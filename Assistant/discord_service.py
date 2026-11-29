"""
discord_service.py - Служба управления и мониторинга Discord-бота NoiraLimai.
Обеспечивает:
1. Запуск, остановку и мониторинг фонового процесса бота (discord_bot.py) через pythonw.exe
2. Проверку валидности Discord Bot Token через официальный REST API без запуска процесса
3. Чтение статуса моста (подключенные сервера, аптайм, ошибки)
4. Управление автозагрузкой бота в Windows
"""

import sys
import os
import json
import time
import uuid
import winreg
import urllib.request
import urllib.error
import subprocess
from pathlib import Path
from typing import Optional, Dict, Any, Tuple, List, Union
from datetime import datetime

import psutil

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from shared.process_utils import find_python_runner as _shared_find_python_runner
from shared.system_event_hub import emit_event, emit_probe

# Пути (динамические относительно корня проекта для переносимости на GitHub)
BASE_DIR = Path(__file__).resolve().parent.parent
DISCORD_BOT_DIR = BASE_DIR / "discordbot"
DISCORD_BOT_SCRIPT = DISCORD_BOT_DIR / "discord_bot.py"
DISCORD_CONFIG_FILE = DISCORD_BOT_DIR / "discord_config.json"
DISCORD_BRIDGE_FILE = DISCORD_BOT_DIR / "bot_control_bridge.json"
DISCORD_INCOMING_FILE = DISCORD_BOT_DIR / "discord_incoming.json"
DISCORD_OUTGOING_FILE = DISCORD_BOT_DIR / "discord_outgoing.json"
DISCORD_LOG_FILE = DISCORD_BOT_DIR / "discord_bot.log"
DISCORD_ACTIVITY_LOG = DISCORD_BOT_DIR / "discord_activity.log"
DISCORD_ACTIVITY_JSON = DISCORD_BOT_DIR / "discord_activity.json"

STARTUP_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_APP_NAME = "NoiraLimai_DiscordBot"


def find_python_runner() -> str:
    """Возвращает абсолютный путь к pythonw.exe или python.exe (с приоритетом .venv)."""
    return _shared_find_python_runner(prefer_gui=True, project_root=BASE_DIR)


