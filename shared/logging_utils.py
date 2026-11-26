"""
logging_utils.py - Утилиты безопасного логирования с ротацией для фоновых процессов Windows.
Заменяет перенаправление stdout/stderr в os.devnull при запуске через pythonw.exe
или встроенный лаунчер без консоли, чтобы не терять неперехваченные исключения.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional


class RotatingStreamWrapper:
    """Файлоподобный поток, буферизующий строки и пишущий через RotatingFileHandler."""

    def __init__(self, handler: RotatingFileHandler, stream_label: str = "STDOUT"):
        self._handler = handler
        self._stream_label = stream_label
        self._buffer = ""
        self._lock = threading.Lock()
        self.encoding = "utf-8"
        self.errors = "replace"

    def isatty(self) -> bool:
        return False

    def writable(self) -> bool:
        return True

    def readable(self) -> bool:
        return False

    def fileno(self) -> int:
        # Некоторые низкоуровневые библиотеки проверяют fileno();
        # базовый stream handler может его не иметь в виртуальном потоке.
        if self._handler.stream and hasattr(self._handler.stream, "fileno"):
            return self._handler.stream.fileno()
        raise OSError("RotatingStreamWrapper does not expose a raw file descriptor")

    def _emit_line(self, line: str) -> None:
        if not line:
            return
        record = logging.LogRecord(
            name=self._stream_label,
            level=logging.ERROR if self._stream_label == "STDERR" else logging.INFO,
            pathname="",
            lineno=0,
            msg=line,
            args=(),
            exc_info=None,
        )
        self._handler.emit(record)

    def write(self, data: str) -> int:
        if not isinstance(data, str):
            data = str(data)
        if not data:
            return 0
        with self._lock:
            self._buffer += data
            while "\n" in self._buffer:
                line, self._buffer = self._buffer.split("\n", 1)
                self._emit_line(line.rstrip("\r"))
        return len(data)

    def flush(self) -> None:
        with self._lock:
            if self._buffer:
                self._emit_line(self._buffer.rstrip("\r"))
                self._buffer = ""
            try:
                self._handler.flush()
            except Exception:
                pass


def create_rotating_handler(
    log_file: Path | str,
    max_bytes: int = 5 * 1024 * 1024,
    backup_count: int = 3,
    fmt: str = "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
) -> RotatingFileHandler:
    """Создает UTF-8 RotatingFileHandler с гарантированным созданием каталога."""
    path = Path(log_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        str(path),
        maxBytes=max_bytes,
        backupCount=backup_count,
        encoding="utf-8",
        delay=False,
    )
    handler.setFormatter(logging.Formatter(fmt))
    return handler


def setup_background_stdio(
    log_file: Path | str,
    max_bytes: int = 5 * 1024 * 1024,
    backup_count: int = 3,
    force_redirect: bool = False,
) -> Optional[RotatingFileHandler]:
    """
    Настраивает перехват sys.stdout / sys.stderr в ротируемый лог-файл
    при отсутствии консоли (pythonw.exe / WinForms-лаунчер), а также
    устанавливает перехват неперехваченных исключений (sys.excepthook, threading.excepthook).

    Возвращает созданный RotatingFileHandler, если перенаправление было активировано,
    либо None, если процесс запущен с активной консолью и force_redirect=False.
    """
    if sys.stdin is None:
        try:
            sys.stdin = open(os.devnull, "r", encoding="utf-8", errors="ignore")
        except Exception:
            pass

    need_stdout = force_redirect or (sys.stdout is None)
    need_stderr = force_redirect or (sys.stderr is None)

    if not need_stdout and not need_stderr:
        return None

    handler = create_rotating_handler(
        log_file=log_file,
        max_bytes=max_bytes,
        backup_count=backup_count,
        fmt="%(asctime)s [%(name)s] %(message)s",
    )

    if need_stdout:
        sys.stdout = RotatingStreamWrapper(handler, stream_label="STDOUT")
    if need_stderr:
        sys.stderr = RotatingStreamWrapper(handler, stream_label="STDERR")

    # Гарантируем запись неперехваченных исключений главного и фоновых потоков
    prev_excepthook = sys.excepthook

    def _unhandled_excepthook(exc_type, exc_value, exc_tb):
        if issubclass(exc_type, KeyboardInterrupt):
            prev_excepthook(exc_type, exc_value, exc_tb)
            return
        tb_text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb)).rstrip()
        try:
            for line in tb_text.splitlines():
                record = logging.LogRecord("UNCAUGHT", logging.CRITICAL, "", 0, line, (), None)
                handler.emit(record)
            handler.flush()
        except Exception:
            pass
        if prev_excepthook is not sys.__excepthook__ or not need_stderr:
            try:
                prev_excepthook(exc_type, exc_value, exc_tb)
            except Exception:
                pass

    sys.excepthook = _unhandled_excepthook

    if hasattr(threading, "excepthook"):
        prev_thread_hook = threading.excepthook

        def _thread_excepthook(args):
            tb_text = "".join(
                traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)
            ).rstrip()
            t_name = getattr(args.thread, "name", "Thread")
            try:
                header = logging.LogRecord("THREAD_ERR", logging.ERROR, "", 0, f"Unhandled error in {t_name}:", (), None)
                handler.emit(header)
                for line in tb_text.splitlines():
                    handler.emit(logging.LogRecord("THREAD_ERR", logging.ERROR, "", 0, line, (), None))
                handler.flush()
            except Exception:
                pass
            if not need_stderr and prev_thread_hook:
                try:
                    prev_thread_hook(args)
                except Exception:
                    pass

        threading.excepthook = _thread_excepthook

    return handler
