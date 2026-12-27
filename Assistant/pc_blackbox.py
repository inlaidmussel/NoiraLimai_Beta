"""
pc_blackbox.py - Лёгкий фоновый «Чёрный ящик» состояния ПК для диагностики внезапных выключений.
Пишет атомарный срез телеметрии каждые 30 секунд в logs/pc_blackbox/live_telemetry.json
и защищает предсмертный снимок при нештатном завершении работы Windows.
"""

from __future__ import annotations

import ctypes
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import threading
import time
from typing import Any, Dict, List, Optional

import psutil


def _default_blackbox_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "logs" / "pc_blackbox"


def _get_windows_uptime_seconds() -> int:
    try:
        ms = int(ctypes.windll.kernel32.GetTickCount64())
        return max(0, ms // 1000)
    except Exception:
        try:
            return max(0, int(time.time() - psutil.boot_time()))
        except Exception:
            return 0


def _format_uptime(seconds: int) -> str:
    hrs, rem = divmod(max(0, int(seconds)), 3600)
    mins, secs = divmod(rem, 60)
    if hrs >= 24:
        days, hrs = divmod(hrs, 24)
        return f"{days}д {hrs}ч {mins}м"
    return f"{hrs}ч {mins}м {secs}с"


def _read_cpu_temp_c() -> Optional[float]:
    """Пытается получить температуру CPU без тяжёлых подпроцессов (LibreHardwareMonitor / WMI)."""
    try:
        import wmi  # type: ignore

        for ns in ("root\\LibreHardwareMonitor", "root\\OpenHardwareMonitor"):
            try:
                conn = wmi.WMI(namespace=ns)
                for sensor in conn.Sensor():
                    if getattr(sensor, "SensorType", "") == "Temperature":
                        name = str(getattr(sensor, "Name", "") or "").lower()
                        if "cpu" in name or "package" in name or "core" in name:
                            val = getattr(sensor, "Value", None)
                            if val is not None and 5.0 < float(val) < 125.0:
                                return round(float(val), 1)
            except Exception:
                continue

        try:
            conn_acpi = wmi.WMI(namespace="root\\wmi")
            zones = conn_acpi.MSAcpi_ThermalZoneTemperature()
            for z in zones:
                raw = getattr(z, "CurrentTemperature", None)
                if raw is not None:
                    celsius = (float(raw) / 10.0) - 273.15
                    if 5.0 < celsius < 125.0:
                        return round(celsius, 1)
        except Exception:
            pass
    except Exception:
        pass
    return None


def _read_gpu_metrics() -> Dict[str, Any]:
    """Собирает метрики GPU через pynvml с мягким fallback."""
    info: Dict[str, Any] = {
        "name": None,
        "load_percent": None,
        "temp_c": None,
        "vram_used_mb": None,
        "vram_total_mb": None,
        "power_watts": None,
        "fan_percent": None,
    }
    try:
        import pynvml  # type: ignore

        pynvml.nvmlInit()
        try:
            if pynvml.nvmlDeviceGetCount() > 0:
                h = pynvml.nvmlDeviceGetHandleByIndex(0)
                raw_name = pynvml.nvmlDeviceGetName(h)
                info["name"] = raw_name.decode("utf-8", errors="ignore") if isinstance(raw_name, bytes) else str(raw_name)
                try:
                    util = pynvml.nvmlDeviceGetUtilizationRates(h)
                    info["load_percent"] = round(float(util.gpu), 1)
                except Exception:
                    pass
                try:
                    info["temp_c"] = round(float(pynvml.nvmlDeviceGetTemperature(h, pynvml.NVML_TEMPERATURE_GPU)), 1)
                except Exception:
                    pass
                try:
                    mem = pynvml.nvmlDeviceGetMemoryInfo(h)
                    info["vram_used_mb"] = round(mem.used / (1024 * 1024), 1)
                    info["vram_total_mb"] = round(mem.total / (1024 * 1024), 1)
                except Exception:
                    pass
                try:
                    mw = pynvml.nvmlDeviceGetPowerUsage(h)
                    info["power_watts"] = round(float(mw) / 1000.0, 1)
                except Exception:
                    pass
                try:
                    info["fan_percent"] = int(pynvml.nvmlDeviceGetFanSpeed(h))
                except Exception:
                    pass
                return info
        finally:
            try:
                pynvml.nvmlShutdown()
            except Exception:
                pass
    except Exception:
        pass
    return info


class PCBlackboxLogger:
    """Лёгкий фоновый регистратор состояния ПК («Чёрный ящик»)."""

    def __init__(self, log_dir: Optional[Path] = None, interval_sec: float = 30.0) -> None:
        self.log_dir = Path(log_dir) if log_dir else _default_blackbox_dir()
        self.interval_sec = max(5.0, float(interval_sec))
        self.live_path = self.log_dir / "live_telemetry.json"
        self.crash_path = self.log_dir / "last_unexpected_shutdown.json"

        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._unexpected_shutdown_detected = False
        self._last_disk_io: Optional[Any] = None
        self._last_disk_ts: Optional[float] = None
        self._proc_cpu_primed = False

    @property
    def unexpected_shutdown_detected(self) -> bool:
        return self._unexpected_shutdown_detected

    def _atomic_write_json(self, path: Path, payload: Dict[str, Any]) -> None:
        self.log_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_suffix(path.suffix + ".tmp")
        data = json.dumps(payload, ensure_ascii=False, indent=2)
        with open(tmp_path, "w", encoding="utf-8") as fh:
            fh.write(data)
        os.replace(tmp_path, path)

    def _preserve_previous_crash_if_needed(self) -> bool:
        self.log_dir.mkdir(parents=True, exist_ok=True)
        if not self.live_path.exists():
            return False
        try:
            raw = self.live_path.read_text(encoding="utf-8", errors="ignore").strip()
            if not raw:
                return False
            prev = json.loads(raw)
            if not isinstance(prev, dict):
                return False
            clean_prev = bool(prev.get("clean_shutdown", False) or prev.get("clean_exit", False))
            if clean_prev:
                return False
            # Сверяем boot_time ОС: если Windows не перезагружалась (разница <= 60с),
            # значит был перезапуск только самой NoiraLimai, а не внезапное выключение ПК.
            prev_boot = prev.get("boot_time")
            try:
                cur_boot = float(psutil.boot_time())
            except Exception:
                cur_boot = 0.0
            if prev_boot is not None and cur_boot > 0.0:
                try:
                    if abs(cur_boot - float(prev_boot)) <= 60.0:
                        return False
                except Exception:
                    pass
            shutil.copy2(self.live_path, self.crash_path)
            self._unexpected_shutdown_detected = True
            return True
        except Exception:
            pass
        return False

    def collect_snapshot(self, *, clean_shutdown: bool = False) -> Dict[str, Any]:
        now_dt = datetime.now()
        uptime_s = _get_windows_uptime_seconds()

        # CPU
        cpu_pct = round(float(psutil.cpu_percent(interval=None)), 1)
        freq_mhz: Optional[float] = None
        try:
            freq = psutil.cpu_freq()
            if freq and freq.current:
                freq_mhz = round(float(freq.current), 0)
        except Exception:
            pass

        # RAM
        vm = psutil.virtual_memory()
        ram_used_gb = round(vm.used / (1024 ** 3), 2)
        ram_total_gb = round(vm.total / (1024 ** 3), 2)
        ram_pct = round(float(vm.percent), 1)

        # Disk
        sys_drive = os.environ.get("SystemDrive", "C:") + "\\"
        disk_used_gb = 0.0
        disk_total_gb = 0.0
        disk_pct = 0.0
        try:
            du = psutil.disk_usage(sys_drive)
            disk_used_gb = round(du.used / (1024 ** 3), 2)
            disk_total_gb = round(du.total / (1024 ** 3), 2)
            disk_pct = round(float(du.percent), 1)
        except Exception:
            pass

        read_mb_s = 0.0
        write_mb_s = 0.0
        try:
            io = psutil.disk_io_counters()
            now_mono = time.monotonic()
            if io is not None:
                if self._last_disk_io is not None and self._last_disk_ts is not None:
                    dt = max(0.1, now_mono - self._last_disk_ts)
                    read_mb_s = round(max(0, io.read_bytes - self._last_disk_io.read_bytes) / (1024 * 1024 * dt), 2)
                    write_mb_s = round(max(0, io.write_bytes - self._last_disk_io.write_bytes) / (1024 * 1024 * dt), 2)
                self._last_disk_io = io
                self._last_disk_ts = now_mono
        except Exception:
            pass

        # Top-5 процессов по CPU/RAM
        top_procs: List[Dict[str, Any]] = []
        try:
            rows: List[Dict[str, Any]] = []
            cpu_count = max(1, psutil.cpu_count(logical=True) or 1)
            for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_info"]):
                try:
                    info = p.info
                    pid = int(info.get("pid") or 0)
                    if pid <= 4:
                        continue
                    name = str(info.get("name") or "").strip()
                    if not name:
                        continue
                    c_pct = float(info.get("cpu_percent") or 0.0) / cpu_count
                    mem_info = info.get("memory_info")
                    ram_mb = round((mem_info.rss / (1024 * 1024)) if mem_info else 0.0, 1)
                    rows.append({
                        "name": name,
                        "pid": pid,
                        "cpu_percent": round(c_pct, 1),
                        "ram_mb": ram_mb,
                    })
                except Exception:
                    continue
            self._proc_cpu_primed = True
            rows.sort(key=lambda r: (r["cpu_percent"], r["ram_mb"]), reverse=True)
            top_procs = rows[:5]
        except Exception:
            pass

        try:
            boot_ts = round(float(psutil.boot_time()), 1)
        except Exception:
            boot_ts = 0.0

        return {
            "timestamp": now_dt.strftime("%Y-%m-%d %H:%M:%S"),
            "boot_time": boot_ts,
            "uptime_seconds": uptime_s,
            "uptime_human": _format_uptime(uptime_s),
            "clean_shutdown": bool(clean_shutdown),
            "clean_exit": bool(clean_shutdown),
            "cpu": {
                "percent": cpu_pct,
                "temp_c": _read_cpu_temp_c(),
                "freq_mhz": freq_mhz,
            },
            "gpu": _read_gpu_metrics(),
            "ram": {
                "used_gb": ram_used_gb,
                "total_gb": ram_total_gb,
                "percent": ram_pct,
            },
            "disk": {
                "drive": sys_drive,
                "used_gb": disk_used_gb,
                "total_gb": disk_total_gb,
                "percent": disk_pct,
                "read_mb_s": read_mb_s,
                "write_mb_s": write_mb_s,
            },
            "top_processes": top_procs,
        }

    def write_snapshot(self, *, clean_shutdown: bool = False) -> Path:
        with self._lock:
            snap = self.collect_snapshot(clean_shutdown=clean_shutdown)
            self._atomic_write_json(self.live_path, snap)
            # Очищаем случайные зависшие .tmp файлы, чтобы папка не росла
            for leftover in self.log_dir.glob("*.tmp"):
                try:
                    leftover.unlink()
                except Exception:
                    pass
            return self.live_path

    def start(self) -> bool:
        """Запускает фоновый мониторинг. Возвращает True, если обнаружен снимок внезапного выключения."""
        preserved = self._preserve_previous_crash_if_needed()
        # Праймим счётчики CPU, чтобы первый снимок имел реальные значения
        try:
            psutil.cpu_percent(interval=None)
        except Exception:
            pass
        self.write_snapshot(clean_shutdown=False)
        if self._thread is None or not self._thread.is_alive():
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run_loop,
                name="PCBlackboxLogger",
                daemon=True,
            )
            self._thread.start()
        return preserved

    def _run_loop(self) -> None:
        while not self._stop_event.wait(self.interval_sec):
            try:
                self.write_snapshot(clean_shutdown=False)
            except Exception:
                pass

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        try:
            if self.live_path.exists():
                raw = self.live_path.read_text(encoding="utf-8", errors="ignore").strip()
                if raw:
                    data = json.loads(raw)
                    if isinstance(data, dict):
                        data["clean_shutdown"] = True
                        data["clean_exit"] = True
                        data["shutdown_timestamp"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        with self._lock:
                            self._atomic_write_json(self.live_path, data)
                        return
            self.write_snapshot(clean_shutdown=True)
        except Exception:
            pass

    def read_last_crash_snapshot(self) -> Optional[Dict[str, Any]]:
        if not self.crash_path.exists():
            return None
        try:
            data = json.loads(self.crash_path.read_text(encoding="utf-8", errors="ignore"))
            return data if isinstance(data, dict) else None
        except Exception:
            return None
