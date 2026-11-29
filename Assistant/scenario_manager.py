"""
scenario_manager.py - Менеджер и движок выполнения сценариев автоматизации ПК.
Хранение данных в scenarios.json, последовательное неблокирующее выполнение цепочек действий.
"""

import os
import re
import sys
import time
import json
import uuid
import ctypes
import logging
from difflib import SequenceMatcher

logger = logging.getLogger("ScenarioManager")
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

try:
    from shared.system_event_hub import emit_event
except Exception:
    def emit_event(*args, **kwargs):
        return None
import datetime
import threading
import webbrowser
import subprocess
import urllib.parse
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple

from PySide6.QtCore import QThread, Signal

# Константы путей
BASE_DIR = Path(__file__).resolve().parent
SCENARIOS_FILE = BASE_DIR / "scenarios.json"

# Media virtual keys (Win32)
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_STOP = 0xB2
VK_MEDIA_PLAY_PAUSE = 0xB3
VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF

HOTKEY_MAP = {
    "play_pause": VK_MEDIA_PLAY_PAUSE,
    "play": VK_MEDIA_PLAY_PAUSE,
    "pause": VK_MEDIA_PLAY_PAUSE,
    "next_track": VK_MEDIA_NEXT_TRACK,
    "next": VK_MEDIA_NEXT_TRACK,
    "prev_track": VK_MEDIA_PREV_TRACK,
    "prev": VK_MEDIA_PREV_TRACK,
    "stop": VK_MEDIA_STOP,
    "mute": VK_VOLUME_MUTE,
    "volume_up": VK_VOLUME_UP,
    "volume_down": VK_VOLUME_DOWN,
}


# =============================================================================
# 1. МОДЕЛИ ДАННЫХ (DTO)
# =============================================================================
class ScenarioBlockDTO:
    """Блок (шаг) автоматизации внутри сценария."""
    def __init__(
        self,
        step: int,
        block_type: str,
        target: str = "",
        value: Optional[float] = None,
        enabled: bool = True
    ):
        self.step = step
        self.type = block_type.upper().strip()
        self.target = target.strip()
        self.value = value
        self.enabled = enabled

    def get_type_label(self) -> str:
        labels = {
            "CLOSE_APP": "Закрыть программы",
            "OPEN_APP": "Открыть приложение / игру",
            "OPEN_URL_OR_MEDIA": "Открыть ссылку / медиа",
            "SET_VOLUME": "Управление громкостью",
            "DELAY": "Пауза / Ожидание",
            "HOTKEY": "Эмуляция клавиш / Медиа",
            "MOUSE_CLICK": "Клик мышью / по кнопке",
            "SMART_CLICK": "Умный клик по экрану (Vision)",
        }
        return labels.get(self.type, self.type)

    def get_summary(self) -> str:
        """Краткое описание параметров блока для отображения в списке."""
        if self.type == "CLOSE_APP":
            return f"Закрыть: {self.target}" if self.target else "Закрыть программы"
        elif self.type == "OPEN_APP":
            # Отображаем только имя файла или команды
            name = Path(self.target).name if ("\\" in self.target or "/" in self.target) else self.target
            return f"Запуск: {name}" if name else "Открыть программу"
        elif self.type == "OPEN_URL_OR_MEDIA":
            if self.target.startswith("playlist:"):
                return f"Плейлист: {self.target[9:]}"
            return f"URL/Медиа: {self.target}"
        elif self.type == "SET_VOLUME":
            tgt = "Система" if not self.target or self.target.lower() in ["master", "система", "системная"] else self.target
            pct = int(self.value) if self.value is not None else 50
            return f"Громкость ({tgt}): {pct}%"
        elif self.type == "DELAY":
            sec = int(self.value) if self.value is not None else 3
            return f"Ожидание {sec} сек"
        elif self.type == "HOTKEY":
            return f"Клавиша: {self.target}"
        elif self.type == "MOUSE_CLICK":
            tgt = (self.target or "").lower()
            if any(k in tgt for k in ["full", "combo", "все", "всё"]):
                return "Музыка: Слушать + 🔀 Случайный + 🔁 Повтор"
            elif "shuffle" in tgt or "случайный" in tgt:
                return "Клик: 🔀 Случайный трек"
            elif "repeat" in tgt or "повтор" in tgt:
                return "Клик: 🔁 Повторение плейлиста"
            elif not self.target or any(k in tgt for k in ["yellow", "слушать", "кнопка"]):
                return "Клик: ▶ Кнопка «Слушать»"
            elif self.target.startswith("coords:"):
                return f"Клик ({self.target[7:]})"
            elif self.target == "current":
                return "Клик в позиции мыши"
            return f"Клик: {self.target}"
        elif self.type == "SMART_CLICK":
            return f"Умный клик: {self.target}" if self.target else "Умный клик (Vision)"
        return self.target or "Действие"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "step": self.step,
            "type": self.type,
            "target": self.target,
            "value": self.value,
            "enabled": self.enabled
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ScenarioBlockDTO":
        return cls(
            step=int(data.get("step", 1)),
            block_type=str(data.get("type", "OPEN_APP")),
            target=str(data.get("target", "")),
            value=data.get("value"),
            enabled=bool(data.get("enabled", True))
        )


