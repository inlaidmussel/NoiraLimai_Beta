"""
apply_dave_patch.py — Патч синхронизации DAVE E2EE voice для discord.py 2.7.1.

Исправляет рассинхронизацию MLS-состояния при переходе DAVE в голосовых каналах
(учет connected_user_ids, обработка CLIENTS_CONNECT / CLIENT_DISCONNECT,
корректный порядок prepare_transition / execute_transition и пропуск пакетов
до завершения согласования ключей).

Назначение по версиям discord.py:
- Требуется для: discord.py == 2.7.1 (при установленной библиотеке davey)
- Для более новых версий discord.py (>= 2.8.0 или при несовпадении исходников)
  скрипт проверяет состояние и не модифицирует несовместимый код.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import importlib.util
import shutil
import sys
from pathlib import Path
from typing import List, Optional, Tuple

TARGET_DISCORD_VERSION = "2.7.1"

PatchHunk = Tuple[str, str, str]  # (description, old_code, new_code)

VOICE_STATE_HUNKS: List[PatchHunk] = [
    (
        "Import Set in typing",
        "from typing import TYPE_CHECKING, Optional, Dict, List, Callable, Coroutine, Any, Tuple",
        "from typing import TYPE_CHECKING, Optional, Dict, List, Set, Callable, Coroutine, Any, Tuple",
    ),
    (
        "Track connected_user_ids",
        """        self.dave_downgraded: bool = False

        self._state: ConnectionFlowState = ConnectionFlowState.disconnected""",
        """        self.dave_downgraded: bool = False
        self.connected_user_ids: Set[int] = set()

        self._state: ConnectionFlowState = ConnectionFlowState.disconnected""",
    ),
    (
        "Respect dave_downgraded in can_encrypt",
        """    @property
    def can_encrypt(self) -> bool:
        return self.dave_protocol_version != 0 and self.dave_session != None and self.dave_session.ready""",
        """    @property
    def can_encrypt(self) -> bool:
        return (
            self.dave_protocol_version != 0
            and not self.dave_downgraded
            and self.dave_session is not None
            and self.dave_session.ready
        )""",
    ),
    (
        "Preserve passthrough during DAVE upgrade in reinit_dave_session",
        """    async def reinit_dave_session(self) -> None:
        if self.dave_protocol_version > 0:
            if not has_dave:
                raise RuntimeError('davey library needed in order to use E2EE voice')
            if self.dave_session is not None:
                self.dave_session.reinit(self.dave_protocol_version, self.user.id, self.voice_client.channel.id)
            else:
                self.dave_session = davey.DaveSession(self.dave_protocol_version, self.user.id, self.voice_client.channel.id)

            if self.dave_session is not None:
                await self.voice_client.ws.send_binary(
                    DiscordVoiceWebSocket.MLS_KEY_PACKAGE, self.dave_session.get_serialized_key_package()
                )
        elif self.dave_session:
            self.dave_session.reset()
            self.dave_session.set_passthrough_mode(True, 10)
        pass""",
        """    async def reinit_dave_session(self) -> None:
        self.dave_pending_transitions.clear()
        if self.dave_protocol_version > 0:
            if not has_dave:
                raise RuntimeError('davey library needed in order to use E2EE voice')
            session = self.dave_session
            if session is not None:
                session.reinit(self.dave_protocol_version, self.user.id, self.voice_client.channel.id)
            else:
                session = davey.DaveSession(self.dave_protocol_version, self.user.id, self.voice_client.channel.id)
                self.dave_session = session

            # When upgrading, unencrypted packets are still sent until the transition is executed
            if self.dave_downgraded:
                session.set_passthrough_mode(True)

            await self.voice_client.ws.send_binary(
                DiscordVoiceWebSocket.MLS_KEY_PACKAGE, session.get_serialized_key_package()
            )
        elif self.dave_session:
            self.dave_session.reset()
            self.dave_session.set_passthrough_mode(True)""",
    ),
    (
        "Execute dave_session transition cleanly in _execute_transition",
        """    async def _execute_transition(self, transition_id: int) -> None:
        _log.debug('Executing transition id %d', transition_id)
        if transition_id not in self.dave_pending_transitions:
            _log.warning("Received execute transition, but we don't have a pending transition for id %d", transition_id)
            return

        old_version = self.dave_protocol_version
        self.dave_protocol_version = self.dave_pending_transitions.pop(transition_id)

        if old_version != self.dave_protocol_version and self.dave_protocol_version == 0:
            self.dave_downgraded = True
            _log.debug('DAVE Session downgraded')
        elif transition_id > 0 and self.dave_downgraded:
            self.dave_downgraded = False
            if self.dave_session:
                self.dave_session.set_passthrough_mode(True, 10)
            _log.debug('DAVE Session upgraded')

        # In the future, the session should be signaled too, but for now theres just v1
        _log.debug('Transition id %d executed', transition_id)""",
        """    async def _execute_transition(self, transition_id: int) -> None:
        _log.debug('Executing transition id %d', transition_id)
        if transition_id not in self.dave_pending_transitions:
            _log.warning("Received execute transition, but we don't have a pending transition for id %d", transition_id)
            return

        # ID 0 already gets executed by davey
        if self.dave_session and transition_id != 0:
            try:
                if not self.dave_session.execute_transition(transition_id):
                    self.dave_pending_transitions.pop(transition_id, None)
                    _log.warning('Failed to execute DAVE transition id %d: davey did not execute it', transition_id)
                    return
            except Exception:
                self.dave_pending_transitions.pop(transition_id, None)
                _log.exception('Failed to execute DAVE transition id %d', transition_id)
                return

        old_version = self.dave_protocol_version
        self.dave_protocol_version = self.dave_pending_transitions.pop(transition_id)

        if old_version != self.dave_protocol_version and self.dave_protocol_version == 0:
            self.dave_downgraded = True
            _log.debug('DAVE Session downgraded')
        elif transition_id > 0 and self.dave_downgraded:
            self.dave_downgraded = False
            if self.dave_session:
                self.dave_session.set_passthrough_mode(False, 10)
            _log.debug('DAVE Session upgraded')

        _log.debug('Transition id %d executed', transition_id)""",
    ),
    (
        "Clear connected_user_ids on fresh websocket connection",
        """    async def _connect_websocket(self, resume: bool) -> DiscordVoiceWebSocket:
        seq_ack = -1
        if self.ws is not MISSING:
            seq_ack = self.ws.seq_ack
        ws = await DiscordVoiceWebSocket.from_connection_state(self, resume=resume, hook=self.hook, seq_ack=seq_ack)""",
        """    async def _connect_websocket(self, resume: bool) -> DiscordVoiceWebSocket:
        seq_ack = -1
        if self.ws is not MISSING:
            seq_ack = self.ws.seq_ack
        if not resume:
            self.connected_user_ids.clear()
        ws = await DiscordVoiceWebSocket.from_connection_state(self, resume=resume, hook=self.hook, seq_ack=seq_ack)""",
    ),
]

GATEWAY_HUNKS: List[PatchHunk] = [
    (
        "Handle CLIENTS_CONNECT / CLIENT_DISCONNECT and prepare_transition in received_message",
        """    async def received_message(self, msg: Dict[str, Any]) -> None:
        _log.debug('Voice websocket frame received: %s', msg)
        op = msg['op']
        data = msg['d']  # According to Discord this key is always given
        self.seq_ack = msg.get('seq', self.seq_ack)  # this key could not be given

        if op == self.READY:
            await self.initial_connection(data)
        elif op == self.HEARTBEAT_ACK:
            if self._keep_alive:
                self._keep_alive.ack()
        elif op == self.RESUMED:
            _log.debug('Voice RESUME succeeded.')
        elif op == self.SESSION_DESCRIPTION:
            self._connection.mode = data['mode']
            await self.load_secret_key(data)
            self._connection.dave_protocol_version = data['dave_protocol_version']
            if data['dave_protocol_version'] > 0:
                await self._connection.reinit_dave_session()
        elif op == self.HELLO:
            interval = data['heartbeat_interval'] / 1000.0
            self._keep_alive = VoiceKeepAliveHandler(ws=self, interval=min(interval, 5.0))
            self._keep_alive.start()
        elif self._connection.dave_session:
            state = self._connection
            if op == self.DAVE_PREPARE_TRANSITION:
                _log.debug(
                    'Preparing for DAVE transition id %d for protocol version %d',
                    data['transition_id'],
                    data['protocol_version'],
                )
                state.dave_pending_transitions[data['transition_id']] = data['protocol_version']
                if data['transition_id'] == 0:
                    await state._execute_transition(data['transition_id'])
                else:
                    if data['protocol_version'] == 0 and state.dave_session:
                        state.dave_session.set_passthrough_mode(True, 120)

                    await self.send_transition_ready(data['transition_id'])""",
        """    async def received_message(self, msg: Dict[str, Any]) -> None:
        _log.debug('Voice websocket frame received: %s', msg)
        op = msg['op']
        data = msg['d']  # According to Discord this key is always given
        self.seq_ack = msg.get('seq', self.seq_ack)  # this key could not be given
        state = self._connection

        if op == self.READY:
            await self.initial_connection(data)
        elif op == self.HEARTBEAT_ACK:
            if self._keep_alive:
                self._keep_alive.ack()
        elif op == self.RESUMED:
            _log.debug('Voice RESUME succeeded.')
        elif op == self.SESSION_DESCRIPTION:
            self._connection.mode = data['mode']
            await self.load_secret_key(data)
            self._connection.dave_protocol_version = data['dave_protocol_version']
            self._connection.dave_downgraded = data['dave_protocol_version'] == 0
            if data['dave_protocol_version'] > 0:
                await self._connection.reinit_dave_session()
        elif op == self.HELLO:
            interval = data['heartbeat_interval'] / 1000.0
            self._keep_alive = VoiceKeepAliveHandler(ws=self, interval=min(interval, 5.0))
            self._keep_alive.start()
        elif op == self.CLIENTS_CONNECT:
            self._connection.connected_user_ids.update(int(user_id) for user_id in data['user_ids'])
        elif op == self.CLIENT_DISCONNECT:
            self._connection.connected_user_ids.discard(int(data['user_id']))
        elif state.dave_session:
            if op == self.DAVE_PREPARE_TRANSITION:
                _log.debug(
                    'Preparing for DAVE transition id %d for protocol version %d',
                    data['transition_id'],
                    data['protocol_version'],
                )
                state.dave_pending_transitions[data['transition_id']] = data['protocol_version']
                try:
                    state.dave_session.prepare_transition(data['transition_id'], data['protocol_version'])
                except Exception:
                    _log.exception('Failed to prepare DAVE transition id %d', data['transition_id'])

                if data['protocol_version'] == 0:
                    state.dave_session.set_passthrough_mode(True)

                if data['transition_id'] == 0:
                    await state._execute_transition(data['transition_id'])
                else:
                    await self.send_transition_ready(data['transition_id'])""",
    ),
    (
        "Pass connected_user_ids and prepare_transition in MLS binary handlers",
        """        elif op == self.MLS_PROPOSALS:
            optype = msg[3]
            result = state.dave_session.process_proposals(
                davey.ProposalsOperationType.append if optype == 0 else davey.ProposalsOperationType.revoke, msg[4:]
            )
            if isinstance(result, davey.CommitWelcome):
                await self.send_binary(
                    DiscordVoiceWebSocket.MLS_COMMIT_WELCOME,
                    result.commit + result.welcome if result.welcome else result.commit,
                )
            _log.debug('MLS proposals processed')
        elif op == self.MLS_ANNOUNCE_COMMIT_TRANSITION:
            transition_id = struct.unpack_from('>H', msg, 3)[0]
            try:
                state.dave_session.process_commit(msg[5:])
                if transition_id != 0:
                    state.dave_pending_transitions[transition_id] = state.dave_protocol_version
                    await self.send_transition_ready(transition_id)
                _log.debug('MLS commit processed for transition id %d', transition_id)
            except Exception:
                await state._recover_from_invalid_commit(transition_id)
        elif op == self.MLS_WELCOME:
            transition_id = struct.unpack_from('>H', msg, 3)[0]
            try:
                state.dave_session.process_welcome(msg[5:])
                if transition_id != 0:
                    state.dave_pending_transitions[transition_id] = state.dave_protocol_version
                    await self.send_transition_ready(transition_id)
                _log.debug('MLS welcome processed for transition id %d', transition_id)
            except Exception:
                await state._recover_from_invalid_commit(transition_id)""",
        """        elif op == self.MLS_PROPOSALS:
            optype = msg[3]
            result = state.dave_session.process_proposals(
                davey.ProposalsOperationType.append if optype == 0 else davey.ProposalsOperationType.revoke,
                msg[4:],
                [*state.connected_user_ids, state.user.id],
            )
            if isinstance(result, davey.CommitWelcome):
                await self.send_binary(
                    DiscordVoiceWebSocket.MLS_COMMIT_WELCOME,
                    result.commit + result.welcome if result.welcome else result.commit,
                )
            _log.debug('MLS proposals processed')
        elif op == self.MLS_ANNOUNCE_COMMIT_TRANSITION:
            transition_id = struct.unpack_from('>H', msg, 3)[0]
            try:
                if not state.dave_session.process_commit(msg[5:]):
                    _log.debug('MLS commit ignored for transition id %d', transition_id)
                    return
                state.dave_session.prepare_transition(transition_id, state.dave_session.protocol_version)
                if transition_id != 0:
                    state.dave_pending_transitions[transition_id] = state.dave_protocol_version
                    await self.send_transition_ready(transition_id)
                _log.debug('MLS commit processed for transition id %d', transition_id)
            except Exception:
                await state._recover_from_invalid_commit(transition_id)
        elif op == self.MLS_WELCOME:
            transition_id = struct.unpack_from('>H', msg, 3)[0]
            try:
                # Welcome rosters include ourselves
                state.dave_session.process_welcome(msg[5:], [*state.connected_user_ids, state.user.id])
                state.dave_session.prepare_transition(transition_id, state.dave_session.protocol_version)
                if transition_id != 0:
                    state.dave_pending_transitions[transition_id] = state.dave_protocol_version
                    await self.send_transition_ready(transition_id)
                _log.debug('MLS welcome processed for transition id %d', transition_id)
            except Exception:
                await state._recover_from_invalid_commit(transition_id)""",
    ),
]

VOICE_CLIENT_HUNKS: List[PatchHunk] = [
    (
        "Drop pre-transition frames before dave_session.can_encrypt is ready",
        """    def _get_voice_packet(self, data: bytes):
        packet = (
            self._connection.dave_session.encrypt_opus(data)
            if self._connection.dave_session and self._connection.can_encrypt
            else data
        )""",
        """    def _get_voice_packet(self, data: bytes) -> Optional[bytes]:
        packet = data
        if self._connection.dave_session and self._connection.can_encrypt:
            # After a welcome, we dont yet have a key until the transition is executed,
            # so we need to drop outgoing frames until then to avoid leakage
            if not self._connection.dave_session.can_encrypt:
                return None
            packet = self._connection.dave_session.encrypt_opus(data)""",
    ),
    (
        "Skip send_packet when _get_voice_packet returns None",
        """        packet = self._get_voice_packet(encoded_data)
        try:
            self._connection.send_packet(packet)
        except OSError:
            _log.debug('A packet has been dropped (seq: %s, timestamp: %s)', self.sequence, self.timestamp)""",
        """        packet = self._get_voice_packet(encoded_data)
        if packet is not None:
            try:
                self._connection.send_packet(packet)
            except OSError:
                _log.debug('A packet has been dropped (seq: %s, timestamp: %s)', self.sequence, self.timestamp)""",
    ),
]

PATCH_SPECS: List[Tuple[str, List[PatchHunk]]] = [
    ("voice_state.py", VOICE_STATE_HUNKS),
    ("gateway.py", GATEWAY_HUNKS),
    ("voice_client.py", VOICE_CLIENT_HUNKS),
]


def find_discord_package_dir() -> Optional[Path]:
    """Динамически находит установленный пакет discord через importlib.util.find_spec."""
    spec = importlib.util.find_spec("discord")
    if spec is None:
        return None
    if spec.origin:
        return Path(spec.origin).resolve().parent
    if spec.submodule_search_locations:
        for loc in spec.submodule_search_locations:
            p = Path(loc).resolve()
            if p.exists():
                return p
    return None


def get_discord_version() -> str:
    """Возвращает версию установленного пакета discord.py."""
    for pkg_name in ("discord.py", "py-cord", "discord"):
        try:
            return importlib.metadata.version(pkg_name)
        except importlib.metadata.PackageNotFoundError:
            continue
    return "unknown"


def check_or_apply_file(file_path: Path, hunks: List[PatchHunk], dry_run: bool = False) -> Tuple[int, int, int]:
    """
    Проверяет или применяет патч к одному файлу.
    Возвращает кортеж (applied_now, already_applied, unmatched).
    """
    content = file_path.read_text(encoding="utf-8")
    updated = content
    applied = 0
    already = 0
    unmatched = 0

    for desc, old_code, new_code in hunks:
        if new_code in updated:
            already += 1
        elif old_code in updated:
            updated = updated.replace(old_code, new_code, 1)
            applied += 1
        else:
            print(f"  [!] Hunk did not match in {file_path.name}: {desc}")
            unmatched += 1

    if applied > 0 and not dry_run:
        bak_path = file_path.with_suffix(file_path.suffix + ".bak")
        if not bak_path.exists():
            shutil.copy2(file_path, bak_path)
            print(f"Backed up {file_path.name} -> {bak_path.name}")
        file_path.write_text(updated, encoding="utf-8")
        print(f"Updated {file_path.name} ({applied} change(s) applied)")

    return applied, already, unmatched


def restore_backups(discord_dir: Path) -> int:
    restored = 0
    for filename, _ in PATCH_SPECS:
        target = discord_dir / filename
        bak = target.with_suffix(target.suffix + ".bak")
        if bak.exists():
            shutil.copy2(bak, target)
            print(f"Restored {filename} from {bak.name}")
            restored += 1
    return restored


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Apply or check discord.py 2.7.1 DAVE E2EE voice patch.")
    parser.add_argument("--check", action="store_true", help="Only inspect whether the patch is needed/applied.")
    parser.add_argument("--restore", action="store_true", help="Restore original .bak files if present.")
    args = parser.parse_args(argv)

    discord_dir = find_discord_package_dir()
    if not discord_dir or not discord_dir.exists():
        print("Error: package 'discord' was not found in the active Python environment.")
        return 1

    version = get_discord_version()
    print(f"Found discord package at: {discord_dir} (discord.py version: {version})")

    if args.restore:
        count = restore_backups(discord_dir)
        print(f"Restored {count} file(s).")
        return 0

    if version != "unknown" and version != TARGET_DISCORD_VERSION:
        print(
            f"Note: This patch targets discord.py == {TARGET_DISCORD_VERSION}, "
            f"detected {version}. Checking file compatibility safely..."
        )

    total_applied = 0
    total_already = 0
    total_unmatched = 0

    for filename, hunks in PATCH_SPECS:
        file_path = discord_dir / filename
        if not file_path.exists():
            print(f"Warning: {file_path} does not exist; skipping.")
            continue
        applied, already, unmatched = check_or_apply_file(file_path, hunks, dry_run=args.check)
        total_applied += applied
        total_already += already
        total_unmatched += unmatched

    total_hunks = sum(len(h) for _, h in PATCH_SPECS)

    if total_already == total_hunks:
        print("DAVE E2EE patch is already applied (no changes needed).")
        return 0
    if args.check:
        print(
            f"Check result: {total_applied} hunk(s) pending, "
            f"{total_already} already applied, {total_unmatched} unmatched."
        )
        return 0 if total_unmatched == 0 else 2
    if total_applied > 0 and total_unmatched == 0:
        print("All DAVE patches applied successfully!")
        return 0
    if total_unmatched > 0 and total_applied == 0:
        print("Patch not required or source layout differs from discord.py 2.7.1; no files modified.")
        return 0
    print(f"Partial patch result: applied={total_applied}, already={total_already}, unmatched={total_unmatched}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
