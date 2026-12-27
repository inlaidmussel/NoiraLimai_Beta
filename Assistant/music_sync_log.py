"""
Assistant/music_sync_log.py — Выделенный журнал событий NoiraMusic (тексты, синхронизация, VAD, Whisper, кэш).

Пишет одновременно:
1. В кольцевой буфер в памяти (последние 600 строк) для мгновенного отображения во вкладке «Настройки» NoiraMusic.
2. В файл `data/music_logs/lyrics_sync.log` (с безопасной ротацией при превышении 1 МБ).
"""

from __future__ import annotations

import os
import threading
import time
from collections import deque
from pathlib import Path
from typing import Deque, List, Optional

from PySide6.QtCore import QObject, Signal

_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MUSIC_LOG_PATH = _ROOT / "data" / "music_logs" / "lyrics_sync.log"
_MAX_FILE_BYTES = 1024 * 1024
_MAX_BUFFER_LINES = 600


class MusicSyncLogger(QObject):
    """Потокобезопасный логгер синхронизации текстов и аудио для NoiraMusic."""

    entry_added = Signal(str)
    cleared = Signal()

    def __init__(self, log_path: Optional[Path] = None, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.log_path = Path(log_path) if log_path is not None else DEFAULT_MUSIC_LOG_PATH
        self._lock = threading.Lock()
        self._buffer: Deque[str] = deque(maxlen=_MAX_BUFFER_LINES)
        self._load_tail()

    def _load_tail(self) -> None:
        if not self.log_path.exists():
            return
        try:
            text = self.log_path.read_text(encoding="utf-8", errors="ignore")
            for ln in text.splitlines()[-200:]:
                if ln.strip():
                    self._buffer.append(ln)
        except Exception:
            pass

    def log(self, tag: str, message: str) -> str:
        now = time.time()
        ms = int((now - int(now)) * 1000.0)
        ts = time.strftime("%H:%M:%S", time.localtime(now))
        clean_tag = str(tag or "INFO").strip().upper()
        clean_msg = str(message or "").replace("\r", " ").replace("\n", " | ").strip()
        line = f"[{ts}.{ms:03d}] [{clean_tag}] {clean_msg}"

        with self._lock:
            self._buffer.append(line)
            try:
                self.log_path.parent.mkdir(parents=True, exist_ok=True)
                if self.log_path.exists() and self.log_path.stat().st_size > _MAX_FILE_BYTES:
                    bak = self.log_path.with_suffix(".log.old")
                    os.replace(self.log_path, bak)
                with self.log_path.open("a", encoding="utf-8") as fh:
                    fh.write(line + "\n")
            except Exception:
                pass

        try:
            self.entry_added.emit(line)
        except RuntimeError:
            pass
        return line

    def get_lines(self) -> List[str]:
        with self._lock:
            return list(self._buffer)

    def get_text(self) -> str:
        return "\n".join(self.get_lines())

    def clear(self) -> None:
        with self._lock:
            self._buffer.clear()
            try:
                if self.log_path.exists():
                    self.log_path.write_text("", encoding="utf-8")
            except Exception:
                pass
        try:
            self.cleared.emit()
        except RuntimeError:
            pass


_GLOBAL_LOGGER: Optional[MusicSyncLogger] = None
_LOGGER_LOCK = threading.Lock()


def get_music_sync_logger() -> MusicSyncLogger:
    global _GLOBAL_LOGGER
    with _LOGGER_LOCK:
        if _GLOBAL_LOGGER is None:
            _GLOBAL_LOGGER = MusicSyncLogger()
        return _GLOBAL_LOGGER


def log_music_sync(tag: str, message: str) -> None:
    try:
        get_music_sync_logger().log(tag, message)
    except Exception:
        pass
