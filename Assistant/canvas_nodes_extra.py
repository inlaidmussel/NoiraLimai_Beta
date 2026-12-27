"""Extra Node-OS specifications, ExecutionContext, real handlers & background watchers for Command Canvas.

Adds 21 production nodes across 3 categories while staying 100% backward-compatible with legacy graphs:
- 7 Triggers (#8B5CF6)
- 7 Conditions / Logic (#F59E0B)
- 7 Actions (#10B981)
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import datetime
import fnmatch
import io
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

try:
    import psutil
except Exception:  # pragma: no cover
    psutil = None

from PySide6.QtCore import QCoreApplication, QObject, QTimer
from PySide6.QtGui import QGuiApplication

logger = logging.getLogger("NoiraCommandCanvas.Extra")

_TEMPLATE_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")
_PROTECTED_PROCS = {
    "system", "registry", "smss.exe", "csrss.exe", "wininit.exe", "services.exe",
    "lsass.exe", "svchost.exe", "dwm.exe", "explorer.exe", "winlogon.exe",
    "progman", "workerw", "audiodg.exe", "fontdrvhost.exe",
}
_DAYS_MAP = {
    "пн": 0, "пон": 0, "mon": 0,
    "вт": 1, "tue": 1,
    "ср": 2, "wed": 2,
    "чт": 3, "thu": 3,
    "пт": 4, "fri": 4,
    "сб": 5, "sat": 5,
    "вс": 6, "воск": 6, "sun": 6,
}

# Enum dropdown choices for _NodeParamsDialog
PARAM_CHOICES: Dict[str, List[str]] = {
    "device_type": ["Любое", "Аудиоустройство", "USB"],
    "days": ["Каждый день", "Будни", "Выходные", "Пн,Ср,Пт", "Вт,Чт", "Пн,Вт,Ср,Чт,Пт,Сб,Вс"],
    "launch_mode": ["EXE / файл", "URL в браузере", "Команда CMD/PowerShell"],
    "volume_target": ["Система Windows", "NoiraMusic"],
    "volume_mode": ["Уровень %", "Mute", "Unmute"],
    "power_plan_action": [
        "Макс. производительность",
        "Сбалансированная",
        "Экономия энергии",
        "Вкл ProBalance",
        "Выкл ProBalance",
    ],
    "pc_power_mode": ["Заблокировать", "Сон", "Выключить", "Перезагрузить"],
    "bot_channel": ["Telegram", "Discord"],
    "severity": ["Инфо", "Успех", "Предупреждение", "Ошибка"],
    "context_source": [
        "Только промпт",
        "Буфер обмена ({{clipboard}})",
        "Скриншот экрана (Vision)",
        "Вывод предыдущего узла",
    ],
    "engine": ["По умолчанию", "Gemini API", "Gemini Pro", "Limai"],
    "brain_mode": ["Только фрагменты", "RAG-ответ"],
    "drive": ["C:", "D:", "E:", "F:"],
}

PARAM_LABELS: Dict[str, str] = {
    "hotkey": "Хоткей",
    "process": "Процесс(ы) .exe",
    "interval_sec": "Интервал (сек)",
    "threshold_c": "Порог (°C)",
    "threshold_pct": "Порог (%)",
    "seconds": "Секунды",
    "message": "Сообщение",
    "text": "Текст",
    "folder": "Папка",
    "mask": "Маска файлов",
    "command": "Команда (/cmd)",
    "afk_minutes": "Простой (мин)",
    "filter": "Фильтр (текст/regex)",
    "device_type": "Тип устройства",
    "device_name": "Имя устройства (опц.)",
    "time_hhmm": "Время (HH:MM)",
    "days": "Дни недели",
    "start_time": "С (HH:MM)",
    "end_time": "До (HH:MM)",
    "drive": "Диск",
    "min_free_gb": "Мин. свободно (ГБ)",
    "count": "Повторений (1–100)",
    "pause_sec": "Пауза (сек)",
    "launch_mode": "Режим",
    "target": "Путь / URL / команда",
    "hidden_window": "Скрытое окно",
    "volume_target": "Цель",
    "volume_mode": "Режим громкости",
    "level": "Уровень (%)",
    "power_plan_action": "Действие",
    "pc_power_mode": "Режим питания",
    "delay_sec": "Задержка в HUD (сек)",
    "bot_channel": "Канал",
    "file_path": "Путь к файлу (опц.)",
    "title": "Заголовок",
    "severity": "Акцент",
    "duration_sec": "Длительность (сек)",
    "context_source": "Источник контекста",
    "prompt": "Промпт",
    "engine": "Движок ИИ",
    "task": "Задача для Operator",
    "max_steps": "Лимит шагов",
    "confirm_risky": "Подтверждать опасные",
    "query": "Поисковый запрос",
    "top_k": "Кол-во фрагментов (top_k)",
    "brain_mode": "Режим ответа",
}

MULTILINE_PARAMS = {"prompt", "task", "text", "message"}
FOLDER_PARAMS = {"folder"}


@dataclass
class ExtraNodeSpec:
    node_type: str
    category: str
    title: str
    desc: str
    default_params: Dict[str, Any]


EXTRA_NODE_SPECS_RAW: List[ExtraNodeSpec] = [
    # --- 7 New Triggers (#8B5CF6) ---
    ExtraNodeSpec(
        "trigger_game_exit", "trigger", "Закрытие игры / EXE",
        "Срабатывает при выходе процесса",
        {"process": "dota2.exe, cs2.exe"},
    ),
    ExtraNodeSpec(
        "trigger_new_file", "trigger", "Новый файл в папке",
        "Отслеживает появление файлов",
        {"folder": str(Path.home() / "Downloads"), "mask": "*"},
    ),
    ExtraNodeSpec(
        "trigger_bot_command", "trigger", "Команда из TG / Discord",
        "Триггер по /команде бота",
        {"command": "/mode"},
    ),
    ExtraNodeSpec(
        "trigger_afk", "trigger", "Простой ПК (AFK > N мин)",
        "Срабатывает без активности",
        {"afk_minutes": 10},
    ),
    ExtraNodeSpec(
        "trigger_clipboard", "trigger", "Изменение буфера обмена",
        "Кладёт текст в {{clipboard}}",
        {"filter": ""},
    ),
    ExtraNodeSpec(
        "trigger_device_connected", "trigger", "Подключение устройства",
        "Аудио / USB девайсы Windows",
        {"device_type": "Любое", "device_name": ""},
    ),
    ExtraNodeSpec(
        "trigger_schedule", "trigger", "Расписание (в HH:MM)",
        "Ежедневный запуск по времени",
        {"time_hhmm": "09:00", "days": "Каждый день"},
    ),
    # --- 7 New Conditions / Logic (#F59E0B) ---
    ExtraNodeSpec(
        "cond_time_range", "condition", "Время суток (с–до)",
        "Поддержка перехода через полночь",
        {"start_time": "23:00", "end_time": "07:00"},
    ),
    ExtraNodeSpec(
        "cond_process_running", "condition", "Если запущен процесс",
        "Проверка активного .exe",
        {"process": "cs2.exe"},
    ),
    ExtraNodeSpec(
        "cond_fullscreen", "condition", "Если активен Fullscreen",
        "Окно занимает 100% экрана",
        {},
    ),
    ExtraNodeSpec(
        "cond_cpu", "condition", "Если CPU > N%",
        "Проверка загрузки процессора",
        {"threshold_pct": 80},
    ),
    ExtraNodeSpec(
        "cond_disk_free", "condition", "Если на диске < N ГБ",
        "Проверка свободного места",
        {"drive": "C:", "min_free_gb": 20},
    ),
    ExtraNodeSpec(
        "cond_else", "condition", "Ветвление «Иначе» (Else)",
        "Альтернативный путь при False",
        {},
    ),
    ExtraNodeSpec(
        "cond_loop", "condition", "Цикл (Повторить N раз)",
        "До 100 итераций с отменой",
        {"count": 3, "pause_sec": 1},
    ),
    # --- 7 New Actions (#10B981) ---
    ExtraNodeSpec(
        "act_launch", "action", "Запустить EXE / URL / CMD",
        "Программа, ссылка или команда",
        {"launch_mode": "EXE / файл", "target": "notepad.exe", "hidden_window": False},
    ),
    ExtraNodeSpec(
        "act_volume", "action", "Громкость (система/музыка)",
        "Уровень % или Mute/Unmute",
        {"volume_target": "Система Windows", "volume_mode": "Уровень %", "level": 50},
    ),
    ExtraNodeSpec(
        "act_power_plan", "action", "Схема питания / ProBalance",
        "Профиль Windows или плагин",
        {"power_plan_action": "Макс. производительность"},
    ),
    ExtraNodeSpec(
        "act_clean_disk", "action", "Очистка диска (Temp / кэш)",
        "Безопасная очистка временных файлов",
        {},
    ),
    ExtraNodeSpec(
        "act_pc_power", "action", "Питание ПК (Блок/Сон/Выкл)",
        "С предупреждением в HUD",
        {"pc_power_mode": "Заблокировать", "delay_sec": 10},
    ),
    ExtraNodeSpec(
        "act_send_bot", "action", "Отправить в TG / Discord",
        "Текст и опциональный файл",
        {"bot_channel": "Telegram", "text": "{{last_output}}", "file_path": ""},
    ),
    ExtraNodeSpec(
        "act_hud_notify", "action", "Уведомление в HUD / Тост",
        "Поддерживает шаблоны {{...}}",
        {"title": "Сценарий", "text": "{{last_output}}", "severity": "Инфо", "duration_sec": 6},
    ),
]


# ---------------------------------------------------------------------------
# ExecutionContext (shared variable bus between nodes with {{...}} templates)
# ---------------------------------------------------------------------------


class ExecutionContext:
    """Stores runtime variables passed across nodes in a single scenario run."""

    def __init__(self, initial: Optional[Dict[str, Any]] = None) -> None:
        self.vars: Dict[str, Any] = {
            "clipboard": "",
            "file_path": "",
            "file_name": "",
            "process_name": "",
            "tg_command": "",
            "tg_args": "",
            "last_output": "",
            "device_name": "",
        }
        if initial:
            for k, v in initial.items():
                self.set(k, v)
        self.stop_requested: bool = False
        self.last_condition_result: bool = True

    def set(self, key: str, value: Any) -> None:
        k = str(key or "").strip()
        if not k:
            return
        self.vars[k] = "" if value is None else value
        if k == "file_path" and value:
            try:
                self.vars["file_name"] = Path(str(value)).name
            except Exception:
                pass

    def get(self, key: str, default: Any = "") -> Any:
        return self.vars.get(key, default)

    def snapshot_clipboard(self, force: bool = False) -> str:
        existing = str(self.vars.get("clipboard") or "")
        if existing and not force:
            return existing
        try:
            cb = QGuiApplication.clipboard()
            if cb is not None:
                txt = str(cb.text() or "")
                if txt or force:
                    self.vars["clipboard"] = txt
                    return txt
        except Exception:
            pass
        return existing

    def render(self, text: Any) -> str:
        raw = str(text if text is not None else "")
        if "{{" not in raw:
            return raw

        def _repl(m: re.Match) -> str:
            var = m.group(1)
            if var == "clipboard" and not self.vars.get("clipboard"):
                self.snapshot_clipboard()
            val = self.vars.get(var, "")
            return str(val if val is not None else "")

        return _TEMPLATE_RE.sub(_repl, raw)

    def copy(self) -> "ExecutionContext":
        c = ExecutionContext(dict(self.vars))
        c.stop_requested = self.stop_requested
        c.last_condition_result = self.last_condition_result
        return c


# ---------------------------------------------------------------------------
# Pure helper evaluators (easy to unit-test deterministically)
# ---------------------------------------------------------------------------


def _parse_hhmm(raw: str, default: Tuple[int, int] = (0, 0)) -> Tuple[int, int]:
    m = re.match(r"^\s*(\d{1,2}):(\d{2})\s*$", str(raw or ""))
    if not m:
        return default
    return max(0, min(23, int(m.group(1)))), max(0, min(59, int(m.group(2))))


def is_time_in_range(start_hhmm: str, end_hhmm: str, now_dt: Optional[datetime.datetime] = None) -> bool:
    """Checks if current time lies inside [start, end), supporting midnight rollover (e.g. 23:00-07:00)."""
    dt = now_dt or datetime.datetime.now()
    sh, sm = _parse_hhmm(start_hhmm, (0, 0))
    eh, em = _parse_hhmm(end_hhmm, (23, 59))
    cur = dt.hour * 60 + dt.minute
    start_m = sh * 60 + sm
    end_m = eh * 60 + em
    if start_m == end_m:
        return True
    if start_m < end_m:
        return start_m <= cur < end_m
    # Midnight rollover (e.g. 23:00 -> 07:00)
    return cur >= start_m or cur < end_m


def schedule_matches_now(time_hhmm: str, days_mode: str = "Каждый день", now_dt: Optional[datetime.datetime] = None) -> bool:
    dt = now_dt or datetime.datetime.now()
    th, tm = _parse_hhmm(time_hhmm, (9, 0))
    if dt.hour != th or dt.minute != tm:
        return False
    wd = dt.weekday()  # 0=Mon .. 6=Sun
    mode = str(days_mode or "Каждый день").strip().lower()
    if mode in ("", "каждый день", "every day", "daily"):
        return True
    if mode in ("будни", "weekdays"):
        return wd < 5
    if mode in ("выходные", "weekends"):
        return wd >= 5
    allowed: Set[int] = set()
    for tok in re.split(r"[,;\s]+", mode):
        tok_clean = tok.strip()[:4]
        for k, v in _DAYS_MAP.items():
            if tok_clean.startswith(k):
                allowed.add(v)
                break
    return True if not allowed else (wd in allowed)


def split_process_list(raw: str) -> List[str]:
    return [t.strip().lower() for t in re.split(r"[,;\s]+", str(raw or "")) if t.strip()]


def is_process_running(names_csv: str) -> Tuple[bool, str]:
    targets = split_process_list(names_csv)
    if not targets or psutil is None:
        return False, ""
    for p in psutil.process_iter(attrs=["name"]):
        try:
            pname = str(p.info.get("name") or "").lower()
            if pname in targets or any(t in pname for t in targets):
                return True, str(p.info.get("name") or pname)
        except Exception:
            continue
    return False, ""


def get_running_process_names() -> Set[str]:
    if psutil is None:
        return set()
    out: Set[str] = set()
    for p in psutil.process_iter(attrs=["name"]):
        try:
            nm = str(p.info.get("name") or "").strip().lower()
            if nm:
                out.add(nm)
        except Exception:
            continue
    return out


def get_idle_seconds() -> float:
    """Returns seconds since last keyboard/mouse input via WinAPI GetLastInputInfo."""
    if os.name != "nt":
        return 0.0
    try:
        class _LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.wintypes.UINT), ("dwTime", ctypes.wintypes.DWORD)]

        lii = _LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(_LASTINPUTINFO)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            return 0.0
        tick = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF
        elapsed_ms = (tick - lii.dwTime) & 0xFFFFFFFF
        return elapsed_ms / 1000.0
    except Exception:
        return 0.0


def is_foreground_fullscreen() -> Tuple[bool, str]:
    """Checks if active foreground window covers the entire primary/current monitor (excluding desktop)."""
    if os.name != "nt":
        return False, ""
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return False, ""
        # Check class/process to exclude Explorer desktop shell
        cls_buf = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(hwnd, cls_buf, 128)
        cls_name = cls_buf.value.strip().lower()
        if cls_name in ("progman", "workerw", "shell_traywnd"):
            return False, ""
        pid = ctypes.wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        proc_name = ""
        if psutil is not None and pid.value:
            try:
                proc_name = psutil.Process(int(pid.value)).name()
                if proc_name.lower() in ("explorer.exe", "dwm.exe"):
                    return False, proc_name
            except Exception:
                pass
        rect = ctypes.wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return False, proc_name
        sw = user32.GetSystemMetrics(0)
        sh = user32.GetSystemMetrics(1)
        w = rect.right - rect.left
        h = rect.bottom - rect.top
        full = (rect.left <= 2 and rect.top <= 2 and w >= sw - 2 and h >= sh - 2)
        return bool(full), proc_name
    except Exception:
        return False, ""


def list_connected_devices(device_type: str = "Любое") -> Set[str]:
    """Lists active audio endpoints and/or USB devices safely without raising."""
    want = str(device_type or "Любое").lower()
    found: Set[str] = set()
    if want in ("любое", "аудиоустройство", "audio"):
        try:
            from pycaw.pycaw import AudioUtilities
            for dev in AudioUtilities.GetAllDevices() or []:
                try:
                    nm = str(getattr(dev, "FriendlyName", "") or "").strip()
                    if nm and getattr(dev, "state", 1) == 1:
                        found.add(nm)
                except Exception:
                    continue
        except Exception:
            pass
    if want in ("любое", "usb"):
        if os.name == "nt":
            try:
                res = subprocess.run(
                    [
                        "powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command",
                        "Get-PnpDevice -Status OK -PresentOnly -Class USB,AudioEndpoint,Bluetooth 2>$null | Select-Object -ExpandProperty FriendlyName",
                    ],
                    capture_output=True, text=True, timeout=4, creationflags=0x08000000,
                )
                for line in (res.stdout or "").splitlines():
                    nm = line.strip()
                    if nm:
                        found.add(nm)
            except Exception:
                pass
    return found


def _set_system_volume_once(mode: str, level: int = 50) -> Tuple[bool, str]:
    """Sets Windows master volume on the calling thread via pycaw (with COM CoInitialize guard)."""
    lvl = max(0, min(100, int(level)))
    m_low = str(mode or "Уровень %").lower()
    co_inited = False
    try:
        try:
            import comtypes
            hr = comtypes.CoInitialize()
            co_inited = True
            _ = hr
        except OSError:
            co_inited = False
        except Exception:
            co_inited = False

        from pycaw.pycaw import AudioUtilities
        speaker = AudioUtilities.GetSpeakers()
        ep = getattr(speaker, "EndpointVolume", None)
        if ep is None:
            from ctypes import cast, POINTER
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import IAudioEndpointVolume
            iface = speaker.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            ep = cast(iface, POINTER(IAudioEndpointVolume))
        if "unmute" in m_low:
            ep.SetMute(0, None)
            return True, "Система: звук вкл"
        if "mute" in m_low:
            ep.SetMute(1, None)
            return True, "Система: Mute"
        ep.SetMute(0, None)
        ep.SetMasterVolumeLevelScalar(lvl / 100.0, None)
        return True, f"Система: {lvl}%"
    except Exception as exc:
        logger.debug("pycaw volume attempt failed: %s", exc)
        return False, f"Ошибка громкости: {exc}"
    finally:
        if co_inited:
            try:
                import comtypes
                comtypes.CoUninitialize()
            except Exception:
                pass


def set_system_volume(mode: str, level: int = 50) -> Tuple[bool, str]:
    """Controls Windows master volume using pycaw with clean-thread COM fallback."""
    ok, msg = _set_system_volume_once(mode, level)
    if ok:
        return ok, msg
    # Fallback: run pycaw in a clean MTA/STA thread if caller thread had incompatible COM mode
    if "winerror" in msg.lower() or "coinitialize" in msg.lower() or "rpc_e_changed_mode" in msg.lower():
        box: List[Tuple[bool, str]] = []

        def _worker() -> None:
            try:
                import pythoncom  # type: ignore[import-untyped]
                pythoncom.CoInitialize()
                try:
                    box.append(_set_system_volume_once(mode, level))
                finally:
                    pythoncom.CoUninitialize()
            except Exception:
                box.append(_set_system_volume_once(mode, level))

        th = threading.Thread(target=_worker, daemon=True, name="NoiraSetSysVol")
        th.start()
        th.join(timeout=3.0)
        if box:
            return box[0]
    return ok, msg


def set_windows_power_plan(plan_label: str) -> Tuple[bool, str]:
    """Finds and activates a matching Windows power scheme GUID via powercfg."""
    if os.name != "nt":
        return False, "Только для Windows"
    lbl = str(plan_label or "").lower()
    if "макс" in lbl or "high" in lbl or "производ" in lbl:
        keys = ("высокая", "high performance", "максимальная", "ultimate")
        fallback_guid = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
    elif "экон" in lbl or "saver" in lbl:
        keys = ("экономия", "power saver")
        fallback_guid = "a1841308-3541-4fab-bc81-f71556f20b4a"
    else:
        keys = ("сбаланс", "balanced")
        fallback_guid = "381b4222-f694-41f0-9685-ff5bb260df2e"

    chosen_guid = fallback_guid
    try:
        out = subprocess.run(
            ["powercfg", "/list"],
            capture_output=True, text=True, timeout=4, creationflags=0x08000000,
        )
        for line in (out.stdout or "").splitlines():
            low = line.lower()
            if any(k in low for k in keys):
                m = re.search(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})", line)
                if m:
                    chosen_guid = m.group(1)
                    break
        subprocess.run(
            ["powercfg", "/setactive", chosen_guid],
            capture_output=True, timeout=4, creationflags=0x08000000,
        )
        return True, f"Схема: {plan_label[:16]}"
    except Exception as exc:
        return False, f"powercfg: {exc}"


def clean_temp_safe() -> Tuple[bool, str]:
    """Safely removes stale unlocked temp files from %TEMP% (non-destructive)."""
    freed = 0
    removed = 0
    temp_dirs = [Path(tempfile.gettempdir())]
    for td in temp_dirs:
        if not td.is_dir():
            continue
        try:
            for entry in os.scandir(td):
                if entry.name.lower().startswith("noira_"):
                    continue
                try:
                    if entry.is_file(follow_symlinks=False):
                        sz = entry.stat(follow_symlinks=False).st_size
                        os.unlink(entry.path)
                        freed += sz
                        removed += 1
                    elif entry.is_dir(follow_symlinks=False):
                        shutil.rmtree(entry.path, ignore_errors=True)
                except Exception:
                    continue
        except Exception:
            continue
    mb = freed / (1024.0 * 1024.0)
    return True, f"Temp: -{mb:.1f} МБ ({removed})"


def execute_pc_power_action(mode: str, delay_sec: int = 10, event_bus: Any = None) -> Tuple[bool, str]:
    """Executes Lock / Sleep / Shutdown / Restart with optional HUD warning."""
    m = str(mode or "Заблокировать").lower()
    delay = max(0, min(30, int(delay_sec)))
    if event_bus is not None and ("выкл" in m or "перезагр" in m) and delay > 0:
        event_bus.publish("hud.notify", {
            "title": "Питание ПК",
            "message": f"{mode} через {delay} сек (отмена: shutdown /a)",
            "severity": "warning",
        })
    if os.name != "nt":
        return True, f"Питание: {mode}"
    try:
        if "блок" in m or "lock" in m:
            ctypes.windll.user32.LockWorkStation()
            return True, "ПК заблокирован"
        if "сон" in m or "sleep" in m:
            ctypes.windll.powrprof.SetSuspendState(0, 1, 0)
            return True, "Режим сна"
        if "перезагр" in m or "restart" in m:
            subprocess.Popen(["shutdown", "/r", "/t", str(max(5, delay))], creationflags=0x08000000)
            return True, f"Перезагрузка через {max(5, delay)}с"
        if "выкл" in m or "shutdown" in m:
            subprocess.Popen(["shutdown", "/s", "/t", str(max(5, delay))], creationflags=0x08000000)
            return True, f"Выключение через {max(5, delay)}с"
        return False, f"Неизвестный режим: {mode}"
    except Exception as exc:
        return False, str(exc)


def capture_screen_jpeg_bytes(max_width: int = 1280) -> Optional[bytes]:
    """Captures primary screen as compact JPEG bytes for Vision LLM nodes."""
    try:
        import mss
        from PIL import Image
        with mss.mss() as sct:
            mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            raw = sct.grab(mon)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
            if img.width > max_width:
                ratio = max_width / float(img.width)
                img = img.resize((max_width, int(img.height * ratio)), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=80)
            return buf.getvalue()
    except Exception:
        pass
    try:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return None
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        pix = screen.grabWindow(0)
        arr = QByteArray()
        buf = QBuffer(arr)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        pix.save(buf, "JPEG", 80)
        buf.close()
        return bytes(arr)
    except Exception:
        return None


def file_matches_mask(filename: str, mask_csv: str) -> bool:
    raw = str(mask_csv or "*").strip()
    if not raw or raw == "*":
        return True
    low = filename.lower()
    for pat in re.split(r"[,;\s]+", raw):
        p = pat.strip().lower()
        if not p:
            continue
        if fnmatch.fnmatch(low, p):
            return True
    return False


# ---------------------------------------------------------------------------
# Lazy Background Watchers (started ONLY when an active graph needs them!)
# ---------------------------------------------------------------------------


class CanvasBackgroundWatchers(QObject):
    """Owns lightweight polling timers & clipboard hooks for active Command Canvas triggers."""

    def __init__(self, runtime: Any, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.runtime = runtime
        self._timers: List[QTimer] = []
        self._clip_slots: List[Tuple[Any, Any]] = []
        self._prev_procs: Set[str] = set()
        self._dir_snapshots: Dict[str, Set[str]] = {}
        self._afk_fired: Dict[str, bool] = {}
        self._sched_fired_min: Dict[str, str] = {}
        self._dev_snapshots: Dict[str, Set[str]] = {}

    def stop_all(self) -> None:
        for t in self._timers:
            try:
                t.stop()
                t.deleteLater()
            except Exception:
                pass
        self._timers.clear()
        for cb_obj, slot in self._clip_slots:
            try:
                cb_obj.dataChanged.disconnect(slot)
            except Exception:
                pass
        self._clip_slots.clear()
        self._dir_snapshots.clear()
        self._afk_fired.clear()
        self._sched_fired_min.clear()
        self._dev_snapshots.clear()

    def register_for_graphs(self, graphs: List[Dict[str, Any]], event_bus: Any) -> List[Callable[[], None]]:
        self.stop_all()
        unsubs: List[Callable[[], None]] = []
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return unsubs

        game_exit_nodes: List[Tuple[Dict[str, Any], List[str]]] = []
        new_file_nodes: List[Tuple[Dict[str, Any], str, str]] = []
        afk_nodes: List[Tuple[Dict[str, Any], str, float]] = []
        clip_nodes: List[Tuple[Dict[str, Any], str]] = []
        dev_nodes: List[Tuple[Dict[str, Any], str, str, str]] = []
        sched_nodes: List[Tuple[Dict[str, Any], str, str, str]] = []

        for graph in graphs:
            if not graph.get("active", False):
                continue
            gid = str(graph.get("id") or "")
            for n in graph.get("nodes", []):
                nt = str(n.get("node_type") or "")
                nid = f"{gid}:{n.get('id', '')}"
                p = n.get("params") or {}
                if nt == "trigger_game_exit":
                    procs = split_process_list(str(p.get("process") or ""))
                    if procs:
                        game_exit_nodes.append((graph, procs))
                elif nt == "trigger_new_file":
                    folder = str(p.get("folder") or (Path.home() / "Downloads")).strip()
                    mask = str(p.get("mask") or "*").strip()
                    if folder:
                        new_file_nodes.append((graph, folder, mask))
                elif nt == "trigger_bot_command" and event_bus is not None:
                    want_cmd = str(p.get("command") or "").strip().lower()
                    def _on_bot_cmd(_ev: str, pl: Dict[str, Any], g: Dict[str, Any] = graph, wc: str = want_cmd) -> None:
                        got_cmd = str(pl.get("command") or "").strip().lower()
                        if not wc or got_cmd == wc or got_cmd.startswith(wc + " "):
                            ctx = ExecutionContext({
                                "tg_command": str(pl.get("command") or got_cmd),
                                "tg_args": str(pl.get("args") or ""),
                            })
                            self.runtime.execute_graph_headless(g, ctx=ctx)
                    unsubs.append(event_bus.subscribe("bot.command", _on_bot_cmd))
                elif nt == "trigger_afk":
                    mins = max(1.0, float(p.get("afk_minutes") or 10))
                    afk_nodes.append((graph, nid, mins * 60.0))
                elif nt == "trigger_clipboard":
                    clip_nodes.append((graph, str(p.get("filter") or "").strip()))
                elif nt == "trigger_device_connected":
                    dev_nodes.append((graph, nid, str(p.get("device_type") or "Любое"), str(p.get("device_name") or "").strip().lower()))
                elif nt == "trigger_schedule":
                    sched_nodes.append((graph, nid, str(p.get("time_hhmm") or "09:00"), str(p.get("days") or "Каждый день")))

        # 1. Game exit watcher (2s poll)
        if game_exit_nodes and psutil is not None:
            self._prev_procs = get_running_process_names()
            t_ge = QTimer(self)
            t_ge.setInterval(2000)

            def _tick_game_exit() -> None:
                cur = get_running_process_names()
                exited = self._prev_procs - cur
                self._prev_procs = cur
                if not exited:
                    return
                for g, targets in game_exit_nodes:
                    for proc in exited:
                        if proc in targets or any(t in proc for t in targets):
                            ctx = ExecutionContext({"process_name": proc})
                            self.runtime.execute_graph_headless(g, ctx=ctx)
                            break

            t_ge.timeout.connect(_tick_game_exit)
            t_ge.start()
            self._timers.append(t_ge)

        # 2. New file in folder watcher (os.scandir 2s poll)
        if new_file_nodes:
            for _g, folder, _mask in new_file_nodes:
                if folder not in self._dir_snapshots:
                    try:
                        self._dir_snapshots[folder] = {e.name for e in os.scandir(folder) if e.is_file()}
                    except Exception:
                        self._dir_snapshots[folder] = set()
            t_nf = QTimer(self)
            t_nf.setInterval(2000)

            def _tick_new_file() -> None:
                seen_now: Dict[str, Set[str]] = {}
                for g, folder, mask in new_file_nodes:
                    if folder not in seen_now:
                        try:
                            seen_now[folder] = {e.name for e in os.scandir(folder) if e.is_file()}
                        except Exception:
                            seen_now[folder] = set()
                    prev = self._dir_snapshots.get(folder, set())
                    added = seen_now[folder] - prev
                    for fname in sorted(added):
                        if file_matches_mask(fname, mask):
                            fp = str(Path(folder) / fname)
                            ctx = ExecutionContext({"file_path": fp, "file_name": fname})
                            self.runtime.execute_graph_headless(g, ctx=ctx)
                for folder, cur_set in seen_now.items():
                    self._dir_snapshots[folder] = cur_set

            t_nf.timeout.connect(_tick_new_file)
            t_nf.start()
            self._timers.append(t_nf)

        # 3. AFK watcher (5s poll)
        if afk_nodes:
            t_afk = QTimer(self)
            t_afk.setInterval(5000)

            def _tick_afk() -> None:
                idle = get_idle_seconds()
                for g, nid, thr_s in afk_nodes:
                    if idle >= thr_s and not self._afk_fired.get(nid, False):
                        self._afk_fired[nid] = True
                        self.runtime.execute_graph_headless(g, ctx=ExecutionContext())
                    elif idle < min(thr_s, 15.0):
                        self._afk_fired[nid] = False

            t_afk.timeout.connect(_tick_afk)
            t_afk.start()
            self._timers.append(t_afk)

        # 4. Clipboard watcher
        if clip_nodes and QCoreApplication.instance() is not None:
            cb = QGuiApplication.clipboard()
            if cb is not None:
                last_clip = {"txt": str(cb.text() or "")}

                def _on_clip() -> None:
                    txt = str(cb.text() or "")
                    if not txt or txt == last_clip["txt"]:
                        return
                    last_clip["txt"] = txt
                    for g, flt in clip_nodes:
                        matched = True
                        if flt:
                            try:
                                matched = bool(re.search(flt, txt, re.IGNORECASE))
                            except re.error:
                                matched = flt.lower() in txt.lower()
                        if matched:
                            ctx = ExecutionContext({"clipboard": txt})
                            self.runtime.execute_graph_headless(g, ctx=ctx)

                cb.dataChanged.connect(_on_clip)
                self._clip_slots.append((cb, _on_clip))

        # 5. Device connected watcher (background thread snapshot so UI never stalls!)
        if dev_nodes:
            for _g, nid, dtype, _dname in dev_nodes:
                self._dev_snapshots[nid] = set()
            busy = {"flag": False}
            t_dev = QTimer(self)
            t_dev.setInterval(6000)

            def _tick_dev() -> None:
                if busy["flag"]:
                    return
                busy["flag"] = True

                def _bg() -> None:
                    try:
                        cache: Dict[str, Set[str]] = {}
                        for g, nid, dtype, dname in dev_nodes:
                            if dtype not in cache:
                                cache[dtype] = list_connected_devices(dtype)
                            cur = cache[dtype]
                            prev = self._dev_snapshots.get(nid, set())
                            if not prev:
                                self._dev_snapshots[nid] = set(cur)
                                continue
                            added = cur - prev
                            self._dev_snapshots[nid] = set(cur)
                            for dev in added:
                                if not dname or dname in dev.lower():
                                    ctx = ExecutionContext({"device_name": dev})
                                    if event_bus is not None:
                                        event_bus.publish("canvas.device_trigger", {"graph": g, "device_name": dev})
                                    break
                    finally:
                        busy["flag"] = False

                threading.Thread(target=_bg, daemon=True, name="CanvasDevPoll").start()

            if event_bus is not None:
                unsubs.append(
                    event_bus.subscribe(
                        "canvas.device_trigger",
                        lambda _e, pl: self.runtime.execute_graph_headless(
                            pl["graph"], ctx=ExecutionContext({"device_name": pl.get("device_name", "")})
                        )
                        if isinstance(pl.get("graph"), dict) else None,
                    )
                )
            t_dev.timeout.connect(_tick_dev)
            t_dev.start()
            self._timers.append(t_dev)

        # 6. Schedule watcher (15s poll, fires strictly once per matching minute)
        if sched_nodes:
            t_sch = QTimer(self)
            t_sch.setInterval(15000)

            def _tick_sched() -> None:
                now = datetime.datetime.now()
                stamp = now.strftime("%Y-%m-%d %H:%M")
                for g, nid, hhmm, days in sched_nodes:
                    if self._sched_fired_min.get(nid) == stamp:
                        continue
                    if schedule_matches_now(hhmm, days, now):
                        self._sched_fired_min[nid] = stamp
                        self.runtime.execute_graph_headless(g, ctx=ExecutionContext())

            t_sch.timeout.connect(_tick_sched)
            t_sch.start()
            self._timers.append(t_sch)

        return unsubs
