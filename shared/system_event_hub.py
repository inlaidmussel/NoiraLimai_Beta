"""
system_event_hub.py - Единый потокобезопасный хаб событий, логов, проб подключения
и ошибок в реальном времени для всех компонентов NoiraLimai PC Control:
- NoiraLimai Desktop App (logging, Qt, stdout/stderr, исключения, действия ПК, ИИ)
- Пробы подключений (Gemini API, Telegram MTProto/прокси, Discord REST, Gmail IMAP, Geo/Net API, приложения)
- Внешние процессы ботов (инкрементальное чтение userbot.log, userbot_stdio.log, discord_bot.log,
  discord_stdio.log, assistant_stdio.log, telegram_activity.json, discord_activity.json)
"""

from __future__ import annotations

import collections
import json
import logging
import os
import re
import sys
import threading
import time
import traceback
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = PROJECT_ROOT / "Assistant"
TGBOT_DIR = PROJECT_ROOT / "tgbotforpc"
DISCORD_DIR = PROJECT_ROOT / "discordbot"

DEFAULT_SYSTEM_LOG_FILE = ASSISTANT_DIR / "system_events.log"

VALID_SOURCES = ("noira", "llm", "telegram", "discord", "probe")
VALID_LEVELS = ("DEBUG", "INFO", "SUCCESS", "WARNING", "ERROR")

_STD_LINE_RE = re.compile(
    r"^(?:(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}(?:[,.]\d{3})?)\s+)?"
    r"\[(DEBUG|INFO|SUCCESS|WARNING|WARN|ERROR|CRITICAL|STDOUT|STDERR|UNCAUGHT|THREAD_ERR)\]\s*"
    r"(?:([A-Za-z0-9_.\-]+)\s*[:|]\s*)?(.*)$"
)
_PIPE_LINE_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}(?:[,.]\d{3})?)\s*\|\s*"
    r"(DEBUG|INFO|WARNING|WARN|ERROR|CRITICAL)\s*\|\s*(.*)$"
)


@dataclass
class SystemEvent:
    """Единая запись события для Live-консоли."""

    id: str
    seq: int
    timestamp: float
    time_str: str
    source: str       # noira | telegram | discord | probe
    level: str        # DEBUG | INFO | SUCCESS | WARNING | ERROR
    component: str
    title: str
    details: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _infer_source_from_logger(logger_name: str, msg: str = "") -> str:
    low_name = (logger_name or "").lower()
    low_msg = (msg or "").lower()

    if any(k in low_name for k in ("local_llm", "limai", "gemini", "llm")):
        return "llm"
    if any(k in low_msg for k in ("проба", "probe", "подключен", "connection", "imap.gmail", "ip-api", "ipinfo", "api.ipify", "gemini api", "socks5", "gradio")):
        if any(k in low_msg for k in ("проба", "probe", "попытка подключения", "проверка подключения", "пинг", "прокси")):
            return "probe"
    if any(k in low_name for k in ("discord", "voiceengine", "musicplayer")):
        return "discord"
    if any(k in low_name for k in ("telegram", "telethon", "userbot")):
        return "telegram"
    if any(k in low_name for k in ("network", "gmail", "weather", "news", "rates")):
        return "probe"
    return "noira"


def _normalize_level(raw_level: str) -> str:
    up = (raw_level or "INFO").upper().strip()
    if up in ("CRITICAL", "FATAL", "ERROR", "STDERR", "UNCAUGHT", "THREAD_ERR"):
        return "ERROR"
    if up in ("WARN", "WARNING"):
        return "WARNING"
    if up in ("OK", "SUCCESS"):
        return "SUCCESS"
    if up == "DEBUG":
        return "DEBUG"
    return "INFO"


