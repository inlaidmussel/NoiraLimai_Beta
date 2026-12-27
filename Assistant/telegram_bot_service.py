r"""
telegram_bot_service.py — Сервис управления Telegram-ботом удаленного контроля ПК (PCAssistant).
Интегрирует userbot из папки tgbotforpc в основную среду NoiraLimai:
- Запуск и остановка фонового процесса бота (PCAssistant.exe / telegram_userbot.py)
- Мониторинг состояния процесса (PID, время работы, использование памяти)
- Управление автозагрузкой Windows через реестр
- Синхронизация файлов сессии Telethon
- Чтение и отслеживание очереди событий DialogBridge (dialog_bridge.json)
- Каталог доступных команд управления для UI и ИИ-помощницы
"""

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
import winreg
import ctypes
from ctypes import wintypes
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Any

import psutil

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from shared import read_env_var
from shared.process_utils import find_python_runner as _shared_find_python_runner, open_with_os
from shared.system_event_hub import emit_event

import asyncio
import importlib.util

TelegramClient = None
SessionPasswordNeededError = Exception
PhoneCodeInvalidError = Exception
PhoneCodeExpiredError = Exception
FloodWaitError = Exception
ApiIdInvalidError = Exception
_TELETHON_LOADED = False
TELETHON_AVAILABLE = importlib.util.find_spec("telethon") is not None


def _ensure_telethon() -> bool:
    global _TELETHON_LOADED, TELETHON_AVAILABLE
    global TelegramClient, SessionPasswordNeededError, PhoneCodeInvalidError
    global PhoneCodeExpiredError, FloodWaitError, ApiIdInvalidError
    if _TELETHON_LOADED:
        return True
    try:
        from telethon import TelegramClient as _TC
        from telethon.errors import (
            SessionPasswordNeededError as _SPNE,
            PhoneCodeInvalidError as _PCIE,
            PhoneCodeExpiredError as _PCEE,
            FloodWaitError as _FWE,
            ApiIdInvalidError as _AIIE,
        )
        TelegramClient = _TC
        SessionPasswordNeededError = _SPNE
        PhoneCodeInvalidError = _PCIE
        PhoneCodeExpiredError = _PCEE
        FloodWaitError = _FWE
        ApiIdInvalidError = _AIIE
        _TELETHON_LOADED = True
        TELETHON_AVAILABLE = True
        return True
    except ImportError:
        TELETHON_AVAILABLE = False
        return False

logger = logging.getLogger("TelegramBotService")

_raw_tg_api_id = read_env_var("TELEGRAM_API_ID", "").strip()
TELEGRAM_API_ID = int(_raw_tg_api_id) if _raw_tg_api_id.isdigit() else 0
TELEGRAM_API_HASH = read_env_var("TELEGRAM_API_HASH", "").strip()

def get_best_telegram_proxy():
    """Автоматически определяет доступность локальных прокси-шлюзов на портах 10808 (SOCKS5) или 10809 (HTTP)."""
    import socket
    for port in [10808, 2080, 7890]:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.3)
        try:
            s.connect(("127.0.0.1", port))
            s.close()
            return ("socks5", "127.0.0.1", port)
        except Exception:
            pass
    for port in [10809, 8080]:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.3)
        try:
            s.connect(("127.0.0.1", port))
            s.close()
            return ("http", "127.0.0.1", port)
        except Exception:
            pass
    return None

# ─────────────────────────────────────────────────────────────────────────────
#  Win32 Fast Snapshot Structures (в 200 раз быстрее psutil.process_iter)
# ─────────────────────────────────────────────────────────────────────────────

TH32CS_SNAPPROCESS = 0x00000002

class PROCESSENTRY32(ctypes.Structure):
    _fields_ = [
        ('dwSize', wintypes.DWORD),
        ('cntUsage', wintypes.DWORD),
        ('th32ProcessID', wintypes.DWORD),
        ('th32DefaultHeapID', ctypes.c_size_t),
        ('th32ModuleID', wintypes.DWORD),
        ('cntThreads', wintypes.DWORD),
        ('th32ParentProcessID', wintypes.DWORD),
        ('pcPriClassBase', wintypes.LONG),
        ('dwFlags', wintypes.DWORD),
        ('szExeFile', ctypes.c_char * 260)
    ]

# ─────────────────────────────────────────────────────────────────────────────
#  Пути и константы
# ─────────────────────────────────────────────────────────────────────────────

MAIN_APP_DIR = Path(__file__).resolve().parent
TGBOT_DIR = MAIN_APP_DIR.parent / "tgbotforpc"
TGBOT_EXE = TGBOT_DIR / "PCAssistant.exe"
TGBOT_SCRIPT = TGBOT_DIR / "telegram_userbot.py"
BRIDGE_FILE = TGBOT_DIR / "dialog_bridge.json"
LOG_FILE = TGBOT_DIR / "userbot.log"
SESSION_FILE = TGBOT_DIR / "assistant_session.session"
BOT_CONFIG_FILE = TGBOT_DIR / "bot_config.json"
AUTH_USERS_FILE = TGBOT_DIR / "authorized_users.json"
TG_ACTIVITY_LOG = TGBOT_DIR / "telegram_activity.log"
TG_ACTIVITY_JSON = TGBOT_DIR / "telegram_activity.json"

