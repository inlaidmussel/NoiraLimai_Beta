"""
discord_rpc_service.py - Динамический Discord Rich Presence в стиле Spotify для NoiraMusic.
Показывает исключительно активно играющий трек (ActivityType.LISTENING = 2,
чистая обложка, название, артист, альбом при наведении и живая полоса прогресса).
При паузе или остановке мгновенно очищает статус (rpc.clear()).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import threading
import time
from typing import Any, Dict, Optional


DEFAULT_DISCORD_CLIENT_ID = "1317401189993578526"
DEFAULT_RPC_CONFIG_PATH = Path(__file__).resolve().parent.parent / "data" / "discord_rpc_config.json"


def _clamp_rpc_str(text: str, min_len: int = 2, max_len: int = 128, fallback: str = "NoiraMusic") -> str:
    clean = str(text or "").strip()
    if len(clean) < min_len:
        clean = fallback
    if len(clean) > max_len:
        clean = clean[: max_len - 1].rstrip() + "…"
    return clean


class DiscordRPCManager:
    """Асинхронный фоновый менеджер Discord Rich Presence (только NoiraMusic, стиль Spotify)."""

    def __init__(self, config_path: Optional[Path] = None) -> None:
        self.config_path = Path(config_path) if config_path else DEFAULT_RPC_CONFIG_PATH
        self._lock = threading.RLock()
        self._wake_event = threading.Event()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self._enabled: bool = True
        self._client_id: str = DEFAULT_DISCORD_CLIENT_ID
        self._load_config()

        self._rpc: Any = None
        self._rpc_loop: Any = None
        self._connected: bool = False
        self._connected_client_id: str = ""
        self._last_error: str = ""
        self._last_reconnect_try: float = 0.0
        self._last_payload_sig: str = ""
        self._last_push_ts: float = 0.0

        # Состояние текущего трека NoiraMusic
        self._music_status: str = "idle"
        self._track_title: str = ""
        self._track_artist: str = ""
        self._album_title: str = ""
        self._track_cover_url: str = ""
        self._pos_ms: int = 0
        self._dur_ms: int = 0
        self._pos_updated_mono: float = time.monotonic()

    def _load_config(self) -> None:
        with self._lock:
            if not self.config_path.exists():
                return
            try:
                data = json.loads(self.config_path.read_text(encoding="utf-8", errors="ignore"))
                if isinstance(data, dict):
                    self._enabled = bool(data.get("enabled", True))
                    cid = str(data.get("client_id") or "").strip()
                    if cid:
                        self._client_id = cid
            except Exception:
                pass

    def _save_config(self) -> None:
        with self._lock:
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.config_path.with_suffix(".json.tmp")
            payload = {"enabled": self._enabled, "client_id": self._client_id}
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self.config_path)

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._enabled

    @property
    def client_id(self) -> str:
        with self._lock:
            return self._client_id

    @property
    def is_connected(self) -> bool:
        return self._connected

    @property
    def last_error(self) -> str:
        with self._lock:
            return self._last_error

    def set_enabled(self, enabled: bool) -> None:
        with self._lock:
            self._enabled = bool(enabled)
            self._save_config()
            self._last_payload_sig = ""
        self._wake_event.set()

    def set_client_id(self, client_id: str) -> None:
        clean = str(client_id or "").strip() or DEFAULT_DISCORD_CLIENT_ID
        with self._lock:
            if clean != self._client_id:
                self._client_id = clean
                self._save_config()
                self._last_payload_sig = ""
                if self._connected_client_id and self._connected_client_id != clean:
                    self._disconnect_locked()
        self._wake_event.set()

    def update_music_state(
        self,
        *,
        status: str,
        title: str = "",
        artist: str = "",
        album: str = "",
        cover_url: str = "",
        pos_ms: Optional[int] = None,
        dur_ms: Optional[int] = None,
        **_ignored: Any,
    ) -> None:
        with self._lock:
            self._music_status = str(status or "idle").strip().lower()
            self._track_title = str(title or "").strip()
            self._track_artist = str(artist or "").strip()
            self._album_title = str(album or "").strip()
            self._track_cover_url = str(cover_url or "").strip()
            if pos_ms is not None:
                self._pos_ms = max(0, int(pos_ms))
                self._pos_updated_mono = time.monotonic()
            if dur_ms is not None:
                self._dur_ms = max(0, int(dur_ms))
            self._last_payload_sig = ""
        self._wake_event.set()

    def update_music_position(self, pos_ms: int, dur_ms: int, *, seeked: bool = False) -> None:
        with self._lock:
            prev_pos = self._pos_ms
            new_pos = max(0, int(pos_ms))
            new_dur = max(0, int(dur_ms))
            now_m = time.monotonic()
            expected = prev_pos + int((now_m - self._pos_updated_mono) * 1000)
            jumped = seeked or abs(new_pos - expected) > 1800 or (new_dur > 0 and new_dur != self._dur_ms)
            self._pos_ms = new_pos
            if new_dur > 0:
                self._dur_ms = new_dur
            self._pos_updated_mono = now_m
            if jumped:
                self._last_payload_sig = ""
                self._wake_event.set()

    def build_presence_payload(self, now_unix: Optional[float] = None) -> Dict[str, Any]:
        now = float(now_unix if now_unix is not None else time.time())
        with self._lock:
            if self._music_status != "playing" or not self._track_title:
                return {}

            art = self._track_artist or "Неизвестный исполнитель"
            large_img = (
                self._track_cover_url
                if self._track_cover_url.startswith("https://")
                else "noira_logo"
            )
            hover_text = self._album_title or self._track_title
            payload: Dict[str, Any] = {
                "activity_type": 2,
                "details": _clamp_rpc_str(self._track_title, fallback="NoiraMusic"),
                "state": _clamp_rpc_str(art, fallback="NoiraMusic"),
                "large_image": large_img,
                "large_text": _clamp_rpc_str(hover_text, fallback="NoiraMusic"),
            }
            if self._dur_ms > 0:
                elapsed_ms = self._pos_ms + int((time.monotonic() - self._pos_updated_mono) * 1000)
                elapsed_ms = max(0, min(self._dur_ms, elapsed_ms))
                start_ts = int(now - (elapsed_ms / 1000.0))
                end_ts = int(start_ts + (self._dur_ms / 1000.0))
                payload["start"] = start_ts
                payload["end"] = end_ts
            return payload

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="DiscordRPCManager", daemon=True)
        self._thread.start()

    def shutdown(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        with self._lock:
            self._disconnect_locked()

    def _disconnect_locked(self) -> None:
        if self._rpc is not None:
            try:
                self._rpc.clear()
            except Exception:
                pass
            try:
                self._rpc.close()
            except Exception:
                pass
        self._rpc = None
        if self._rpc_loop is not None:
            try:
                self._rpc_loop.close()
            except Exception:
                pass
        self._rpc_loop = None
        self._connected = False
        self._connected_client_id = ""
        self._last_payload_sig = ""

    def _resolve_effective_client_id(self) -> str:
        cid = self._client_id
        if cid and cid != DEFAULT_DISCORD_CLIENT_ID:
            return cid
        try:
            import base64
            from settings_manager import SettingsManager
            dc = SettingsManager().get_discord_settings()
            tok = str(dc.get("token") or dc.get("bot_token") or "").strip()
            if "." in tok:
                b = tok.split(".")[0]
                b += "=" * ((4 - len(b) % 4) % 4)
                dec = base64.b64decode(b).decode("utf-8", errors="ignore")
                if dec.isdigit() and len(dec) >= 17:
                    return dec
        except Exception:
            pass
        return cid

    def _ensure_connected(self) -> bool:
        with self._lock:
            if not self._enabled:
                if self._connected:
                    self._disconnect_locked()
                return False
            cid = self._resolve_effective_client_id()
            if self._connected and self._rpc is not None and self._connected_client_id == cid:
                return True
            now = time.monotonic()
            if now - self._last_reconnect_try < 10.0:
                return False
            self._last_reconnect_try = now
            self._disconnect_locked()

        try:
            import asyncio
            from pypresence import Presence  # type: ignore

            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            rpc = Presence(cid, loop=loop)
            rpc.connect()
            with self._lock:
                self._rpc = rpc
                self._rpc_loop = loop
                self._connected = True
                self._connected_client_id = cid
                self._last_error = ""
            return True
        except Exception as exc:
            err_txt = str(exc or "")
            with self._lock:
                self._rpc = None
                self._rpc_loop = None
                self._connected = False
                if "4000" in err_txt or "Invalid" in err_txt:
                    self._last_error = "Укажите свой Application Client ID из Discord Developer Portal"
                else:
                    self._last_error = err_txt[:120]
            return False

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                if self._ensure_connected():
                    payload = self.build_presence_payload()
                    now_m = time.monotonic()
                    with self._lock:
                        rpc = self._rpc
                    if not payload:
                        if self._last_payload_sig != "__CLEARED__" and rpc is not None:
                            try:
                                rpc.clear()
                                self._last_payload_sig = "__CLEARED__"
                                self._last_push_ts = now_m
                            except Exception:
                                with self._lock:
                                    self._disconnect_locked()
                    else:
                        sig = json.dumps(payload, sort_keys=True, ensure_ascii=False)
                        if sig != self._last_payload_sig or (now_m - self._last_push_ts) >= 15.0:
                            if rpc is not None:
                                try:
                                    upd_kwargs = dict(payload)
                                    act_type = upd_kwargs.pop("activity_type", None)
                                    if act_type is not None:
                                        try:
                                            from pypresence.types import ActivityType  # type: ignore
                                            upd_kwargs["activity_type"] = ActivityType.LISTENING
                                        except Exception:
                                            pass
                                    rpc.update(**upd_kwargs)
                                    self._last_payload_sig = sig
                                    self._last_push_ts = now_m
                                except Exception:
                                    with self._lock:
                                        self._disconnect_locked()
            except Exception:
                pass
            self._wake_event.wait(timeout=5.0)
            self._wake_event.clear()


_GLOBAL_RPC_LOCK = threading.Lock()
_GLOBAL_RPC_INSTANCE: Optional[DiscordRPCManager] = None


def get_discord_rpc_manager() -> DiscordRPCManager:
    global _GLOBAL_RPC_INSTANCE
    with _GLOBAL_RPC_LOCK:
        if _GLOBAL_RPC_INSTANCE is None:
            _GLOBAL_RPC_INSTANCE = DiscordRPCManager()
        return _GLOBAL_RPC_INSTANCE
