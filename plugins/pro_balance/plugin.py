"""Noira ProBalance plugin — background CPU/I/O priority balancer & power manager."""

from __future__ import annotations

import ctypes
import json
import logging
import os
import re
import subprocess
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Set, Tuple

try:
    import psutil
except Exception:  # pragma: no cover
    psutil = None

try:
    from core.plugin_manager import BasePlugin
except ImportError:
    from Assistant.core.plugin_manager import BasePlugin

logger = logging.getLogger("NoiraProBalance")

HARDCODED_NEVER_TOUCH: Set[str] = {
    "system",
    "system idle process",
    "registry",
    "smss.exe",
    "csrss.exe",
    "wininit.exe",
    "services.exe",
    "lsass.exe",
    "svchost.exe",
    "dwm.exe",
    "explorer.exe",
    "audiodg.exe",
    "fontdrvhost.exe",
    "msmpeng.exe",
    "noiralimai.exe",
}

DEFAULT_HEAVY_APPS: Set[str] = {
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "discord.exe",
    "code.exe",
    "electron.exe",
}

HIGH_PERF_GUID = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
BALANCED_GUID = "381b4222-f694-41f0-9685-ff5bb260df2e"

DEFAULT_CONFIG: Dict[str, Any] = {
    "enabled": True,
    "anti_stutter_enabled": True,
    "auto_throttle_enabled": True,
    "power_switch_enabled": True,
    "cpu_threshold_pct": 18,
    "whitelist": ["discord.exe", "obs64.exe", "vpn"],
    "priority_list": [
        "cs2.exe",
        "dota2.exe",
        "valorant-win64-shipping.exe",
        "cyberpunk2077.exe",
        "eldenring.exe",
        "gta5.exe",
    ],
}


def _get_foreground_pid() -> int:
    if os.name != "nt":
        return 0
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return 0
        pid = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return int(pid.value)
    except Exception:
        return 0


def _get_minimized_pids() -> Set[int]:
    """Return PIDs that currently have at least one minimized top-level visible window."""
    if os.name != "nt":
        return set()
    result: Set[int] = set()
    try:
        user32 = ctypes.windll.user32
        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def _cb(hwnd, _lparam):
            try:
                if user32.IsWindowVisible(hwnd) and user32.IsIconic(hwnd):
                    pid = ctypes.c_ulong(0)
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    if pid.value:
                        result.add(int(pid.value))
            except Exception:
                pass
            return True

        user32.EnumWindows(WNDENUMPROC(_cb), 0)
    except Exception:
        pass
    return result


def _trim_working_set(pid: int) -> bool:
    if os.name != "nt":
        return False
    PROCESS_SET_QUOTA = 0x0100
    PROCESS_QUERY_INFORMATION = 0x0400
    try:
        k32 = ctypes.windll.kernel32
        psapi = ctypes.windll.psapi
        h = k32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_QUERY_INFORMATION, False, int(pid))
        if not h:
            return False
        try:
            return bool(psapi.EmptyWorkingSet(h))
        finally:
            k32.CloseHandle(h)
    except Exception:
        return False


def _powercfg_run(args: List[str]) -> str:
    if os.name != "nt":
        return ""
    try:
        proc = subprocess.run(
            ["powercfg"] + args,
            capture_output=True,
            text=True,
            encoding="cp866",
            errors="ignore",
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return proc.stdout or ""
    except Exception:
        return ""


def get_active_power_scheme() -> Tuple[str, str]:
    out = _powercfg_run(["/getactivescheme"])
    m_guid = re.search(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})", out)
    m_name = re.search(r"\(([^)]+)\)", out)
    guid = m_guid.group(1).lower() if m_guid else ""
    name = m_name.group(1).strip() if m_name else "Сбалансированная"
    return guid, name


def find_high_perf_guid() -> str:
    out = _powercfg_run(["/list"])
    if HIGH_PERF_GUID in out.lower():
        return HIGH_PERF_GUID
    for line in out.splitlines():
        low = line.lower()
        if any(k in low for k in ("максимальная", "высокая", "ultimate", "high performance")):
            m = re.search(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})", line)
            if m:
                return m.group(1).lower()
    return HIGH_PERF_GUID


def set_power_scheme(guid: str) -> bool:
    if not guid or os.name != "nt":
        return False
    _powercfg_run(["/setactive", guid])
    cur_guid, _ = get_active_power_scheme()
    return cur_guid.lower() == guid.lower()