class _HubLoggingHandler(logging.Handler):
    """Перехватывает все записи Python logging и направляет их в SystemEventHub."""

    def __init__(self, hub: "SystemEventHub") -> None:
        super().__init__(level=logging.NOTSET)
        self._hub = hub
        self._local = threading.local()

    def emit(self, record: logging.LogRecord) -> None:
        if getattr(self._local, "in_emit", False):
            return
        # Пропускаем внутренние записи самого hub, чтобы избежать зацикливания
        if record.name == "SystemEventHub":
            return

        self._local.in_emit = True
        try:
            msg = record.getMessage()
            details = ""
            if record.exc_info:
                try:
                    tb = "".join(traceback.format_exception(*record.exc_info)).strip()
                    details = tb[-1200:] if len(tb) > 1200 else tb
                except Exception:
                    pass

            level = _normalize_level(record.levelname)
            source = getattr(record, "event_source", None) or _infer_source_from_logger(record.name, msg)
            component = getattr(record, "event_component", None) or record.name or "App"

            self._hub.emit(
                source=source,
                level=level,
                component=component,
                title=msg,
                details=details,
                write_to_file=True,
            )
        except Exception:
            pass
        finally:
            self._local.in_emit = False


class SystemEventHub:
    """
    Потокобезопасный агрегатор событий реального времени для NoiraLimai.
    Собирает события in-process (logging, Qt, исключения, пробы) и инкрементально
    подтягивает логи внешних процессов Telegram- и Discord-ботов с диска.
    """

    def __init__(
        self,
        max_events: int = 2000,
        system_log_file: Path | str = DEFAULT_SYSTEM_LOG_FILE,
        root_dir: Path | str = PROJECT_ROOT,
    ) -> None:
        self._lock = threading.RLock()
        self._events: Deque[SystemEvent] = collections.deque(maxlen=max_events)
        self._max_events = max_events
        self._seq = 0
        self._revision = 0
        self._counts: Dict[str, int] = {
            "total": 0,
            "noira": 0,
            "llm": 0,
            "telegram": 0,
            "discord": 0,
            "probe": 0,
            "errors": 0,
            "warnings": 0,
        }
        self._listeners: List[Callable[[], None]] = []

        self._root_dir = Path(root_dir)
        self._system_log_file = Path(system_log_file)
        self._file_handler: Optional[RotatingFileHandler] = None

        self._hooks_installed = False
        self._qt_hook_installed = False
        self._log_handler: Optional[_HubLoggingHandler] = None

        # Смещение байтов и сигнатура начала файла для tail-мониторинга внешних логов
        self._tail_offsets: Dict[str, int] = {}
        self._tail_heads: Dict[str, bytes] = {}
        self._tail_seeded = False
        self._seen_activity_keys: set[str] = set()
        self._seen_activity_order: Deque[str] = collections.deque(maxlen=800)

    def _ensure_file_handler(self) -> Optional[RotatingFileHandler]:
        if self._file_handler is not None:
            return self._file_handler
        try:
            self._system_log_file.parent.mkdir(parents=True, exist_ok=True)
            handler = RotatingFileHandler(
                str(self._system_log_file),
                maxBytes=5 * 1024 * 1024,
                backupCount=3,
                encoding="utf-8",
                delay=True,
            )
            handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
            self._file_handler = handler
        except Exception:
            self._file_handler = None
        return self._file_handler

    def _notify_listeners(self) -> None:
        with self._lock:
            callbacks = list(self._listeners)
        for cb in callbacks:
            try:
                cb()
            except Exception:
                pass

    def subscribe(self, callback: Callable[[], None]) -> None:
        with self._lock:
            if callback not in self._listeners:
                self._listeners.append(callback)

    def unsubscribe(self, callback: Callable[[], None]) -> None:
        with self._lock:
            if callback in self._listeners:
                self._listeners.remove(callback)

    def emit(
        self,
        source: str,
        level: str,
        component: str,
        title: str,
        details: str = "",
        timestamp: Optional[float] = None,
        time_str: Optional[str] = None,
        write_to_file: bool = True,
    ) -> SystemEvent:
        """Добавляет событие в буфер в реальном времени и уведомляет подписчиков."""
        norm_source = (source or "noira").lower().strip()
        if norm_source not in VALID_SOURCES:
            norm_source = "noira"

        norm_level = _normalize_level(level)
        now_ts = float(timestamp) if timestamp is not None else time.time()
        formatted_time = time_str or datetime.fromtimestamp(now_ts).strftime("%H:%M:%S")

        clean_title = (title or "").strip() or "(пустое событие)"
        clean_details = (details or "").strip()
        clean_component = (component or "App").strip()

        with self._lock:
            self._seq += 1
            self._revision += 1
            ev = SystemEvent(
                id=f"{self._seq}-{uuid.uuid4().hex[:4]}",
                seq=self._seq,
                timestamp=now_ts,
                time_str=formatted_time,
                source=norm_source,
                level=norm_level,
                component=clean_component,
                title=clean_title,
                details=clean_details,
            )
            # При вытеснении старого события из bounded deque корректируем счётчики
            if len(self._events) == self._events.maxlen:
                dropped = self._events[0]
                self._adjust_counts(dropped, -1)
            self._events.append(ev)
            self._adjust_counts(ev, 1)

        if write_to_file:
            fh = self._ensure_file_handler()
            if fh is not None:
                try:
                    msg = f"[{norm_source.upper()}][{clean_component}] {clean_title}"
                    if clean_details:
                        msg += f" | {clean_details.replace(os.linesep, ' ')}"
                    rec = logging.LogRecord("SystemEventHub", logging.INFO, "", 0, msg, (), None)
                    rec.levelname = norm_level
                    fh.emit(rec)
                except Exception:
                    pass

        self._notify_listeners()
        return ev

    def _adjust_counts(self, ev: SystemEvent, delta: int) -> None:
        self._counts["total"] = max(0, self._counts["total"] + delta)
        if ev.source in self._counts:
            self._counts[ev.source] = max(0, self._counts[ev.source] + delta)
        if ev.level == "ERROR":
            self._counts["errors"] = max(0, self._counts["errors"] + delta)
        elif ev.level == "WARNING":
            self._counts["warnings"] = max(0, self._counts["warnings"] + delta)

    def probe(self, target: str, status: str, details: str = "", component: str = "Probe") -> SystemEvent:
        """Фиксирует пробу подключения к приложению, API, порту или сервису."""
        st = (status or "info").lower().strip()
        level_map = {
            "start": "INFO",
            "info": "INFO",
            "ok": "SUCCESS",
            "success": "SUCCESS",
            "warn": "WARNING",
            "warning": "WARNING",
            "fail": "ERROR",
            "error": "ERROR",
        }
        lvl = level_map.get(st, "INFO")
        prefix = {
            "start": "Проверка подключения",
            "ok": "Подключение успешно",
            "success": "Подключение успешно",
            "warn": "Предупреждение подключения",
            "warning": "Предупреждение подключения",
            "fail": "Сбой подключения",
            "error": "Сбой подключения",
        }.get(st, "Проба подключения")
        return self.emit(
            source="probe",
            level=lvl,
            component=component or target,
            title=f"{prefix}: {target}",
            details=details,
        )

    def error(
        self,
        source: str,
        component: str,
        title: str,
        details: str = "",
        exc: Optional[BaseException] = None,
    ) -> SystemEvent:
        """Фиксирует ошибку с опциональным текстом исключения и traceback."""
        full_details = (details or "").strip()
        if exc is not None:
            exc_txt = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)).strip()
            if exc_txt:
                exc_short = exc_txt[-900:] if len(exc_txt) > 900 else exc_txt
                full_details = f"{full_details}\n{exc_short}".strip() if full_details else exc_short
        return self.emit(
            source=source,
            level="ERROR",
            component=component,
            title=title,
            details=full_details,
        )

    def get_snapshot(
        self,
        source_filter: str = "all",
        only_errors: bool = False,
        include_debug: bool = False,
        search_text: str = "",
        limit: int = 800,
    ) -> Tuple[int, Dict[str, int], List[SystemEvent]]:
        """Возвращает (revision, counts_copy, filtered_events)."""
        q = (search_text or "").strip().lower()
        src_filt = (source_filter or "all").lower().strip()

        with self._lock:
            rev = self._revision
            counts = dict(self._counts)
            events_copy = list(self._events)

        filtered: List[SystemEvent] = []
        for ev in events_copy:
            if not include_debug and ev.level == "DEBUG":
                continue
            if only_errors and ev.level not in ("ERROR", "WARNING"):
                continue
            if src_filt not in ("all", "errors") and ev.source != src_filt:
                continue
            if src_filt == "errors" and ev.level not in ("ERROR", "WARNING"):
                continue
            if q:
                haystack = f"{ev.source} {ev.level} {ev.component} {ev.title} {ev.details}".lower()
                if q not in haystack:
                    continue
            filtered.append(ev)

        if limit and len(filtered) > limit:
            filtered = filtered[-limit:]

        return rev, counts, filtered

    def get_revision(self) -> int:
        with self._lock:
            return self._revision

    def clear(self) -> None:
        with self._lock:
            self._events.clear()
            self._revision += 1
            for k in self._counts:
                self._counts[k] = 0
        self._notify_listeners()

    # -------------------------------------------------------------------------
    # Глобальные перехватчики (Python logging, exceptions, Qt)
    # -------------------------------------------------------------------------

    def install_global_hooks(self) -> None:
        """Подключает перехват root logging, sys.excepthook и threading.excepthook."""
        if self._hooks_installed:
            return
        self._hooks_installed = True

        root_logger = logging.getLogger()
        if root_logger.level == logging.NOTSET or root_logger.level > logging.INFO:
            root_logger.setLevel(logging.INFO)

        if self._log_handler is None:
            self._log_handler = _HubLoggingHandler(self)
        if self._log_handler not in root_logger.handlers:
            root_logger.addHandler(self._log_handler)

        # Цепляем sys.excepthook без поломки существующего stdio-хука
        prev_sys_hook = sys.excepthook

        def _hub_excepthook(exc_type, exc_value, exc_tb):
            if not issubclass(exc_type, KeyboardInterrupt):
                tb_txt = "".join(traceback.format_exception(exc_type, exc_value, exc_tb)).strip()
                self.emit(
                    source="noira",
                    level="ERROR",
                    component="UncaughtException",
                    title=f"{exc_type.__name__}: {exc_value}",
                    details=tb_txt[-1200:] if len(tb_txt) > 1200 else tb_txt,
                )
            if prev_sys_hook:
                try:
                    prev_sys_hook(exc_type, exc_value, exc_tb)
                except Exception:
                    pass

        sys.excepthook = _hub_excepthook

        if hasattr(threading, "excepthook"):
            prev_thread_hook = threading.excepthook

            def _hub_thread_excepthook(args):
                tb_txt = "".join(
                    traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)
                ).strip()
                t_name = getattr(args.thread, "name", "WorkerThread")
                self.emit(
                    source="noira",
                    level="ERROR",
                    component=f"Thread:{t_name}",
                    title=f"Неперехваченная ошибка потока: {args.exc_type.__name__}: {args.exc_value}",
                    details=tb_txt[-1200:] if len(tb_txt) > 1200 else tb_txt,
                )
                if prev_thread_hook:
                    try:
                        prev_thread_hook(args)
                    except Exception:
                        pass

            threading.excepthook = _hub_thread_excepthook

    def install_qt_message_handler(self) -> None:
        """Подключает перехват сообщений Qt (warnings, critical, fatal)."""
        if self._qt_hook_installed:
            return
        try:
            from PySide6.QtCore import QtMsgType, qInstallMessageHandler

            self._qt_hook_installed = True
            hub = self

            def _qt_msg_handler(mode, context, message):
                try:
                    msg_str = str(message or "").strip()
                    if not msg_str:
                        return
                    if mode == QtMsgType.QtDebugMsg:
                        lvl = "DEBUG"
                    elif mode == QtMsgType.QtInfoMsg:
                        lvl = "INFO"
                    elif mode == QtMsgType.QtWarningMsg:
                        lvl = "WARNING"
                    else:
                        lvl = "ERROR"
                    hub.emit(
                        source="noira",
                        level=lvl,
                        component="Qt",
                        title=msg_str,
                    )
                except Exception:
                    pass

            qInstallMessageHandler(_qt_msg_handler)
        except Exception:
            pass

    # -------------------------------------------------------------------------
    # Инкрементальное чтение логов ботов и фоновых файлов
    # -------------------------------------------------------------------------

    def _external_text_sources(self) -> List[Tuple[Path, str, str]]:
        return [
            (self._root_dir / "Assistant" / "assistant_stdio.log", "noira", "AssistantStdIO"),
            (self._root_dir / "tgbotforpc" / "userbot.log", "telegram", "TelegramUserbot"),
            (self._root_dir / "tgbotforpc" / "userbot_stdio.log", "telegram", "TelegramStdIO"),
            (self._root_dir / "discordbot" / "discord_bot.log", "discord", "DiscordBot"),
            (self._root_dir / "discordbot" / "discord_stdio.log", "discord", "DiscordStdIO"),
        ]

    def _external_activity_sources(self) -> List[Tuple[Path, str]]:
        return [
            (self._root_dir / "tgbotforpc" / "telegram_activity.json", "telegram"),
            (self._root_dir / "discordbot" / "discord_activity.json", "discord"),
        ]

    def _parse_log_line(self, raw_line: str, default_source: str, default_comp: str) -> Tuple[str, str, str, str, str]:
        """Разбирает строку лог-файла и возвращает (time_str, source, level, component, text)."""
        line = raw_line.strip()
        now_time = datetime.now().strftime("%H:%M:%S")

        m_pipe = _PIPE_LINE_RE.match(line)
        if m_pipe:
            dt_part, lvl_part, msg_part = m_pipe.groups()
            t_str = dt_part.split()[-1][:8]
            lvl = _normalize_level(lvl_part)
            src = _infer_source_from_logger(default_comp, msg_part)
            if default_source in ("telegram", "discord") and src != "probe":
                src = default_source
            return t_str, src, lvl, default_comp, msg_part.strip()

        m_std = _STD_LINE_RE.match(line)
        if m_std:
            dt_part, tag_part, logger_part, rest = m_std.groups()
            t_str = dt_part.split()[-1][:8] if dt_part else now_time
            lvl = _normalize_level(tag_part or "INFO")
            low_line = line.lower()
            if any(err_tok in low_line for err_tok in ("traceback (most recent", "exception:", "error:", "failed", "ошибка")):
                if lvl == "INFO":
                    lvl = "ERROR" if "traceback" in low_line or "error" in low_line or "ошибка" in low_line else "WARNING"
            comp = logger_part or (tag_part if tag_part in ("STDOUT", "STDERR", "UNCAUGHT", "THREAD_ERR") else default_comp)
            text = (rest or line).strip()
            src = default_source
            if "voice" in comp.lower() or "dave" in low_line or "rvc" in low_line or "gradio" in low_line:
                if "rvc" in low_line or "gradio" in low_line or "провер" in low_line:
                    src = "probe"
            return t_str, src, lvl, comp, text

        low_line = line.lower()
        lvl = "ERROR" if any(k in low_line for k in ("traceback", "error", "ошибка", "exception")) else "INFO"
        return now_time, default_source, lvl, default_comp, line

    def poll_external_sources(self, initial_lines: int = 30) -> int:
        """
        Подтягивает новые строки из лог-файлов и JSON-журналов ботов без дублирования.
        На первом вызове подгружает последние initial_lines из каждого файла.
        Возвращает число добавленных событий.
        """
        added = 0
        is_first_seed = not self._tail_seeded

        # 1. Текстовые ротируемые логи (assistant_stdio, userbot, discord_bot, *_stdio)
        for file_path, default_source, default_comp in self._external_text_sources():
            key = str(file_path)
            if not file_path.exists():
                self._tail_offsets[key] = 0
                continue
            try:
                size = file_path.stat().st_size
            except Exception:
                continue

            prev_offset = self._tail_offsets.get(key)
            prev_head = self._tail_heads.get(key, b"")
            lines_to_process: List[str] = []

            try:
                with open(file_path, "rb") as fb:
                    cur_head = fb.read(64)
                    if prev_offset is None:
                        # Первичное чтение — берём только хвост файла (последние N КБ -> последние N строк)
                        read_back = min(size, 24 * 1024)
                        fb.seek(max(0, size - read_back))
                        raw_bytes = fb.read()
                        new_offset = fb.tell()
                        self._tail_offsets[key] = new_offset
                        self._tail_heads[key] = cur_head
                        chunk_text = raw_bytes.decode("utf-8", errors="replace")
                        all_lines = [ln for ln in chunk_text.splitlines() if ln.strip()]
                        lines_to_process = all_lines[-initial_lines:]
                    else:
                        head_len = min(len(prev_head), len(cur_head))
                        file_replaced = (size < prev_offset) or (head_len > 0 and cur_head[:head_len] != prev_head[:head_len])
                        if file_replaced:
                            # Произошла ротация, пересоздание или очистка файла — читаем с начала
                            fb.seek(0)
                            raw_bytes = fb.read()
                            new_offset = fb.tell()
                            self._tail_offsets[key] = new_offset
                            self._tail_heads[key] = cur_head
                            chunk_text = raw_bytes.decode("utf-8", errors="replace")
                            lines_to_process = [ln for ln in chunk_text.splitlines() if ln.strip()]
                        elif size > prev_offset:
                            fb.seek(prev_offset)
                            raw_bytes = fb.read()
                            new_offset = fb.tell()
                            self._tail_offsets[key] = new_offset
                            self._tail_heads[key] = cur_head
                            chunk_text = raw_bytes.decode("utf-8", errors="replace")
                            lines_to_process = [ln for ln in chunk_text.splitlines() if ln.strip()]
            except Exception:
                continue

            for raw_ln in lines_to_process:
                # Фильтруем уже продублированный эхо-вывод SystemEventHub в stdio
                if "[SystemEventHub]" in raw_ln:
                    continue
                t_str, src, lvl, comp, msg_text = self._parse_log_line(raw_ln, default_source, default_comp)
                if not msg_text:
                    continue
                self.emit(
                    source=src,
                    level=lvl,
                    component=comp,
                    title=msg_text,
                    time_str=t_str,
                    write_to_file=False,
                )
                added += 1

        # 2. Структурированные activity JSON журналы (Telegram и Discord)
        limit_seed = 20 if is_first_seed else 50
        for json_path, default_source in self._external_activity_sources():
            if not json_path.exists():
                continue
            try:
                raw = json_path.read_text(encoding="utf-8", errors="replace").strip()
                if not raw:
                    continue
                items = json.loads(raw)
                if not isinstance(items, list):
                    continue
            except Exception:
                continue

            for ev in items[-limit_seed:]:
                if not isinstance(ev, dict):
                    continue
                ev_uid = f"{default_source}:{ev.get('id', '')}:{ev.get('timestamp', '')}:{ev.get('title', '')}"
                if ev_uid in self._seen_activity_keys:
                    continue
                if len(self._seen_activity_order) == self._seen_activity_order.maxlen:
                    old_key = self._seen_activity_order[0]
                    self._seen_activity_keys.discard(old_key)
                self._seen_activity_keys.add(ev_uid)
                self._seen_activity_order.append(ev_uid)

                cat = str(ev.get("category", "event")).strip() or "event"
                title = str(ev.get("title", "")).strip()
                if not title:
                    continue
                det_parts: List[str] = []
                if ev.get("details"):
                    det_parts.append(str(ev["details"]))
                if ev.get("user"):
                    det_parts.append(f"👤 {ev['user']}")
                if ev.get("server"):
                    det_parts.append(f"🌐 {ev['server']}")
                if ev.get("channel"):
                    det_parts.append(f"#{ev['channel']}")

                status = str(ev.get("status", "info")).lower().strip()
                lvl = {
                    "success": "SUCCESS",
                    "warning": "WARNING",
                    "error": "ERROR",
                }.get(status, "INFO")

                comp = f"{'TG' if default_source == 'telegram' else 'Discord'}:{cat}"
                self.emit(
                    source=default_source,
                    level=lvl,
                    component=comp,
                    title=title,
                    details=" • ".join(det_parts),
                    timestamp=ev.get("timestamp"),
                    time_str=ev.get("time"),
                    write_to_file=False,
                )
                added += 1

        self._tail_seeded = True
        return added


global_event_hub = SystemEventHub()


def emit_event(source: str, level: str, component: str, title: str, details: str = "") -> SystemEvent:
    return global_event_hub.emit(source=source, level=level, component=component, title=title, details=details)


def emit_probe(target: str, status: str, details: str = "", component: str = "Probe") -> SystemEvent:
    return global_event_hub.probe(target=target, status=status, details=details, component=component)


def emit_error(
    source: str,
    component: str,
    title: str,
    details: str = "",
    exc: Optional[BaseException] = None,
) -> SystemEvent:
    return global_event_hub.error(source=source, component=component, title=title, details=details, exc=exc)
