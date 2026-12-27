"""NoiraLimai Agent Swarm — 4 lightweight micro-agents communicating via EventBus.

Agents:
- AgentEngineer: monitors PCBlackboxLogger snapshots & running game processes;
  publishes system.game_started, system.game_stopped, system.crash_detected, system.anomaly.
- AgentOptimizer: reacts to AgentEngineer events (pauses/resumes heavy background work).
- AgentCourier: bridges PC <-> Telegram file transfer events on EventBus.
- AgentGuard: safety guard (blocks destructive deletion of critical OS paths) and
  rate-limits HUD notifications so agents never spam the user.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set

try:
    import psutil
except Exception:  # pragma: no cover
    psutil = None

logger = logging.getLogger("NoiraAgentSwarm")

KNOWN_GAME_EXES: Set[str] = {
    "cs2.exe",
    "csgo.exe",
    "dota2.exe",
    "valorant-win64-shipping.exe",
    "gta5.exe",
    "rdr2.exe",
    "cyberpunk2077.exe",
    "eldenring.exe",
    "witcher3.exe",
    "fortniteclient-win64-shipping.exe",
    "apexlegends.exe",
    "r5apex.exe",
    "overwatch.exe",
    "minecraft.exe",
    "javaw.exe",
    "pubg.exe",
    "tslgame.exe",
    "escapefromtarkov.exe",
    "baldursgate3.exe",
    "bg3.exe",
    "rustclient.exe",
}

CRITICAL_PATH_PARTS: tuple[str, ...] = (
    "\\windows\\",
    "\\windows\\system32",
    "\\windows\\syswow64",
    "\\program files",
    "\\system volume information",
    "\\boot\\",
    "\\recovery\\",
    "\\efi\\",
)


class _BaseMicroAgent:
    name: str = "BaseAgent"

    def __init__(self, event_bus: Any) -> None:
        self.event_bus = event_bus
        self._unsubs: List[Callable[[], None]] = []
        self.active: bool = False
        self.events_handled: int = 0

    def _sub(self, event_name: str, cb: Callable[[str, Dict[str, Any]], Any]) -> None:
        if self.event_bus is not None and hasattr(self.event_bus, "subscribe"):
            self._unsubs.append(self.event_bus.subscribe(event_name, cb))

    def _pub(self, event_name: str, payload: Optional[Dict[str, Any]] = None) -> None:
        if self.event_bus is not None and hasattr(self.event_bus, "publish"):
            self.event_bus.publish(event_name, payload or {})

    def start(self) -> None:
        self.active = True

    def stop(self) -> None:
        self.active = False
        for unsub in self._unsubs:
            try:
                unsub()
            except Exception:
                pass
        self._unsubs.clear()

    def status_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "active": self.active,
            "events_handled": self.events_handled,
        }


class AgentGuard(_BaseMicroAgent):
    """Safety & anti-spam gatekeeper for all swarm agents."""

    name = "AgentGuard"

    def __init__(self, event_bus: Any, notify_cooldown_sec: float = 20.0) -> None:
        super().__init__(event_bus)
        self.notify_cooldown_sec = float(notify_cooldown_sec)
        self._last_sent: Dict[str, float] = {}
        self._lock = threading.Lock()
        self.blocked_notifications: int = 0
        self.blocked_paths: int = 0

    def start(self) -> None:
        super().start()
        self._sub("guard.notify_request", self._on_notify_request)
        self._sub("system.anomaly", self._on_system_event)
        self._sub("system.crash_detected", self._on_system_event)

    def is_path_safe_to_delete(self, raw_path: str | Path) -> bool:
        try:
            p_str = str(Path(raw_path).resolve()).lower()
        except Exception:
            p_str = str(raw_path).lower()

        if len(p_str) <= 3 and p_str.endswith(":\\"):
            self.blocked_paths += 1
            return False

        p_norm = p_str if p_str.endswith("\\") else p_str + "\\"
        for marker in CRITICAL_PATH_PARTS:
            if marker in p_norm:
                self.blocked_paths += 1
                return False
        return True

    def _allow_notification(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            prev = self._last_sent.get(key, 0.0)
            if (now - prev) < self.notify_cooldown_sec:
                self.blocked_notifications += 1
                return False
            self._last_sent[key] = now
            return True

    def _on_notify_request(self, _ev: str, payload: Dict[str, Any]) -> None:
        self.events_handled += 1
        source = str(payload.get("source") or "swarm")
        title = str(payload.get("title") or "Noira Core")
        message = str(payload.get("message") or "")
        key = f"{source}:{payload.get('dedup_key') or title}"
        if not self._allow_notification(key):
            return
        self._pub(
            "hud.notify",
            {
                "source": source,
                "title": title,
                "message": message,
                "severity": str(payload.get("severity") or "info"),
                "open_folder": str(payload.get("open_folder") or ""),
            },
        )

    def _on_system_event(self, ev: str, payload: Dict[str, Any]) -> None:
        self.events_handled += 1
        title = "Аномалия системы" if ev == "system.anomaly" else "Обнаружен сбой"
        msg = str(payload.get("summary") or payload.get("message") or "Проверьте раздел «Утилиты → Сбои».")
        dedup = str(payload.get("kind") or payload.get("process") or ev)
        if not self._allow_notification(f"sys:{dedup}"):
            return
        self._pub(
            "hud.notify",
            {
                "source": "AgentGuard",
                "title": title,
                "message": msg,
                "severity": "warning",
            },
        )


class AgentEngineer(_BaseMicroAgent):
    """Monitors PCBlackboxLogger & running processes for games and anomalies."""

    name = "AgentEngineer"

    def __init__(
        self,
        event_bus: Any,
        pc_blackbox: Optional[Any] = None,
        poll_interval_sec: float = 15.0,
    ) -> None:
        super().__init__(event_bus)
        self.pc_blackbox = pc_blackbox
        self.poll_interval_sec = max(2.0, float(poll_interval_sec))
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._active_game: str = ""
        self._reported_crash: bool = False

    def start(self) -> None:
        super().start()
        self._stop_event.clear()
        if (
            self.pc_blackbox is not None
            and getattr(self.pc_blackbox, "unexpected_shutdown_detected", False)
            and not self._reported_crash
        ):
            self._reported_crash = True
            self._pub(
                "system.crash_detected",
                {
                    "kind": "unexpected_shutdown",
                    "summary": "Обнаружено прошлое внезапное выключение ПК (снимок blackbox сохранён).",
                },
            )
        if not os.environ.get("PYTEST_CURRENT_TEST"):
            self._thread = threading.Thread(target=self._loop, daemon=True, name="AgentEngineer")
            self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        super().stop()

    def inspect_once(self) -> None:
        """Single lightweight telemetry & game detection pass."""
        self.events_handled += 1
        detected_game = self._detect_running_game()
        if detected_game and detected_game != self._active_game:
            self._active_game = detected_game
            self._pub("system.game_started", {"process": detected_game})
        elif not detected_game and self._active_game:
            prev = self._active_game
            self._active_game = ""
            self._pub("system.game_stopped", {"process": prev})

        if psutil is not None:
            try:
                ram_pct = float(psutil.virtual_memory().percent)
                if ram_pct >= 94.0:
                    self._pub(
                        "system.anomaly",
                        {
                            "kind": "high_ram",
                            "value": ram_pct,
                            "summary": f"Критическая загрузка ОЗУ: {ram_pct:.0f}%.",
                        },
                    )
            except Exception:
                pass

    def _detect_running_game(self) -> str:
        if psutil is None:
            return ""
        try:
            for proc in psutil.process_iter(attrs=["name"]):
                name = str(proc.info.get("name") or "").lower()
                if name in KNOWN_GAME_EXES:
                    return name
        except Exception:
            pass
        return ""

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.inspect_once()
            except Exception as exc:
                logger.debug("AgentEngineer pass error: %s", exc)
            self._stop_event.wait(self.poll_interval_sec)


class AgentOptimizer(_BaseMicroAgent):
    """Reacts to game start/stop & anomaly events to pause heavy background jobs."""

    name = "AgentOptimizer"

    def __init__(self, event_bus: Any) -> None:
        super().__init__(event_bus)
        self.heavy_tasks_paused: bool = False
        self.active_game: str = ""

    def start(self) -> None:
        super().start()
        self._sub("system.game_started", self._on_game_started)
        self._sub("system.game_stopped", self._on_game_stopped)

    def _on_game_started(self, _ev: str, payload: Dict[str, Any]) -> None:
        self.events_handled += 1
        self.active_game = str(payload.get("process") or "")
        if not self.heavy_tasks_paused:
            self.heavy_tasks_paused = True
            self._pub("optimizer.pause_heavy_tasks", {"reason": f"game:{self.active_game}"})
            self._pub(
                "guard.notify_request",
                {
                    "source": "AgentOptimizer",
                    "dedup_key": f"game_mode:{self.active_game}",
                    "title": "Игровой режим активирован",
                    "message": f"Обнаружена игра ({self.active_game}): тяжёлые фоновые задачи на паузе.",
                    "severity": "info",
                },
            )

    def _on_game_stopped(self, _ev: str, payload: Dict[str, Any]) -> None:
        self.events_handled += 1
        prev = str(payload.get("process") or self.active_game)
        self.active_game = ""
        if self.heavy_tasks_paused:
            self.heavy_tasks_paused = False
            self._pub("optimizer.resume_heavy_tasks", {"reason": f"game_exit:{prev}"})


class AgentCourier(_BaseMicroAgent):
    """Coordinates PC <-> Telegram file routing events on EventBus."""

    name = "AgentCourier"

    def __init__(self, event_bus: Any) -> None:
        super().__init__(event_bus)
        self.files_received: int = 0
        self.files_sent: int = 0

    def start(self) -> None:
        super().start()
        self._sub("courier.file_sorted", self._on_file_sorted)
        self._sub("courier.file_sent", self._on_file_sent)

    def _on_file_sorted(self, _ev: str, payload: Dict[str, Any]) -> None:
        self.events_handled += 1
        self.files_received += 1
        fname = str(payload.get("name") or "файл")
        folder = str(payload.get("folder") or "")
        category = str(payload.get("category") or "Other")
        self._pub(
            "guard.notify_request",
            {
                "source": "AgentCourier",
                "dedup_key": f"inbox:{fname}",
                "title": f"Файл из Telegram → {category}",
                "message": f"Сохранён: {fname}",
                "severity": "info",
                "open_folder": folder,
            },
        )

    def _on_file_sent(self, _ev: str, payload: Dict[str, Any]) -> None:
        self.events_handled += 1
        self.files_sent += 1
        fname = str(payload.get("name") or "файл")
        self._pub(
            "guard.notify_request",
            {
                "source": "AgentCourier",
                "dedup_key": f"outbox:{fname}",
                "title": "Отправлено в Telegram",
                "message": f"Файл передан в мост: {fname}",
                "severity": "info",
            },
        )


class AgentSwarm:
    """Orchestrates the 4 autonomous micro-agents over EventBus."""

    def __init__(self, event_bus: Any, pc_blackbox: Optional[Any] = None) -> None:
        self.event_bus = event_bus
        self.guard = AgentGuard(event_bus)
        self.engineer = AgentEngineer(event_bus, pc_blackbox=pc_blackbox)
        self.optimizer = AgentOptimizer(event_bus)
        self.courier = AgentCourier(event_bus)
        self.agents: List[_BaseMicroAgent] = [
            self.guard,
            self.engineer,
            self.optimizer,
            self.courier,
        ]
        self._started: bool = False

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        for ag in self.agents:
            try:
                ag.start()
            except Exception as exc:
                logger.warning("Failed to start %s: %s", ag.name, exc)

    def stop(self) -> None:
        self._started = False
        for ag in reversed(self.agents):
            try:
                ag.stop()
            except Exception as exc:
                logger.warning("Failed to stop %s: %s", ag.name, exc)

    def get_status(self) -> Dict[str, Any]:
        return {
            "started": self._started,
            "agents": [ag.status_dict() for ag in self.agents],
            "guard_blocked_notifications": self.guard.blocked_notifications,
            "guard_blocked_paths": self.guard.blocked_paths,
            "optimizer_paused": self.optimizer.heavy_tasks_paused,
            "courier_received": self.courier.files_received,
            "courier_sent": self.courier.files_sent,
        }