STARTUP_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_APP_NAME = "PCAssistant"
MASTER_PASSWORD  = ""


def find_python_runner(prefer_gui: bool = True) -> str:
    """Возвращает абсолютный путь к pythonw.exe или python.exe (с приоритетом .venv)."""
    return _shared_find_python_runner(prefer_gui=prefer_gui, project_root=MAIN_APP_DIR.parent)


# ─────────────────────────────────────────────────────────────────────────────
#  Справочник команд Telegram-бота для UI и ИИ
# ─────────────────────────────────────────────────────────────────────────────

COMMAND_CATEGORIES = {
    "📸 Экран и окна": [
        ("Скриншот экрана", "Скриншот / Снимок экрана", "Делает снимок всех мониторов и мгновенно отправляет фото в чат"),
        ("Выключение дисплея", "Выключи монитор / Погаси экран", "Отправляет аппаратный сигнал отключения питания монитора (SC_MONITORPOWER)"),
        ("Свернуть все окна", "Сверни всё / Рабочий стол", "Эмулирует нажатие Win + D, открывая чистый рабочий стол"),
        ("Закрыть активное окно", "Закрой окно / Alt+F4", "Посылает комбинацию Alt + F4 активному приложению"),
    ],
    "🔊 Звук и мультимедиа": [
        ("Увеличить громкость", "Громче / Прибавь звук", "Увеличивает системную громкость Windows на 10%"),
        ("Уменьшить громкость", "Тише / Сделай тише", "Снижает системную громкость Windows на 10%"),
        ("Включить/выключить звук", "Без звука / Mute", "Переключает режим полного отключения звука"),
        ("Пауза / Воспроизведение", "Пауза / Плей / Play", "Управляет активным медиаплеером, браузером, YouTube или Spotify"),
        ("Следующий / Предыдущий трек", "Следующий трек / Назад", "Переключает трек вперед или назад"),
    ],
    "📊 Мониторинг и статус ПК": [
        ("Полный статус ПК", "Статус ПК / Железо", "Отчет по загрузке CPU, свободной RAM, температуре видеокарты и аптайму"),
        ("Диски и накопители", "Диски / Свободное место", "Список всех разделов (C:, D:) с занятым и доступным объемом"),
        ("Сетевой статус", "Сеть / Мой IP", "Локальный IP-адрес в LAN и внешний публичный IPv4"),
        ("Заряд батареи", "Батарея / Зарядка", "Для ноутбуков: процент заряда, статус питания от сети и остаток времени"),
        ("Топ процессов по CPU", "Топ процессов / Топ CPU", "Список 7 самых требовательных процессов по нагрузке на процессор"),
        ("Топ процессов по памяти", "Топ RAM / Процессы по памяти", "Список 7 процессов, потребляющих больше всего оперативной памяти"),
    ],
    "🚪 Приложения и Процессы": [
        ("Запуск программы", "Открой <название>", "Поиск и запуск exe (Хром, Дискорд, Блокнот, Стим, Дота 2, VS Code, Телеграм и др.)"),
        ("Закрытие программы", "Закрой <название>", "Мягкое завершение всех процессов указанного приложения"),
        ("Завершение по PID", "Убей pid 1234", "Принудительное завершение конкретного процесса по его ID"),
    ],
    "📋 Буфер обмена и Браузер": [
        ("Прочитать буфер", "Буфер / Что в буфере?", "Считывает текущий текстовый буфер обмена Windows"),
        ("Записать в буфер", "Скопируй <текст>", "Помещает указанный текст в системный буфер обмена ПК"),
        ("Открыть ссылку", "Открой ссылку <URL>", "Запускает URL в браузере Windows по умолчанию"),
        ("Поиск в Google", "Найди в гугле <запрос>", "Открывает страницу поиска Google по вашему запросу"),
    ],
    "📁 Файлы и Терминал": [
        ("Список файлов", "Файлы в загрузках / на рабочем столе", "Список последних 15 файлов с размерами и датами изменения"),
        ("Скачать файл с ПК", "Пришли файл <путь>", "Отправляет файл с компьютера прямо документом в Telegram"),
        ("Загрузка на ПК", "Отправьте фото/файл боту", "Автоматически сохраняет присланные файлы в папку «Загрузки» на ПК"),
        ("Очистить корзину", "Очисти корзину", "Очищает корзину Windows без подтверждающих диалогов"),
        ("Выполнить в CMD", "cmd: <команда>", "Выполняет команду Windows CMD и присылает stdout/stderr"),
        ("Сообщение на экран", "Сообщение на экран: <текст>", "Показывает всплывающее окно на мониторе ПК"),
    ],
    "⚡ Питание и Безопасность": [
        ("Заблокировать компьютер", "Заблокируй компьютер", "Мгновенная блокировка сессии Windows (Win+L)"),
        ("Спящий режим", "Спящий режим / В сон", "Переводит компьютер в энергосберегающий режим Sleep"),
        ("Выключение ПК", "Выключи ПК", "Инициирует таймер выключения Windows (30 сек)"),
        ("Перезагрузка ПК", "Перезагрузи ПК", "Инициирует таймер перезагрузки Windows (30 сек)"),
        ("Отмена выключения", "Отмена / /cancel", "Прерывает запланированное выключение или перезагрузку"),
        ("Блокировка сессии", "/lock", "Сбрасывает авторизацию чата (требует повторного ввода пароля)"),
    ],
}


