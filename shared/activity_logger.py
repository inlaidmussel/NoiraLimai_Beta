"""
activity_logger.py - Общая система структурированного логирования активности
для Discord-бота и Telegram-бота NoiraLimai.

Записывает события в:
1. Человекочитаемый .log файл (с автоматической ротацией при превышении лимита размера)
2. Структурированный .json файл последних событий для отображения в GUI
3. Опциональный файл совместимости (например, dialog_bridge.json для Telegram)
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_MAX_LOG_SIZE = 5 * 1024 * 1024  # 5 MB
DEFAULT_MAX_JSON_EVENTS = 100

_STATUS_ICONS = {
    "success": "✅",
    "info": "ℹ️",
    "warning": "⚠️",
    "error": "❌",
}


class BaseActivityLogger:
    """Потокобезопасный журнал активности с ротацией текстового лога и JSON-буфером."""

    def __init__(
        self,
        log_file: Path | str,
        json_file: Path | str,
        *,
        max_log_size: int = DEFAULT_MAX_LOG_SIZE,
        max_json_events: int = DEFAULT_MAX_JSON_EVENTS,
        bridge_file: Optional[Path | str] = None,
        include_location_fields: bool = False,
        tag: str = "ActivityLogger",
    ) -> None:
        self.log_file = Path(log_file)
        self.json_file = Path(json_file)
        self.bridge_file = Path(bridge_file) if bridge_file else None
        self.max_log_size = max_log_size
        self.max_json_events = max_json_events
        self.include_location_fields = include_location_fields
        self.tag = tag
        self._file_lock = threading.Lock()

    def _rotate_log_if_needed(self) -> None:
        try:
            if self.log_file.exists() and self.log_file.stat().st_size > self.max_log_size:
                bak = self.log_file.with_suffix(".log.1")
                if bak.exists():
                    bak.unlink(missing_ok=True)
                self.log_file.rename(bak)
        except Exception:
            pass

    def _read_json_list(self, target: Path) -> List[Dict[str, Any]]:
        if not target.exists():
            return []
        try:
            raw = target.read_text(encoding="utf-8").strip()
            if not raw:
                return []
            data = json.loads(raw)
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def _write_json_list(self, target: Path, items: List[Dict[str, Any]]) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        trimmed = items[-self.max_json_events :] if len(items) > self.max_json_events else items
        target.write_text(json.dumps(trimmed, ensure_ascii=False, indent=2), encoding="utf-8")

    def log(
        self,
        category: str,
        title: str,
        details: str = "",
        user: str = "",
        server: str = "",
        channel: str = "",
        status: str = "success",
    ) -> Dict[str, Any]:
        """Записывает событие в текстовый лог и JSON-хранилище."""
        now = datetime.now()
        ts = time.time()
        time_str = now.strftime("%H:%M:%S")
        date_str = now.strftime("%Y-%m-%d %H:%M:%S")

        norm_category = category.lower().strip()
        norm_title = title.strip()
        norm_details = details.strip()
        norm_user = user.strip()
        norm_status = status.lower().strip()

        event: Dict[str, Any] = {
            "id": str(uuid.uuid4())[:8],
            "timestamp": ts,
            "datetime": date_str,
            "time": time_str,
            "category": norm_category,
            "title": norm_title,
            "details": norm_details,
            "user": norm_user,
        }
        if self.include_location_fields:
            event["server"] = server.strip()
            event["channel"] = channel.strip()
        event["status"] = norm_status

        with self._file_lock:
            # 1. Текстовый лог с ротацией
            try:
                self.log_file.parent.mkdir(parents=True, exist_ok=True)
                self._rotate_log_if_needed()

                loc_parts: List[str] = []
                if norm_user:
                    loc_parts.append(f"user: {norm_user}")
                if self.include_location_fields:
                    if server.strip():
                        loc_parts.append(f"srv: {server.strip()}")
                    if channel.strip():
                        loc_parts.append(f"#{channel.strip()}")
                loc_str = f" [{', '.join(loc_parts)}]" if loc_parts else ""

                det_str = f" | {norm_details}" if norm_details else ""
                status_icon = _STATUS_ICONS.get(norm_status, "❌")
                line = f"[{date_str}] [{status_icon} {norm_category.upper()}]{loc_str} {norm_title}{det_str}\n"

                with open(self.log_file, "a", encoding="utf-8") as f:
                    f.write(line)
            except Exception as e:
                print(f"[{self.tag}] Ошибка записи в {self.log_file}: {e}")

            # 2. JSON-очередь
            try:
                events = self._read_json_list(self.json_file)
                events.append(event)
                self._write_json_list(self.json_file, events)
            except Exception as e:
                print(f"[{self.tag}] Ошибка записи в {self.json_file}: {e}")

            # 3. Опциональная синхронизация (dialog_bridge.json)
            if self.bridge_file is not None:
                try:
                    bridge_status = (
                        "completed"
                        if norm_status == "success"
                        else ("pending" if norm_status == "info" else "error")
                    )
                    bridge_entry = {
                        "timestamp": now.isoformat(),
                        "source": "telegram",
                        "command": norm_title,
                        "details": {"full_details": norm_details, "user": norm_user},
                        "status": bridge_status,
                    }
                    b_queue = self._read_json_list(self.bridge_file)
                    b_queue.append(bridge_entry)
                    self._write_json_list(self.bridge_file, b_queue)
                except Exception:
                    pass

        return event

    def get_events(self, limit: int = 50, category: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._file_lock:
            data = self._read_json_list(self.json_file)
            if not data:
                return []
            if category and category.strip().lower() != "all":
                cat = category.strip().lower()
                data = [e for e in data if e.get("category") == cat]
            return list(reversed(data[-limit:]))

    def clear(self) -> bool:
        with self._file_lock:
            try:
                self._write_json_list(self.json_file, [])
                if self.bridge_file is not None:
                    self._write_json_list(self.bridge_file, [])
                if self.log_file.exists():
                    self.log_file.write_text(
                        f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] Журнал активности очищен пользователем.\n",
                        encoding="utf-8",
                    )
                return True
            except Exception:
                return False


class DiscordActivityLogger(BaseActivityLogger):
    """Журнал активности Discord-бота NoiraLimai."""

    def __init__(
        self,
        log_file: Optional[Path | str] = None,
        json_file: Optional[Path | str] = None,
    ) -> None:
        base_dir = PROJECT_ROOT / "discordbot"
        super().__init__(
            log_file=log_file or (base_dir / "discord_activity.log"),
            json_file=json_file or (base_dir / "discord_activity.json"),
            include_location_fields=True,
            tag="ActivityLogger",
        )

    def log_command(
        self,
        cmd: str,
        user: str = "",
        server: str = "",
        channel: str = "",
        reply: str = "",
        status: str = "success",
    ) -> Dict[str, Any]:
        det = f"Ответ: {reply}" if reply else ""
        return self.log("command", f"Команда: {cmd}", details=det, user=user, server=server, channel=channel, status=status)

    def log_music(
        self,
        action: str,
        title: str,
        user: str = "",
        server: str = "",
        channel: str = "",
        details: str = "",
        status: str = "success",
    ) -> Dict[str, Any]:
        return self.log("music", f"{action}: «{title}»", details=details, user=user, server=server, channel=channel, status=status)

    def log_voice(
        self,
        action: str,
        channel: str = "",
        server: str = "",
        user: str = "",
        details: str = "",
        status: str = "info",
    ) -> Dict[str, Any]:
        chan_label = f"#{channel}" if channel else ""
        return self.log("voice", f"{action} {chan_label}".strip(), details=details, user=user, server=server, channel=channel, status=status)

    def log_bridge(self, action: str, details: str = "", status: str = "info") -> Dict[str, Any]:
        return self.log("bridge", f"Команда из приложения NoiraLimai: {action}", details=details, status=status)

    def log_auth(self, user: str, action: str, server: str = "", status: str = "success") -> Dict[str, Any]:
        return self.log("auth", f"Безопасность: {action}", user=user, server=server, status=status)


class TelegramActivityLogger(BaseActivityLogger):
    """Журнал активности Telegram-бота NoiraLimai."""

    def __init__(
        self,
        log_file: Optional[Path | str] = None,
        json_file: Optional[Path | str] = None,
        bridge_file: Optional[Path | str] = None,
    ) -> None:
        base_dir = PROJECT_ROOT / "tgbotforpc"
        super().__init__(
            log_file=log_file or (base_dir / "telegram_activity.log"),
            json_file=json_file or (base_dir / "telegram_activity.json"),
            bridge_file=bridge_file if bridge_file is not None else (base_dir / "dialog_bridge.json"),
            include_location_fields=False,
            tag="TgActivityLogger",
        )

    def log_command(self, cmd: str, user: str = "", details: str = "", status: str = "success") -> Dict[str, Any]:
        return self.log("command", f"Команда: {cmd}", details=details, user=user, status=status)

    def log_system(self, action: str, details: str = "", user: str = "", status: str = "info") -> Dict[str, Any]:
        return self.log("system", f"Действие ПК: {action}", details=details, user=user, status=status)

    def log_auth(self, user: str, action: str, status: str = "success") -> Dict[str, Any]:
        return self.log("auth", f"Безопасность: {action}", user=user, status=status)

    def log_bridge(self, action: str, details: str = "", status: str = "info") -> Dict[str, Any]:
        return self.log("bridge", f"Событие моста NoiraLimai: {action}", details=details, status=status)

    def log_file(self, action: str, filename: str, user: str = "", status: str = "success") -> Dict[str, Any]:
        return self.log("file", f"{action}: {filename}", user=user, status=status)


global_discord_activity_logger = DiscordActivityLogger()
global_tg_activity_logger = TelegramActivityLogger()