class DiscordBotService:
    def __init__(self):
        self._cache_procs: List[psutil.Process] = []
        self._cache_ts: float = 0.0
        self._last_set_volume: Optional[int] = None
        self._last_set_volume_ts: float = 0.0

    @staticmethod
    def _is_own_bot_cmdline(cmd: List[str]) -> bool:
        expected_script = os.path.normcase(os.path.abspath(str(DISCORD_BOT_SCRIPT)))
        expected_dir = os.path.normcase(os.path.abspath(str(DISCORD_BOT_DIR)))
        for arg in cmd:
            if not arg:
                continue
            norm_arg = os.path.normcase(os.path.abspath(arg)) if "discord_bot.py" in arg.lower() else os.path.normcase(arg)
            if norm_arg == expected_script or expected_script in os.path.normcase(arg):
                return True
            if "discord_bot.py" in arg.lower() and expected_dir in norm_arg:
                return True
        return False

    @staticmethod
    def _find_foreign_bot_processes() -> List[psutil.Process]:
        """Ищет зависшие процессы discord_bot.py из других каталогов проекта (например старой копии PC)."""
        foreign: List[psutil.Process] = []
        for p in psutil.process_iter(["pid", "name"]):
            try:
                name = (p.info["name"] or "").lower()
                if "python" in name or "noiralimai" in name:
                    cmd = p.cmdline() or []
                    if any("discord_bot.py" in arg.lower() for arg in cmd) and not DiscordBotService._is_own_bot_cmdline(cmd):
                        foreign.append(p)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        return foreign

    def find_bot_processes(self, force: bool = False) -> List[psutil.Process]:
        now = time.time()
        if not force and (now - self._cache_ts) < 1.5:
            return self._cache_procs

        found = []
        for p in psutil.process_iter(["pid", "name"]):
            try:
                name = (p.info["name"] or "").lower()
                if "python" in name or "noiralimai" in name:
                    cmd = p.cmdline() or []
                    if self._is_own_bot_cmdline(cmd):
                        found.append(p)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

        self._cache_procs = found
        self._cache_ts = now
        return found

    def is_running(self) -> bool:
        """Проверяет, работает ли бот в данный момент."""
        return len(self.find_bot_processes()) > 0

    def get_process_info(self) -> Optional[Dict[str, Any]]:
        procs = self.find_bot_processes()
        if not procs:
            return None
        proc = procs[0]
        try:
            create_time = datetime.fromtimestamp(proc.create_time()).strftime("%H:%M:%S")
            mem_mb = round(proc.memory_info().rss / (1024 * 1024), 1)
            return {
                "running": True,
                "pid": proc.pid,
                "name": proc.name(),
                "started_at": create_time,
                "memory_mb": mem_mb,
            }
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            return None

    def get_bridge_status(self) -> Dict[str, Any]:
        """Возвращает информацию из bot_control_bridge.json, нормализуя ключи для UI и команд."""
        if not DISCORD_BRIDGE_FILE.exists():
            return {"status": "offline", "is_voice_connected": False, "player": {}}
        try:
            data = json.loads(DISCORD_BRIDGE_FILE.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return {"status": "unknown", "is_voice_connected": False, "player": {}}

            vc = data.get("voice", {})
            data["is_voice_connected"] = vc.get("connected", False)
            data["voice_channel_name"] = vc.get("channel_name", "")
            data["voice_guild_name"] = vc.get("guild_name", "")

            music = data.get("music", {})
            cur = music.get("current_track") or {}
            vol = music.get("volume", 50)
            if getattr(self, "_last_set_volume", None) is not None and (time.time() - getattr(self, "_last_set_volume_ts", 0.0) < 2.5):
                vol = self._last_set_volume
            data["player"] = {
                "is_playing": music.get("is_playing", False),
                "is_paused": music.get("is_paused", False),
                "title": cur.get("title", ""),
                "duration_str": cur.get("duration", ""),
                "requester": cur.get("requester", ""),
                "volume": vol,
                "queue": music.get("queue", [])
            }
            if data.get("guilds"):
                data["guild_name"] = data["guilds"][0]
            return data
        except Exception:
            return {"status": "unknown", "is_voice_connected": False, "player": {}}

    # -------------------------------------------------------------------------
    # Двухсторонний мост NoiraLimai <-> Discord
    # -------------------------------------------------------------------------
    def _has_configured_token(self) -> bool:
        if os.environ.get("DISCORD_BOT_TOKEN", "").strip():
            return True
        if DISCORD_CONFIG_FILE.exists():
            try:
                cfg = json.loads(DISCORD_CONFIG_FILE.read_text(encoding="utf-8"))
                return bool(str(cfg.get("token", "") or "").strip())
            except Exception:
                pass
        return False

    def _enqueue_outgoing_command(
        self, action: str, params: Optional[Dict[str, Any]] = None
    ) -> Tuple[bool, str, str]:
        """Добавляет команду в discord_outgoing.json и возвращает `(ok, message, cmd_id)`."""
        cmd_id = str(uuid.uuid4())
        cmd = {
            "id": cmd_id,
            "action": action,
            "params": params or {},
            "timestamp": time.time(),
            "status": "pending",
        }
        try:
            items = []
            if DISCORD_OUTGOING_FILE.exists():
                try:
                    raw = DISCORD_OUTGOING_FILE.read_text(encoding="utf-8").strip()
                    if raw:
                        parsed = json.loads(raw)
                        if isinstance(parsed, list):
                            items = parsed
                except Exception:
                    items = []
            if action == "volume":
                items = [
                    it for it in items
                    if not (it.get("action") == "volume" and it.get("status") == "pending")
                ]
            items.append(cmd)
            if len(items) > 30:
                items = items[-30:]
            DISCORD_OUTGOING_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
            return True, f"Команда «{action}» передана в Discord-бот.", cmd_id
        except Exception as e:
            return False, f"Ошибка отправки команды в Discord-бот: {e}", ""

    def send_outgoing_command(self, action: str, params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
        """Записывает команду в discord_outgoing.json для выполнения Discord-ботом."""
        ok, msg, _ = self._enqueue_outgoing_command(action, params)
        return ok, msg

    def send_outgoing_command_and_wait(
        self,
        action: str,
        params: Optional[Dict[str, Any]] = None,
        *,
        timeout: float = 4.0,
        auto_start: bool = True,
    ) -> Tuple[bool, str]:
        """
        Отправляет команду Discord-боту (при необходимости автоматически запуская его,
        если токен настроен) и дожидается реального ответа из моста `discord_outgoing.json`.
        """
        if not self.is_running():
            if auto_start and self._has_configured_token():
                ok_start, start_msg = self.start_bot()
                if not ok_start:
                    return False, start_msg
                # Ждём выхода бота в статус online в bot_control_bridge.json
                deadline_online = time.monotonic() + 7.0
                while time.monotonic() < deadline_online:
                    st = self.get_bridge_status()
                    if st.get("status") == "online" and (time.time() - float(st.get("updated_at") or 0.0)) < 15.0:
                        break
                    time.sleep(0.2)
            else:
                return (
                    False,
                    "Discord-бот сейчас не запущен. Скажите «Запусти дискорд бота» или включите его в разделе «Интеграции».",
                )

        ok, msg, cmd_id = self._enqueue_outgoing_command(action, params)
        if not ok or not cmd_id:
            return ok, msg

        deadline = time.monotonic() + max(0.2, float(timeout))
        while time.monotonic() < deadline:
            time.sleep(0.15)
            try:
                if not DISCORD_OUTGOING_FILE.exists():
                    continue
                items = json.loads(DISCORD_OUTGOING_FILE.read_text(encoding="utf-8"))
                for it in items:
                    if it.get("id") == cmd_id:
                        st_val = it.get("status")
                        if st_val == "completed":
                            return True, str(it.get("result") or msg)
                        if st_val == "error":
                            return False, str(it.get("error") or "Ошибка выполнения команды Discord-ботом.")
            except Exception:
                continue

        return True, msg

    def send_message(
        self,
        text: str,
        channel_id: Optional[int] = None,
        channel_name: str = "",
    ) -> Tuple[bool, str]:
        params: Dict[str, Any] = {"text": text, "channel_id": channel_id}
        if channel_name:
            params["channel_name"] = channel_name
        return self.send_outgoing_command_and_wait("send_message", params, timeout=3.5, auto_start=True)

    def play_music(self, query: str) -> Tuple[bool, str]:
        return self.send_outgoing_command_and_wait("play", {"query": query}, timeout=5.0, auto_start=True)

    def play_playlist(self, name: str) -> Tuple[bool, str]:
        return self.send_outgoing_command_and_wait("playlist", {"name": name}, timeout=5.0, auto_start=True)

    def add_track_to_playlist(self, playlist_name: str = "Избранное") -> Tuple[bool, str]:
        return self.send_outgoing_command_and_wait(
            "add_to_playlist",
            {"playlist_name": (playlist_name or "Избранное").strip() or "Избранное"},
            timeout=3.5,
            auto_start=False,
        )

    def pause_music(self) -> Tuple[bool, str]:
        return self.send_outgoing_command_and_wait("pause", timeout=2.5, auto_start=False)

    def resume_music(self) -> Tuple[bool, str]:
        return self.send_outgoing_command_and_wait("resume", timeout=2.5, auto_start=False)

    def skip_music(self) -> Tuple[bool, str]:
        return self.send_outgoing_command_and_wait("skip", timeout=2.5, auto_start=False)

    def stop_music(self) -> Tuple[bool, str]:
        return self.send_outgoing_command_and_wait("stop", timeout=2.5, auto_start=False)

    def set_volume(self, volume: int) -> Tuple[bool, str]:
        self._last_set_volume = max(0, min(100, int(volume)))
        self._last_set_volume_ts = time.time()
        return self.send_outgoing_command_and_wait(
            "volume", {"volume": self._last_set_volume}, timeout=2.5, auto_start=False
        )

    def remove_track(self, index: int) -> Tuple[bool, str]:
        return self.send_outgoing_command_and_wait("remove", {"index": index}, timeout=2.5, auto_start=False)

    def join_voice(self, channel: str = "") -> Tuple[bool, str]:
        params = {"channel": channel.strip()} if (channel or "").strip() else {}
        return self.send_outgoing_command_and_wait("join", params, timeout=5.0, auto_start=True)

    def leave_voice(self) -> Tuple[bool, str]:
        return self.send_outgoing_command_and_wait("leave", timeout=3.0, auto_start=False)

    def say_in_voice(self, text: str) -> Tuple[bool, str]:
        return self.send_outgoing_command_and_wait("say", {"text": text}, timeout=5.0, auto_start=True)

    def start_stream(self) -> Tuple[bool, str]:
        return self.send_outgoing_command_and_wait("stream_start", timeout=4.5, auto_start=True)

    def stop_stream(self) -> Tuple[bool, str]:
        return self.send_outgoing_command_and_wait("stream_stop", timeout=3.0, auto_start=False)

    def execute_command(self, command: str) -> Tuple[bool, str]:
        """Отправляет команду (!say, !play, !volume, !status и т.д.) в Discord-бот."""
        return self.send_outgoing_command_and_wait("execute_command", {"command": command}, timeout=4.0, auto_start=True)

    def get_pending_incoming_events(self) -> List[Dict[str, Any]]:
        """Извлекает новые входящие события из Discord и помечает их прочитанными."""
        if not DISCORD_INCOMING_FILE.exists():
            return []
        try:
            raw = DISCORD_INCOMING_FILE.read_text(encoding="utf-8").strip()
            if not raw:
                return []
            items = json.loads(raw)
            if not isinstance(items, list) or not items:
                return []

            pending = [ev for ev in items if ev.get("status") == "pending"]
            if not pending:
                return []

            # Помечаем прочитанными
            for ev in items:
                if ev.get("status") == "pending":
                    ev["status"] = "read"

            if len(items) > 50:
                items = items[-50:]

            DISCORD_INCOMING_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
            return pending
        except Exception:
            return []

    def verify_token(self, token: str) -> Tuple[bool, str, Dict[str, Any]]:
        """
        Проверяет валидность Discord Bot Token через официальный Discord REST API.
        Возвращает (успех, сообщение, данные_бота).
        """
        token = token.strip()
        if not token:
            return False, "Токен не может быть пустым.", {}

        # Если пользователь случайно скопировал с префиксом 'Bot '
        if token.lower().startswith("bot "):
            token = token[4:].strip()

        url = "https://discord.com/api/v10/users/@me"
        headers = {
            "Authorization": f"Bot {token}",
            "User-Agent": "NoiraLimaiBot (https://github.com, 2.0)"
        }
        req = urllib.request.Request(url, headers=headers)

        try:
            emit_probe("Discord REST API (/users/@me)", "start", "Проверка Bot Token", component="DiscordAPI")
            with urllib.request.urlopen(req, timeout=6.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                username = data.get("username", "")
                discrim = data.get("discriminator", "0")
                tag = f"{username}#{discrim}" if discrim != "0" else username
                bot_id = data.get("id", "")
                emit_probe("Discord REST API (/users/@me)", "success", f"Токен валиден: {tag} (ID: {bot_id})", component="DiscordAPI")
                return True, f"Токен валиден! Бот: {tag} (ID: {bot_id})", data
        except urllib.error.HTTPError as e:
            emit_probe("Discord REST API (/users/@me)", "error", f"HTTP {e.code}: {e.reason}", component="DiscordAPI")
            if e.code == 401:
                return False, "Ошибка авторизации: неверный Bot Token (HTTP 401 Unauthorized).", {}
            elif e.code == 403:
                return False, "Доступ заблокирован (HTTP 403 Forbidden).", {}
            else:
                return False, f"Ошибка Discord API: HTTP {e.code}", {}
        except urllib.error.URLError as e:
            emit_probe("Discord REST API (/users/@me)", "error", str(e.reason), component="DiscordAPI")
            return False, f"Ошибка сетевого подключения: {e.reason}", {}
        except Exception as e:
            emit_probe("Discord REST API (/users/@me)", "error", str(e), component="DiscordAPI")
            return False, f"Непредвиденная ошибка: {e}", {}

    def start_bot(self) -> Tuple[bool, str]:
        """Запускает Discord-бота из текущего проекта в скрытом фоновом режиме через pythonw."""
        if self.is_running():
            return True, "Discord-бот уже запущен и работает в фоновом режиме."

        # Останавливаем старую копию discord_bot.py из другого каталога, если она висит с тем же токеном
        for fp in self._find_foreign_bot_processes():
            try:
                emit_event("discord", "WARNING", "DiscordService", f"Останавливаю стороннюю копию discord_bot.py (PID {fp.pid}) перед запуском актуального бота")
                fp.terminate()
                fp.wait(timeout=2.0)
            except Exception:
                try:
                    fp.kill()
                except Exception:
                    pass

        if not DISCORD_BOT_SCRIPT.exists():
            emit_event("discord", "ERROR", "DiscordService", "Файл скрипта discord_bot.py не найден", str(DISCORD_BOT_SCRIPT))
            return False, f"Файл скрипта бота не найден: {DISCORD_BOT_SCRIPT}"

        emit_event("discord", "INFO", "DiscordService", "Запуск процесса Discord-бота (--hidden)")
        runner = find_python_runner()
        noira_exe = BASE_DIR / "Assistant" / "NoiraLimai.exe"
        is_admin = False
        try:
            import ctypes
            is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            is_admin = False
        use_branded_exe = is_admin and noira_exe.exists()
        try:
            # Используем WMI для запуска независимого системного процесса, не привязанного к Job Object
            if use_branded_exe:
                cmdline = f'"{noira_exe}" --noira-worker "{DISCORD_BOT_SCRIPT}" --hidden'
            else:
                cmdline = f'"{runner}" "{DISCORD_BOT_SCRIPT}" --hidden'
            ps_script = f"Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{{CommandLine = '{cmdline}'; CurrentDirectory = '{DISCORD_BOT_DIR}'}}"
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_script],
                creationflags=subprocess.CREATE_NO_WINDOW,
                capture_output=True,
                text=True,
                check=False
            )
            time.sleep(1.5)
            self._cache_ts = 0.0  # Сбрасываем кэш
            if self.is_running():
                emit_event("discord", "SUCCESS", "DiscordService", "Discord-бот успешно запущен (WMI)")
                return True, "Discord-бот успешно запущен в фоновом режиме!"

            # Fallback Start-Process
            emit_event("discord", "WARNING", "DiscordService", "WMI-запуск не подтвердился, пробуем Start-Process", (res.stderr or "").strip())
            if use_branded_exe:
                ps_fallback = f"Start-Process '{noira_exe}' -ArgumentList '--noira-worker', '{DISCORD_BOT_SCRIPT}', '--hidden' -WorkingDirectory '{DISCORD_BOT_DIR}'"
            else:
                ps_fallback = f"Start-Process '{runner}' -ArgumentList '{DISCORD_BOT_SCRIPT}', '--hidden' -WorkingDirectory '{DISCORD_BOT_DIR}'"
            subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_fallback],
                creationflags=subprocess.CREATE_NO_WINDOW,
                check=False
            )
            time.sleep(1.0)
            self._cache_ts = 0.0
            emit_event("discord", "SUCCESS", "DiscordService", "Discord-бот запущен (fallback Start-Process)")
            return True, "Discord-бот успешно запущен в фоновом режиме!"
        except Exception as e:
            emit_event("discord", "ERROR", "DiscordService", f"Ошибка запуска процесса Discord-бота: {e}")
            return False, f"Ошибка запуска процесса Discord-бота: {e}"

    def stop_bot(self) -> Tuple[bool, str]:
        """Останавливает процесс Discord-бота."""
        procs = self.find_bot_processes(force=True)
        if not procs:
            return True, "Discord-бот не был запущен."

        killed = 0
        for p in procs:
            try:
                p.terminate()
                p.wait(timeout=2.0)
                killed += 1
            except Exception:
                try:
                    p.kill()
                    killed += 1
                except Exception:
                    pass

        self._cache_ts = 0.0
        return True, f"Discord-бот успешно остановлен (завершено процессов: {killed})."

    def restart_bot(self) -> Tuple[bool, str]:
        self.stop_bot()
        time.sleep(1.0)
        return self.start_bot()

    def get_master_password(self) -> str:
        """Возвращает актуальный мастер-пароль подтверждения доступа (единый с Telegram)."""
        if DISCORD_CONFIG_FILE.exists():
            try:
                cfg = json.loads(DISCORD_CONFIG_FILE.read_text(encoding="utf-8"))
                pw = cfg.get("master_password")
                if pw and isinstance(pw, str) and pw.strip():
                    return pw.strip()
            except Exception:
                pass
        cfg_path = BASE_DIR / "Assistant" / "integrations_config.json"
        if cfg_path.exists():
            try:
                cdata = json.loads(cfg_path.read_text(encoding="utf-8"))
                pw = cdata.get("telegram_bot", {}).get("master_password")
                if pw and isinstance(pw, str) and pw.strip():
                    return pw.strip()
            except Exception:
                pass
        tg_cfg = BASE_DIR / "tgbotforpc" / "bot_config.json"
        if tg_cfg.exists():
            try:
                tc = json.loads(tg_cfg.read_text(encoding="utf-8"))
                pw = tc.get("master_password")
                if pw and isinstance(pw, str) and pw.strip():
                    return pw.strip()
            except Exception:
                pass
        return ""

    def get_authorized_users(self) -> List[int]:
        auth_file = DISCORD_BOT_DIR / "authorized_users.json"
        if auth_file.exists():
            try:
                data = json.loads(auth_file.read_text(encoding="utf-8"))
                return data.get("users", [])
            except Exception:
                pass
        return []

    def get_authorized_users_detailed(self) -> List[Dict[str, Any]]:
        """Возвращает детальный список доверенных пользователей с именами."""
        auth_file = DISCORD_BOT_DIR / "authorized_users.json"
        users = []
        user_names = {}
        if auth_file.exists():
            try:
                data = json.loads(auth_file.read_text(encoding="utf-8"))
                users = data.get("users", [])
                user_names = data.get("user_names", {})
            except Exception:
                pass

        from shared import read_env_var

        raw_owner = read_env_var("DISCORD_OWNER_ID", "")
        owner_id = int(raw_owner) if raw_owner.isdigit() else 0
        result = []
        for idx, u in enumerate(users):
            uid_str = str(u)
            name = user_names.get(uid_str, "")
            is_owner = (int(u) == owner_id) if owner_id else (idx == 0)
            if not name:
                name = "Владелец ПК" if is_owner else f"Пользователь {u}"
            result.append({
                "id": int(u),
                "name": name,
                "is_owner": is_owner
            })
        return result

    def add_authorized_user(self, user_id_or_input: Union[int, str], display_name: str = "") -> Tuple[bool, str]:
        """Добавляет пользователя в список доверенных."""
        auth_file = DISCORD_BOT_DIR / "authorized_users.json"
        raw_val = str(user_id_or_input).strip()
        if not raw_val:
            return False, "Укажите ID пользователя Discord."

        try:
            uid = int(raw_val)
        except ValueError:
            return False, "Укажите числовой ID пользователя Discord (ПКМ по профилю в Discord -> Копировать ID пользователя)."

        current_data = {"users": [], "user_names": {}}
        if auth_file.exists():
            try:
                loaded = json.loads(auth_file.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    current_data["users"] = loaded.get("users", [])
                    current_data["user_names"] = loaded.get("user_names", {})
            except Exception:
                pass

        if uid in current_data["users"]:
            return False, f"Пользователь с ID {uid} уже есть в списке доверенных."

        current_data["users"].append(uid)
        lbl_name = display_name.strip() if display_name else f"ID: {uid}"
        current_data["user_names"][str(uid)] = lbl_name

        try:
            auth_file.write_text(json.dumps(current_data, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception as e:
            return False, f"Ошибка сохранения: {e}"

        if DISCORD_CONFIG_FILE.exists():
            try:
                cfg = json.loads(DISCORD_CONFIG_FILE.read_text(encoding="utf-8"))
                cfg["authorized_users"] = current_data["users"]
                DISCORD_CONFIG_FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
            except Exception:
                pass

        return True, f"Пользователь {lbl_name} добавлен в доверенные!"

    def remove_authorized_user(self, user_id: Union[int, str]) -> Tuple[bool, str]:
        """Удаляет пользователя из доверенных (отзывает доступ)."""
        auth_file = DISCORD_BOT_DIR / "authorized_users.json"
        try:
            uid = int(user_id)
        except Exception:
            return False, "Некорректный ID пользователя."

        current_data = {"users": [], "user_names": {}}
        if auth_file.exists():
            try:
                loaded = json.loads(auth_file.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    current_data["users"] = loaded.get("users", [])
                    current_data["user_names"] = loaded.get("user_names", {})
            except Exception:
                pass

        if uid not in current_data["users"]:
            return False, f"Пользователь с ID {uid} не найден в списке."

        current_data["users"] = [u for u in current_data["users"] if u != uid]
        removed_name = current_data["user_names"].pop(str(uid), f"ID {uid}")

        try:
            auth_file.write_text(json.dumps(current_data, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception as e:
            return False, f"Ошибка сохранения: {e}"

        if DISCORD_CONFIG_FILE.exists():
            try:
                cfg = json.loads(DISCORD_CONFIG_FILE.read_text(encoding="utf-8"))
                cfg["authorized_users"] = current_data["users"]
                DISCORD_CONFIG_FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
            except Exception:
                pass

        return True, f"Доступ для {removed_name} успешно отозван."

    def reset_authorized_users(self) -> Tuple[bool, str]:
        auth_file = DISCORD_BOT_DIR / "authorized_users.json"
        try:
            auth_file.write_text(json.dumps({"users": []}, indent=2), encoding="utf-8")
        except Exception:
            pass
        if DISCORD_CONFIG_FILE.exists():
            try:
                cfg = json.loads(DISCORD_CONFIG_FILE.read_text(encoding="utf-8"))
                cfg["authorized_users"] = []
                DISCORD_CONFIG_FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
            except Exception:
                pass
        return True, "Список авторизованных пользователей Discord успешно сброшен."

    def is_windows_autostart_enabled(self) -> bool:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_REG_PATH, 0, winreg.KEY_READ) as key:
                winreg.QueryValueEx(key, STARTUP_APP_NAME)
                return True
        except FileNotFoundError:
            return False
        except Exception:
            return False

    def set_windows_autostart(self, enable: bool) -> Tuple[bool, str]:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
                if enable:
                    runner = find_python_runner()
                    cmd = f'"{runner}" "{DISCORD_BOT_SCRIPT}" --hidden'
                    winreg.SetValueEx(key, STARTUP_APP_NAME, 0, winreg.REG_SZ, cmd)
                    return True, "Автозагрузка Discord-бота в Windows успешно включена!"
                else:
                    try:
                        winreg.DeleteValue(key, STARTUP_APP_NAME)
                        return True, "Автозагрузка Discord-бота отключена."
                    except FileNotFoundError:
                        return True, "Автозагрузка уже отключена."
        except Exception as e:
            return False, f"Ошибка реестра Windows: {e}"

    def get_activity_log(self, limit: int = 30, category: Optional[str] = None) -> List[Dict[str, Any]]:
        """Возвращает последние события из discord_activity.json (самые свежие первыми)."""
        if not DISCORD_ACTIVITY_JSON.exists():
            return []
        try:
            raw = DISCORD_ACTIVITY_JSON.read_text(encoding="utf-8").strip()
            if not raw:
                return []
            data = json.loads(raw)
            if not isinstance(data, list):
                return []
            if category and category.strip().lower() not in ("all", "все", ""):
                cat = category.strip().lower()
                data = [e for e in data if e.get("category") == cat]
            return list(reversed(data[-limit:]))
        except Exception:
            return []

    def clear_activity_log(self) -> bool:
        """Очищает журнал активности Discord-бота."""
        try:
            DISCORD_ACTIVITY_JSON.write_text("[]", encoding="utf-8")
            if DISCORD_ACTIVITY_LOG.exists():
                DISCORD_ACTIVITY_LOG.write_text(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] Журнал активности очищен пользователем.\n", encoding="utf-8")
            return True
        except Exception:
            return False

    def get_activity_log_path(self) -> Path:
        """Возвращает абсолютный путь к discord_activity.log."""
        return DISCORD_ACTIVITY_LOG


# Глобальный синглтон службы
global_discord_service = DiscordBotService()