class ProBalancePlugin(BasePlugin):
    """Process Lasso-style background CPU/I/O balancer & Windows power plan manager."""

    def __init__(self, manifest: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(manifest)
        root = Path(__file__).resolve().parent.parent.parent
        self.config_path = root / "data" / "pro_balance_config.json"
        self.tick_interval_sec: float = 1.6

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None

        self._config: Dict[str, Any] = dict(DEFAULT_CONFIG)
        self._load_config()

        self._self_pids: Set[int] = {os.getpid()}
        if psutil is not None:
            try:
                p_obj = psutil.Process(os.getpid())
                if p_obj.ppid():
                    self._self_pids.add(int(p_obj.ppid()))
            except Exception:
                pass

        # Runtime tracking maps
        self._cpu_high_ticks: Dict[int, int] = {}
        self._cpu_low_ticks: Dict[int, int] = {}
        self._minimized_since: Dict[int, float] = {}
        self._last_trim_ts: Dict[int, float] = {}

        # Saved original priorities for safe restoration: pid -> (orig_nice, orig_ionice, name, reason)
        self._throttled: Dict[int, Tuple[Any, Any, str, str]] = {}
        self._boosted: Dict[int, Tuple[Any, str]] = {}

        # Metrics & UI log
        self._freezes_prevented: int = 0
        self._last_throttled_name: str = "—"
        self._logs: Deque[str] = deque(maxlen=30)

        # Power scheme tracking
        self._saved_power_guid: str = ""
        self._current_power_name: str = "Сбалансированная"
        self._game_power_active: bool = False

    def _load_config(self) -> None:
        try:
            if self.config_path.exists():
                raw = json.loads(self.config_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    merged = dict(DEFAULT_CONFIG)
                    merged.update(raw)
                    merged["whitelist"] = [str(x).strip() for x in (raw.get("whitelist") or DEFAULT_CONFIG["whitelist"]) if str(x).strip()]
                    merged["priority_list"] = [str(x).strip() for x in (raw.get("priority_list") or DEFAULT_CONFIG["priority_list"]) if str(x).strip()]
                    merged["cpu_threshold_pct"] = max(10, min(40, int(raw.get("cpu_threshold_pct", 18))))
                    self._config = merged
        except Exception as exc:
            logger.debug("ProBalance config load error: %s", exc)

    def _save_config(self) -> None:
        try:
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.config_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self._config, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self.config_path)
        except Exception as exc:
            logger.debug("ProBalance config save error: %s", exc)

    def _log(self, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        with self._lock:
            self._logs.appendleft(f"[{ts}] {msg}")

    def _is_whitelisted(self, pid: int, name_low: str) -> bool:
        if pid in self._self_pids:
            return True
        if name_low in HARDCODED_NEVER_TOUCH:
            return True
        for pat in self._config.get("whitelist", ()):
            p = pat.lower().strip()
            if p and (name_low == p or p in name_low):
                return True
        return False

    def _is_priority(self, name_low: str) -> bool:
        for pat in self._config.get("priority_list", ()):
            p = pat.lower().strip()
            if p and (name_low == p or p in name_low):
                return True
        return False

    def _set_low_priority(self, proc: Any, name: str, reason: str, cpu_pct: float = 0.0) -> bool:
        if psutil is None:
            return False
        pid = int(proc.pid)
        if pid in self._throttled:
            return False
        try:
            orig_nice = proc.nice()
            orig_io = proc.ionice() if hasattr(proc, "ionice") else None
            below = getattr(psutil, "BELOW_NORMAL_PRIORITY_CLASS", None)
            if below is not None:
                proc.nice(below)
            if hasattr(proc, "ionice") and hasattr(psutil, "IOPRIO_VERYLOW"):
                try:
                    proc.ionice(psutil.IOPRIO_VERYLOW)
                except (psutil.AccessDenied, psutil.NoSuchProcess, OSError, AttributeError):
                    pass
            with self._lock:
                self._throttled[pid] = (orig_nice, orig_io, name, reason)
                self._freezes_prevented += 1
                self._last_throttled_name = name
            if reason == "anti_stutter":
                self._log(f"Приглушён {name} (CPU {cpu_pct:.0f}%) → Below Normal")
                if self.event_bus is not None:
                    self.event_bus.publish(
                        "pro_balance.throttled",
                        {"process_name": name, "pid": pid, "cpu_percent": round(cpu_pct, 1), "reason": reason},
                    )
            else:
                self._log(f"Свёрнут {name} → Below Normal + сброс памяти")
            return True
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            return False

    def _restore_priority(self, pid: int, reason_note: str = "") -> None:
        with self._lock:
            entry = self._throttled.pop(pid, None)
        if entry is None or psutil is None:
            return
        orig_nice, orig_io, name, _reason = entry
        try:
            proc = psutil.Process(pid)
            if orig_nice is not None:
                proc.nice(orig_nice)
            if orig_io is not None and hasattr(proc, "ionice"):
                try:
                    proc.ionice(orig_io)
                except (psutil.AccessDenied, psutil.NoSuchProcess, OSError):
                    pass
            self._log(f"Восстановлен {name}{reason_note}")
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            pass

    def _restore_boost(self, pid: int) -> None:
        with self._lock:
            entry = self._boosted.pop(pid, None)
        if entry is None or psutil is None:
            return
        orig_nice, name = entry
        try:
            proc = psutil.Process(pid)
            if orig_nice is not None:
                proc.nice(orig_nice)
            self._log(f"Boost снят: {name} → Normal")
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            pass

    def _restore_all(self) -> None:
        for pid in list(self._throttled.keys()):
            self._restore_priority(pid, " (остановка)")
        for pid in list(self._boosted.keys()):
            self._restore_boost(pid)
        self._restore_power_scheme()

    def _activate_game_power_scheme(self) -> None:
        if not self._config.get("power_switch_enabled", True) or self._game_power_active:
            return
        cur_guid, _cur_name = get_active_power_scheme()
        if not cur_guid:
            return
        self._saved_power_guid = cur_guid
        target = find_high_perf_guid()
        if target and target.lower() != cur_guid.lower():
            if set_power_scheme(target):
                self._game_power_active = True
                self._current_power_name = "Высокая производительность"
                self._log("Схема питания → Высокая производительность")

    def _restore_power_scheme(self) -> None:
        if not self._game_power_active or not self._saved_power_guid:
            return
        if set_power_scheme(self._saved_power_guid):
            self._log("Схема питания восстановлена")
        self._game_power_active = False
        _g, name = get_active_power_scheme()
        if name:
            self._current_power_name = name

    def on_start(self) -> None:
        super().on_start()
        self._stop_event.clear()
        guid, name = get_active_power_scheme()
        if guid:
            self._saved_power_guid = guid
            self._current_power_name = name
        if not os.environ.get("PYTEST_CURRENT_TEST"):
            self._worker_thread = threading.Thread(
                target=self._loop, daemon=True, name="NoiraProBalance"
            )
            self._worker_thread.start()

    def on_stop(self) -> None:
        self._stop_event.set()
        self._restore_all()
        super().on_stop()

    def on_event(self, event_name: str, payload: Dict[str, Any]) -> None:
        if not self.is_running:
            return
        if event_name == "pro_balance.set_enabled":
            self.update_setting("enabled", bool((payload or {}).get("enabled", True)))
            return
        if not self._config.get("enabled", True):
            return
        if event_name == "system.game_started":
            self._activate_game_power_scheme()
        elif event_name == "system.game_stopped":
            self._restore_power_scheme()

    def step_once(self) -> None:
        """Single balancing tick (safe for direct invocation in unit tests)."""
        if psutil is None or not self._config.get("enabled", True):
            return

        fg_pid = _get_foreground_pid()
        minimized_pids = _get_minimized_pids() if self._config.get("auto_throttle_enabled", True) else set()
        now = time.monotonic()
        threshold = float(self._config.get("cpu_threshold_pct", 18))
        anti_stutter_on = bool(self._config.get("anti_stutter_enabled", True))
        auto_throttle_on = bool(self._config.get("auto_throttle_enabled", True))
        ncpu = max(1, psutil.cpu_count() or 1)
        alive_pids: Set[int] = set()

        for proc in psutil.process_iter(attrs=["pid", "name"]):
            try:
                pid = int(proc.info["pid"])
                name = str(proc.info.get("name") or "")
                name_low = name.lower()
                alive_pids.add(pid)
            except (psutil.NoSuchProcess, psutil.AccessDenied, OSError, KeyError):
                continue

            if self._is_whitelisted(pid, name_low):
                continue

            # Foreground Boost for Priority List
            if pid == fg_pid:
                if pid in self._throttled:
                    self._restore_priority(pid, " (фокус)")
                self._minimized_since.pop(pid, None)
                self._cpu_high_ticks.pop(pid, None)
                self._cpu_low_ticks.pop(pid, None)
                if self._is_priority(name_low) and pid not in self._boosted:
                    try:
                        orig = proc.nice()
                        high_cls = getattr(psutil, "HIGH_PRIORITY_CLASS", None)
                        if high_cls is not None:
                            proc.nice(high_cls)
                            with self._lock:
                                self._boosted[pid] = (orig, name)
                            self._log(f"Foreground Boost: {name} → High")
                            self._activate_game_power_scheme()
                    except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
                        pass
                continue
            elif pid in self._boosted:
                self._restore_boost(pid)

            # Auto-Throttle minimized heavy apps (> 20s)
            if auto_throttle_on and name_low in DEFAULT_HEAVY_APPS and pid in minimized_pids:
                since = self._minimized_since.setdefault(pid, now)
                if (now - since) >= 20.0:
                    self._set_low_priority(proc, name, reason="minimized")
                    last_trim = self._last_trim_ts.get(pid, 0.0)
                    if (now - last_trim) >= 300.0:
                        if _trim_working_set(pid):
                            self._last_trim_ts[pid] = now
            else:
                self._minimized_since.pop(pid, None)
                if pid in self._throttled and self._throttled[pid][3] == "minimized":
                    self._restore_priority(pid, " (развёрнуто)")

            # Anti-Stutter background CPU spike suppression (> threshold for 2 ticks ~3.2s)
            if anti_stutter_on:
                try:
                    raw_cpu = float(proc.cpu_percent(interval=None)) / float(ncpu)
                except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
                    continue
                if raw_cpu > threshold:
                    self._cpu_low_ticks.pop(pid, None)
                    cnt = self._cpu_high_ticks.get(pid, 0) + 1
                    self._cpu_high_ticks[pid] = cnt
                    if cnt >= 2 and pid not in self._throttled:
                        self._set_low_priority(proc, name, reason="anti_stutter", cpu_pct=raw_cpu)
                elif pid in self._throttled and self._throttled[pid][3] == "anti_stutter":
                    if raw_cpu < 8.0:
                        low_cnt = self._cpu_low_ticks.get(pid, 0) + 1
                        self._cpu_low_ticks[pid] = low_cnt
                        if low_cnt >= 3:
                            self._restore_priority(pid)
                            self._cpu_low_ticks.pop(pid, None)
                            self._cpu_high_ticks.pop(pid, None)
                    else:
                        self._cpu_low_ticks.pop(pid, None)
                else:
                    self._cpu_high_ticks.pop(pid, None)

        # Prune dead PIDs
        for dead_pid in list(self._throttled.keys()):
            if dead_pid not in alive_pids:
                self._throttled.pop(dead_pid, None)
        for dead_pid in list(self._boosted.keys()):
            if dead_pid not in alive_pids:
                self._boosted.pop(dead_pid, None)

    def _loop(self) -> None:
        # Prime cpu_percent counters once before starting loop
        if psutil is not None:
            try:
                for p in psutil.process_iter():
                    try:
                        p.cpu_percent(interval=None)
                    except Exception:
                        pass
            except Exception:
                pass
        while not self._stop_event.is_set():
            try:
                self.step_once()
            except Exception as exc:
                logger.debug("ProBalance step error: %s", exc)
            self._stop_event.wait(self.tick_interval_sec)

    # ------------------------------------------------------------------
    # Public API for Utilities -> ProBalance UI tab
    # ------------------------------------------------------------------

    def get_state(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "config": dict(self._config),
                "freezes_prevented": self._freezes_prevented,
                "last_throttled": self._last_throttled_name,
                "power_scheme": self._current_power_name,
                "active_throttled_count": len(self._throttled),
                "logs": list(self._logs),
            }

    def update_setting(self, key: str, value: Any) -> None:
        with self._lock:
            self._config[key] = value
            self._save_config()
            if key == "enabled" and not value:
                self._restore_all()

    def add_list_item(self, list_key: str, exe_name: str) -> bool:
        clean = str(exe_name or "").strip().lower()
        if not clean or list_key not in ("whitelist", "priority_list"):
            return False
        with self._lock:
            cur = [x.lower() for x in self._config.get(list_key, [])]
            if clean in cur:
                return False
            self._config.setdefault(list_key, []).append(clean)
            self._save_config()
            return True

    def remove_list_item(self, list_key: str, exe_name: str) -> bool:
        clean = str(exe_name or "").strip().lower()
        if list_key not in ("whitelist", "priority_list"):
            return False
        with self._lock:
            items = list(self._config.get(list_key, []))
            new_items = [x for x in items if x.lower() != clean]
            if len(new_items) == len(items):
                return False
            self._config[list_key] = new_items
            self._save_config()
            return True


def create_plugin(manifest: Dict[str, Any]) -> ProBalancePlugin:
    return ProBalancePlugin(manifest)
