"""Thread-safe Event Bus for NoiraLimai Autonomous System Core.

Dispatches events safely onto the Qt main thread when a QApplication exists,
and falls back to direct synchronous delivery in headless environments.
All subscriber exceptions are isolated so a broken handler never crashes the app.
"""

from __future__ import annotations

import logging
import os
import queue
import threading
import time
from collections import deque
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

from PySide6.QtCore import QCoreApplication, QObject, QTimer, Qt, Signal

logger = logging.getLogger("NoiraEventBus")

EventCallback = Callable[[str, Dict[str, Any]], Any]


class EventBus(QObject):
    """Lightweight publish/subscribe bus with Qt thread marshaling and error isolation."""

    _dispatch_signal = Signal(str, object)

    def __init__(self, max_history: int = 120, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._lock = threading.RLock()
        self._subscribers: Dict[str, List[EventCallback]] = {}
        self._history: Deque[Dict[str, Any]] = deque(maxlen=max(10, int(max_history)))
        # Потокобезопасная очередь: фоновые воркеры (ProBalance/AgentSwarm/CrashDetective) НЕ зовут
        # Signal.emit() напрямую (защита от 0xc0000005 в Python 3.14 GC)
        self._dispatch_q: "queue.SimpleQueue[tuple[str, Dict[str, Any]]]" = queue.SimpleQueue()
        self._dispatch_timer: Optional[QTimer] = None
        if QCoreApplication.instance() is not None and threading.current_thread() is threading.main_thread():
            self._dispatch_timer = QTimer(self)
            self._dispatch_timer.setInterval(25)
            self._dispatch_timer.timeout.connect(self._drain_dispatch_queue)
            self._dispatch_timer.start()
        self._dispatch_signal.connect(self._deliver_on_owner_thread, Qt.ConnectionType.QueuedConnection)

    def _drain_dispatch_queue(self) -> None:
        for _ in range(32):
            try:
                key, data = self._dispatch_q.get_nowait()
            except queue.Empty:
                break
            self._deliver_on_owner_thread(key, data)

    def subscribe(self, event_name: str, callback: EventCallback) -> Callable[[], None]:
        """Subscribe callback(event_name, payload) to event_name (or '*' for all).

        Returns an idempotent unsubscribe function.
        """
        key = str(event_name or "").strip()
        if not key or not callable(callback):
            return lambda: None
        with self._lock:
            lst = self._subscribers.setdefault(key, [])
            if callback not in lst:
                lst.append(callback)

        def _unsub() -> None:
            self.unsubscribe(key, callback)

        return _unsub

    def unsubscribe(self, event_name: str, callback: EventCallback) -> None:
        key = str(event_name or "").strip()
        with self._lock:
            lst = self._subscribers.get(key)
            if not lst:
                return
            try:
                lst.remove(callback)
            except ValueError:
                pass
            if not lst:
                self._subscribers.pop(key, None)

    def publish(self, event_name: str, payload: Optional[Dict[str, Any]] = None) -> None:
        """Publish an event without blocking the caller."""
        key = str(event_name or "").strip()
        if not key:
            return
        data = dict(payload) if isinstance(payload, dict) else {"value": payload}
        entry = {
            "event": key,
            "payload": data,
            "ts": time.time(),
        }
        with self._lock:
            self._history.append(entry)

        app = QCoreApplication.instance()
        if app is not None and threading.current_thread() is threading.main_thread():
            self._deliver_on_owner_thread(key, data)
        elif app is not None:
            if self._dispatch_timer is not None and not os.environ.get("PYTEST_CURRENT_TEST"):
                self._dispatch_q.put((key, data))
            else:
                try:
                    self._dispatch_signal.emit(key, data)
                except Exception:
                    self._deliver_on_owner_thread(key, data)
        else:
            self._deliver_on_owner_thread(key, data)

    def _deliver_on_owner_thread(self, event_name: str, payload: Any) -> None:
        data = payload if isinstance(payload, dict) else {}
        with self._lock:
            callbacks = list(self._subscribers.get(event_name, ()))
            if event_name != "*":
                callbacks.extend(self._subscribers.get("*", ()))

        for cb in callbacks:
            try:
                cb(event_name, data)
            except Exception as exc:
                logger.warning("EventBus handler error for '%s': %s", event_name, exc)

    def recent_events(self, limit: int = 30) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._history)
        if limit <= 0:
            return []
        return items[-limit:]

    def subscriber_count(self, event_name: Optional[str] = None) -> int:
        with self._lock:
            if event_name is None:
                return sum(len(v) for v in self._subscribers.values())
            return len(self._subscribers.get(event_name, ()))


_GLOBAL_BUS_LOCK = threading.Lock()
_GLOBAL_EVENT_BUS: Optional[EventBus] = None


def get_event_bus() -> EventBus:
    global _GLOBAL_EVENT_BUS
    with _GLOBAL_BUS_LOCK:
        if _GLOBAL_EVENT_BUS is None:
            _GLOBAL_EVENT_BUS = EventBus()
        return _GLOBAL_EVENT_BUS