class ScenarioDTO:
    """Модель полного сценария автоматизации."""
    def __init__(
        self,
        id: str,
        name: str,
        description: str = "",
        blocks: Optional[List[ScenarioBlockDTO]] = None,
        created_at: Optional[str] = None,
        updated_at: Optional[str] = None
    ):
        self.id = id or f"scen_{uuid.uuid4().hex[:8]}"
        self.name = name.strip() or "Новый сценарий"
        self.description = description.strip()
        self.blocks = blocks or []
        self.created_at = created_at or datetime.datetime.now().isoformat()
        self.updated_at = updated_at or datetime.datetime.now().isoformat()

    def get_steps_count(self) -> int:
        return len(self.blocks)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "blocks": [b.to_dict() for b in self.blocks],
            "created_at": self.created_at,
            "updated_at": self.updated_at
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ScenarioDTO":
        blocks = [ScenarioBlockDTO.from_dict(b) for b in data.get("blocks", [])]
        return cls(
            id=data.get("id", ""),
            name=data.get("name", "Сценарий"),
            description=data.get("description", ""),
            blocks=blocks,
            created_at=data.get("created_at"),
            updated_at=data.get("updated_at")
        )


# =============================================================================
# 2. МЕНЕДЖЕР СЦЕНАРИЕВ (ScenarioManager)
# =============================================================================
class ScenarioManager:
    """Управляет сохранением, загрузкой и системным исполнением сценариев."""

    _TRANSLIT_MAP = {
        "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
        "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
        "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
        "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch",
        "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    }

    def __init__(self, storage_path: Path = SCENARIOS_FILE):
        self.storage_path = storage_path
        self._lock = threading.Lock()
        self.scenarios: List[ScenarioDTO] = []
        self._last_mtime: Optional[float] = None
        self._load_scenarios()

    @classmethod
    def _normalize_scen_key(cls, raw: str) -> Tuple[str, str]:
        """Возвращает (кириллический/исходный компактный ключ, латинизированный ключ)."""
        txt = (raw or "").lower().replace("ё", "е").strip(" «»\"'.,!?;:\t\r\n")
        txt = re.sub(r"[^0-9a-zа-я_\-\s]+", " ", txt)
        txt = re.sub(r"\s+", " ", txt).strip()
        compact = re.sub(r"[\s_\-]+", "", txt)
        trans = "".join(cls._TRANSLIT_MAP.get(ch, ch) for ch in compact)
        return compact, trans

    def reload_if_changed(self) -> None:
        """Перечитывает scenarios.json с диска, если файл обновился извне или в UI."""
        if not self.storage_path.exists():
            return
        try:
            cur_mtime = self.storage_path.stat().st_mtime
        except OSError:
            return
        if self._last_mtime is None or abs(cur_mtime - self._last_mtime) > 1e-6:
            self._load_scenarios()

    def _get_default_scenario(self) -> ScenarioDTO:
        """Создает дефолтный демонстрационный сценарий 'Dota2' по ТЗ."""
        blocks = [
            ScenarioBlockDTO(step=1, block_type="CLOSE_APP", target="chrome.exe, Telegram.exe"),
            ScenarioBlockDTO(step=2, block_type="OPEN_APP", target="steam://rungameid/570"),
            ScenarioBlockDTO(step=3, block_type="OPEN_APP", target="Яндекс.Музыка"),
            ScenarioBlockDTO(step=4, block_type="OPEN_URL_OR_MEDIA", target="playlist:zxcursed"),
            ScenarioBlockDTO(step=5, block_type="SET_VOLUME", target="Яндекс.Музыка", value=10)
        ]
        return ScenarioDTO(
            id="scen_dota2",
            name="Dota2",
            description="Закрывает фоновые программы, запускает Dota 2 и музыку",
            blocks=blocks
        )

    def _load_scenarios(self):
        with self._lock:
            if not self.storage_path.exists():
                # Первый запуск — создаем дефолтный сценарий Dota2
                self.scenarios = [self._get_default_scenario()]
                self._save_scenarios_unlocked()
                return

            try:
                with open(self.storage_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, list) and data:
                    self.scenarios = [ScenarioDTO.from_dict(item) for item in data]
                else:
                    self.scenarios = [self._get_default_scenario()]
                    self._save_scenarios_unlocked()
                try:
                    self._last_mtime = self.storage_path.stat().st_mtime
                except OSError:
                    pass
            except Exception as e:
                print(f"[ScenarioManager] Ошибка чтения {self.storage_path}: {e}")
                self.scenarios = [self._get_default_scenario()]
                self._save_scenarios_unlocked()

    def _save_scenarios_unlocked(self):
        try:
            self.storage_path.parent.mkdir(parents=True, exist_ok=True)
            data = [s.to_dict() for s in self.scenarios]
            with open(self.storage_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            try:
                self._last_mtime = self.storage_path.stat().st_mtime
            except OSError:
                pass
        except Exception as e:
            print(f"[ScenarioManager] Ошибка сохранения {self.storage_path}: {e}")

    def get_all_scenarios(self) -> List[ScenarioDTO]:
        self.reload_if_changed()
        with self._lock:
            return list(self.scenarios)

    def get_scenario(self, scen_id: str) -> Optional[ScenarioDTO]:
        self.reload_if_changed()
        with self._lock:
            for s in self.scenarios:
                if s.id == scen_id:
                    return s
            return None

    def find_scenario(self, query: str) -> Optional[ScenarioDTO]:
        """
        Умный поиск сценария по имени или ID с поддержкой транслита
        («dota» -> «дота»), падежных окончаний и нечёткого сопоставления.
        """
        q_raw = (query or "").strip()
        if not q_raw:
            return None
        q_norm, q_lat = self._normalize_scen_key(q_raw)
        q_lower = q_raw.lower().strip(" «»\"'.,!?;:")
        scenarios = self.get_all_scenarios()

        # 1. Точное совпадение (имя, ID, нормализация или транслит)
        for s in scenarios:
            if s.id.lower() == q_lower or s.name.lower().strip() == q_lower:
                return s
            s_norm, s_lat = self._normalize_scen_key(s.name)
            if (q_norm and q_norm == s_norm) or (q_lat and q_lat == s_lat):
                return s

        # 2. Нечёткое / падежное / префиксное совпадение (например «доту» -> «дота»)
        best_scen = None
        best_score = 0.0
        for s in scenarios:
            s_norm, s_lat = self._normalize_scen_key(s.name)
            r_norm = SequenceMatcher(None, q_norm, s_norm).ratio() if (q_norm and s_norm) else 0.0
            r_lat = SequenceMatcher(None, q_lat, s_lat).ratio() if (q_lat and s_lat) else 0.0
            score = max(r_norm, r_lat)
            if len(q_norm) >= 3 and len(s_norm) >= 3:
                if s_norm.startswith(q_norm[:3]) or q_norm.startswith(s_norm[:3]):
                    score = max(score, 0.78)
            if len(q_lat) >= 3 and len(s_lat) >= 3:
                if s_lat.startswith(q_lat[:3]) or q_lat.startswith(s_lat[:3]):
                    score = max(score, 0.78)
            if score > best_score and score >= 0.72:
                best_score = score
                best_scen = s
        return best_scen

    def execute_scenario(
        self, scenario: ScenarioDTO
    ) -> Tuple[bool, List[Tuple[ScenarioBlockDTO, bool, str]]]:
        """Последовательно выполняет все включённые блоки сценария с межшаговой паузой."""
        emit_event("noira", "INFO", "ScenarioManager", f"Запуск сценария «{scenario.name}» ({len(scenario.blocks)} блоков)")
        step_results: List[Tuple[ScenarioBlockDTO, bool, str]] = []
        all_ok = True
        enabled_blocks = [b for b in scenario.blocks if getattr(b, "enabled", True)]

        for idx, b in enumerate(enabled_blocks):
            ok, msg = self.execute_block(b)
            step_results.append((b, ok, msg))
            if not ok:
                all_ok = False
            if idx + 1 < len(enabled_blocks):
                time.sleep(0.3)

        emit_event(
            "noira",
            "SUCCESS" if all_ok else "WARNING",
            "ScenarioManager",
            f"Сценарий «{scenario.name}» {'успешно выполнен' if all_ok else 'выполнен с предупреждениями'}",
        )
        return all_ok, step_results


    def save_scenario(self, scen: ScenarioDTO):
        """Добавляет новый или обновляет существующий сценарий."""
        with self._lock:
            scen.updated_at = datetime.datetime.now().isoformat()
            # Обновляем номера шагов по порядку
            for idx, b in enumerate(scen.blocks, start=1):
                b.step = idx

            found = False
            for i, s in enumerate(self.scenarios):
                if s.id == scen.id:
                    self.scenarios[i] = scen
                    found = True
                    break
            if not found:
                self.scenarios.append(scen)
            self._save_scenarios_unlocked()

    def delete_scenario(self, scen_id: str) -> bool:
        """Удаляет сценарий по ID."""
        with self._lock:
            orig_len = len(self.scenarios)
            self.scenarios = [s for s in self.scenarios if s.id != scen_id]
            if len(self.scenarios) != orig_len:
                self._save_scenarios_unlocked()
                return True
            return False

    # -------------------------------------------------------------------------
    # Исполнение отдельных блоков сценария
    # -------------------------------------------------------------------------
    def execute_block(self, block: ScenarioBlockDTO) -> Tuple[bool, str]:
        """
        Выполняет один конкретный блок сценария.
        Возвращает (success, message). Важно: если закрываемая программа уже закрыта,
        блок не считается ошибкой и продолжает выполнение.
        """
        b_type = block.type
        target = block.target

        # 1. CLOSE_APP
        if b_type == "CLOSE_APP":
            if not target:
                return True, "Нет процессов для закрытия"
            procs = [p.strip() for p in target.split(',') if p.strip()]
            closed_msgs = []
            skipped_msgs = []
            failed_msgs = []
            try:
                from app_manager import ProcessManager
            except Exception:
                ProcessManager = None

            for proc in procs:
                if ProcessManager is not None:
                    ok_kill, kill_msg, count = ProcessManager.kill_application(proc)
                    if ok_kill:
                        closed_msgs.append(f"{proc} ({count})")
                    elif "в данный момент не запущено" in kill_msg.lower():
                        skipped_msgs.append(proc)
                    else:
                        failed_msgs.append(kill_msg)
                else:
                    import psutil

                    cand = proc.lower().replace(".exe", "")
                    target_pids = []
                    for p in psutil.process_iter(['pid', 'name']):
                        try:
                            p_name = (p.info['name'] or '').lower().replace(".exe", "")
                            if cand == p_name or proc.lower() == (p.info['name'] or '').lower():
                                target_pids.append(p.info['pid'])
                        except Exception:
                            pass
                    for pid in target_pids:
                        try:
                            subprocess.run(
                                ["taskkill", "/F", "/PID", str(int(pid)), "/T"],
                                shell=False,
                                capture_output=True,
                                encoding="oem",
                                errors="replace",
                            )
                            closed_msgs.append(proc)
                        except Exception:
                            pass
            if failed_msgs:
                return False, "; ".join(failed_msgs)
            if closed_msgs:
                return True, f"Завершены процессы: {', '.join(closed_msgs)}"
            return True, f"Процессы «{', '.join(skipped_msgs) or target}» не были запущены (пропущено)"

        # 2. OPEN_APP
        elif b_type == "OPEN_APP":
            if not target:
                return False, "Не указан путь или программа"
            # Если это URI-протокол (Steam, Epic, Store)
            if any(target.lower().startswith(p) for p in ["steam://", "com.epicgames.launcher://", "ms-settings:"]):
                try:
                    os.startfile(target)
                    return True, f"Запущен протокол: {target}"
                except Exception as e:
                    return False, f"Ошибка запуска протокола: {e}"

            # Если это путь к файлу
            p_obj = Path(target)
            if p_obj.exists():
                try:
                    from app_manager import launch_interactive_native
                    ok = launch_interactive_native(str(p_obj))
                    if ok:
                        return True, f"Запущен файл: {p_obj.name}"
                    os.startfile(str(p_obj))
                    return True, f"Запущен файл: {p_obj.name}"
                except Exception as e:
                    return False, f"Ошибка запуска файла: {e}"

            # Иначе ищем через ApplicationController
            try:
                from app_manager import ApplicationController
                app_ctrl = ApplicationController()
                ok, msg = app_ctrl.launch(target)
                return ok, msg
            except Exception as e:
                return False, f"Ошибка поиска и запуска «{target}»: {e}"

        # 3. OPEN_URL_OR_MEDIA
        elif b_type == "OPEN_URL_OR_MEDIA":
            if not target:
                return False, "Не указан URL или медиа-ссылка"
            # Поддержка плейлистов / поиска музыки
            if target.lower().startswith("playlist:") or target.lower().startswith("музыка:"):
                query = target.split(":", 1)[1].strip()
                url = f"https://music.yandex.ru/search?text={urllib.parse.quote(query)}"
                webbrowser.open(url)
                return True, f"Открыт плейлист/поиск: {query}"
            elif target.lower().startswith("http://") or target.lower().startswith("https://"):
                webbrowser.open(target)
                return True, f"Открыт веб-сайт: {target}"
            else:
                # Если указано название программы (например «Яндекс музыка») без URL/пути — пробуем запустить её через ApplicationController
                looks_like_file_or_uri = (
                    "://" in target
                    or "\\" in target
                    or "/" in target
                    or os.path.exists(target)
                )
                if not looks_like_file_or_uri:
                    try:
                        from app_manager import ApplicationController

                        app_ctrl = ApplicationController()
                        if app_ctrl.indexer.find_app_path(target):
                            ok, msg = app_ctrl.launch(target)
                            if ok:
                                return True, msg
                    except Exception:
                        pass
                try:
                    os.startfile(target)
                    return True, f"Открыт системный объект: {target}"
                except Exception:
                    webbrowser.open(f"https://yandex.ru/search/?text={urllib.parse.quote(target)}")
                    return True, f"Выполнен поиск в браузере: {target}"

        # 4. SET_VOLUME
        elif b_type == "SET_VOLUME":
            vol_pct = max(0, min(100, int(block.value if block.value is not None else 50)))
            scalar = vol_pct / 100.0
            tgt_clean = target.lower().strip()

            # Если системная громкость
            if not tgt_clean or tgt_clean in ["master", "система", "системная", "системная громкость", "все"]:
                try:
                    from pycaw.pycaw import AudioUtilities
                    speakers = AudioUtilities.GetSpeakers()
                    speakers.EndpointVolume.SetMasterVolumeLevelScalar(scalar, None)
                    return True, f"Системная громкость установлена на {vol_pct}%"
                except Exception as e:
                    return False, f"Ошибка изменения системной громкости: {e}"
            else:
                # Изменение громкости конкретного приложения
                try:
                    from pycaw.pycaw import AudioUtilities
                    sessions = AudioUtilities.GetAllSessions()
                    matched = False
                    for s in sessions:
                        p = s.Process
                        if p:
                            p_name = p.name().lower()
                            if tgt_clean in p_name or p_name.replace(".exe", "") in tgt_clean or (tgt_clean in ["музыка", "яндекс.музыка", "яндекс музыка"] and any(k in p_name for k in ["music", "yandex"])):
                                s.SimpleAudioVolume.SetMasterVolume(scalar, None)
                                matched = True
                    if matched:
                        return True, f"Громкость «{target}» установлена на {vol_pct}%"
                    return True, f"Приложение «{target}» не воспроизводило звук (громкость не применена)"
                except Exception as e:
                    return False, f"Ошибка настройки громкости приложения: {e}"

        # 5. DELAY
        elif b_type == "DELAY":
            sec = max(0.5, float(block.value if block.value is not None else 3.0))
            time.sleep(sec)
            return True, f"Пауза {sec:.1f} сек выполнена"

        # 6. HOTKEY
        elif b_type == "HOTKEY":
            if not target:
                return False, "Не указана клавиша"
            k_key = target.lower().strip().replace(" ", "_").replace("/", "_")
            vk = HOTKEY_MAP.get(k_key)
            if vk:
                try:
                    ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
                    time.sleep(0.05)
                    ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
                    return True, f"Выполнен медиа-сигнал: {target}"
                except Exception as e:
                    return False, f"Ошибка клавиши: {e}"
            else:
                # Пробуем разобрать комбинацию типа Ctrl+Shift+Esc
                try:
                    parts = [p.strip().lower() for p in target.split('+')]
                    key_codes = {
                        "ctrl": 0x11, "control": 0x11,
                        "shift": 0x10,
                        "alt": 0x12,
                        "win": 0x5B, "windows": 0x5B,
                        "esc": 0x1B, "escape": 0x1B,
                        "tab": 0x09, "enter": 0x0D,
                        "space": 0x20, "backspace": 0x08
                    }
                    vks = []
                    for pt in parts:
                        if pt in key_codes:
                            vks.append(key_codes[pt])
                        elif len(pt) == 1:
                            vks.append(ord(pt.upper()))
                    if vks:
                        for vk_code in vks:
                            ctypes.windll.user32.keybd_event(vk_code, 0, 0, 0)
                        time.sleep(0.05)
                        for vk_code in reversed(vks):
                            ctypes.windll.user32.keybd_event(vk_code, 0, 2, 0)
                        return True, f"Нажата комбинация: {target}"
                except Exception as e:
                    return False, f"Ошибка нажатия клавиш: {e}"
                return False, f"Неизвестная клавиша: {target}"

        # 7. MOUSE_CLICK
        elif b_type == "MOUSE_CLICK":
            clicks = int(block.value if block.value is not None and block.value > 0 else 1)
            tgt = (target or "").strip().lower()

            # Режим 1: Полный запуск музыки «Всё в одном» (Слушать + Случайный трек + Повтор плейлиста)
            if tgt in ["yandex_play_full", "full_music", "combo", "всё_в_одном", "все_в_одном"]:
                # 1. Нажимаем жёлтую кнопку "Слушать" на странице плейлиста
                play_coords = self._find_yellow_play_button_on_screen(max_retries=6, delay_between=0.8)
                if not play_coords:
                    user32 = ctypes.windll.user32
                    if user32.GetSystemMetrics(0) == 1920 and user32.GetSystemMetrics(1) == 1080:
                        play_coords = (598, 389)
                    else:
                        return False, "Жёлтая кнопка «Слушать» не найдена на экране. Убедитесь, что страница открыта."

                cx, cy = play_coords
                logger.info(f"Клик по кнопке «Слушать»: ({cx}, {cy})")
                self._simulate_click(cx, cy, clicks=1)

                # 2. Ждём запуска трека и появления нижней панели управления плеером
                time.sleep(1.6)

                # 3. Ищем круглую жёлтую кнопку паузы в нижней панели
                bar_coords = self._find_bottom_player_bar_yellow_circle_on_screen(max_retries=6, delay_between=0.6)
                if not bar_coords:
                    user32 = ctypes.windll.user32
                    if user32.GetSystemMetrics(0) == 1920 and user32.GetSystemMetrics(1) == 1080:
                        bar_coords = (1064, 981)

                if bar_coords:
                    bx, by = bar_coords
                    sh_target, rep_target = self._get_shuffle_and_repeat_coords_on_screen(bx, by)
                    logger.info(f"Панель плеера: Play=({bx}, {by}), Shuffle={sh_target}, Repeat={rep_target}")

                    # Клик по кнопке "Случайный трек" (🔀, переплетающиеся стрелочки)
                    self._simulate_click(sh_target[0], sh_target[1], clicks=1)
                    time.sleep(0.4)

                    # Клик по кнопке "Повторение плейлиста" (🔁, стрелочки друг за другом)
                    self._simulate_click(rep_target[0], rep_target[1], clicks=1)
                    return True, f"Запущен плейлист: нажаты «Слушать» ({cx}, {cy}), «Случайный трек» {sh_target} и «Повтор» {rep_target}"
                else:
                    return True, "Нажата кнопка «Слушать» (нижняя панель плеера ещё не появилась для переключения режима)"

            # Режим 2: Отдельный клик по кнопке "Случайный трек" (🔀)
            elif tgt in ["yandex_shuffle", "shuffle", "случайный_трек", "перемешать"]:
                bar_coords = self._find_bottom_player_bar_yellow_circle_on_screen(max_retries=6, delay_between=0.6)
                if not bar_coords:
                    user32 = ctypes.windll.user32
                    if user32.GetSystemMetrics(0) == 1920 and user32.GetSystemMetrics(1) == 1080:
                        bar_coords = (1064, 981)
                    else:
                        return False, "Панель плеера Яндекс Музыки не найдена на экране."
                bx, by = bar_coords
                sh_target, _ = self._get_shuffle_and_repeat_coords_on_screen(bx, by)
                self._simulate_click(sh_target[0], sh_target[1], clicks=1)
                return True, f"Нажата кнопка «Случайный трек» ({sh_target[0]}, {sh_target[1]})"

            # Режим 3: Отдельный клик по кнопке "Повторение плейлиста" (🔁)
            elif tgt in ["yandex_repeat", "repeat", "повторение_плейлиста", "повтор"]:
                bar_coords = self._find_bottom_player_bar_yellow_circle_on_screen(max_retries=6, delay_between=0.6)
                if not bar_coords:
                    user32 = ctypes.windll.user32
                    if user32.GetSystemMetrics(0) == 1920 and user32.GetSystemMetrics(1) == 1080:
                        bar_coords = (1064, 981)
                    else:
                        return False, "Панель плеера Яндекс Музыки не найдена на экране."
                bx, by = bar_coords
                _, rep_target = self._get_shuffle_and_repeat_coords_on_screen(bx, by)
                self._simulate_click(rep_target[0], rep_target[1], clicks=1)
                return True, f"Нажата кнопка «Повторение плейлиста» ({rep_target[0]}, {rep_target[1]})"

            # Режим 4: Одиночная жёлтая кнопка "Слушать"
            elif not tgt or tgt in ["yellow_play_button", "кнопка_слушать", "yellow", "слушать", "yandex_music_play"]:
                coords = self._find_yellow_play_button_on_screen(max_retries=6, delay_between=0.8)
                if not coords:
                    user32 = ctypes.windll.user32
                    if user32.GetSystemMetrics(0) == 1920 and user32.GetSystemMetrics(1) == 1080:
                        coords = (598, 389)
                    else:
                        return False, "Жёлтая кнопка «Слушать» не найдена на экране. Убедитесь, что страница открыта."
                cx, cy = coords
                self._simulate_click(cx, cy, clicks=clicks)
                return True, f"Нажата жёлтая кнопка «Слушать» ({cx}, {cy})"

            elif tgt.startswith("coords:"):
                raw_c = tgt[7:].replace(" ", "")
                if "," in raw_c:
                    parts = raw_c.split(",")
                    try:
                        x = int(parts[0])
                        y = int(parts[1])
                        self._simulate_click(x, y, clicks=clicks)
                        return True, f"Клик по координатам ({x}, {y})"
                    except Exception as e:
                        return False, f"Неверные координаты: {e}"
                return False, f"Ожидался формат coords:X,Y, получено: {tgt}"

            elif tgt == "current":
                from ctypes import wintypes
                pt = wintypes.POINT()
                ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
                self._simulate_click(pt.x, pt.y, clicks=clicks)
                return True, f"Клик в текущей позиции ({pt.x}, {pt.y})"

            else:
                if "," in tgt:
                    parts = tgt.replace(" ", "").split(",")
                    try:
                        x = int(parts[0])
                        y = int(parts[1])
                        self._simulate_click(x, y, clicks=clicks)
                        return True, f"Клик по координатам ({x}, {y})"
                    except Exception:
                        pass
                # Умный клик по названию элемента (UIA / WinOCR / Gemini Vision)
                try:
                    from screen_agent import ScreenAutomationAgent

                    ok_smart, smart_msg = ScreenAutomationAgent.smart_click(target, clicks=clicks)
                    return ok_smart, smart_msg
                except Exception as exc:
                    return False, f"Не удалось выполнить умный клик «{target}»: {exc}"

        elif b_type == "SMART_CLICK":
            clicks = int(block.value if block.value is not None and block.value > 0 else 1)
            try:
                from screen_agent import ScreenAutomationAgent

                return ScreenAutomationAgent.smart_click(target, clicks=clicks)
            except Exception as exc:
                return False, f"Ошибка SMART_CLICK «{target}»: {exc}"

        return False, f"Неизвестный тип блока: {b_type}"

    # -------------------------------------------------------------------------
    # Вспомогательные методы эмуляции мыши и поиска кнопок Яндекс Музыки
    # -------------------------------------------------------------------------
    @staticmethod
    def _simulate_click(x: int, y: int, clicks: int = 1, interval: float = 0.08):
        """Перемещает курсор и надёжно эмулирует клик(и) левой кнопкой мыши."""
        try:
            import pyautogui
            pyautogui.moveTo(int(x), int(y))
            time.sleep(0.05)
            pyautogui.click(int(x), int(y), clicks=clicks, interval=interval)
            return
        except Exception:
            pass
        user32 = ctypes.windll.user32
        user32.SetCursorPos(int(x), int(y))
        time.sleep(0.08)
        mouse_event = user32.mouse_event
        for _ in range(clicks):
            mouse_event(0x0002, 0, 0, 0, 0)  # MOUSEEVENTF_LEFTDOWN
            time.sleep(0.06)
            mouse_event(0x0004, 0, 0, 0, 0)  # MOUSEEVENTF_LEFTUP
            if clicks > 1:
                time.sleep(interval)
        time.sleep(0.08)

    @staticmethod
    def _capture_screen():
        """Быстрый захват первичного монитора через Win32 GDI (без сторонних зависимостей)."""
        try:
            from PIL import Image
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            gdi32 = ctypes.windll.gdi32

            w = user32.GetSystemMetrics(0)
            h = user32.GetSystemMetrics(1)
            hdesktop = user32.GetDesktopWindow()
            hdc_screen = user32.GetDC(hdesktop)
            hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
            hbitmap = gdi32.CreateCompatibleBitmap(hdc_screen, w, h)
            hold_bmp = gdi32.SelectObject(hdc_mem, hbitmap)

            # SRCCOPY = 0x00CC0020
            gdi32.BitBlt(hdc_mem, 0, 0, w, h, hdc_screen, 0, 0, 0x00CC0020)

            class BITMAPINFOHEADER(ctypes.Structure):
                _fields_ = [
                    ('biSize', wintypes.DWORD),
                    ('biWidth', wintypes.LONG),
                    ('biHeight', wintypes.LONG),
                    ('biPlanes', wintypes.WORD),
                    ('biBitCount', wintypes.WORD),
                    ('biCompression', wintypes.DWORD),
                    ('biSizeImage', wintypes.DWORD),
                    ('biXPelsPerMeter', wintypes.LONG),
                    ('biYPelsPerMeter', wintypes.LONG),
                    ('biClrUsed', wintypes.DWORD),
                    ('biClrImportant', wintypes.DWORD),
                ]

            class BITMAPINFO(ctypes.Structure):
                _fields_ = [
                    ('bmiHeader', BITMAPINFOHEADER),
                    ('bmiColors', wintypes.DWORD * 3)
                ]

            bmi = BITMAPINFO()
            bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            bmi.bmiHeader.biWidth = w
            bmi.bmiHeader.biHeight = -h  # top-down DIB
            bmi.bmiHeader.biPlanes = 1
            bmi.bmiHeader.biBitCount = 32
            bmi.bmiHeader.biCompression = 0

            buf = (ctypes.c_ubyte * (w * h * 4))()
            gdi32.GetDIBits(hdc_mem, hbitmap, 0, h, ctypes.byref(buf), ctypes.byref(bmi), 0)

            gdi32.SelectObject(hdc_mem, hold_bmp)
            gdi32.DeleteObject(hbitmap)
            gdi32.DeleteDC(hdc_mem)
            user32.ReleaseDC(hdesktop, hdc_screen)

            return Image.frombuffer('RGBA', (w, h), buf, 'raw', 'BGRA', 0, 1)
        except Exception as e:
            logger.warning(f"Ошибка захвата экрана через GDI: {e}")
            return None

    @staticmethod
    def _find_yellow_button_in_image(image, step: int = 3) -> Optional[Tuple[int, int]]:
        """Ищет большую жёлтую кнопку «Слушать» в шапке плейлиста."""
        w, h = image.size
        cells = {}
        pixels = image.load()
        # Кнопка «Слушать» в верхней половине экрана
        for y in range(0, int(h * 0.65), step):
            for x in range(0, w, step):
                r, g, b = pixels[x, y][:3]
                # Яркий жёлтый цвет Яндекс Музыки (R > 200, G > 175, B < 70)
                if r > 200 and g > 175 and b < 70:
                    bx, by = x // 50, y // 50
                    cells.setdefault((bx, by), []).append((x, y))

        if not cells:
            if w == 1920 and h == 1080:
                return 598, 389
            return None

        clusters = []
        visited = set()
        for b in list(cells.keys()):
            if b in visited:
                continue
            cluster_pts = []
            queue = [b]
            visited.add(b)
            while queue:
                curr = queue.pop()
                cluster_pts.extend(cells[curr])
                cx, cy = curr
                for dx in [-1, 0, 1]:
                    for dy in [-1, 0, 1]:
                        nbr = (cx + dx, cy + dy)
                        if nbr in cells and nbr not in visited:
                            visited.add(nbr)
                            queue.append(nbr)
            clusters.append(cluster_pts)

        candidates = []
        for c in clusters:
            if len(c) < 15:
                continue
            min_x = min(p[0] for p in c)
            max_x = max(p[0] for p in c)
            min_y = min(p[1] for p in c)
            max_y = max(p[1] for p in c)
            bw = max_x - min_x
            bh = max_y - min_y
            if 35 <= bw <= 500 and 15 <= bh <= 120:
                candidates.append((len(c), (min_x + max_x) // 2, (min_y + max_y) // 2, bw, bh))

        if not candidates:
            if w == 1920 and h == 1080:
                return 598, 389
            return None

        candidates.sort(reverse=True, key=lambda item: item[0])
        best = candidates[0]
        return best[1], best[2]

    @staticmethod
    def _find_yellow_play_button_on_screen(max_retries: int = 6, delay_between: float = 0.8) -> Optional[Tuple[int, int]]:
        """Ищет жёлтую кнопку 'Слушать' на экране с повторными попытками."""
        for attempt in range(max_retries):
            try:
                img = ScenarioManager._capture_screen()
                if img:
                    coords = ScenarioManager._find_yellow_button_in_image(img)
                    if coords:
                        return coords
            except Exception as e:
                logger.warning(f"Попытка {attempt + 1}: {e}")
            if attempt < max_retries - 1:
                time.sleep(delay_between)
        import ctypes

        user32 = ctypes.windll.user32
        if user32.GetSystemMetrics(0) == 1920 and user32.GetSystemMetrics(1) == 1080:
            return 598, 389
        return None

    @staticmethod
    def _find_bottom_player_circle_in_image(image, step: int = 2) -> Optional[Tuple[int, int]]:
        """Ищет круглую жёлтую кнопку воспроизведения/паузы в нижней панели плеера (строго исключая панель задач Windows)."""
        w, h = image.size
        pixels = image.load()
        yellow_pts = []
        # Нижняя панель плеера всегда находится строго над панелью задач Windows:
        # Панель задач занимает нижние 45-48px (y >= h - 48).
        # Область плеера: от (h - 170) до (h - 48).
        y_min = max(0, h - 170)
        y_max = max(0, h - 48)
        for y in range(y_min, y_max, step):
            for x in range(0, w, step):
                r, g, b = pixels[x, y][:3]
                if r > 200 and g > 175 and b < 70:
                    yellow_pts.append((x, y))

        if not yellow_pts:
            if w == 1920 and h == 1080:
                return 1064, 981
            return None

        cells = {}
        for p in yellow_pts:
            bx, by = p[0] // 25, p[1] // 25
            cells.setdefault((bx, by), []).append(p)

        clusters = []
        visited = set()
        for b in list(cells.keys()):
            if b in visited:
                continue
            c_pts = []
            queue = [b]
            visited.add(b)
            while queue:
                curr = queue.pop()
                c_pts.extend(cells[curr])
                for dx in [-1, 0, 1]:
                    for dy in [-1, 0, 1]:
                        nbr = (curr[0] + dx, curr[1] + dy)
                        if nbr in cells and nbr not in visited:
                            visited.add(nbr)
                            queue.append(nbr)
            clusters.append(c_pts)

        candidates = []
        for c in clusters:
            min_x = min(p[0] for p in c)
            max_x = max(p[0] for p in c)
            min_y = min(p[1] for p in c)
            max_y = max(p[1] for p in c)
            bw = max_x - min_x
            bh = max_y - min_y
            aspect = bw / bh if bh > 0 else 0
            if 16 <= bw <= 75 and 16 <= bh <= 75 and 0.6 <= aspect <= 1.5:
                candidates.append(((min_x + max_x) // 2, (min_y + max_y) // 2))

        if not candidates:
            if w == 1920 and h == 1080:
                return 1064, 981
            return None
        return candidates[0]

    @staticmethod
    def _find_bottom_player_bar_yellow_circle_on_screen(max_retries: int = 6, delay_between: float = 0.6) -> Optional[Tuple[int, int]]:
        """Ищет жёлтый кружок паузы в нижней панели плеера на экране с повторами."""
        for attempt in range(max_retries):
            try:
                img = ScenarioManager._capture_screen()
                if img:
                    coords = ScenarioManager._find_bottom_player_circle_in_image(img)
                    if coords:
                        return coords
            except Exception as e:
                logger.warning(f"Попытка поиска панели плеера ({attempt + 1}): {e}")
            if attempt < max_retries - 1:
                time.sleep(delay_between)
        import ctypes

        user32 = ctypes.windll.user32
        if user32.GetSystemMetrics(0) == 1920 and user32.GetSystemMetrics(1) == 1080:
            return 1064, 981
        return None

    @staticmethod
    def _get_shuffle_and_repeat_coords_on_screen(cx: int, cy: int) -> Tuple[Tuple[int, int], Tuple[int, int]]:
        """
        Определяет точные координаты кнопок «Случайный трек» (🔀) и «Повторение плейлиста» (🔁).
        В Яндекс Музыке на 1080p кнопки расположены на сетке с шагом ~55px:
        - Предыдущий / Следующий трек: ±55px
        - Случайный трек (🔀) / Повторение (🔁): ±110..112px
        """
        try:
            img = ScenarioManager._capture_screen()
            if img:
                pixels = img.load()
                w, h = img.size

                # Shuffle: ищем светлые пиксели иконки в области [cx-135, cx-85] x [cy-22, cy+22]
                sh_pts = []
                for y in range(max(0, cy - 22), min(h, cy + 22)):
                    for x in range(max(0, cx - 135), min(w, cx - 85)):
                        r, g, b = pixels[x, y][:3]
                        if (r + g + b) // 3 > 80:
                            sh_pts.append((x, y))
                if sh_pts:
                    sh_cx = (min(p[0] for p in sh_pts) + max(p[0] for p in sh_pts)) // 2
                    sh_cy = (min(p[1] for p in sh_pts) + max(p[1] for p in sh_pts)) // 2
                else:
                    sh_cx, sh_cy = cx - 110, cy

                # Repeat: ищем светлые пиксели иконки в области [cx+85, cx+135] x [cy-22, cy+22]
                rep_pts = []
                for y in range(max(0, cy - 22), min(h, cy + 22)):
                    for x in range(max(0, cx + 85), min(w, cx + 135)):
                        r, g, b = pixels[x, y][:3]
                        if (r + g + b) // 3 > 80:
                            rep_pts.append((x, y))
                if rep_pts:
                    rep_cx = (min(p[0] for p in rep_pts) + max(p[0] for p in rep_pts)) // 2
                    rep_cy = (min(p[1] for p in rep_pts) + max(p[1] for p in rep_pts)) // 2
                else:
                    rep_cx, rep_cy = cx + 112, cy

                return (sh_cx, sh_cy), (rep_cx, rep_cy)
        except Exception as e:
            logger.warning(f"Ошибка уточнения координат Shuffle/Repeat: {e}")

        return (cx - 110, cy), (cx + 112, cy)


# =============================================================================
# 3. ПОТОК ВЫПОЛНЕНИЯ СЦЕНАРИЯ (ScenarioRunnerThread)
# =============================================================================

class ScenarioRunnerThread(QThread):
    """
    Отдельный рабочий поток для последовательного неблокирующего выполнения сценария.
    Эмитит сигналы о старте, текущем шаге, прогрессе и финальном завершении.
    """
    scenario_started = Signal(str, int)  # scen_id, total_steps
    step_progress = Signal(str, int, int, str, str)  # scen_id, step (1-based), total, title, detail
    step_completed = Signal(str, int, int, str, bool, str)  # scen_id, step, total, title, success, msg
    scenario_finished = Signal(str, bool, str)  # scen_id, success, message

    def __init__(self, scenario: ScenarioDTO, manager: ScenarioManager, parent=None):
        super().__init__(parent)
        self.scenario = scenario
        self.manager = manager
        self._is_cancelled = False

    def stop(self):
        """Прерывает выполнение сценария."""
        self._is_cancelled = True

    def run(self):
        total_steps = len(self.scenario.blocks)
        self.scenario_started.emit(self.scenario.id, total_steps)

        if total_steps == 0:
            self.scenario_finished.emit(self.scenario.id, True, "Сценарий не содержит блоков.")
            return

        all_ok = True
        failed_msgs = []

        for idx, block in enumerate(self.scenario.blocks, start=1):
            if not getattr(block, "enabled", True):
                continue
            if self._is_cancelled:
                self.scenario_finished.emit(self.scenario.id, False, "Выполнение сценария отменено пользователем.")
                return

            step_title = block.get_summary()
            self.step_progress.emit(
                self.scenario.id,
                idx,
                total_steps,
                block.get_type_label(),
                f"Выполняется шаг {idx}/{total_steps}: {step_title}..."
            )

            # Если блок задержки — спим квантами по 0.1 сек для мгновенной отмены
            if block.type == "DELAY":
                sec = max(0.5, float(block.value if block.value is not None else 3.0))
                slept = 0.0
                while slept < sec:
                    if self._is_cancelled:
                        self.scenario_finished.emit(self.scenario.id, False, "Выполнение отменено во время паузы.")
                        return
                    time.sleep(0.1)
                    slept += 0.1
                ok, msg = True, f"Пауза {sec:.1f} сек завершена"
            else:
                ok, msg = self.manager.execute_block(block)

            self.step_completed.emit(
                self.scenario.id,
                idx,
                total_steps,
                block.get_type_label(),
                ok,
                msg
            )

            if not ok:
                all_ok = False
                failed_msgs.append(f"Шаг {idx} ({step_title}): {msg}")

            # Небольшая пауза между шагами (0.3 сек) для стабильности ОС
            time.sleep(0.3)

        if self._is_cancelled:
            self.scenario_finished.emit(self.scenario.id, False, "Сценарий отменен.")
        elif all_ok:
            self.scenario_finished.emit(self.scenario.id, True, f"Сценарий «{self.scenario.name}» успешно выполнен ({total_steps} шагов).")
        else:
            summary = "; ".join(failed_msgs)
            self.scenario_finished.emit(self.scenario.id, False, f"Сценарий выполнен с предупреждениями: {summary}")
