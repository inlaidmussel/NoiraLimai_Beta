"""
todo_service.py - Служба управления Списком дел, Напоминаниями, Будильниками и Таймерами.
Обеспечивает сохранение в JSON, фоновый отсчет таймеров, звуковые оповещения и парсинг из чата.
"""

import os
import time
import json
import uuid
import datetime
import threading
import logging
from dataclasses import dataclass, asdict
from typing import List, Dict, Any, Optional, Tuple
from pathlib import Path

logger = logging.getLogger("TodoService")

# Файл хранения задач по умолчанию
DEFAULT_STORAGE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "todo_tasks.json")


class SoundRinger:
    """Управление циклическим воспроизведением рингтона Samsung 'Over the Horizon' при срабатывании будильника/таймера."""
    def __init__(self):
        self._ringing = False
        self._thread: Optional[threading.Thread] = None
        base_dir = Path(__file__).resolve().parent
        self.sound_path = str(base_dir / "sounds" / "over_the_horizon.wav")

    def start_ringing(self):
        if self._ringing:
            return
        self._ringing = True
        self._thread = threading.Thread(target=self._ring_loop, daemon=True)
        self._thread.start()

    def _ring_loop(self):
        import winsound
        t_start = time.time()
        # Воспроизводим рингтон Samsung Over the Horizon циклически
        if os.path.exists(self.sound_path):
            try:
                winsound.PlaySound(self.sound_path, winsound.SND_ASYNC | winsound.SND_LOOP)
                while self._ringing and (time.time() - t_start < 60):
                    time.sleep(0.3)
            except Exception:
                pass
            finally:
                winsound.PlaySound(None, winsound.SND_PURGE)
        else:
            while self._ringing and (time.time() - t_start < 40):
                try:
                    winsound.PlaySound("SystemExclamation", winsound.SND_ALIAS)
                except Exception:
                    try:
                        winsound.Beep(1000, 350)
                    except Exception:
                        pass
                time.sleep(1.2)
        self._ringing = False

    def stop_ringing(self):
        self._ringing = False
        try:
            import winsound
            winsound.PlaySound(None, winsound.SND_PURGE)
        except Exception:
            pass


@dataclass
class TaskItemDTO:
    id: str
    task_type: str           # "reminder" | "alarm" | "timer"
    title: str
    created_at: float
    target_time: float       # Epoch timestamp срабатывания
    duration_seconds: int    # Исходная длительность (для таймеров)
    remaining_seconds: int   # Оставшиеся секунды
    is_paused: bool          # Таймер на паузе
    is_active: bool          # Включен ли будильник/напоминание
    notify_mode: str         # "sound_and_popup" | "sound_only" | "popup_only"
    is_triggered: bool = False

    def to_dict(self) -> Dict[str, Any]:
        from dataclasses import asdict
        return asdict(self)

    def get_type_label(self) -> str:
        if self.task_type == "timer":
            return "⏳ ТАЙМЕР"
        elif self.task_type == "alarm":
            return "⏰ БУДИЛЬНИК"
        else:
            return "📅 НАПОМИНАНИЕ"

    def get_notify_mode_label(self) -> str:
        if self.notify_mode == "sound_and_popup":
            return "🔔 Звук + Уведомление"
        elif self.notify_mode == "sound_only":
            return "🔊 Только звук"
        else:
            return "🔕 Только уведомление"

    def get_formatted_time(self) -> str:
        """Возвращает форматированную строку времени для карточки."""
        if self.task_type == "timer":
            rem = max(0, self.remaining_seconds)
            h = rem // 3600
            m = (rem % 3600) // 60
            s = rem % 60
            return f"{h:02d}:{m:02d}:{s:02d}"
        else:
            # Для будильников и напоминаний
            dt = datetime.datetime.fromtimestamp(self.target_time)
            now = datetime.datetime.now()
            if self.task_type == "alarm":
                return dt.strftime("%H:%M")
            else:
                if dt.date() == now.date():
                    return f"Сегодня в {dt.strftime('%H:%M')}"
                elif dt.date() == (now + datetime.timedelta(days=1)).date():
                    return f"Завтра в {dt.strftime('%H:%M')}"
                return dt.strftime("%d.%m в %H:%M")


