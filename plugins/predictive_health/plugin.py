"""Predictive Health ('Digital Twin') plugin — SQLite trend monitoring."""

from __future__ import annotations

import logging
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

try:
    import psutil
except Exception:  # pragma: no cover
    psutil = None

try:
    from core.plugin_manager import BasePlugin
except ImportError:
    from Assistant.core.plugin_manager import BasePlugin

logger = logging.getLogger("PredictiveHealth")


class PredictiveHealthPlugin(BasePlugin):
    """Lightweight statistical system health monitor stored in SQLite."""

    def __init__(self, manifest: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(manifest)
        root = Path(__file__).resolve().parent.parent.parent
        self.db_path = root / "data" / "health_history.db"
        self._base_interval_sec: float = 45.0
        self.interval_sec: float = self._base_interval_sec
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._last_summary: Dict[str, Any] = {
            "samples": 0,
            "cpu_pct": 0.0,
            "ram_pct": 0.0,
            "cpu_temp": None,
            "gpu_temp": None,
            "disk_c_free_gb": None,
            "status": "Сбор базовой нормы...",
        }

    def on_load(self, app_context: Dict[str, Any]) -> None:
        super().on_load(app_context)
        self._init_db()

    def on_start(self) -> None:
        super().on_start()
        self._stop_event.clear()
        if not os.environ.get("PYTEST_CURRENT_TEST"):
            self._thread = threading.Thread(target=self._loop, daemon=True, name="PredictiveHealthTwin")
            self._thread.start()

    def on_stop(self) -> None:
        self._stop_event.set()
        super().on_stop()

    def on_event(self, event_name: str, payload: Dict[str, Any]) -> None:
        if not self.is_running:
            return
        if event_name == "optimizer.pause_heavy_tasks":
            self.interval_sec = self._base_interval_sec * 3.0
        elif event_name == "optimizer.resume_heavy_tasks":
            self.interval_sec = self._base_interval_sec

    def _init_db(self) -> None:
        try:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            with sqlite3.connect(str(self.db_path)) as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS samples (
                        ts REAL NOT NULL,
                        cpu_pct REAL,
                        cpu_temp REAL,
                        gpu_temp REAL,
                        ram_pct REAL,
                        disk_c_free_gb REAL
                    )
                    """
                )
                conn.commit()
        except Exception as exc:
            logger.debug("SQLite init failed: %s", exc)

    def _read_temps_from_blackbox(self) -> tuple[Optional[float], Optional[float]]:
        root = Path(__file__).resolve().parent.parent.parent
        live_p = root / "logs" / "pc_blackbox" / "live_telemetry.json"
        if not live_p.exists():
            return None, None
        try:
            import json
            data = json.loads(live_p.read_text(encoding="utf-8", errors="ignore"))
            cpu_t = data.get("cpu", {}).get("temp_c") if isinstance(data.get("cpu"), dict) else None
            gpu_t = data.get("gpu", {}).get("temp_c") if isinstance(data.get("gpu"), dict) else None
            return (
                float(cpu_t) if cpu_t not in (None, "", 0) else None,
                float(gpu_t) if gpu_t not in (None, "", 0) else None,
            )
        except Exception:
            return None, None

    def collect_and_analyze_once(self) -> Dict[str, Any]:
        now = time.time()
        cpu_pct = 0.0
        ram_pct = 0.0
        disk_free_gb: Optional[float] = None
        if psutil is not None:
            try:
                cpu_pct = float(psutil.cpu_percent(interval=None))
                ram_pct = float(psutil.virtual_memory().percent)
                du = psutil.disk_usage("C:\\" if os.name == "nt" else "/")
                disk_free_gb = round(du.free / (1024 ** 3), 2)
            except Exception:
                pass
        cpu_temp, gpu_temp = self._read_temps_from_blackbox()

        try:
            self._init_db()
            with sqlite3.connect(str(self.db_path)) as conn:
                conn.execute(
                    "INSERT INTO samples (ts, cpu_pct, cpu_temp, gpu_temp, ram_pct, disk_c_free_gb) VALUES (?, ?, ?, ?, ?, ?)",
                    (now, cpu_pct, cpu_temp, gpu_temp, ram_pct, disk_free_gb),
                )
                # Keep only last 14 days
                cutoff = now - 14 * 86400
                conn.execute("DELETE FROM samples WHERE ts < ?", (cutoff,))
                conn.commit()
                summary = self._analyze_trends(conn, now, cpu_pct, cpu_temp, gpu_temp, ram_pct, disk_free_gb)
        except Exception as exc:
            logger.debug("PredictiveHealth collect error: %s", exc)
            summary = {
                "samples": 0,
                "cpu_pct": cpu_pct,
                "ram_pct": ram_pct,
                "cpu_temp": cpu_temp,
                "gpu_temp": gpu_temp,
                "disk_c_free_gb": disk_free_gb,
                "status": "Ошибка БД телеметрии",
            }

        with self._lock:
            self._last_summary = summary
        return summary

    def _analyze_trends(
        self,
        conn: sqlite3.Connection,
        now: float,
        cpu_pct: float,
        cpu_temp: Optional[float],
        gpu_temp: Optional[float],
        ram_pct: float,
        disk_free_gb: Optional[float],
    ) -> Dict[str, Any]:
        total_cnt = int(conn.execute("SELECT COUNT(*) FROM samples").fetchone()[0])
        t24 = now - 86400
        t7d = now - 7 * 86400

        row_24 = conn.execute(
            "SELECT AVG(cpu_temp), AVG(gpu_temp), AVG(ram_pct) FROM samples WHERE ts >= ?",
            (t24,),
        ).fetchone()
        row_7d = conn.execute(
            "SELECT AVG(cpu_temp), AVG(gpu_temp), AVG(ram_pct) FROM samples WHERE ts >= ? AND ts < ?",
            (t7d, t24),
        ).fetchone()

        status = "Норма · отклонений не выявлено"
        anomalies = []

        if disk_free_gb is not None and disk_free_gb < 15.0:
            msg = f"На диске C осталось всего {disk_free_gb:.1f} ГБ свободного места."
            anomalies.append(msg)
            self._emit_anomaly("low_disk_c", msg, disk_free_gb)

        if row_24 and row_7d:
            avg_cpu_24, avg_gpu_24, _ = row_24
            avg_cpu_base, avg_gpu_base, _ = row_7d
            if avg_cpu_24 is not None and avg_cpu_base is not None and (avg_cpu_24 - avg_cpu_base) >= 6.0:
                msg = f"Рост температуры CPU за 24ч: +{avg_cpu_24 - avg_cpu_base:.1f}°C к норме."
                anomalies.append(msg)
                self._emit_anomaly("cpu_temp_drift", msg, avg_cpu_24)
            if avg_gpu_24 is not None and avg_gpu_base is not None and (avg_gpu_24 - avg_gpu_base) >= 6.0:
                msg = f"Рост температуры GPU за 24ч: +{avg_gpu_24 - avg_gpu_base:.1f}°C к норме."
                anomalies.append(msg)
                self._emit_anomaly("gpu_temp_drift", msg, avg_gpu_24)

        if anomalies:
            status = anomalies[0]

        return {
            "samples": total_cnt,
            "cpu_pct": round(cpu_pct, 1),
            "ram_pct": round(ram_pct, 1),
            "cpu_temp": cpu_temp,
            "gpu_temp": gpu_temp,
            "disk_c_free_gb": disk_free_gb,
            "status": status,
            "anomalies": anomalies,
        }

    def _emit_anomaly(self, kind: str, summary: str, value: float) -> None:
        if self.event_bus is not None:
            self.event_bus.publish(
                "system.anomaly",
                {"kind": kind, "summary": summary, "value": value, "source": self.plugin_id},
            )

    def get_health_summary(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._last_summary)

    def _loop(self) -> None:
        # Initial quick sample after boot settles
        self._stop_event.wait(3.0)
        while not self._stop_event.is_set():
            try:
                self.collect_and_analyze_once()
            except Exception as exc:
                logger.debug("PredictiveHealth tick error: %s", exc)
            self._stop_event.wait(self.interval_sec)


def create_plugin(manifest: Dict[str, Any]) -> PredictiveHealthPlugin:
    return PredictiveHealthPlugin(manifest)
