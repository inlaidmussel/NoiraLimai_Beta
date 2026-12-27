"""
workers.py - Фоновые потоки Qt (QThread) для ИИ-ответов, Telegram-моста,
анализа процессов RAM и сканирования/очистки дисков.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from PySide6.QtCore import QThread, Signal

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from app_helpers import load_env_gemini_key, probe_gemini_api_key
from backend_engine import AssistantAICore
from disk_analyzer import DiskAnalyzerService
from shared.system_event_hub import emit_error, emit_event, emit_probe


def _attach_interactive_desktop() -> None:
    try:
        import ctypes
        import win32con
        import win32service

        h_desk = win32service.OpenDesktop("default", 0, False, win32con.GENERIC_ALL)
        ctypes.windll.user32.SetThreadDesktop(int(h_desk))
    except Exception:
        pass


class AIWorker(QThread):
    chunk_received = Signal(str)
    stream_finished = Signal()
    response_ready = Signal(dict)

    def __init__(self, prompt: str, ai_core: AssistantAICore, input_mode: str = "text", image_path: str = ""):
        super().__init__()
        self.prompt = prompt.strip()
        self.ai_core = ai_core
        self.input_mode = (input_mode or "text").strip().lower()
        self.image_path = str(image_path or "").strip()

    def run(self):
        _attach_interactive_desktop()
        time.sleep(0.05)
        api_key = load_env_gemini_key()
        emit_event(
            "noira",
            "INFO",
            "AIWorker",
            f"Обработка запроса ({'голос' if self.input_mode == 'voice' else 'текст'})",
            self.prompt[:120],
        )

        def _on_chunk(chunk: str):
            self.chunk_received.emit(chunk)

        try:
            prompt_eff = self.prompt
            if self.image_path and Path(self.image_path).exists():
                prompt_eff = f"{prompt_eff}\n\n[Прикреплённое изображение: {self.image_path}]"
            try:
                res = self.ai_core.process_query(
                    prompt_eff,
                    gemini_api_key=api_key,
                    on_chunk=_on_chunk,
                    input_mode=self.input_mode,
                    image_path=self.image_path or None,
                )
            except TypeError:
                res = self.ai_core.process_query(
                    prompt_eff,
                    gemini_api_key=api_key,
                    on_chunk=_on_chunk,
                    input_mode=self.input_mode,
                )
            intent = res.get("intent", "OFFLINE") if isinstance(res, dict) else "UNKNOWN"
            emit_event("noira", "SUCCESS", "AIWorker", f"Запрос обработан ({intent})")
        except Exception as exc:
            emit_error("noira", "AIWorker", "Сбой обработки запроса", self.prompt[:120], exc=exc)
            res = {"intent": "ERROR", "text": f"❌ Ошибка обработки запроса: {exc}", "action_result": None}
        self.stream_finished.emit()
        self.response_ready.emit(res)


class TelegramRemoteWorker(QThread):
    finished_with_result = Signal(dict)

    def __init__(self, query_text: str, ai_core: AssistantAICore):
        super().__init__()
        self.query_text = query_text
        self.ai_core = ai_core

    def run(self):
        _attach_interactive_desktop()
        time.sleep(0.15)
        api_key = load_env_gemini_key()
        emit_event("telegram", "INFO", "TelegramRemote", "Входящая команда из Telegram для NoiraLimai", self.query_text[:120])
        try:
            res = self.ai_core.process_query(self.query_text, gemini_api_key=api_key, input_mode="text")
            intent = res.get("intent", "OFFLINE") if isinstance(res, dict) else "UNKNOWN"
            emit_event("telegram", "SUCCESS", "TelegramRemote", f"Команда Telegram выполнена ({intent})")
        except Exception as exc:
            emit_error("telegram", "TelegramRemote", "Ошибка выполнения команды Telegram", self.query_text[:120], exc=exc)
            res = {"intent": "ERROR", "text": f"❌ Ошибка выполнения команды: {exc}", "action_result": None}
        self.finished_with_result.emit(res)


class MemoryHogsWorker(QThread):
    hogs_ready = Signal(list)

    def __init__(self, action_engine, threshold_mb: int = 35, parent=None):
        super().__init__(parent)
        self.action_engine = action_engine
        self.threshold_mb = threshold_mb
        self._stopped = False

    def stop(self):
        self._stopped = True

    def run(self):
        try:
            if self._stopped:
                return
            hogs = self.action_engine.find_memory_hogs(threshold_mb=self.threshold_mb)
            if not self._stopped:
                self.hogs_ready.emit(hogs or [])
        except Exception:
            if not self._stopped:
                self.hogs_ready.emit([])


class DiskScanWorker(QThread):
    progress = Signal(int, str)
    finished = Signal(list)
    error = Signal(str)

    def __init__(self, analyzer: DiskAnalyzerService, path: str, used_bytes: int):
        super().__init__()
        self.analyzer = analyzer
        self.path = path
        self.used_bytes = used_bytes
        self._stopped = False

    def stop(self):
        self._stopped = True
        self.requestInterruption()

    def is_stopped(self) -> bool:
        return self._stopped or self.isInterruptionRequested()

    def run(self):
        emit_event("noira", "INFO", "DiskScan", f"Запущено сканирование диска: {self.path}")
        try:
            items = self.analyzer.scan_path(
                self.path,
                self.used_bytes,
                progress_cb=self._on_progress,
                stop_check=self.is_stopped,
            )
            if not self.is_stopped():
                emit_event("noira", "SUCCESS", "DiskScan", f"Сканирование {self.path} завершено (элементов: {len(items)})")
                self.finished.emit(items)
        except Exception as exc:
            emit_error("noira", "DiskScan", f"Ошибка сканирования {self.path}", exc=exc)
            if not self.is_stopped():
                self.error.emit(str(exc))

    def _on_progress(self, pct: int, text: str):
        if not self.is_stopped():
            self.progress.emit(pct, text)


class QuickCleanWorker(QThread):
    finished = Signal(object)

    def __init__(self, analyzer: DiskAnalyzerService):
        super().__init__()
        self.analyzer = analyzer

    def run(self):
        rep = self.analyzer.run_quick_cache_clean()
        self.finished.emit(rep)


class GeminiHealthProbeWorker(QThread):
    """Фоновая проверка доступности Google Gemini API Key для индикатора в шапке приложения."""

    status_ready = Signal(str, str)  # (state, detail)

    def __init__(self, api_key: str | None = None, parent=None):
        super().__init__(parent)
        self._explicit_key = api_key

    def run(self):
        key = self._explicit_key.strip() if self._explicit_key is not None else load_env_gemini_key()
        emit_probe("Gemini Status Check", "start", "Проверка доступности Google Gemini API", component="GeminiStatus")
        state, detail = probe_gemini_api_key(key)
        probe_level = "success" if state == "ready" else ("warning" if state in ("no_key", "quota") else "error")
        emit_probe("Gemini Status Check", probe_level, detail, component="GeminiStatus")
        self.status_ready.emit(state, detail)