class TodoService:
    """Сервис хранения и управления задачами, будильниками и таймерами."""

    def __init__(self, storage_path: str = DEFAULT_STORAGE_PATH):
        self.storage_path = storage_path
        self._tasks: List[TaskItemDTO] = []
        self._lock = threading.Lock()
        self.ringer = SoundRinger()
        self._load_from_disk()

    def _load_from_disk(self):
        with self._lock:
            if not os.path.exists(self.storage_path):
                self._tasks = []
                return
            try:
                with open(self.storage_path, "r", encoding="utf-8") as f:
                    raw_list = json.load(f)
                    self._tasks = []
                    for item in raw_list:
                        self._tasks.append(TaskItemDTO(
                            id=item.get("id", str(uuid.uuid4())),
                            task_type=item.get("task_type", "reminder"),
                            title=item.get("title", ""),
                            created_at=item.get("created_at", time.time()),
                            target_time=item.get("target_time", time.time()),
                            duration_seconds=item.get("duration_seconds", 0),
                            remaining_seconds=item.get("remaining_seconds", 0),
                            is_paused=item.get("is_paused", False),
                            is_active=item.get("is_active", True),
                            notify_mode=item.get("notify_mode", "sound_and_popup"),
                            is_triggered=item.get("is_triggered", False)
                        ))
            except Exception as e:
                logger.warning(f"Ошибка загрузки todo_tasks.json: {e}")
                self._tasks = []

    def _save_to_disk(self):
        try:
            with open(self.storage_path, "w", encoding="utf-8") as f:
                raw_list = [asdict(t) for t in self._tasks]
                json.dump(raw_list, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.warning(f"Ошибка сохранения todo_tasks.json: {e}")

    def get_all_tasks(self) -> List[TaskItemDTO]:
        with self._lock:
            return list(self._tasks)

    def add_timer(self, title: str, duration_seconds: int, notify_mode: str = "sound_and_popup") -> TaskItemDTO:
        """Создает и сразу запускает таймер."""
        with self._lock:
            now = time.time()
            task = TaskItemDTO(
                id=str(uuid.uuid4()),
                task_type="timer",
                title=title.strip() or "Таймер",
                created_at=now,
                target_time=now + duration_seconds,
                duration_seconds=duration_seconds,
                remaining_seconds=duration_seconds,
                is_paused=False,
                is_active=True,
                notify_mode=notify_mode,
                is_triggered=False
            )
            self._tasks.insert(0, task)
            self._save_to_disk()
            return task

    def add_alarm(self, title: str, target_time_str: str, notify_mode: str = "sound_and_popup") -> TaskItemDTO:
        """Создает будильник на указанное время HH:MM (ближайшее наступление)."""
        with self._lock:
            now_dt = datetime.datetime.now()
            parts = target_time_str.split(":")
            hour = int(parts[0])
            minute = int(parts[1]) if len(parts) > 1 else 0

            target_dt = now_dt.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if target_dt <= now_dt:
                target_dt += datetime.timedelta(days=1)

            task = TaskItemDTO(
                id=str(uuid.uuid4()),
                task_type="alarm",
                title=title.strip() or "Будильник",
                created_at=time.time(),
                target_time=target_dt.timestamp(),
                duration_seconds=0,
                remaining_seconds=0,
                is_paused=False,
                is_active=True,
                notify_mode=notify_mode,
                is_triggered=False
            )
            self._tasks.insert(0, task)
            self._save_to_disk()
            return task

    def add_reminder(self, title: str, target_dt: datetime.datetime, notify_mode: str = "sound_and_popup") -> TaskItemDTO:
        """Создает напоминание на точную дату и время."""
        with self._lock:
            task = TaskItemDTO(
                id=str(uuid.uuid4()),
                task_type="reminder",
                title=title.strip() or "Напоминание",
                created_at=time.time(),
                target_time=target_dt.timestamp(),
                duration_seconds=0,
                remaining_seconds=0,
                is_paused=False,
                is_active=True,
                notify_mode=notify_mode,
                is_triggered=False
            )
            self._tasks.insert(0, task)
            self._save_to_disk()
            return task

    def delete_task(self, task_id: str) -> bool:
        with self._lock:
            init_len = len(self._tasks)
            self._tasks = [t for t in self._tasks if t.id != task_id]
            if len(self._tasks) != init_len:
                self._save_to_disk()
                return True
            return False

    def toggle_task_active(self, task_id: str, is_active: bool) -> bool:
        with self._lock:
            for t in self._tasks:
                if t.id == task_id:
                    t.is_active = is_active
                    # Если будильник включают снова, пересчитываем ближайшее время, если прошло
                    if is_active and t.task_type == "alarm" and t.target_time <= time.time():
                        prev_dt = datetime.datetime.fromtimestamp(t.target_time)
                        now_dt = datetime.datetime.now()
                        new_dt = now_dt.replace(hour=prev_dt.hour, minute=prev_dt.minute, second=0, microsecond=0)
                        if new_dt <= now_dt:
                            new_dt += datetime.timedelta(days=1)
                        t.target_time = new_dt.timestamp()
                        t.is_triggered = False
                    self._save_to_disk()
                    return True
            return False

    def pause_timer(self, task_id: str) -> bool:
        with self._lock:
            for t in self._tasks:
                if t.id == task_id and t.task_type == "timer" and not t.is_paused:
                    t.is_paused = True
                    # Фиксируем остаток
                    rem = int(max(0, t.target_time - time.time()))
                    t.remaining_seconds = rem
                    self._save_to_disk()
                    return True
            return False

    def resume_timer(self, task_id: str) -> bool:
        with self._lock:
            for t in self._tasks:
                if t.id == task_id and t.task_type == "timer" and t.is_paused:
                    t.is_paused = False
                    t.target_time = time.time() + t.remaining_seconds
                    self._save_to_disk()
                    return True
            return False

    def reset_timer(self, task_id: str) -> bool:
        with self._lock:
            for t in self._tasks:
                if t.id == task_id and t.task_type == "timer":
                    t.is_paused = True
                    t.remaining_seconds = t.duration_seconds
                    t.target_time = time.time() + t.duration_seconds
                    t.is_triggered = False
                    self._save_to_disk()
                    return True
            return False

    def tick_second(self) -> List[TaskItemDTO]:
        """
        Вызывается каждую секунду таймером GUI/Engine.
        Обновляет остаток секунд таймеров и возвращает список сработавших задач.
        """
        triggered: List[TaskItemDTO] = []
        now = time.time()
        need_save = False

        with self._lock:
            for t in self._tasks:
                if not t.is_active or t.is_triggered:
                    continue

                if t.task_type == "timer":
                    if not t.is_paused:
                        rem = int(t.target_time - now)
                        t.remaining_seconds = max(0, rem)
                        if rem <= 0:
                            t.is_triggered = True
                            t.is_paused = True
                            triggered.append(t)
                            need_save = True
                else:
                    # Напоминание или Будильник
                    if now >= t.target_time:
                        t.is_triggered = True
                        triggered.append(t)
                        need_save = True

            if need_save:
                self._save_to_disk()

        return triggered

    # -------------------------------------------------------------------------
    # Умный парсинг естественного языка из диалога
    # -------------------------------------------------------------------------
    @staticmethod
    def extract_task_description(query: str, task_type: str) -> str:
        """Извлекает лаконичное и точное описание задачи из пользовательского запроса."""
        import re
        # 1. Поиск явных вводных маркеров описания (с напоминанием, с описанием, с текстом и т.д.)
        explicit_pat = r'(?:с\s+напоминанием|с\s+описанием|с\s+текстом|с\s+названием|с\s+задачей|описание|текст|название|чтобы|на\s+тему|по\s+поводу)\s+[:\-]?\s*["«\']?([^"»\']+)["»\']?'
        m = re.search(explicit_pat, query, re.IGNORECASE)
        if m:
            desc = m.group(1).strip()
            # Очищаем хвост от фраз режима оповещения
            desc = re.sub(r'\b(только\s+со\s+звуком|только\s+звук|только\s+уведомление|без\s+звука|со\s+звуком)\b.*', '', desc, flags=re.IGNORECASE).strip()
            if desc:
                return desc[:60].capitalize()

        # 2. Если явного маркера нет, очищаем от служебных слов
        text = query
        text = re.sub(r'\b(только\s+со\s+звуком|только\s+звук|только\s+уведомление|без\s+звука|со\s+звуком|с\s+уведомлением)\b', ' ', text, flags=re.IGNORECASE)
        text = re.sub(r'\b(поставь|поставить|заведи|завести|включи|включить|запусти|запустить|засеки|засечь|создай|создать|добавь|добавить|напомни|напомнить|будильник|таймер|напоминание|разбуди\s+меня|разбуди|alarm|timer|remind)\b', ' ', text, flags=re.IGNORECASE)
        text = re.sub(r'\bчерез\s+(?:полчаса|четверть\s+часа|час|пару\s+часов)\b', ' ', text, flags=re.IGNORECASE)
        text = re.sub(r'\b(сегодня|завтра|послезавтра|утром|вечером|днем|днём|ночью)\b', ' ', text, flags=re.IGNORECASE)
        text = re.sub(r'\b(?:в|на|через)?\s*\d{1,2}[:.]\d{2}\b', ' ', text, flags=re.IGNORECASE)
        text = re.sub(r'\b(?:в|на|через)?\s*\d+\s*(?:ч|час|часа|часов|hours?|м|мин|минут|минуты|минуту|mins?|minutes?|с|сек|секунд|seconds?)\b', ' ', text, flags=re.IGNORECASE)
        text = re.sub(r'\b(?:в|на)\s*\d{1,2}\s*(?:утра|вечера|дня|ночи|часов)?\b', ' ', text, flags=re.IGNORECASE)
        text = re.sub(r'\b(мне|нам|пожалуйста|плиз|быстро|сейчас|что|чтобы|про|о|об|о\s+том\s+что|на|в|с|к)\b', ' ', text, flags=re.IGNORECASE)
        cleaned = re.sub(r'[\s\-:;,]+', ' ', text).strip()
        if cleaned and len(cleaned) >= 2 and not cleaned.isdigit():
            return cleaned[:60].capitalize()

        if task_type == "alarm":
            return "Подъём" if "разбуди" in query.lower() else "Будильник"
        elif task_type == "timer":
            return "Таймер"
        else:
            return "Напоминание"

    def parse_and_create_from_query(self, query: str) -> Optional[Dict[str, Any]]:
        """
        Анализирует текст пользователя на наличие намерения поставить таймер,
        будильник или напоминание и создает запись.
        Возвращает структурированный результат для вывода в чат.
        """
        lower = query.lower().strip()
        import re

        # Режим уведомления
        notify = "sound_and_popup"
        if "только со звуком" in lower or "только звук" in lower:
            notify = "sound_only"
        elif "только уведомление" in lower or "без звука" in lower:
            notify = "popup_only"

        # 1. ТАЙМЕРЫ
        is_timer_keyword = any(k in lower for k in [
            "таймер", "засеки", "поставь таймер", "заведи таймер", "включи таймер", "timer"
        ])
        if is_timer_keyword:
            hrs = 0
            mins = 0
            secs = 0

            hm = re.search(r'(\d+)\s*(?:ч|час|часа|часов|hours?)\b', lower)
            if hm:
                hrs = int(hm.group(1))
            mm = re.search(r'(\d+)\s*(?:м|мин|минут|минуты|минуту|mins?|minutes?)\b', lower)
            if mm:
                mins = int(mm.group(1))
            sm = re.search(r'(\d+)\s*(?:с|сек|секунд|секунды|секунду|secs?|seconds?)\b', lower)
            if sm:
                secs = int(sm.group(1))

            if "полчаса" in lower:
                mins += 30
            if "четверть часа" in lower:
                mins += 15

            total_seconds = hrs * 3600 + mins * 60 + secs
            if total_seconds == 0:
                digit_m = re.search(r'(?:на|таймер)\s+(\d+)\b', lower)
                if digit_m:
                    total_seconds = int(digit_m.group(1)) * 60

            if total_seconds > 0:
                desc = self.extract_task_description(query, "timer")
                task = self.add_timer(desc, total_seconds, notify)
                h_str = f"{hrs} ч " if hrs > 0 else ""
                m_str = f"{mins} мин " if mins > 0 else ""
                s_str = f"{secs} сек" if secs > 0 else ""
                dur_str = (h_str + m_str + s_str).strip() or f"{total_seconds} сек"

                return {
                    "type": "timer",
                    "task": task,
                    "text": (
                        f"⏳ **Таймер запущен на {dur_str}!**\n\n"
                        f"• **Задача:** {task.title}\n"
                        f"• **Режим оповещения:** {task.get_notify_mode_label()}\n"
                        f"• **Статус:** Активен в разделе «Список дел»."
                    )
                }

        # 2. БУДИЛЬНИКИ
        is_alarm_keyword = any(k in lower for k in [
            "будильник", "разбуди", "разбудить", "поставь будильник", "заведи будильник", "alarm"
        ])
        if is_alarm_keyword:
            tm = re.search(r'\b(?:в|на)?\s*([0-1]?[0-9]|2[0-3])[:.]([0-5][0-9])\b', lower)
            hour = None
            minute = 0
            if tm:
                hour = int(tm.group(1))
                minute = int(tm.group(2))
            else:
                tm2 = re.search(r'\b(?:в|на)\s*([0-1]?[0-9]|2[0-3])\s*(?:утра|вечера|часов|дня)?\b', lower)
                if tm2:
                    hour = int(tm2.group(1))
                    if "вечера" in lower and hour < 12:
                        hour += 12

            if hour is not None:
                time_str = f"{hour:02d}:{minute:02d}"
                desc = self.extract_task_description(query, "alarm")

                task = self.add_alarm(desc, time_str, notify)
                target_dt = datetime.datetime.fromtimestamp(task.target_time)
                day_str = "сегодня" if target_dt.date() == datetime.datetime.now().date() else "завтра"

                return {
                    "type": "alarm",
                    "task": task,
                    "text": (
                        f"⏰ **Будильник установлен на {time_str} ({day_str})!**\n\n"
                        f"• **Описание:** {task.title}\n"
                        f"• **Режим оповещения:** {task.get_notify_mode_label()}\n"
                        f"• **Статус:** Добавлен в «Список дел»."
                    )
                }

        # 3. НАПОМИНАНИЯ
        is_reminder_keyword = any(k in lower for k in [
            "напомни", "напомнить", "напоминание", "поставь напоминание", "создай напоминание", "заведи напоминание", "remind"
        ])
        if is_reminder_keyword:
            now = datetime.datetime.now()
            target_dt = None

            # Относительное время (через X минут / часов / полчаса)
            rm = re.search(r'через\s+(\d+)\s*(?:м|мин|минут|минуты|минуту)\b', lower)
            rh = re.search(r'через\s+(\d+)\s*(?:ч|час|часа|часов)\b', lower)
            if rm or rh:
                add_mins = int(rm.group(1)) if rm else 0
                add_hrs = int(rh.group(1)) if rh else 0
                target_dt = now + datetime.timedelta(hours=add_hrs, minutes=add_mins)
            elif "через полчаса" in lower:
                target_dt = now + datetime.timedelta(minutes=30)
            elif "через четверть часа" in lower:
                target_dt = now + datetime.timedelta(minutes=15)
            elif "через час" in lower:
                target_dt = now + datetime.timedelta(hours=1)
            else:
                day_offset = 0
                if "завтра" in lower:
                    day_offset = 1
                elif "послезавтра" in lower:
                    day_offset = 2

                # Поиск времени HH:MM
                tm = re.search(r'\b(?:в|на)?\s*([0-1]?[0-9]|2[0-3])[:.]([0-5][0-9])\b', lower)
                hour = None
                minute = 0
                if tm:
                    hour = int(tm.group(1))
                    minute = int(tm.group(2))
                else:
                    tm2 = re.search(r'\b(?:в|на)\s*([0-1]?[0-9]|2[0-3])\s*(?:утра|вечера|дня|ночи|часов)?\b', lower)
                    if tm2:
                        hour = int(tm2.group(1))
                        if "вечера" in lower and hour < 12:
                            hour += 12
                        elif "ночи" in lower and hour == 12:
                            hour = 0
                    elif "утром" in lower:
                        hour = 9
                    elif "днем" in lower or "днём" in lower:
                        hour = 14
                    elif "вечером" in lower:
                        hour = 19
                    elif "ночью" in lower:
                        hour = 22

                if hour is not None:
                    target_dt = (now + datetime.timedelta(days=day_offset)).replace(hour=hour, minute=minute, second=0, microsecond=0)
                    if day_offset == 0 and target_dt <= now:
                        target_dt += datetime.timedelta(days=1)
                elif day_offset > 0:
                    # Указан день (завтра/послезавтра), но время не указано -> 10:00 утра
                    target_dt = (now + datetime.timedelta(days=day_offset)).replace(hour=10, minute=0, second=0, microsecond=0)
                else:
                    # Время и день не указаны вообще -> по умолчанию через 1 час
                    target_dt = now + datetime.timedelta(hours=1)

            if target_dt is not None:
                desc = self.extract_task_description(query, "reminder")
                task = self.add_reminder(desc, target_dt, notify)
                time_repr = target_dt.strftime("%d.%m в %H:%M") if target_dt.date() != now.date() else f"сегодня в {target_dt.strftime('%H:%M')}"

                return {
                    "type": "reminder",
                    "task": task,
                    "text": (
                        f"📅 **Напоминание сохранено на {time_repr}!**\n\n"
                        f"• **Суть:** {task.title}\n"
                        f"• **Режим оповещения:** {task.get_notify_mode_label()}\n"
                        f"• **Статус:** Отображается в «Списке дел»."
                    )
                }

        return None
