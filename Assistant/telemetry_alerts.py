"""
telemetry_alerts.py - Монитор критических событий ПК (перегрев CPU/GPU, нехватка диска, обрыв сети).
Использует гистерезис и cooldown, чтобы не спамить одинаковыми уведомлениями.
"""

from __future__ import annotations

import socket
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional


@dataclass
class TelemetryAlert:
    key: str
    severity: str  # WARNING | ERROR | SUCCESS
    title: str
    message: str


class TelemetryAlertMonitor:
    """Отслеживает пороговые значения телеметрии и состояние сети с защитой от спама."""

    def __init__(self, cooldown_sec: float = 300.0, net_probe_interval_sec: float = 35.0) -> None:
        self.cooldown_sec = max(10.0, float(cooldown_sec))
        self.net_probe_interval_sec = max(5.0, float(net_probe_interval_sec))
        self._last_sent: Dict[str, float] = {}
        self._last_net_probe_at: Optional[float] = None
        self._was_offline: bool = False

    @staticmethod
    def _default_network_probe() -> bool:
        for host, port in (("1.1.1.1", 53), ("8.8.8.8", 53)):
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(1.5)
            try:
                sock.connect((host, port))
                return True
            except Exception:
                pass
            finally:
                try:
                    sock.close()
                except Exception:
                    pass
        return False

    def _can_emit(self, key: str, now: float) -> bool:
        if key not in self._last_sent or (now - self._last_sent[key] >= self.cooldown_sec):
            self._last_sent[key] = now
            return True
        return False

    def evaluate(
        self,
        *,
        cpu_temp_c: float,
        gpu_temp_c: float,
        disk_free_gb: float,
        enabled: bool = True,
        cpu_threshold: int = 90,
        gpu_threshold: int = 85,
        disk_threshold_gb: float = 5.0,
        now_monotonic: Optional[float] = None,
        net_probe_fn: Optional[Callable[[], bool]] = None,
    ) -> List[TelemetryAlert]:
        if not enabled:
            return []

        now = time.monotonic() if now_monotonic is None else float(now_monotonic)
        alerts: List[TelemetryAlert] = []

        if cpu_temp_c and cpu_temp_c >= float(cpu_threshold) and self._can_emit("cpu_hot", now):
            alerts.append(
                TelemetryAlert(
                    key="cpu_hot",
                    severity="WARNING",
                    title="Перегрев процессора",
                    message=f"Температура CPU достигла {cpu_temp_c:.0f}°C (порог {cpu_threshold}°C).",
                )
            )

        if gpu_temp_c and gpu_temp_c >= float(gpu_threshold) and self._can_emit("gpu_hot", now):
            alerts.append(
                TelemetryAlert(
                    key="gpu_hot",
                    severity="WARNING",
                    title="Перегрев видеокарты",
                    message=f"Температура GPU достигла {gpu_temp_c:.0f}°C (порог {gpu_threshold}°C).",
                )
            )

        if disk_free_gb > 0 and disk_free_gb < float(disk_threshold_gb) and self._can_emit("disk_low", now):
            alerts.append(
                TelemetryAlert(
                    key="disk_low",
                    severity="WARNING",
                    title="Мало места на диске C:",
                    message=f"На системном диске осталось {disk_free_gb:.1f} ГБ (порог {disk_threshold_gb:.1f} ГБ).",
                )
            )

        if self._last_net_probe_at is None or (now - self._last_net_probe_at >= self.net_probe_interval_sec):
            self._last_net_probe_at = now
            online = (net_probe_fn or self._default_network_probe)()
            if not online and not self._was_offline:
                self._was_offline = True
                if self._can_emit("net_offline", now):
                    alerts.append(
                        TelemetryAlert(
                            key="net_offline",
                            severity="WARNING",
                            title="Потеряно подключение к сети",
                            message="Интернет недоступен. Локальные команды и оффлайн STT продолжают работать.",
                        )
                    )
            elif online and self._was_offline:
                self._was_offline = False
                alerts.append(
                    TelemetryAlert(
                        key="net_online",
                        severity="SUCCESS",
                        title="Интернет восстановлен",
                        message="Сетевое соединение с интернетом снова активно.",
                    )
                )

        return alerts


global_telemetry_alerts = TelemetryAlertMonitor()
