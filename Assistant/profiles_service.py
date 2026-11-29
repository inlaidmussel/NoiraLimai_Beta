"""
profiles_service.py - Контекстные режимы ПК и авто-триггеры NoiraLimai (Игровой, Ночной, Рабочий и пользовательские).
Автоматически управляют схемой электропитания Windows, приоритетом игры, очисткой ОЗУ,
буфером отката клипов, громкостью ПК, браузерами, автозакрытием/автозапуском программ и сценариями.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import threading
import webbrowser
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

logger = logging.getLogger("AutoProfiles")

BASE_DIR = Path(__file__).resolve().parent
PROFILES_FILE = BASE_DIR / "auto_profiles.json"

BROWSER_PROCESS_NAMES = frozenset({
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "opera.exe",
    "opera_gx.exe",
    "browser.exe",
    "yandex.exe",
    "brave.exe",
    "vivaldi.exe",
})

POWER_PLAN_GUIDS: Dict[str, str] = {
    "high": "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c",
    "balanced": "381b4222-f694-41f0-9685-ff5bb260df2e",
    "saver": "a1841308-3541-4fab-bc81-f71556f20b4a",
}

POWER_PLAN_LABELS: Dict[str, str] = {
    "keep": "питание не менять",
    "high": "питание: Макс. производительность",
    "balanced": "питание: Сбалансированное",
    "saver": "питание: Экономия энергии",
}

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _normalize_proc_list(raw: Any) -> List[str]:
    if isinstance(raw, str):
        items = [p.strip() for p in raw.split(",") if p.strip()]
    elif isinstance(raw, Iterable):
        items = [str(p).strip() for p in raw if str(p).strip()]
    else:
        return []
    out: List[str] = []
    seen = set()
    for it in items:
        low = it.lower()
        if low not in seen:
            seen.add(low)
            out.append(low)
    return out


def _normalize_str_list(raw: Any) -> List[str]:
    if isinstance(raw, str):
        items = [p.strip() for p in raw.split(",") if p.strip()]
    elif isinstance(raw, Iterable):
        items = [str(p).strip() for p in raw if str(p).strip()]
    else:
        return []
    out: List[str] = []
    seen = set()
    for it in items:
        low = it.lower()
        if low not in seen:
            seen.add(low)
            out.append(it)
    return out


@dataclass
class ContextProfile:
    id: str
    name: str
    enabled: bool = False
    trigger_processes: List[str] = field(default_factory=list)
    trigger_time_range: str = ""  # например "23:00-07:00"
    match_mode: str = "any"  # "any" (процесс ИЛИ время) / "all" (процесс И время)
    tts_enabled: Optional[bool] = None
    mute_browsers: bool = False
    master_volume: Optional[int] = None
    scenario_name: str = ""
    power_plan: str = "keep"  # "keep" | "high" | "balanced" | "saver"
    clips_buffer_mode: str = "keep"  # "keep" | "on" | "off"
    boost_trigger_priority: bool = False
    clean_ram_on_enter: bool = False
    kill_processes: List[str] = field(default_factory=list)
    launch_apps: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ContextProfile":
        mv_raw = data.get("master_volume", None)
        mv = max(0, min(100, int(mv_raw))) if mv_raw is not None and str(mv_raw).strip() != "" else None
        tts_raw = data.get("tts_enabled", None)
        tts_val = bool(tts_raw) if tts_raw is not None else None
        mm = str(data.get("match_mode", "any") or "any").strip().lower()
        if mm not in ("any", "all"):
            mm = "any"
        pp = str(data.get("power_plan", "keep") or "keep").strip().lower()
        if pp not in POWER_PLAN_LABELS:
            pp = "keep"
        cb = str(data.get("clips_buffer_mode", "keep") or "keep").strip().lower()
        if cb not in ("keep", "on", "off"):
            cb = "keep"
        return cls(
            id=str(data.get("id") or "custom"),
            name=str(data.get("name") or "Профиль").strip(),
            enabled=bool(data.get("enabled", False)),
            trigger_processes=_normalize_proc_list(data.get("trigger_processes", [])),
            trigger_time_range=str(data.get("trigger_time_range", "") or "").strip(),
            match_mode=mm,
            tts_enabled=tts_val,
            mute_browsers=bool(data.get("mute_browsers", False)),
            master_volume=mv,
            scenario_name=str(data.get("scenario_name", "") or "").strip(),
            power_plan=pp,
            clips_buffer_mode=cb,
            boost_trigger_priority=bool(data.get("boost_trigger_priority", False)),
            clean_ram_on_enter=bool(data.get("clean_ram_on_enter", False)),
            kill_processes=_normalize_proc_list(data.get("kill_processes", [])),
            launch_apps=_normalize_str_list(data.get("launch_apps", [])),
        )

    def describe_triggers(self) -> str:
        parts: List[str] = []
        if self.trigger_processes:
            parts.append(f"запущена программа ({', '.join(self.trigger_processes)})")
        if self.trigger_time_range:
            parts.append(f"время {self.trigger_time_range}")
        if not parts:
            return "Только вручную (авто-условия не заданы)"
        joiner = " И одновременно " if (self.match_mode == "all" and len(parts) > 1) else " ИЛИ "
        return joiner.join(parts)

    def describe_actions(self) -> str:
        acts: List[str] = []
        if self.power_plan in ("high", "balanced", "saver"):
            acts.append(POWER_PLAN_LABELS[self.power_plan])
        if self.boost_trigger_priority:
            acts.append("высокий приоритет (High) для игры/программы")
        if self.clean_ram_on_enter:
            acts.append("очистить ОЗУ")
        if self.clips_buffer_mode == "on":
            acts.append("включить откат клипов")
        elif self.clips_buffer_mode == "off":
            acts.append("выключить откат клипов (0 нагрузки)")
        if self.master_volume is not None:
            acts.append(f"громкость ПК {self.master_volume}%")
        if self.mute_browsers:
            acts.append("заглушить браузеры")
        if self.kill_processes:
            acts.append(f"закрыть ({', '.join(self.kill_processes)})")
        if self.launch_apps:
            acts.append(f"запустить ({', '.join(self.launch_apps)})")
        if self.tts_enabled is True:
            acts.append("озвучка Ноиры: Вкл")
        elif self.tts_enabled is False:
            acts.append("озвучка Ноиры: Выкл")
        if self.scenario_name:
            acts.append(f"сценарий «{self.scenario_name}»")
        return " • ".join(acts) if acts else "действия не выбраны"


def _default_profiles() -> List[ContextProfile]:
    return [
        ContextProfile(
            id="gaming",
            name="Игровой режим",
            enabled=False,
            trigger_processes=["dota2.exe", "cs2.exe", "valorant.exe", "eldenring.exe", "cyberpunk2077.exe"],
            power_plan="high",
            boost_trigger_priority=True,
            clean_ram_on_enter=True,
            clips_buffer_mode="on",
            mute_browsers=True,
            tts_enabled=None,
        ),
        ContextProfile(
            id="night",
            name="Ночной режим",
            enabled=False,
            trigger_time_range="23:00-07:00",
            power_plan="saver",
            clips_buffer_mode="off",
            master_volume=20,
            tts_enabled=False,
        ),
        ContextProfile(
            id="work",
            name="Рабочий режим",
            enabled=False,
            trigger_processes=["code.exe", "pycharm64.exe", "devenv.exe"],
            power_plan="balanced",
            clips_buffer_mode="off",
            mute_browsers=True,
            tts_enabled=None,
        ),
    ]


def get_system_master_volume() -> Optional[int]:
    """Читает текущую общую громкость Windows (0..100)."""
    try:
        from pycaw.pycaw import AudioUtilities

        speakers = AudioUtilities.GetSpeakers()
        scalar = float(speakers.EndpointVolume.GetMasterVolumeLevelScalar())
        return max(0, min(100, int(round(scalar * 100))))
    except Exception:
        return None


def set_system_master_volume(volume_pct: int) -> bool:
    """Устанавливает общую громкость Windows (0..100)."""
    try:
        from pycaw.pycaw import AudioUtilities

        pct = max(0, min(100, int(volume_pct)))
        speakers = AudioUtilities.GetSpeakers()
        speakers.EndpointVolume.SetMasterVolumeLevelScalar(pct / 100.0, None)
        return True
    except Exception as exc:
        logger.debug(f"Не удалось изменить общую громкость: {exc}")
        return False


def set_browsers_muted(muted: bool) -> int:
    """Включает или снимает Mute для аудиосессий популярных браузеров."""
    changed = 0
    try:
        from pycaw.pycaw import AudioUtilities

        sessions = AudioUtilities.GetAllSessions()
        for sess in sessions:
            proc = getattr(sess, "Process", None)
            if not proc:
                continue
            try:
                pname = str(proc.name() or "").strip().lower()
            except Exception:
                continue
            if pname in BROWSER_PROCESS_NAMES:
                try:
                    sess.SimpleAudioVolume.SetMute(1 if muted else 0, None)
                    changed += 1
                except Exception:
                    pass
    except Exception as exc:
        logger.debug(f"Не удалось переключить звук браузеров: {exc}")
    return changed


def get_active_power_scheme_guid() -> Optional[str]:
    """Возвращает GUID текущей активной схемы электропитания Windows."""
    if os.name != "nt":
        return None
    try:
        res = subprocess.run(
            ["powercfg.exe", "/getactivescheme"],
            capture_output=True,
            text=True,
            timeout=3,
            shell=False,
            creationflags=_CREATE_NO_WINDOW,
        )
        m = re.search(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", res.stdout or "", re.I)
        return m.group(1).lower() if m else None
    except Exception:
        return None


def set_power_plan(plan_or_guid: str) -> bool:
    """Переключает схему электропитания Windows ('high' / 'balanced' / 'saver' или GUID)."""
    if os.name != "nt":
        return False
    key = (plan_or_guid or "").strip().lower()
    if not key or key == "keep":
        return False
    guid = POWER_PLAN_GUIDS.get(key, key)
    if not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", guid):
        return False
    try:
        res = subprocess.run(
            ["powercfg.exe", "/setactive", guid],
            capture_output=True,
            text=True,
            timeout=3,
            shell=False,
            creationflags=_CREATE_NO_WINDOW,
        )
        return res.returncode == 0
    except Exception as exc:
        logger.debug(f"Не удалось переключить схему питания {guid}: {exc}")
        return False


def set_processes_priority(process_names: Iterable[str], high: bool = True) -> int:
    """Повышает до HIGH или возвращает в NORMAL приоритет CPU для указанных процессов."""
    targets = {str(x).strip().lower() for x in process_names if x and str(x).strip()}
    if not targets:
        return 0
    count = 0
    try:
        import psutil

        prio = (
            getattr(psutil, "HIGH_PRIORITY_CLASS", 0x00000080)
            if high
            else getattr(psutil, "NORMAL_PRIORITY_CLASS", 0x00000020)
        )
        for proc in psutil.process_iter(["name"]):
            nm = str((proc.info or {}).get("name") or "").strip().lower()
            if nm in targets:
                try:
                    proc.nice(prio)
                    count += 1
                except Exception:
                    pass
    except Exception:
        pass
    return count


def close_background_processes(process_names: Iterable[str]) -> int:
    """Мягко завершает фоновые пользовательские процессы из списка, не трогая системные."""
    targets = {str(x).strip().lower() for x in process_names if x and str(x).strip()}
    if not targets:
        return 0
    try:
        from memory_cleaner import MemoryOptimizer

        whitelist = set(MemoryOptimizer.SYSTEM_WHITELIST) | {"noiralimai.exe", "python.exe", "pythonw.exe"}
    except Exception:
        whitelist = {"system", "svchost.exe", "explorer.exe", "dwm.exe", "noiralimai.exe"}

    safe_targets = targets - whitelist
    if not safe_targets:
        return 0

    closed = 0
    try:
        import psutil

        my_pid = os.getpid()
        for proc in psutil.process_iter(["pid", "name"]):
            pid = (proc.info or {}).get("pid")
            nm = str((proc.info or {}).get("name") or "").strip().lower()
            if pid == my_pid or nm not in safe_targets:
                continue
            try:
                proc.terminate()
                closed += 1
            except Exception:
                pass
    except Exception:
        pass
    return closed


def launch_profile_targets(targets: Iterable[str]) -> int:
    """Запускает указанные пользователем программы, пути или URL-ссылки (без shell=True)."""
    launched = 0
    for raw in targets:
        t = (raw or "").strip().strip('"')
        if not t:
            continue
        try:
            if t.lower().startswith(("http://", "https://")):
                webbrowser.open(t)
                launched += 1
                continue
            p = Path(t)
            if p.exists():
                subprocess.Popen([str(p)], shell=False)
                launched += 1
            else:
                subprocess.Popen([t], shell=False)
                launched += 1
        except Exception as exc:
            logger.debug(f"Не удалось запустить цель профиля '{t}': {exc}")
    return launched


def clean_ram_async() -> None:
    """Асинхронно освобождает неиспользуемую память Windows без блокировки интерфейса."""
    def _worker():
        try:
            from memory_cleaner import MemoryOptimizer

            MemoryOptimizer().trim_working_sets()
        except Exception as exc:
            logger.debug(f"Фоновая очистка ОЗУ не выполнена: {exc}")

    threading.Thread(target=_worker, daemon=True, name="ProfileRamTrim").start()


def set_clips_buffer_state(enabled: bool) -> Optional[bool]:
    """Включает или останавливает кольцевой буфер отката клипов."""
    try:
        from clip_recorder import global_clip_recorder

        was_running = global_clip_recorder.is_running()
        if enabled and not was_running:
            global_clip_recorder.start_buffer()
        elif not enabled and was_running:
            global_clip_recorder.stop_buffer()
        return was_running
    except Exception as exc:
        logger.debug(f"Не удалось переключить буфер клипов: {exc}")
        return None


def _in_time_range(spec: str, now_dt: datetime) -> bool:
    s = (spec or "").strip()
    if "-" not in s:
        return False
    try:
        start_s, end_s = [p.strip() for p in s.split("-", 1)]
        sh, sm = [int(x) for x in start_s.split(":", 1)]
        eh, em = [int(x) for x in end_s.split(":", 1)]
        cur = now_dt.hour * 60 + now_dt.minute
        start_m = sh * 60 + sm
        end_m = eh * 60 + em
        if start_m <= end_m:
            return start_m <= cur < end_m
        return cur >= start_m or cur < end_m
    except Exception:
        return False


class AutoProfileManager:
    """Управляет профилями режимов, их расширенными действиями и откатом при выходе."""

    def __init__(self, file_path: Optional[Path] = None) -> None:
        self.file_path = Path(file_path) if file_path else PROFILES_FILE
        self.profiles: List[ContextProfile] = self._load()
        self.active_profile_id: Optional[str] = None
        self.manual_override: bool = False
        self._saved_tts_before_profile: Optional[bool] = None
        self._saved_volume_before_profile: Optional[int] = None
        self._saved_power_guid_before_profile: Optional[str] = None
        self._saved_clips_before_profile: Optional[bool] = None
        self._boosted_processes: List[str] = []

    def _load(self) -> List[ContextProfile]:
        if not self.file_path.exists():
            return _default_profiles()
        try:
            raw = json.loads(self.file_path.read_text(encoding="utf-8"))
            if isinstance(raw, list) and raw:
                return [ContextProfile.from_dict(x) for x in raw if isinstance(x, dict)]
        except Exception as exc:
            logger.warning(f"Ошибка загрузки профилей {self.file_path}: {exc}")
        return _default_profiles()

    def reload(self) -> List[ContextProfile]:
        self.profiles = self._load()
        return self.profiles

    def save(self) -> bool:
        try:
            self.file_path.parent.mkdir(parents=True, exist_ok=True)
            payload = [p.to_dict() for p in self.profiles]
            self.file_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            return True
        except Exception as exc:
            logger.error(f"Ошибка сохранения профилей: {exc}")
            return False

    def reset_defaults(self) -> List[ContextProfile]:
        self.active_profile_id = None
        self.manual_override = False
        self.profiles = _default_profiles()
        self.save()
        return self.profiles

    def get_profile(self, profile_id_or_name: str) -> Optional[ContextProfile]:
        q = (profile_id_or_name or "").strip().lower()
        for p in self.profiles:
            if p.id.lower() == q or p.name.lower() == q or q in p.name.lower():
                return p
        return None

    def set_profile_enabled(self, profile_id: str, enabled: bool) -> bool:
        p = self.get_profile(profile_id)
        if not p:
            return False
        p.enabled = bool(enabled)
        return self.save()

    def update_profile_triggers(
        self,
        profile_id: str,
        *,
        name: Optional[str] = None,
        enabled: Optional[bool] = None,
        trigger_processes: Optional[List[str]] = None,
        trigger_time_range: Optional[str] = None,
        match_mode: Optional[str] = None,
        tts_enabled: Optional[bool] = ...,
        mute_browsers: Optional[bool] = None,
        master_volume: Optional[int] = ...,
        scenario_name: Optional[str] = None,
        power_plan: Optional[str] = None,
        clips_buffer_mode: Optional[str] = None,
        boost_trigger_priority: Optional[bool] = None,
        clean_ram_on_enter: Optional[bool] = None,
        kill_processes: Optional[List[str]] = None,
        launch_apps: Optional[List[str]] = None,
    ) -> bool:
        p = self.get_profile(profile_id)
        if not p:
            return False
        if name is not None and name.strip():
            p.name = name.strip()
        if enabled is not None:
            p.enabled = bool(enabled)
        if trigger_processes is not None:
            p.trigger_processes = _normalize_proc_list(trigger_processes)
        if trigger_time_range is not None:
            p.trigger_time_range = trigger_time_range.strip()
        if match_mode is not None:
            mm = match_mode.strip().lower()
            p.match_mode = mm if mm in ("any", "all") else "any"
        if tts_enabled is not ...:
            p.tts_enabled = bool(tts_enabled) if tts_enabled is not None else None
        if mute_browsers is not None:
            p.mute_browsers = bool(mute_browsers)
        if master_volume is not ...:
            p.master_volume = max(0, min(100, int(master_volume))) if master_volume is not None else None
        if scenario_name is not None:
            p.scenario_name = scenario_name.strip()
        if power_plan is not None:
            pp = power_plan.strip().lower()
            p.power_plan = pp if pp in POWER_PLAN_LABELS else "keep"
        if clips_buffer_mode is not None:
            cb = clips_buffer_mode.strip().lower()
            p.clips_buffer_mode = cb if cb in ("keep", "on", "off") else "keep"
        if boost_trigger_priority is not None:
            p.boost_trigger_priority = bool(boost_trigger_priority)
        if clean_ram_on_enter is not None:
            p.clean_ram_on_enter = bool(clean_ram_on_enter)
        if kill_processes is not None:
            p.kill_processes = _normalize_proc_list(kill_processes)
        if launch_apps is not None:
            p.launch_apps = _normalize_str_list(launch_apps)
        return self.save()

    def add_profile(
        self,
        name: str = "Новый профиль",
        *,
        enabled: bool = False,
        trigger_processes: Optional[List[str]] = None,
        trigger_time_range: str = "",
        match_mode: str = "any",
        tts_enabled: Optional[bool] = None,
        mute_browsers: bool = False,
        master_volume: Optional[int] = None,
        scenario_name: str = "",
        power_plan: str = "keep",
        clips_buffer_mode: str = "keep",
        boost_trigger_priority: bool = False,
        clean_ram_on_enter: bool = False,
        kill_processes: Optional[List[str]] = None,
        launch_apps: Optional[List[str]] = None,
    ) -> ContextProfile:
        clean_name = (name or "Новый профиль").strip()
        slug = re.sub(r"[^a-z0-9_]+", "_", clean_name.lower()).strip("_") or "profile"
        existing_ids = {p.id.lower() for p in self.profiles}
        cand_id = f"custom_{slug[:16]}"
        idx = 1
        while cand_id.lower() in existing_ids:
            idx += 1
            cand_id = f"custom_{slug[:12]}_{idx}"
        prof = ContextProfile(
            id=cand_id,
            name=clean_name,
            enabled=bool(enabled),
            trigger_processes=_normalize_proc_list(trigger_processes or []),
            trigger_time_range=(trigger_time_range or "").strip(),
            match_mode=match_mode if match_mode in ("any", "all") else "any",
            tts_enabled=tts_enabled,
            mute_browsers=bool(mute_browsers),
            master_volume=max(0, min(100, int(master_volume))) if master_volume is not None else None,
            scenario_name=(scenario_name or "").strip(),
            power_plan=power_plan if power_plan in POWER_PLAN_LABELS else "keep",
            clips_buffer_mode=clips_buffer_mode if clips_buffer_mode in ("keep", "on", "off") else "keep",
            boost_trigger_priority=bool(boost_trigger_priority),
            clean_ram_on_enter=bool(clean_ram_on_enter),
            kill_processes=_normalize_proc_list(kill_processes or []),
            launch_apps=_normalize_str_list(launch_apps or []),
        )
        self.profiles.append(prof)
        self.save()
        return prof

    def delete_profile(self, profile_id: str) -> bool:
        target = next((p for p in self.profiles if p.id == profile_id), None)
        if target is None:
            return False
        if self.active_profile_id == profile_id:
            self.active_profile_id = None
            self.manual_override = False
        self.profiles = [p for p in self.profiles if p.id != profile_id]
        return self.save()

    @staticmethod
    def apply_profile_effects(
        profile: ContextProfile,
        *,
        settings_mgr: Any = None,
        run_scenario_fn: Optional[Callable[[str], Any]] = None,
        set_volume_fn: Optional[Callable[[int], Any]] = None,
        mute_browsers_fn: Optional[Callable[[bool], Any]] = None,
        set_power_plan_fn: Optional[Callable[[str], Any]] = None,
        set_clips_buffer_fn: Optional[Callable[[bool], Any]] = None,
        clean_ram_fn: Optional[Callable[[], Any]] = None,
        set_priority_fn: Optional[Callable[[List[str], bool], Any]] = None,
        kill_processes_fn: Optional[Callable[[List[str]], Any]] = None,
        launch_apps_fn: Optional[Callable[[List[str]], Any]] = None,
    ) -> List[str]:
        actions_done: List[str] = []
        if profile.power_plan in ("high", "balanced", "saver") and set_power_plan_fn is not None:
            try:
                if set_power_plan_fn(profile.power_plan):
                    actions_done.append(POWER_PLAN_LABELS[profile.power_plan])
            except Exception:
                pass
        if profile.boost_trigger_priority and profile.trigger_processes and set_priority_fn is not None:
            try:
                cnt = set_priority_fn(list(profile.trigger_processes), True)
                if cnt:
                    actions_done.append(f"приоритет High ({cnt})")
            except Exception:
                pass
        if profile.clean_ram_on_enter and clean_ram_fn is not None:
            try:
                clean_ram_fn()
                actions_done.append("очистка ОЗУ")
            except Exception:
                pass
        if profile.clips_buffer_mode in ("on", "off") and set_clips_buffer_fn is not None:
            try:
                enable_clips = profile.clips_buffer_mode == "on"
                set_clips_buffer_fn(enable_clips)
                actions_done.append("откат Вкл" if enable_clips else "откат Выкл")
            except Exception:
                pass
        if profile.kill_processes and kill_processes_fn is not None:
            try:
                killed = kill_processes_fn(list(profile.kill_processes))
                if killed:
                    actions_done.append(f"закрыто процессов: {killed}")
            except Exception:
                pass
        if profile.launch_apps and launch_apps_fn is not None:
            try:
                started = launch_apps_fn(list(profile.launch_apps))
                if started:
                    actions_done.append(f"запущено программ: {started}")
            except Exception:
                pass
        if profile.tts_enabled is not None and settings_mgr is not None:
            try:
                settings_mgr.update_tts_settings(tts_enabled=bool(profile.tts_enabled))
                actions_done.append("озвучка Вкл" if profile.tts_enabled else "озвучка Выкл")
            except Exception:
                pass
        if profile.master_volume is not None and set_volume_fn is not None:
            try:
                set_volume_fn(int(profile.master_volume))
                actions_done.append(f"громкость {profile.master_volume}%")
            except Exception:
                pass
        if profile.mute_browsers and mute_browsers_fn is not None:
            try:
                mute_browsers_fn(True)
                actions_done.append("браузеры приглушены")
            except Exception:
                pass
        if profile.scenario_name and run_scenario_fn is not None:
            try:
                run_scenario_fn(profile.scenario_name)
                actions_done.append(f"сценарий «{profile.scenario_name}»")
            except Exception:
                pass
        return actions_done

    def _snapshot_before_activation(
        self,
        profile: ContextProfile,
        *,
        settings_mgr: Any = None,
        get_volume_fn: Optional[Callable[[], Optional[int]]] = None,
        get_power_plan_fn: Optional[Callable[[], Optional[str]]] = None,
        get_clips_state_fn: Optional[Callable[[], Optional[bool]]] = None,
    ) -> None:
        if self.active_profile_id is not None:
            return
        if settings_mgr is not None:
            try:
                self._saved_tts_before_profile = bool(settings_mgr.settings.tts_enabled)
            except Exception:
                self._saved_tts_before_profile = None
        if get_volume_fn is not None:
            try:
                self._saved_volume_before_profile = get_volume_fn()
            except Exception:
                self._saved_volume_before_profile = None
        if get_power_plan_fn is not None and profile.power_plan in ("high", "balanced", "saver"):
            try:
                self._saved_power_guid_before_profile = get_power_plan_fn()
            except Exception:
                self._saved_power_guid_before_profile = None
        if get_clips_state_fn is not None and profile.clips_buffer_mode in ("on", "off"):
            try:
                self._saved_clips_before_profile = get_clips_state_fn()
            except Exception:
                self._saved_clips_before_profile = None

    def activate_manual(
        self,
        profile_id_or_name: str,
        **effect_kwargs: Any,
    ) -> Tuple[bool, str]:
        p = self.get_profile(profile_id_or_name)
        if not p:
            return False, f"Профиль «{profile_id_or_name}» не найден."
        get_vol_fn = effect_kwargs.pop("get_volume_fn", None)
        if get_vol_fn is None and effect_kwargs.get("set_volume_fn") is set_system_master_volume:
            get_vol_fn = get_system_master_volume
        get_pwr_fn = effect_kwargs.pop("get_power_plan_fn", None)
        if get_pwr_fn is None and effect_kwargs.get("set_power_plan_fn") is set_power_plan:
            get_pwr_fn = get_active_power_scheme_guid
        get_clips_fn = effect_kwargs.pop("get_clips_state_fn", None)

        self._snapshot_before_activation(
            p,
            settings_mgr=effect_kwargs.get("settings_mgr"),
            get_volume_fn=get_vol_fn,
            get_power_plan_fn=get_pwr_fn,
            get_clips_state_fn=get_clips_fn,
        )
        self.active_profile_id = p.id
        self.manual_override = True
        self._boosted_processes = list(p.trigger_processes) if p.boost_trigger_priority else []
        done = self.apply_profile_effects(p, **effect_kwargs)
        detail = f" ({', '.join(done)})" if done else ""
        return True, f"Активирован профиль «{p.name}»{detail}."

    def deactivate_current(
        self,
        *,
        settings_mgr: Any = None,
        mute_browsers_fn: Optional[Callable[[bool], Any]] = None,
        set_volume_fn: Optional[Callable[[int], Any]] = None,
        set_power_plan_fn: Optional[Callable[[str], Any]] = None,
        set_clips_buffer_fn: Optional[Callable[[bool], Any]] = None,
        set_priority_fn: Optional[Callable[[List[str], bool], Any]] = None,
    ) -> Tuple[bool, str]:
        if not self.active_profile_id:
            self.manual_override = False
            return True, "Сейчас активен обычный режим."
        prev_name = self.active_profile_id
        prof = self.get_profile(self.active_profile_id)
        if prof:
            prev_name = prof.name
            if prof.mute_browsers and mute_browsers_fn is not None:
                try:
                    mute_browsers_fn(False)
                except Exception:
                    pass
        if self._boosted_processes and set_priority_fn is not None:
            try:
                set_priority_fn(self._boosted_processes, False)
            except Exception:
                pass
        self._boosted_processes = []
        if self._saved_power_guid_before_profile and set_power_plan_fn is not None:
            try:
                set_power_plan_fn(self._saved_power_guid_before_profile)
            except Exception:
                pass
        self._saved_power_guid_before_profile = None
        if self._saved_clips_before_profile is not None and set_clips_buffer_fn is not None:
            try:
                set_clips_buffer_fn(bool(self._saved_clips_before_profile))
            except Exception:
                pass
        self._saved_clips_before_profile = None
        if (
            self._saved_volume_before_profile is not None
            and set_volume_fn is not None
            and prof
            and prof.master_volume is not None
        ):
            try:
                set_volume_fn(int(self._saved_volume_before_profile))
            except Exception:
                pass
        self._saved_volume_before_profile = None
        if self._saved_tts_before_profile is not None and settings_mgr is not None:
            try:
                settings_mgr.update_tts_settings(tts_enabled=self._saved_tts_before_profile)
            except Exception:
                pass
        self._saved_tts_before_profile = None
        self.active_profile_id = None
        self.manual_override = False
        return True, f"Профиль «{prev_name}» отключён, возвращён обычный режим."

    @staticmethod
    def _matches_profile(p: ContextProfile, proc_set: set[str], now: datetime) -> bool:
        has_proc = bool(p.trigger_processes)
        has_time = bool(p.trigger_time_range)
        if not has_proc and not has_time:
            return False
        proc_hit = has_proc and any(tp in proc_set for tp in p.trigger_processes)
        time_hit = has_time and _in_time_range(p.trigger_time_range, now)
        if p.match_mode == "all" and has_proc and has_time:
            return proc_hit and time_hit
        return proc_hit or time_hit

    def evaluate_tick(
        self,
        running_processes: Iterable[str],
        *,
        now_dt: Optional[datetime] = None,
        **effect_kwargs: Any,
    ) -> Optional[Tuple[str, str]]:
        """
        Проверяет активные процессы/время суток и возвращает `(event_kind, message)`
        только при смене состояния ('activated' или 'deactivated').
        """
        if self.manual_override:
            return None

        proc_set = {str(x).strip().lower() for x in running_processes if x}
        now = now_dt or datetime.now()

        matched: Optional[ContextProfile] = None
        for p in self.profiles:
            if not p.enabled:
                continue
            if self._matches_profile(p, proc_set, now):
                matched = p
                break

        get_vol_fn = effect_kwargs.pop("get_volume_fn", None)
        if get_vol_fn is None and effect_kwargs.get("set_volume_fn") is set_system_master_volume:
            get_vol_fn = get_system_master_volume
        get_pwr_fn = effect_kwargs.pop("get_power_plan_fn", None)
        if get_pwr_fn is None and effect_kwargs.get("set_power_plan_fn") is set_power_plan:
            get_pwr_fn = get_active_power_scheme_guid
        get_clips_fn = effect_kwargs.pop("get_clips_state_fn", None)

        if matched is not None and matched.id != self.active_profile_id:
            self._snapshot_before_activation(
                matched,
                settings_mgr=effect_kwargs.get("settings_mgr"),
                get_volume_fn=get_vol_fn,
                get_power_plan_fn=get_pwr_fn,
                get_clips_state_fn=get_clips_fn,
            )
            self.active_profile_id = matched.id
            self._boosted_processes = list(matched.trigger_processes) if matched.boost_trigger_priority else []
            done = self.apply_profile_effects(matched, **effect_kwargs)
            detail = f" ({', '.join(done)})" if done else ""
            return "activated", f"Автопрофиль: включён «{matched.name}»{detail}"

        if matched is None and self.active_profile_id is not None:
            _, msg = self.deactivate_current(
                settings_mgr=effect_kwargs.get("settings_mgr"),
                mute_browsers_fn=effect_kwargs.get("mute_browsers_fn"),
                set_volume_fn=effect_kwargs.get("set_volume_fn"),
                set_power_plan_fn=effect_kwargs.get("set_power_plan_fn"),
                set_clips_buffer_fn=effect_kwargs.get("set_clips_buffer_fn"),
                set_priority_fn=effect_kwargs.get("set_priority_fn"),
            )
            return "deactivated", msg

        return None


def default_profile_effect_kwargs() -> Dict[str, Any]:
    """Возвращает стандартный набор системных обработчиков для применения/отката профилей."""
    return {
        "set_volume_fn": set_system_master_volume,
        "mute_browsers_fn": set_browsers_muted,
        "set_power_plan_fn": set_power_plan,
        "get_power_plan_fn": get_active_power_scheme_guid,
        "set_clips_buffer_fn": set_clips_buffer_state,
        "clean_ram_fn": clean_ram_async,
        "set_priority_fn": set_processes_priority,
        "kill_processes_fn": close_background_processes,
        "launch_apps_fn": launch_profile_targets,
    }


def default_profile_restore_kwargs() -> Dict[str, Any]:
    """Возвращает набор обработчиков для мягкого отката изменений при отключении профиля."""
    return {
        "set_volume_fn": set_system_master_volume,
        "mute_browsers_fn": set_browsers_muted,
        "set_power_plan_fn": set_power_plan,
        "set_clips_buffer_fn": set_clips_buffer_state,
        "set_priority_fn": set_processes_priority,
    }


global_profiles_mgr = AutoProfileManager()