# ─────────────────────────────────────────────────────────────────────────────
#  Класс сервиса TelegramBotService
# ─────────────────────────────────────────────────────────────────────────────

class TelegramBotService:
    """Сервис управления и интеграции Telegram-бота управления ПК."""

    def __init__(self):
        self._last_known_event_count: int = 0
        self._last_bridge_mtime: float = 0.0
        self._cache_ts: float = 0.0
        self._cache_procs: List[psutil.Process] = []
        self._cache_info: Optional[Dict[str, Any]] = None
        self._known_pid: Optional[int] = None
        self._user_manually_stopped: bool = False
        self._pending_phone: Optional[str] = None
        self._pending_phone_code_hash: Optional[str] = None

    # ── Авторизация второго аккаунта Telegram-бота ────────────────────────────

    def is_bot_session_present(self) -> bool:
        """Проверяет физическое наличие файла сессии второго аккаунта."""
        return SESSION_FILE.exists()

    def get_bot_account_info(self) -> Dict[str, Any]:
        """Возвращает данные привязанного второго аккаунта Telegram."""
        if not self.is_bot_session_present():
            return {
                "authorized": False,
                "status_label": "Не авторизован",
                "phone": "",
                "name": "",
                "username": "",
                "error": "Файл сессии второго аккаунта не найден."
            }

        cfg_path = MAIN_APP_DIR / "integrations_config.json"
        saved_name = ""
        saved_phone = ""
        saved_username = ""
        if cfg_path.exists():
            try:
                cdata = json.loads(cfg_path.read_text(encoding="utf-8"))
                tb = cdata.get("telegram_bot", {})
                saved_phone = tb.get("bot_phone", "")
                saved_name = tb.get("bot_user", "")
                saved_username = tb.get("bot_username", "")
            except Exception:
                pass

        if not TELETHON_AVAILABLE:
            return {
                "authorized": True,
                "name": saved_name or "Бот управления ПК",
                "phone": saved_phone,
                "username": saved_username,
            }

        if self.is_running():
            return {
                "authorized": True,
                "name": saved_name or "Telegram-бот (Активен)",
                "phone": saved_phone,
                "username": saved_username,
            }

        async def _check():
            _ensure_telethon()
            client = TelegramClient(str(SESSION_FILE.with_suffix("")), TELEGRAM_API_ID, TELEGRAM_API_HASH, proxy=get_best_telegram_proxy())
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    return {"authorized": False, "error": "Сессия не авторизована."}
                me = await client.get_me()
                name_str = f"{me.first_name or ''} {me.last_name or ''}".strip()
                return {
                    "authorized": True,
                    "id": me.id,
                    "name": name_str or "Бот управления ПК",
                    "username": me.username or "",
                    "phone": me.phone or "",
                }
            except Exception as e:
                return {
                    "authorized": True,
                    "name": saved_name or "Бот управления ПК",
                    "phone": saved_phone,
                    "username": saved_username,
                    "error": str(e)
                }
            finally:
                await client.disconnect()

        try:
            return asyncio.run(_check())
        except Exception as e:
            return {
                "authorized": True,
                "name": saved_name or "Бот управления ПК",
                "phone": saved_phone,
                "username": saved_username,
                "error": str(e)
            }

    def request_bot_login_code(self, phone: str) -> Tuple[bool, str, Optional[str]]:
        """Шаг 1: Запрашивает код подтверждения для второго аккаунта Telegram."""
        if not TELETHON_AVAILABLE:
            return False, "Библиотека telethon не найдена.", None

        self.stop_bot()

        clean_phone = re.sub(r"[^\d+]", "", phone.strip())
        if not clean_phone.startswith("+"):
            clean_phone = "+" + clean_phone

        async def _req():
            _ensure_telethon()
            client = TelegramClient(str(SESSION_FILE.with_suffix("")), TELEGRAM_API_ID, TELEGRAM_API_HASH, proxy=get_best_telegram_proxy())
            try:
                await client.connect()
                if await client.is_user_authorized():
                    me = await client.get_me()
                    await client.disconnect()
                    return True, f"Этот аккаунт уже авторизован как {me.first_name} (+{me.phone})", None

                res = await client.send_code_request(clean_phone)
                self._pending_phone = clean_phone
                self._pending_phone_code_hash = res.phone_code_hash
                return True, f"Код подтверждения отправлен в Telegram на номер {clean_phone}", res.phone_code_hash
            except FloodWaitError as e:
                return False, f"Слишком много попыток входа. Подождите {e.seconds} сек.", None
            except Exception as e:
                return False, f"Ошибка отправки кода: {e}", None
            finally:
                await client.disconnect()

        try:
            return asyncio.run(_req())
        except Exception as e:
            return False, f"Сетевая ошибка: {e}", None

    def submit_bot_login_code(self, phone: str, code: str, phone_code_hash: Optional[str] = None, password: Optional[str] = None) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        """Шаг 2: Ввод кода подтверждения и 2FA пароля для второго аккаунта."""
        if not TELETHON_AVAILABLE:
            return False, "Библиотека telethon не найдена.", None

        clean_phone = re.sub(r"[^\d+]", "", phone.strip())
        if not clean_phone.startswith("+"):
            clean_phone = "+" + clean_phone
        clean_code = code.strip().replace(" ", "").replace("-", "")
        code_hash = phone_code_hash or self._pending_phone_code_hash

        async def _sign_in():
            _ensure_telethon()
            client = TelegramClient(str(SESSION_FILE.with_suffix("")), TELEGRAM_API_ID, TELEGRAM_API_HASH, proxy=get_best_telegram_proxy())
            try:
                await client.connect()
                try:
                    await client.sign_in(phone=clean_phone, code=clean_code, phone_code_hash=code_hash)
                except SessionPasswordNeededError:
                    if not password:
                        return False, "REQUIRES_2FA_PASSWORD", None
                    await client.sign_in(password=password.strip())

                me = await client.get_me()
                user_info = {
                    "authorized": True,
                    "id": me.id,
                    "name": f"{me.first_name or ''} {me.last_name or ''}".strip(),
                    "username": me.username or "",
                    "phone": me.phone or clean_phone
                }

                cfg_path = MAIN_APP_DIR / "integrations_config.json"
                if cfg_path.exists():
                    try:
                        cdata = json.loads(cfg_path.read_text(encoding="utf-8"))
                        if "telegram_bot" in cdata:
                            cdata["telegram_bot"]["bot_authorized"] = True
                            cdata["telegram_bot"]["bot_phone"] = user_info["phone"]
                            cdata["telegram_bot"]["bot_user"] = user_info["name"]
                            cdata["telegram_bot"]["bot_username"] = user_info["username"]
                            cdata["telegram_bot"]["status"] = "stopped"
                            cdata["telegram_bot"]["status_label"] = "Остановлен"
                            cfg_path.write_text(json.dumps(cdata, ensure_ascii=False, indent=2), encoding="utf-8")
                    except Exception:
                        pass

                return True, f"Второй аккаунт успешно подключен: {user_info['name']} (+{user_info['phone']})", user_info
            except PhoneCodeInvalidError:
                return False, "Неверный код подтверждения из Telegram.", None
            except PhoneCodeExpiredError:
                return False, "Срок действия кода истек. Запросите код заново.", None
            except Exception as e:
                return False, f"Ошибка входа: {e}", None
            finally:
                await client.disconnect()

        try:
            return asyncio.run(_sign_in())
        except Exception as e:
            return False, f"Ошибка авторизации: {e}", None

    def reset_bot_auth(self) -> Tuple[bool, str]:
        """Сбрасывает авторизацию второго аккаунта Telegram-бота."""
        self.stop_bot()

        for p in [SESSION_FILE, TGBOT_DIR / "assistant_session.session-journal"]:
            try:
                if p.exists():
                    p.unlink()
            except Exception as e:
                logger.warning(f"Не удалось удалить файл {p}: {e}")

        cfg_path = MAIN_APP_DIR / "integrations_config.json"
        if cfg_path.exists():
            try:
                cdata = json.loads(cfg_path.read_text(encoding="utf-8"))
                if "telegram_bot" in cdata:
                    cdata["telegram_bot"]["bot_authorized"] = False
                    cdata["telegram_bot"]["bot_phone"] = ""
                    cdata["telegram_bot"]["bot_user"] = ""
                    cdata["telegram_bot"]["bot_username"] = ""
                    cdata["telegram_bot"]["status"] = "not_authorized"
                    cdata["telegram_bot"]["status_label"] = "Не авторизован"
                    cfg_path.write_text(json.dumps(cdata, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception:
                pass

        logger.info("Аутентификация Telegram-бота сброшена")
        return True, "Авторизация второго аккаунта успешно сброшена. Файл сессии удален."

    def reset_master_password(self) -> Tuple[bool, str]:
        """Сбрасывает мастер-пароль бота (делает его пустым/не установленным) и отзывает все сессии."""
        try:
            BOT_CONFIG_FILE.write_text(
                json.dumps({"master_password": ""}, ensure_ascii=False, indent=2),
                encoding="utf-8"
            )
            # Отзываем всех авторизованных пользователей
            try:
                AUTH_USERS_FILE.write_text(json.dumps({"users": []}, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception:
                pass
            cfg_path = MAIN_APP_DIR / "integrations_config.json"
            if cfg_path.exists():
                try:
                    cdata = json.loads(cfg_path.read_text(encoding="utf-8"))
                    if "telegram_bot" in cdata:
                        cdata["telegram_bot"]["master_password"] = ""
                        cfg_path.write_text(json.dumps(cdata, ensure_ascii=False, indent=2), encoding="utf-8")
                except Exception:
                    pass
            logger.info("Мастер-пароль бота сброшен, список пользователей очищен")
            return True, "Мастер-пароль успешно сброшен, все сессии отозваны."
        except Exception as e:
            logger.error(f"Ошибка сброса мастер-пароля: {e}")
            return False, f"Ошибка сброса мастер-пароля: {e}"

    def reset_authorized_users(self) -> Tuple[bool, str]:
        """Сбрасывает всех ранее авторизованных пользователей Telegram (требует повторного ввода пароля)."""
        try:
            AUTH_USERS_FILE.write_text(json.dumps({"users": []}, ensure_ascii=False, indent=2), encoding="utf-8")
            logger.info("Список авторизованных пользователей Telegram сброшен")
            return True, "Все активные сессии Telegram успешно отозваны! При следующей команде бот запросит мастер-пароль."
        except Exception as e:
            return False, f"Ошибка сброса: {e}"

    def start_bot_console_auth(self) -> Tuple[bool, str]:
        """Запускает отдельное окно консоли Windows для входа во второй аккаунт."""
        self.stop_bot()
        bat = TGBOT_DIR / "StartConsole.bat"
        if not bat.exists():
            return False, f"Файл {bat} не найден."
        try:
            if os.name == "nt":
                open_with_os(str(bat))
            else:
                subprocess.Popen([str(bat)], cwd=str(TGBOT_DIR), shell=False)
            return True, "Окно консоли запущено. Введите номер телефона второго аккаунта и код из Telegram."
        except Exception as e:
            return False, f"Ошибка запуска окна консоли: {e}"

    def grant_access(self) -> Tuple[bool, str]:
        """Отправляет сигнал немедленного подтверждения доступа боту в control_bridge.json."""
        ctrl_file = TGBOT_DIR / "control_bridge.json"
        try:
            ctrl_file.write_text(json.dumps({"action": "grant_access"}), encoding="utf-8")
            return True, "Доступ к ПК успешно подтвержден! Команда из Telegram выполняется."
        except Exception as e:
            return False, f"Ошибка отправки подтверждения: {e}"

    def open_password_console(self) -> Tuple[bool, str]:
        """Открывает отдельное окно консоли Windows для безопасного ввода мастер-пароля на ПК."""
        bat = TGBOT_DIR / "PasswordConsole.bat"
        if not bat.exists():
            return False, f"Файл {bat} не найден."
        try:
            if os.name == "nt":
                open_with_os(str(bat))
            else:
                subprocess.Popen([str(bat)], cwd=str(TGBOT_DIR), shell=False)
            return True, "Консоль ввода пароля открыта. Введите мастер-пароль на ПК."
        except Exception as e:
            return False, f"Ошибка запуска консоли: {e}"

    # ── Проверка запущенного процесса (Сверхбыстрый Win32 + Кэш) ───────────────

    def _fast_scan_procs(self) -> List[psutil.Process]:
        """Быстрый поиск процессов через Win32 Snapshot (8-10 мс вместо 1900 мс)."""
        # 1. Быстрый путь: проверка известного PID (0.01 мс)
        if self._known_pid is not None:
            try:
                p = psutil.Process(self._known_pid)
                if p.is_running() and p.status() != psutil.STATUS_ZOMBIE:
                    p_name = p.name().lower()
                    if "pcassistant" in p_name or "python" in p_name or "noiralimai" in p_name:
                        return [p]
            except Exception:
                self._known_pid = None

        # 2. Win32 Toolhelp32Snapshot
        hSnap = ctypes.windll.kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if hSnap == -1:
            return []
        pe = PROCESSENTRY32()
        pe.dwSize = ctypes.sizeof(PROCESSENTRY32)
        found_pids = []
        py_pids = []
        if ctypes.windll.kernel32.Process32First(hSnap, ctypes.byref(pe)):
            while True:
                name = pe.szExeFile.decode('utf-8', errors='ignore').lower()
                if 'pcassistant' in name:
                    found_pids.append(pe.th32ProcessID)
                elif 'python' in name or 'noiralimai' in name:
                    py_pids.append(pe.th32ProcessID)
                if not ctypes.windll.kernel32.Process32Next(hSnap, ctypes.byref(pe)):
                    break
        ctypes.windll.kernel32.CloseHandle(hSnap)

        # Проверяем cmdline для найденных python / NoiraLimai воркер-процессов
        if py_pids:
            for pid in py_pids:
                try:
                    p = psutil.Process(pid)
                    cl = ' '.join(p.cmdline()).lower()
                    if 'telegram_userbot' in cl and pid not in found_pids:
                        found_pids.append(pid)
                except Exception:
                    pass

        procs = []
        for pid in found_pids:
            try:
                procs.append(psutil.Process(pid))
            except Exception:
                pass

        if not procs:
            for p in psutil.process_iter(['pid', 'name', 'cmdline']):
                try:
                    pname = (p.info['name'] or '').lower()
                    if 'pcassistant' in pname:
                        procs.append(p)
                    elif 'python' in pname or 'noiralimai' in pname:
                        cmd = p.info['cmdline'] or []
                        if any('telegram_userbot.py' in arg.lower() for arg in cmd):
                            procs.append(p)
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass

        if procs:
            self._known_pid = procs[0].pid
        else:
            self._known_pid = None
        return procs

    def find_bot_processes(self, force: bool = False) -> List[psutil.Process]:
        """Возвращает запущенные процессы с кэшированием на 1.5 секунды (0.001 мс)."""
        now = time.time()
        if not force and (now - self._cache_ts) < 1.5:
            return self._cache_procs

        self._cache_procs = self._fast_scan_procs()
        self._cache_ts = now
        self._cache_info = None
        return self._cache_procs

    def is_running(self) -> bool:
        """Проверяет, запущен ли бот в данный момент (мгновенно из кэша / Fast Win32)."""
        return len(self.find_bot_processes()) > 0

    def get_process_info(self) -> Optional[Dict[str, Any]]:
        """Возвращает информацию о запущенном процессе бота (с кэшированием)."""
        if self._cache_info is not None and (time.time() - self._cache_ts) < 1.5:
            return self._cache_info

        procs = self.find_bot_processes()
        if not procs:
            self._cache_info = None
            return None
        proc = procs[0]
        try:
            create_time = datetime.fromtimestamp(proc.create_time()).strftime("%H:%M:%S")
            mem_mb = round(proc.memory_info().rss / (1024 * 1024), 1)
            self._cache_info = {
                "running": True,
                "pid": proc.pid,
                "name": proc.name(),
                "started_at": create_time,
                "memory_mb": mem_mb,
                "count": len(procs),
            }
            return self._cache_info
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            self._cache_info = None
            return None

    def get_status_summary(self) -> Tuple[bool, Optional[Dict[str, Any]]]:
        """Возвращает (running, process_info) в ОДИН быстрый вызов без двойного сканирования."""
        procs = self.find_bot_processes()
        if not procs:
            return False, None
        return True, self.get_process_info()

    # ── Запуск и остановка ───────────────────────────────────────────────────

    def start_bot(self) -> Tuple[bool, str]:
        """
        Запускает бота в скрытом фоновом режиме (--hidden).
        Отдает предпочтение скомпилированному PCAssistant.exe, иначе использует pythonw.
        """
        self._user_manually_stopped = False
        try:
            cfg_path = MAIN_APP_DIR / "integrations_config.json"
            if cfg_path.exists():
                cdata = json.loads(cfg_path.read_text(encoding="utf-8"))
                if "telegram_bot" in cdata:
                    cdata["telegram_bot"]["user_stopped"] = False
                    cfg_path.write_text(json.dumps(cdata, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

        if self.is_running():
            info = self.get_process_info()
            pid_str = f" (PID: {info['pid']})" if info else ""
            return True, f"Telegram-бот уже активен и работает{pid_str}."

        # Проверяем наличие сессии второго аккаунта
        if not SESSION_FILE.exists():
            return False, "Для работы бота требуется отдельный (второй) Telegram-аккаунт.\nНажмите «Привязать второй аккаунт», чтобы выполнить вход."

        # Проверяем наличие мастер-пароля
        cur_pw = self.get_master_password()
        if not cur_pw:
            return False, "Мастер-пароль подтверждения доступа не установлен.\nЗадайте мастер-пароль кнопкой «Задать пароль» перед запуском бота."

        try:
            proc_handle = None
            # 1. Приоритетно запускаем telegram_userbot.py (через NoiraLimai.exe воркер при админ-правах, иначе pythonw)
            if TGBOT_SCRIPT.exists():
                noira_exe = MAIN_APP_DIR / "NoiraLimai.exe"
                is_admin = False
                try:
                    is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
                except Exception:
                    is_admin = False
                if is_admin and noira_exe.exists():
                    cmd = [str(noira_exe), "--noira-worker", str(TGBOT_SCRIPT), "--hidden"]
                else:
                    runner = find_python_runner(prefer_gui=True)
                    cmd = [runner, str(TGBOT_SCRIPT), "--hidden"]
                proc_handle = subprocess.Popen(
                    cmd,
                    cwd=str(TGBOT_DIR),
                    creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    stdin=subprocess.DEVNULL,
                )
            # 2. Иначе скомпилированный PCAssistant.exe
            elif TGBOT_EXE.exists():
                cmd = [str(TGBOT_EXE), "--hidden"]
                proc_handle = subprocess.Popen(
                    cmd,
                    cwd=str(TGBOT_DIR),
                    creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    stdin=subprocess.DEVNULL,
                )
            else:
                return False, f"Файлы бота не найдены в папке {TGBOT_DIR}."

            if proc_handle:
                self._known_pid = proc_handle.pid

            # Сбрасываем кэш
            self._cache_ts = 0.0

            # Ждем запуска
            time.sleep(1.0)
            if self.is_running():
                info = self.get_process_info()
                pid = info["pid"] if info else (proc_handle.pid if proc_handle else "?")
                logger.info(f"Telegram-бот успешно запущен с PID {pid}")
                emit_event("telegram", "SUCCESS", "TelegramBotService", f"Telegram-бот запущен (PID: {pid})")
                return True, f"Telegram-бот успешно запущен в фоновом режиме (PID: {pid})."
            else:
                emit_event("telegram", "ERROR", "TelegramBotService", "Процесс Telegram-бота завершился сразу после запуска")
                return False, "Процесс бота запустился, но завершился. Проверьте журнал userbot.log."

        except Exception as e:
            logger.error(f"Ошибка при запуске Telegram-бота: {e}", exc_info=True)
            return False, f"Ошибка запуска: {e}"

    def stop_bot(self) -> Tuple[bool, str]:
        """Останавливает все запущенные процессы бота."""
        self._user_manually_stopped = True
        try:
            cfg_path = MAIN_APP_DIR / "integrations_config.json"
            if cfg_path.exists():
                cdata = json.loads(cfg_path.read_text(encoding="utf-8"))
                if "telegram_bot" not in cdata:
                    cdata["telegram_bot"] = {}
                cdata["telegram_bot"]["user_stopped"] = True
                cfg_path.write_text(json.dumps(cdata, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

        # 1. Принудительное завершение через taskkill для гарантированного снятия всего дерева PCAssistant.exe
        try:
            subprocess.run(["taskkill.exe", "/F", "/T", "/IM", "PCAssistant.exe"], capture_output=True, timeout=4)
        except Exception:
            pass

        procs = self.find_bot_processes(force=True)
        terminated_count = 0
        for proc in procs:
            try:
                proc.terminate()
                terminated_count += 1
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

        # Ждем завершения
        time.sleep(0.6)
        # Если кто-то еще жив — kill
        for proc in procs:
            try:
                if proc.is_running():
                    proc.kill()
                    terminated_count += 1
            except Exception:
                pass

        self._known_pid = None
        self._cache_ts = 0.0
        self._cache_procs = []
        self._cache_info = None

        logger.info(f"Остановлено {terminated_count} процессов Telegram-бота.")
        return True, f"Telegram-бот успешно остановлен (завершено процессов: {max(1, terminated_count)})."

    def restart_bot(self) -> Tuple[bool, str]:
        """Перезапускает процесс бота."""
        self.stop_bot()
        time.sleep(1.0)
        return self.start_bot()

    # ── Автозагрузка Windows ─────────────────────────────────────────────────

    def is_windows_autostart_enabled(self) -> bool:
        """Проверяет наличие ключа автозагрузки в реестре Windows."""
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_REG_PATH, 0, winreg.KEY_READ) as key:
                val, _ = winreg.QueryValueEx(key, STARTUP_APP_NAME)
                return bool(val)
        except FileNotFoundError:
            return False
        except Exception as e:
            logger.warning(f"Ошибка чтения реестра автозагрузки: {e}")
            return False

    def set_windows_autostart(self, enable: bool) -> Tuple[bool, str]:
        """Включает или выключает автозагрузку Windows."""
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
                if enable:
                    if TGBOT_EXE.exists():
                        cmd = f'"{TGBOT_EXE}" --hidden'
                    else:
                        runner = find_python_runner(prefer_gui=True)
                        cmd = f'"{runner}" "{TGBOT_SCRIPT}" --hidden'

                    winreg.SetValueEx(key, STARTUP_APP_NAME, 0, winreg.REG_SZ, cmd)
                    logger.info(f"Автозагрузка Windows включена: {cmd}")
                    return True, "Автозагрузка Windows успешно включена! Бот будет стартовать вместе с системой."
                else:
                    try:
                        winreg.DeleteValue(key, STARTUP_APP_NAME)
                        logger.info("Автозагрузка Windows удалена из реестра.")
                        return True, "Автозагрузка Windows отключена."
                    except FileNotFoundError:
                        return True, "Автозагрузка уже была отключена."
        except Exception as e:
            logger.error(f"Ошибка настройки автозагрузки Windows: {e}")
            return False, f"Ошибка реестра: {e}"

    # ── Чтение очереди событий DialogBridge ──────────────────────────────────

    def get_recent_events(self, limit: int = 25) -> List[Dict[str, Any]]:
        """Возвращает последние события из dialog_bridge.json (самые свежие первыми)."""
        if not BRIDGE_FILE.exists():
            return []
        try:
            raw = BRIDGE_FILE.read_text(encoding="utf-8")
            data = json.loads(raw)
            if isinstance(data, list):
                # Сортируем или переворачиваем, чтобы новые шли первыми
                return list(reversed(data[-limit:]))
            return []
        except Exception as e:
            logger.warning(f"Ошибка чтения {BRIDGE_FILE}: {e}")
            return []

    def get_new_events(self) -> List[Dict[str, Any]]:
        """Возвращает новые события с момента последней проверки (проверка mtime)."""
        if not BRIDGE_FILE.exists():
            return []
        try:
            mtime = BRIDGE_FILE.stat().st_mtime
            if mtime == getattr(self, "_last_bridge_mtime", 0.0):
                return []
            self._last_bridge_mtime = mtime
            events = self.get_recent_events(limit=50)
            cur_count = len(events)
            if self._last_known_event_count == 0:
                self._last_known_event_count = cur_count
                return []
            if cur_count > self._last_known_event_count:
                diff = cur_count - self._last_known_event_count
                self._last_known_event_count = cur_count
                return events[:diff]
            self._last_known_event_count = cur_count
            return []
        except Exception:
            return []

    def log_executed_command(self, command: str, details: dict = None, status: str = "completed"):
        """Записывает выполненную команду в журнал dialog_bridge.json."""
        entry = {
            "timestamp": datetime.now().isoformat(),
            "source": "telegram",
            "command": command,
            "details": details or {},
            "status": status,
        }
        queue = []
        if BRIDGE_FILE.exists():
            try:
                queue = json.loads(BRIDGE_FILE.read_text(encoding="utf-8"))
            except Exception:
                queue = []
        queue.append(entry)
        if len(queue) > 100:
            queue = queue[-100:]
        try:
            BRIDGE_FILE.write_text(json.dumps(queue, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def clear_events_log(self) -> bool:
        """Очищает файл очереди dialog_bridge.json."""
        try:
            BRIDGE_FILE.write_text("[]", encoding="utf-8")
            self._last_known_event_count = 0
            return True
        except Exception as e:
            logger.error(f"Не удалось очистить {BRIDGE_FILE}: {e}")
            return False

    def get_activity_log(self, limit: int = 30, category: Optional[str] = None) -> List[Dict[str, Any]]:
        """Возвращает последние события из telegram_activity.json (или fallback из dialog_bridge.json)."""
        if TG_ACTIVITY_JSON.exists():
            try:
                raw = TG_ACTIVITY_JSON.read_text(encoding="utf-8").strip()
                if raw:
                    data = json.loads(raw)
                    if isinstance(data, list) and data:
                        if category and category.strip().lower() not in ("all", "все", ""):
                            cat = category.strip().lower()
                            data = [e for e in data if e.get("category") == cat]
                        return list(reversed(data[-limit:]))
            except Exception:
                pass
        # Fallback to dialog_bridge.json
        events = self.get_recent_events(limit=limit)
        normalized = []
        for e in events:
            raw_ts = e.get("timestamp", "")
            t_str = raw_ts.split("T")[-1][:8] if "T" in raw_ts else raw_ts[:8]
            normalized.append({
                "id": str(time.time()),
                "time": t_str,
                "datetime": raw_ts,
                "category": "command",
                "title": f"Команда: {e.get('command', '')}",
                "details": str(e.get("details", "")),
                "user": "Telegram",
                "status": "success" if e.get("status") == "completed" else "info"
            })
        return normalized

    def clear_activity_log(self) -> bool:
        """Очищает журнал активности Telegram-бота."""
        try:
            TG_ACTIVITY_JSON.write_text("[]", encoding="utf-8")
            if TG_ACTIVITY_LOG.exists():
                TG_ACTIVITY_LOG.write_text(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] Журнал активности Telegram-бота очищен пользователем.\n", encoding="utf-8")
            self.clear_events_log()
            return True
        except Exception:
            return False

    def get_activity_log_path(self) -> Path:
        """Возвращает абсолютный путь к telegram_activity.log."""
        return TG_ACTIVITY_LOG

    # ── Справка и пароль ─────────────────────────────────────────────────────

    def get_master_password(self) -> str:
        """Возвращает актуальный мастер-пароль подтверждения прав."""
        if BOT_CONFIG_FILE.exists():
            try:
                data = json.loads(BOT_CONFIG_FILE.read_text(encoding="utf-8"))
                pw = data.get("master_password")
                if pw and isinstance(pw, str) and pw.strip():
                    return pw.strip()
            except Exception:
                pass
        return MASTER_PASSWORD

    def set_master_password(self, new_pw: str) -> Tuple[bool, str]:
        """Устанавливает и сохраняет новый мастер-пароль."""
        clean = (new_pw or "").strip()
        if not clean:
            return False, "Пароль не может быть пустым."
        if len(clean) < 4:
            return False, "Пароль должен содержать не менее 4 символов."
        if " " in clean:
            return False, "Пароль не должен содержать пробелы."

        try:
            # 1. Сохраняем в bot_config.json в папке tgbotforpc
            BOT_CONFIG_FILE.write_text(
                json.dumps({"master_password": clean}, ensure_ascii=False, indent=2),
                encoding="utf-8"
            )
            # 2. Отзываем все старые сессии (требует ввода нового пароля в Telegram)
            try:
                AUTH_USERS_FILE.write_text(json.dumps({"users": []}, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception:
                pass
            # 3. Сохраняем в integrations_config.json
            cfg_path = MAIN_APP_DIR / "integrations_config.json"
            if cfg_path.exists():
                try:
                    cfg_data = json.loads(cfg_path.read_text(encoding="utf-8"))
                    if "telegram_bot" in cfg_data:
                        cfg_data["telegram_bot"]["master_password"] = clean
                        cfg_path.write_text(json.dumps(cfg_data, ensure_ascii=False, indent=2), encoding="utf-8")
                except Exception:
                    pass

            logger.info(f"Мастер-пароль Telegram-бота успешно обновлен на '{clean}'")
            return True, f"Мастер-пароль успешно изменен на «{clean}»."
        except Exception as e:
            logger.error(f"Ошибка сохранения мастер-пароля: {e}")
            return False, f"Ошибка сохранения: {e}"

    def get_command_categories(self) -> Dict[str, List[Tuple[str, str, str]]]:
        """Возвращает структурированный каталог команд для UI."""
        return COMMAND_CATEGORIES


# Глобальный синглтон сервиса бота
global_tg_bot_service = TelegramBotService()
