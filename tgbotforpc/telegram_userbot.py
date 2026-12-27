"""
telegram_userbot.py — Telegram Userbot для полноценного управления ПК
======================================================================
Версия 4.5 (Standalone Console Application & Autostart Edition)

Особенности:
- Отдельное консольное приложение ("голая консоль" без графических окон).
- Поддержка пассивного фонового режима без активного окна консоли (--hidden).
- Встроенное управление автозагрузкой Windows (реестр Run + папка Startup).
- Управление автозагрузкой прямо из Telegram («Включи автозагрузку» / «Выключи автозагрузку»).
- Более 30 системных команд управления Windows (звук, медиа, монитор, файлы,
  питание, буфер обмена, окна, приложения, сеть, процессы, терминал CMD).
- Встроенный публичный ID официального клиента Telegram Desktop (2040) —
  пользователю не нужно регистрировать api_id на my.telegram.org.
- Двусторонняя авторизация: ввод мастер-пароля в чате Telegram (с автоудалением)
  или скрытый ввод прямо в окно PowerShell / консоли сервера.
- Интеграционный класс-мост DialogBridge для подключения любого внешнего ИИ-ассистента,
  голосового помощника или Desktop GUI.
"""

import asyncio
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
import winreg
from datetime import datetime
from pathlib import Path

# ─────────────────────────────────────────────────────────────────────────────
#  ФИКСАЦИЯ РАБОЧЕЙ ДИРЕКТОРИИ (Для работы в .exe и автозагрузке)
# ─────────────────────────────────────────────────────────────────────────────

BASE_DIR = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent.resolve()
PROJECT_ROOT = BASE_DIR.parent
for _p in (str(PROJECT_ROOT), str(BASE_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
try:
    os.chdir(BASE_DIR)
except Exception:
    pass

from shared import read_env_var
from shared.logging_utils import create_rotating_handler, setup_background_stdio
from shared.process_utils import run_command_no_shell

_HAS_REAL_CONSOLE = (sys.stdout is not None)

# Защита потоков ввода-вывода при фоновом запуске без консоли (pythonw/.exe) с ротируемым логом
setup_background_stdio(BASE_DIR / "userbot_stdio.log", max_bytes=5 * 1024 * 1024, backup_count=3)

# Флаг фонового запуска
IS_BACKGROUND = False

# ─────────────────────────────────────────────────────────────────────────────
#  1. ЖЕСТКО ЗАДАННАЯ КОНФИГУРАЦИЯ
# ─────────────────────────────────────────────────────────────────────────────

_raw_tg_api_id   = read_env_var("TELEGRAM_API_ID", "").strip()
TELEGRAM_API_ID   = int(_raw_tg_api_id) if _raw_tg_api_id.isdigit() else 0
TELEGRAM_API_HASH = read_env_var("TELEGRAM_API_HASH", "").strip()
SESSION_NAME      = "assistant_session"

MASTER_PASSWORD_DEFAULT = ""
BOT_CONFIG_FILE     = BASE_DIR / "bot_config.json"
CONTROL_BRIDGE_FILE = BASE_DIR / "control_bridge.json"
AUTH_USERS_FILE     = BASE_DIR / "authorized_users.json"
BRIDGE_FILE         = BASE_DIR / "dialog_bridge.json"
TG_INCOMING_FILE    = BASE_DIR / "tg_incoming.json"
TG_RESPONSES_FILE   = BASE_DIR / "tg_responses.json"

def get_current_master_password() -> str:
    """Динамически считывает актуальный мастер-пароль из bot_config.json."""
    if BOT_CONFIG_FILE.exists():
        try:
            cfg = json.loads(BOT_CONFIG_FILE.read_text(encoding="utf-8"))
            pw = cfg.get("master_password")
            if pw and isinstance(pw, str) and pw.strip():
                return pw.strip()
        except Exception:
            pass
    return MASTER_PASSWORD_DEFAULT

MASTER_PASSWORD = get_current_master_password()

DEVICE_MODEL      = "PC-Assistant"
SYSTEM_VERSION    = "4.16.30-vxCUSTOM"
APP_VERSION       = "4.16.30"
LANG_CODE         = "ru"

# Триггеры активации в групповых чатах (без голого "@"!)
GROUP_TRIGGERS = [
    "ноира,", "ноира ", "ноиралимай,", "ноиралимай ",
    "noira,", "noira ", "noiralimai,", "noiralimai ",
    "бот,", "бот ", "помощник,", "помощник ",
    "/bot ", "/bot", "!бот ", "!бот"
]

# Рабочие директории
DOWNLOADS_DIR     = Path.home() / "Downloads"
DESKTOP_DIR       = Path.home() / "Desktop"

# Ключ автозагрузки в реестре Windows
STARTUP_REG_PATH  = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_APP_NAME  = "PCAssistant"

# ─────────────────────────────────────────────────────────────────────────────
#  2. ЛОГИРОВАНИЕ
# ─────────────────────────────────────────────────────────────────────────────

import logging

_tg_log_handlers = [
    create_rotating_handler(
        BASE_DIR / "userbot.log",
        max_bytes=5 * 1024 * 1024,
        backup_count=3,
        fmt="%(asctime)s | %(levelname)s | %(message)s",
    )
]
if _HAS_REAL_CONSOLE and sys.stdout and not getattr(sys.stdout, "closed", False):
    _tg_log_handlers.append(logging.StreamHandler(sys.stdout))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=_tg_log_handlers,
)
log = logging.getLogger("userbot")
try:
    from shared.activity_logger import global_tg_activity_logger
except ImportError:
    from activity_logger import global_tg_activity_logger

# ─────────────────────────────────────────────────────────────────────────────
#  3. ИМПОРТЫ СИСТЕМНЫХ БИБЛИОТЕК
# ─────────────────────────────────────────────────────────────────────────────

try:
    from telethon import TelegramClient, events
except ImportError:
    log.critical("❌ Telethon не установлен. Запустите: pip install telethon")
    sys.exit(1)

try:
    import psutil
    PSUTIL_OK = True
except ImportError:
    log.warning("⚠️  psutil не установлен — мониторинг ПК ограничен.")
    PSUTIL_OK = False

try:
    from PIL import ImageGrab
    PIL_OK = True
except ImportError:
    log.warning("⚠️  Pillow не установлен — скриншоты недоступны.")
    PIL_OK = False

try:
    import pygetwindow as gw
    PYGETWINDOW_OK = True
except ImportError:
    PYGETWINDOW_OK = False

try:
    import wmi as wmi_module
    WMI_OK = True
except ImportError:
    WMI_OK = False

import ctypes

# Win32 Virtual Key Constants
VK_VOLUME_MUTE      = 0xAD
VK_VOLUME_DOWN      = 0xAE
VK_VOLUME_UP        = 0xAF
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_STOP       = 0xB2
VK_MEDIA_PLAY_PAUSE = 0xB3
VK_LWIN             = 0x5B
VK_D                = 0x44
VK_MENU             = 0x12  # Alt
VK_F4               = 0x73  # F4
KEYEVENTF_KEYUP     = 0x0002

HWND_BROADCAST      = 0xFFFF
WM_SYSCOMMAND       = 0x0112
SC_MONITORPOWER     = 0xF170

# ─────────────────────────────────────────────────────────────────────────────
#  4. УПРАВЛЕНИЕ АВТОЗАГРУЗКОЙ WINDOWS И ОКНОМ КОНСОЛИ
# ─────────────────────────────────────────────────────────────────────────────

def hide_console_window():
    """Скрывает окно консоли Windows (пассивный фоновый режим)."""
    try:
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 0)  # 0 = SW_HIDE
    except Exception as e:
        log.warning(f"Не удалось скрыть окно консоли: {e}")


def get_startup_command() -> str:
    """Формирует команду запуска приложения для автозагрузки."""
    if getattr(sys, "frozen", False):
        exe_path = Path(sys.executable).resolve()
        return f'"{exe_path}" --hidden'
    else:
        python_exe = Path(sys.executable).resolve()
        pythonw = python_exe.parent / "pythonw.exe"
        runner = pythonw if pythonw.exists() else python_exe
        script_path = Path(__file__).resolve()
        return f'"{runner}" "{script_path}" --hidden'


def is_startup_enabled() -> bool:
    """Проверяет, включено ли приложение в автозагрузку Windows."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_REG_PATH, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, STARTUP_APP_NAME)
            return True
    except FileNotFoundError:
        return False
    except Exception:
        return False


def set_startup(enable: bool = True) -> str:
    """Включает или отключает автозагрузку Windows."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
            if enable:
                cmd = get_startup_command()
                winreg.SetValueEx(key, STARTUP_APP_NAME, 0, winreg.REG_SZ, cmd)
                log.info(f"Автозагрузка Windows включена: {cmd}")
                return f"✅ Автозагрузка ПК включена!\nКоманда:\n`{cmd}`\nБот будет автоматически запускаться в фоновом режиме при старте Windows."
            else:
                try:
                    winreg.DeleteValue(key, STARTUP_APP_NAME)
                    log.info("Автозагрузка Windows отключена.")
                    return "✅ Автозагрузка отключена (запись удалена из реестра Windows)."
                except FileNotFoundError:
                    return "ℹ️ Автозагрузка уже была отключена."
    except Exception as e:
        return f"❌ Ошибка настройки автозагрузки: {e}"

# ─────────────────────────────────────────────────────────────────────────────
#  5. СЛОВАРЬ СИНОНИМОВ ПРОГРАММ ДЛЯ БЫСТРОГО ЗАПУСКА / ЗАКРЫТИЯ
# ─────────────────────────────────────────────────────────────────────────────

APP_ALIASES: dict[str, str] = {
    # Браузеры
    "хром": "chrome.exe", "chrome": "chrome.exe", "google chrome": "chrome.exe",
    "яндекс": "browser.exe", "yandex": "browser.exe",
    "edge": "msedge.exe", "эдж": "msedge.exe", "microsoft edge": "msedge.exe",
    "firefox": "firefox.exe", "файрфокс": "firefox.exe", "огнелис": "firefox.exe",
    "opera": "opera.exe", "опера": "opera.exe",
    "opera gx": "opera.exe", "опера гх": "opera.exe",
    "brave": "brave.exe", "брейв": "brave.exe",

    # Мессенджеры и соцсети
    "telegram": "Telegram.exe", "телеграм": "Telegram.exe", "телега": "Telegram.exe",
    "discord": "Discord.exe", "дискорд": "Discord.exe",
    "whatsapp": "WhatsApp.exe", "вотсап": "WhatsApp.exe",
    "viber": "Viber.exe", "вайбер": "Viber.exe",
    "skype": "Skype.exe", "скайп": "Skype.exe",

    # Офис, код и редакторы
    "блокнот": "notepad.exe", "notepad": "notepad.exe",
    "word": "WINWORD.EXE", "ворд": "WINWORD.EXE",
    "excel": "EXCEL.EXE", "эксель": "EXCEL.EXE",
    "powerpoint": "POWERPNT.EXE", "презентация": "POWERPNT.EXE",
    "vscode": "Code.exe", "vs code": "Code.exe", "код": "Code.exe",
    "sublime": "sublime_text.exe",

    # Игры и игровые платформы
    "steam": "steam.exe", "стим": "steam.exe",
    "дота": "dota2.exe", "дота 2": "dota2.exe", "dota": "dota2.exe", "dota 2": "dota2.exe",
    "кс": "cs2.exe", "кс2": "cs2.exe", "cs": "cs2.exe", "cs2": "cs2.exe", "csgo": "cs2.exe",
    "epic": "EpicGamesLauncher.exe", "epic games": "EpicGamesLauncher.exe", "эпик": "EpicGamesLauncher.exe",
    "майнкрафт": "MinecraftLauncher.exe", "minecraft": "MinecraftLauncher.exe",
    "battlenet": "Battle.net.exe", "battle.net": "Battle.net.exe",

    # Медиа
    "spotify": "Spotify.exe", "спотифай": "Spotify.exe",
    "vlc": "vlc.exe", "влц": "vlc.exe",
    "aimp": "AIMP.exe", "аимп": "AIMP.exe",

    # Системные утилиты
    "проводник": "explorer.exe", "explorer": "explorer.exe",
    "диспетчер": "taskmgr.exe", "taskmgr": "taskmgr.exe", "диспетчер задач": "taskmgr.exe",
    "paint": "mspaint.exe", "пейнт": "mspaint.exe",
    "калькулятор": "calc.exe", "calc": "calc.exe",
    "cmd": "cmd.exe", "терминал": "cmd.exe", "командная строка": "cmd.exe",
    "powershell": "powershell.exe", "павершелл": "powershell.exe",
    "панель управления": "control.exe", "control": "control.exe",
    "настройки": "ms-settings:", "параметры": "ms-settings:",
}

# ─────────────────────────────────────────────────────────────────────────────
#  6. МОСТ В «ДИАЛОГ» ПОМОЩНИКА (DialogBridge)
# ─────────────────────────────────────────────────────────────────────────────

# BRIDGE_FILE = BASE_DIR / "dialog_bridge.json" (определен в начале файла)

class DialogBridge:
    """
    Класс-мост между Telegram Userbot и внешним модулем «Диалог» ПК-помощника.
    Позволяет стороннему GUI/ИИ подписываться на поток команд или читать очередь из JSON.
    """
    _callback = None

    @classmethod
    def set_callback(cls, fn):
        """Устанавливает синхронный или асинхронный callback для внешнего помощника."""
        cls._callback = fn

    @classmethod
    def send_command(cls, command: str, details: dict | None = None, status: str = "completed") -> dict:
        """
        Записывает событие в dialog_bridge.json и уведомляет зарегистрированный callback.
        """
        entry = {
            "timestamp": datetime.now().isoformat(),
            "source": "telegram",
            "command": command,
            "details": details or {},
            "status": status,
        }

        queue: list = []
        if BRIDGE_FILE.exists():
            try:
                queue = json.loads(BRIDGE_FILE.read_text(encoding="utf-8"))
            except Exception:
                queue = []

        queue.append(entry)
        # Ограничиваем историю файла последними 100 записями
        if len(queue) > 100:
            queue = queue[-100:]

        try:
            BRIDGE_FILE.write_text(json.dumps(queue, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as e:
            log.warning(f"Не удалось записать в {BRIDGE_FILE}: {e}")

        if cls._callback:
            try:
                if asyncio.iscoroutinefunction(cls._callback):
                    asyncio.create_task(cls._callback(entry))
                else:
                    cls._callback(entry)
            except Exception as e:
                log.error(f"Ошибка вызова callback DialogBridge: {e}")

        return entry

# ─────────────────────────────────────────────────────────────────────────────
#  7. СИСТЕМНЫЕ ФУНКЦИИ УПРАВЛЕНИЯ ПК
# ─────────────────────────────────────────────────────────────────────────────

def send_vk_key(vk_code: int):
    """Эмулирует нажатие и отпускание виртуальной клавиши Windows."""
    ctypes.windll.user32.keybd_event(vk_code, 0, 0, 0)
    ctypes.windll.user32.keybd_event(vk_code, 0, KEYEVENTF_KEYUP, 0)


def volume_change(direction: str, steps: int = 5) -> str:
    """Регулировка громкости: 'up' (громче) или 'down' (тише)."""
    vk = VK_VOLUME_UP if direction == "up" else VK_VOLUME_DOWN
    for _ in range(steps):
        send_vk_key(vk)
        time.sleep(0.02)
    DialogBridge.send_command(f"volume_{direction}", {"steps": steps})
    return f"🔊 Громкость {'увеличена' if direction == 'up' else 'уменьшена'} (+/- {steps * 2}%)."


def volume_mute() -> str:
    """Переключение звука (Mute / Unmute)."""
    send_vk_key(VK_VOLUME_MUTE)
    DialogBridge.send_command("volume_mute")
    return "🔇 Режим звука переключен (Вкл/Выкл)."


def media_control(action: str) -> str:
    """Управление медиаплеером / браузером (play_pause, next, prev, stop)."""
    actions = {
        "play_pause": (VK_MEDIA_PLAY_PAUSE, "⏯️ Воспроизведение / Пауза"),
        "next": (VK_MEDIA_NEXT_TRACK, "⏭️ Следующий трек"),
        "prev": (VK_MEDIA_PREV_TRACK, "⏮️ Предыдущий трек"),
        "stop": (VK_MEDIA_STOP, "⏹️ Воспроизведение остановлено"),
    }
    vk, desc = actions.get(action, (VK_MEDIA_PLAY_PAUSE, "Медиа действие"))
    send_vk_key(vk)
    DialogBridge.send_command(f"media_{action}")
    return desc


def turn_off_screen() -> str:
    """Гасит мониторы до первого движения мыши / нажатия клавиши."""
    try:
        ctypes.windll.user32.SendMessageW(HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER, 2)
        DialogBridge.send_command("screen_off")
        return "🌑 Экран выключен (переведен в режим ожидания)."
    except Exception as e:
        return f"❌ Ошибка выключения экрана: {e}"


def minimize_all_windows() -> str:
    """Сворачивает все открытые окна (Win+D)."""
    try:
        ctypes.windll.user32.keybd_event(VK_LWIN, 0, 0, 0)
        ctypes.windll.user32.keybd_event(VK_D, 0, 0, 0)
        ctypes.windll.user32.keybd_event(VK_D, 0, KEYEVENTF_KEYUP, 0)
        ctypes.windll.user32.keybd_event(VK_LWIN, 0, KEYEVENTF_KEYUP, 0)
        DialogBridge.send_command("minimize_all")
        return "🖥️ Все окна свернуты. Показан рабочий стол."
    except Exception as e:
        return f"❌ Ошибка свертывания окон: {e}"


def close_active_window() -> str:
    """Закрывает активное окно комбинацией Alt+F4."""
    try:
        ctypes.windll.user32.keybd_event(VK_MENU, 0, 0, 0)
        ctypes.windll.user32.keybd_event(VK_F4, 0, 0, 0)
        ctypes.windll.user32.keybd_event(VK_F4, 0, KEYEVENTF_KEYUP, 0)
        ctypes.windll.user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
        DialogBridge.send_command("close_active_window")
        return "❎ Активное окно закрыто (Alt+F4)."
    except Exception as e:
        return f"❌ Ошибка: {e}"


def empty_recycle_bin() -> str:
    """Очищает корзину Windows без всплывающих диалоговых окон."""
    try:
        res = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 7)
        DialogBridge.send_command("empty_recycle_bin", {"result_code": res})
        return "🗑️ Корзина Windows успешно очищена."
    except Exception as e:
        return f"❌ Ошибка очистки корзины: {e}"


def get_clipboard() -> str:
    """Считывает текстовое содержимое буфера обмена ПК."""
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Get-Clipboard"],
            capture_output=True, text=True, timeout=5, encoding="utf-8", errors="replace",
        )
        content = res.stdout.strip()
        if not content:
            return "📋 Буфер обмена ПК пуст."
        if len(content) > 3000:
            content = content[:3000] + "\n... [текст обрезан]"
        return f"📋 *Содержимое буфера обмена ПК:*\n```\n{content}\n```"
    except Exception as e:
        return f"❌ Ошибка чтения буфера обмена: {e}"


def set_clipboard(text: str) -> str:
    """Помещает переданный текст в буфер обмена ПК."""
    if not text:
        return "❓ Укажите текст для копирования. Пример: `Скопируй Привет мир`"
    try:
        proc = subprocess.Popen(
            ["powershell", "-NoProfile", "-Command", "$input | Set-Clipboard"],
            stdin=subprocess.PIPE, text=True, encoding="utf-8",
        )
        proc.communicate(input=text, timeout=5)
        DialogBridge.send_command("set_clipboard", {"length": len(text)})
        return f"✅ Текст скопирован в буфер обмена ПК ({len(text)} симв.):\n`{text[:150]}`"
    except Exception as e:
        return f"❌ Ошибка записи в буфер обмена: {e}"


def show_screen_message(msg_text: str, title: str = "Telegram Assistant"):
    """Отображает всплывающее системное окно MessageBox на экране ПК."""
    if not msg_text:
        return "❓ Введите текст сообщения. Пример: `Сообщение на экран: Пора обедать!`"

    def _worker():
        try:
            ctypes.windll.user32.MessageBoxW(0, msg_text, title, 0x40 | 0x10000)
        except Exception as err:
            log.warning(f"MessageBox error: {err}")

    threading.Thread(target=_worker, daemon=True).start()
    DialogBridge.send_command("show_message", {"message": msg_text})
    return f"📢 Сообщение выведено на экран монитора:\n«{msg_text}»"


def open_url_or_search(query: str, is_search: bool = False) -> str:
    """Открывает URL в браузере или выполняет поиск в Google."""
    if not query:
        return "❓ Укажите ссылку или поисковый запрос."
    try:
        if is_search:
            url = f"https://www.google.com/search?q={urllib.parse.quote(query)}"
            webbrowser.open(url)
            DialogBridge.send_command("web_search", {"query": query})
            return f"🔍 Поисковый запрос открыт в браузере: «{query}»"
        else:
            url = query.strip()
            if not url.startswith("http://") and not url.startswith("https://"):
                url = "https://" + url
            webbrowser.open(url)
            DialogBridge.send_command("open_url", {"url": url})
            return f"🌐 Ссылка открыта в браузере:\n{url}"
    except Exception as e:
        return f"❌ Ошибка открытия в браузере: {e}"


def get_disk_info() -> str:
    """Возвращает информацию о дисках, свободном и занятом месте."""
    if not PSUTIL_OK:
        return "❌ psutil не установлен."
    lines = ["💾 *Накопители и дисковое пространство:*\n"]
    for part in psutil.disk_partitions(all=False):
        if "cdrom" in part.opts or part.fstype == "":
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
            total_gb = usage.total / (1024**3)
            free_gb = usage.free / (1024**3)
            used_gb = usage.used / (1024**3)
            percent_free = 100.0 - usage.percent
            lines.append(
                f"• Диск `{part.device}` ({part.fstype}): {used_gb:.1f} / {total_gb:.1f} ГБ "
                f"(свободно: *{free_gb:.1f} ГБ* | {percent_free:.0f}%)"
            )
        except PermissionError:
            continue
    return "\n".join(lines)


def get_network_info() -> str:
    """Возвращает имя ПК, локальный и внешний IP адреса."""
    hostname = socket.gethostname()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        local_ip = s.getsockname()[0]
        s.close()
    except Exception:
        local_ip = "127.0.0.1"

    external_ip = "не удалось определить"
    try:
        req = urllib.request.Request("https://api.ipify.org", headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=3) as resp:
            external_ip = resp.read().decode("utf-8").strip()
    except Exception:
        pass

    return (
        f"🌐 *Сетевые параметры ПК:*\n"
        f"• Имя компьютера: `{hostname}`\n"
        f"• Локальный IP: `{local_ip}`\n"
        f"• Внешний (публичный) IP: `{external_ip}`"
    )


def get_battery_info() -> str:
    """Возвращает состояние аккумулятора (для ноутбуков)."""
    if not PSUTIL_OK or not hasattr(psutil, "sensors_battery"):
        return "🔋 Данные о батарее недоступны на этой системе."
    batt = psutil.sensors_battery()
    if batt is None:
        return "🔌 ПК подключен к стационарной электросети (аккумулятор не обнаружен)."
    status = "⚡ Заряжается от сети" if batt.power_plugged else "🔋 Работает от батареи"
    time_left = ""
    if batt.secsleft > 0 and not batt.power_plugged:
        time_left = f"\n• Осталось: ~{batt.secsleft // 60} мин."
    return f"🔋 *Статус питания:*\n• {status}\n• Заряд: *{batt.percent}%*{time_left}"


def get_top_processes(sort_by: str = "cpu", count: int = 7) -> str:
    """Возвращает топ процессов по потреблению CPU или ОЗУ."""
    if not PSUTIL_OK:
        return "❌ psutil не установлен."
    procs = []
    for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_info"]):
        try:
            procs.append(p.info)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass

    if sort_by == "cpu":
        procs.sort(key=lambda x: x.get("cpu_percent") or 0.0, reverse=True)
        title = "Топ процессов по загрузке CPU"
    else:
        procs.sort(key=lambda x: (x.get("memory_info").rss if x.get("memory_info") else 0), reverse=True)
        title = "Топ процессов по потреблению RAM"

    lines = [f"📊 *{title}:*\n"]
    for i, p in enumerate(procs[:count], 1):
        name = p.get("name") or "unknown"
        pid = p.get("pid")
        cpu = p.get("cpu_percent") or 0.0
        mem_mb = (p.get("memory_info").rss / (1024**2)) if p.get("memory_info") else 0.0
        lines.append(f"{i}. `{name}` (PID: `{pid}`) — CPU: {cpu:.1f}% | RAM: {mem_mb:.1f} MB")
    return "\n".join(lines)


def kill_pid(pid: int) -> str:
    """Принудительно завершает процесс по указанному PID."""
    if not PSUTIL_OK:
        return "❌ psutil не установлен."
    try:
        p = psutil.Process(pid)
        p_name = p.name()
        p.terminate()
        DialogBridge.send_command("kill_pid", {"pid": pid, "name": p_name})
        return f"✅ Процесс `{p_name}` (PID: {pid}) успешно завершен."
    except psutil.NoSuchProcess:
        return f"❓ Процесс с PID {pid} не существует."
    except psutil.AccessDenied:
        return f"⛔ Отказано в доступе для завершения PID {pid} (требуются права Администратора)."
    except Exception as e:
        return f"❌ Ошибка завершения PID {pid}: {e}"


def run_shell_command(cmd_text: str) -> str:
    """Выполняет консольную команду Windows списком аргументов без shell=True."""
    if not cmd_text:
        return "❓ Укажите команду для выполнения. Пример: `cmd: ipconfig`"
    try:
        res = run_command_no_shell(cmd_text, timeout=20, errors="replace")
        out = (res.stdout or "").strip()
        err = (res.stderr or "").strip()
        output = out if out else (err if err else "[Команда выполнена успешно без вывода]")
        if len(output) > 3500:
            output = output[:3500] + "\n... [вывод обрезан лимитом Telegram]"
        DialogBridge.send_command("cmd_run", {"cmd": cmd_text, "returncode": res.returncode})
        return f"💻 *Команда:* `{cmd_text}`\n```\n{output}\n```"
    except subprocess.TimeoutExpired:
        return f"⚠️ Превышен таймаут выполнения команды (20 секунд)."
    except Exception as e:
        return f"❌ Ошибка вызова shell: {e}"


def list_files_in_dir(target_path_str: str = "") -> str:
    """Выводит список файлов в указанной директории (по умолчанию Downloads)."""
    target = target_path_str.strip()
    if not target or target.lower() in ("загрузки", "downloads"):
        folder = DOWNLOADS_DIR
    elif target.lower() in ("рабочий стол", "desktop"):
        folder = DESKTOP_DIR
    else:
        folder = Path(target)

    if not folder.exists() or not folder.is_dir():
        return f"❓ Папка не найдена: `{folder}`"

    try:
        items = list(folder.iterdir())
        files = [f for f in items if f.is_file()]
        dirs = [d for d in items if d.is_dir()]
        files.sort(key=lambda x: x.stat().st_mtime, reverse=True)

        lines = [f"📂 *Файлы в директории:* `{folder}`\n(Папок: {len(dirs)}, файлов: {len(files)})\n"]
        for i, f in enumerate(files[:15], 1):
            size_mb = f.stat().st_size / (1024**2)
            mod_time = datetime.fromtimestamp(f.stat().st_mtime).strftime("%d.%m %H:%M")
            lines.append(f"{i}. `{f.name}` ({size_mb:.2f} MB, {mod_time})")

        if len(files) > 15:
            lines.append(f"\n... и ещё {len(files) - 15} файлов.")
        return "\n".join(lines)
    except Exception as e:
        return f"❌ Ошибка чтения директории: {e}"


def get_open_windows() -> list[str]:
    """Возвращает список видимых пользовательских окон."""
    windows: list[str] = []
    if PYGETWINDOW_OK:
        try:
            for w in gw.getAllWindows():
                if w.title and w.title.strip() and w.visible:
                    windows.append(w.title.strip())
        except Exception:
            pass
    if not windows:
        try:
            WNDENUMPROC = ctypes.WINFUNCTYPE(
                ctypes.c_bool, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)
            )
            def _cb(hwnd, _):
                if ctypes.windll.user32.IsWindowVisible(hwnd):
                    buf = ctypes.create_unicode_buffer(512)
                    ctypes.windll.user32.GetWindowTextW(hwnd, buf, 512)
                    t = buf.value.strip()
                    if t:
                        windows.append(t)
                return True
            ctypes.windll.user32.EnumWindows(WNDENUMPROC(_cb), 0)
        except Exception:
            pass

    skip = {"", "Program Manager", "Windows Input Experience", "Microsoft Text Input Application"}
    seen: set[str] = set()
    result = []
    for w in windows:
        if w not in seen and w not in skip:
            seen.add(w)
            result.append(w)
    return result[:20]


def get_pc_status() -> str:
    """Собирает полный статус ПК: CPU, RAM, GPU, температура и открытые окна."""
    lines = [f"🖥️ *Статус ПК* | {datetime.now().strftime('%H:%M:%S')}\n"]

    if PSUTIL_OK:
        cpu = psutil.cpu_percent(interval=0.5)
        ram = psutil.virtual_memory()
        freq = psutil.cpu_freq()
        freq_s = f" @ {freq.current:.0f} MHz" if freq else ""
        lines.append(f"🔲 CPU: *{cpu:.1f}%*{freq_s}")
        lines.append(f"💾 RAM: *{ram.used/1024**3:.1f} / {ram.total/1024**3:.1f} ГБ* ({ram.percent:.0f}%)")
    else:
        lines.append("🔲 CPU/RAM: psutil недоступен")

    # WMI CPU температура
    cpu_t = "н/д"
    if WMI_OK:
        try:
            c = wmi_module.WMI(namespace=r"root\wmi")
            sensors = c.MSAcpi_ThermalZoneTemperature()
            if sensors:
                cpu_t = f"{max(s.CurrentTemperature/10.0 - 273.15 for s in sensors):.0f}°C"
        except Exception:
            pass
    lines.append(f"🌡️ Температура CPU: {cpu_t}")

    # GPU через nvidia-smi
    try:
        r = subprocess.run(
            ["nvidia-smi", "--query-gpu=temperature.gpu,utilization.gpu,name",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5,
        )
        if r.returncode == 0 and r.stdout.strip():
            p = [x.strip() for x in r.stdout.strip().split(",")]
            if len(p) >= 3:
                lines.append(f"🎮 GPU ({p[2]}): *{p[0]}°C*, нагрузка *{p[1]}%*")
            else:
                lines.append("🎮 GPU: данные получены")
        else:
            lines.append("🎮 GPU: дискретная NVIDIA не обнаружена")
    except FileNotFoundError:
        lines.append("🎮 GPU: nvidia-smi не найден (встроенная графика)")
    except Exception as e:
        lines.append(f"🎮 GPU: ошибка ({e})")

    # Активные окна
    wins = get_open_windows()
    if wins:
        lines.append(f"\n📂 *Открытые окна* ({len(wins)}):")
        for i, w in enumerate(wins[:12], 1):
            lines.append(f"  {i}. {w}")
        if len(wins) > 12:
            lines.append(f"  ... и ещё {len(wins) - 12}")
    else:
        lines.append("\n📂 Открытые окна: список пуст")

    DialogBridge.send_command("pc_status")
    return "\n".join(lines)


async def take_screenshot(client, chat_id: int) -> str:
    """Делает скриншот и отправляет его в чат Telegram."""
    if not PIL_OK:
        return "❌ Pillow не установлен (pip install pillow)."
    try:
        img = ImageGrab.grab()
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        fname = f"screenshot_{ts}.png"
        img.save(fname)

        caption = f"📸 Скриншот от {datetime.now().strftime('%H:%M:%S')}"
        if PYGETWINDOW_OK:
            try:
                aw = gw.getActiveWindow()
                if aw and aw.title:
                    caption += f"\n🪟 Активное окно: {aw.title}"
            except Exception:
                pass

        await client.send_file(chat_id, fname, caption=caption)
        os.remove(fname)
        DialogBridge.send_command("screenshot")
        return ""
    except Exception as e:
        return f"❌ Ошибка создания скриншота: {e}"


def lock_pc() -> str:
    """Блокирует рабочую станцию (Win+L)."""
    try:
        ctypes.windll.user32.LockWorkStation()
        DialogBridge.send_command("lock_pc")
        return "🔐 Компьютер заблокирован (Win+L)."
    except Exception as e:
        return f"❌ Ошибка блокировки: {e}"


def sleep_pc() -> str:
    """Переводит компьютер в спящий режим (Sleep)."""
    try:
        subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
        DialogBridge.send_command("sleep_pc")
        return "🌙 Компьютер переводится в спящий режим..."
    except Exception as e:
        return f"❌ Ошибка перехода в сон: {e}"


def shutdown_pc() -> str:
    """Запускает таймер выключения ПК на 30 секунд."""
    try:
        subprocess.run(["shutdown", "/s", "/t", "30"], check=True)
        DialogBridge.send_command("shutdown_pc")
        return "⚠️ ПК выключится через 30 секунд! Напишите «Отмена» для прерывания."
    except Exception as e:
        return f"❌ Ошибка команды выключения: {e}"


def restart_pc() -> str:
    """Запускает таймер перезагрузки ПК на 30 секунд."""
    try:
        subprocess.run(["shutdown", "/r", "/t", "30"], check=True)
        DialogBridge.send_command("restart_pc")
        return "🔄 ПК перезагрузится через 30 секунд! Напишите «Отмена» для прерывания."
    except Exception as e:
        return f"❌ Ошибка команды перезагрузки: {e}"


def cancel_shutdown() -> str:
    """Отменяет таймер выключения или перезагрузки."""
    try:
        r = subprocess.run(["shutdown", "/a"], capture_output=True, text=True)
        DialogBridge.send_command("cancel_shutdown")
        return "✅ Выключение / перезагрузка отменена." if r.returncode == 0 else "ℹ️ Активного таймера выключения нет."
    except Exception as e:
        return f"❌ Ошибка отмены: {e}"


def _resolve_exe(name_raw: str) -> str:
    """Сопоставляет пользовательское имя с реальным именем исполняемого файла."""
    nl = name_raw.lower().strip()
    if nl in APP_ALIASES:
        return APP_ALIASES[nl]
    for alias, exe in APP_ALIASES.items():
        if alias in nl or nl in alias:
            return exe
    return name_raw


def close_app(app_name_raw: str) -> str:
    """Завершает процесс по названию или синониму."""
    if not PSUTIL_OK:
        return "❌ psutil не установлен."
    exe = _resolve_exe(app_name_raw).lower()
    killed = []
    try:
        for proc in psutil.process_iter(["pid", "name"]):
            pn = (proc.info["name"] or "").lower()
            if exe in pn or app_name_raw.lower() in pn:
                try:
                    proc.terminate()
                    killed.append(proc.info["name"])
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
    except Exception as e:
        return f"❌ Ошибка: {e}"
    if killed:
        DialogBridge.send_command(f"close_app:{app_name_raw}", {"killed": killed})
        return f"✅ Завершено ({len(killed)} процессов): {', '.join(set(killed))}"
    return f"❓ Процесс '{app_name_raw}' не найден среди запущенных."


def open_app(app_name_raw: str) -> str:
    """Запускает приложение по имени, синониму или системному пути."""
    exe = _resolve_exe(app_name_raw)

    # Специальные протоколы Windows (например ms-settings:)
    if ":" in exe:
        try:
            os.startfile(exe)
            DialogBridge.send_command(f"open_app:{app_name_raw}", {"protocol": exe})
            return f"✅ Запущено: {app_name_raw}"
        except Exception as e:
            return f"❌ Ошибка запуска {exe}: {e}"

    paths = [
        Path(os.environ.get("ProgramFiles", "C:/Program Files")),
        Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")),
        Path(os.environ.get("LOCALAPPDATA", "")),
        Path(os.environ.get("APPDATA", "")),
        Path("C:/Windows/System32"),
        Path("C:/Windows"),
    ]
    for base in paths:
        if not base.exists():
            continue
        for found in base.rglob(exe):
            if found.is_file():
                try:
                    subprocess.Popen([str(found)], creationflags=subprocess.DETACHED_PROCESS)
                    DialogBridge.send_command(f"open_app:{app_name_raw}", {"exe": str(found)})
                    return f"✅ Запущено: {found.name}"
                except Exception as e:
                    return f"❌ Ошибка запуска '{found}': {e}"
    try:
        subprocess.Popen([exe], creationflags=subprocess.DETACHED_PROCESS)
        DialogBridge.send_command(f"open_app:{app_name_raw}", {"exe": exe})
        return f"✅ Команда запуска отправлена: {exe}"
    except FileNotFoundError:
        return f"❓ Не удалось найти '{app_name_raw}'. Проверьте корректность названия."
    except Exception as e:
        return f"❌ Ошибка запуска: {e}"

# ─────────────────────────────────────────────────────────────────────────────
#  8. КЛАССИФИКАТОР НАМЕРЕНИЙ (Regex Intent Engine)
# ─────────────────────────────────────────────────────────────────────────────

_HELP_TEXT = (
    "🤖 *PC Assistant — Команды управления компьютером*\n\n"
    "📸 *Экран и окна:*\n"
    "• `Скриншот` / `Снимок экрана` — прислать фото экрана\n"
    "• `Разверни окно` / `На весь экран` — максимизировать окно на весь экран\n"
    "• `Прокрути вниз` / `Прокрути вверх` — листать в проводнике и окнах\n"
    "• `Кликни на <элемент>` / `Открой папку <имя>` — нажать на экране\n"
    "• `Выключи монитор` / `Погаси экран` — отключить дисплей\n"
    "• `Сверни все окна` / `Рабочий стол` — скрыть окна (Win+D)\n"
    "• `Закрой окно` — Alt+F4 текущего окна\n\n"
    "⏰ *Напоминания и дела:*\n"
    "• `Напомни <дело> через <время>` — установить напоминание\n"
    "• `Будильник на <время>` / `Таймер на <время>`\n"
    "• `Список напоминаний` / `Мои напоминания` — список активных дел\n"
    "• `Удали напоминание <номер>` — удалить дело по номеру\n\n"
    "🔊 *Звук и медиа:*\n"
    "• `Громче` / `Тише` — изменить громкость\n"
    "• `Выключи звук` / `Мут` — вкл/выкл звук\n"
    "• `Пауза` / `Плей` — пауза/воспроизведение плеера\n"
    "• `Следующий трек` / `Предыдущий трек`\n\n"
    "📊 *Мониторинг и статус:*\n"
    "• `Статус ПК` / `Температура` — CPU, RAM, GPU, окна\n"
    "• `Диски` / `Память` — свободное место на дисках\n"
    "• `Сеть` / `Мой IP` — локальный и внешний IP\n"
    "• `Топ процессов` — самые прожорливые программы\n"
    "• `Батарея` — заряд аккумулятора ноутбука\n\n"
    "🚀 *Автозагрузка Windows:*\n"
    "• `Включи автозагрузку` — автостарт в фоне при включении ПК\n"
    "• `Выключи автозагрузку` — убрать из автозагрузки\n"
    "• `Статус автозагрузки` — проверить статус автостарта\n\n"
    "⚙️ *Программы и процессы:*\n"
    "• `Открой <программа>` (хром, телеграм, стим, блокнот...)\n"
    "• `Закрой <программа>`\n"
    "• `Убей pid <число>` — завершить по PID\n\n"
    "📋 *Буфер и браузер:*\n"
    "• `Буфер` — прочитать буфер обмена ПК\n"
    "• `Скопируй <текст>` — поместить в буфер обмена ПК\n"
    "• `Открой ссылку <url>`\n"
    "• `Найди в гугле <запрос>`\n\n"
    "📁 *Файлы и терминал:*\n"
    "• `Файлы в загрузках` / `Файлы на рабочем столе`\n"
    "• `Пришли файл <путь>` — отправить файл в Telegram\n"
    "• Отправка любого документа/фото боту — сохранение в Загрузки\n"
    "• `Очисти корзину` — очистка корзины Windows\n"
    "• `Сообщение на экран: <текст>` — всплывающее окно\n"
    "• `cmd: <команда>` — выполнение в командной строке\n\n"
    "🎮 *Мост управления Discord-ботом:*\n"
    "• `/ds play <трек>` или `включи в дискорде <трек>` — музыка в войсе\n"
    "• `/ds pause` / `/ds resume` — пауза и возобновление\n"
    "• `/ds skip` / `/ds stop` — пропустить трек / остановить\n"
    "• `/ds remove <номер>` — удалить трек из очереди по номеру\n"
    "• `/ds volume <0-100>` — громкость музыки в Discord\n"
    "• `/ds say <текст>` — произнести голосом в войс Discord (TTS)\n"
    "• `/ds msg <текст>` — отправить сообщение в чат Discord-сервера\n"
    "• `/ds status` / `/ds queue` — проверить плеер и очередь треков\n\n"
    "⚡ *Питание:*\n"
    "• `Заблокируй компьютер` (Win+L)\n"
    "• `Спящий режим` (Sleep)\n"
    "• `Перезагрузи ПК` / `Выключи ПК`\n"
    "• `Отмена` — отменить таймер выключения/перезагрузки\n"
    "• `/shutdownbot` — деактивировать и выключить бота удаленно\n"
    "• `/lock` — сбросить авторизацию доступа"
)


def classify_intent(text: str) -> tuple[str, str]:
    """
    Классифицирует сообщение пользователя по паттернам регулярных выражений.
    Возвращает (intent, argument).
    """
    t = text.strip()
    tl = t.lower()

    # Справка
    if tl in ("помощь", "справка", "help", "/help", "/start", "команды", "что ты умеешь"):
        return "HELP", ""

    # Отмена таймера (всегда наивысший приоритет)
    if re.search(r"^(отмен[аи]?|cancel|/cancel|стоп|прерви)$", tl):
        return "CANCEL", ""

    # Блокировка доступа / сессии
    if tl in ("/lock", "заблокировать доступ", "сброс доступа"):
        return "LOCK_SESSION", ""

    # Удаленная деактивация / выключение бота
    if tl in ("/shutdownbot", "/stopbot", "/botstop", "выключи бота", "останови бота", "выключить бота", "остановить бота", "деактивируй бота"):
        return "SHUTDOWN_BOT", ""

    # Управление автозагрузкой
    if re.search(r"\b(включ[иь]\s*автозагрузк|добав[иь]\s*в\s*автозагрузк|автозагрузк[ау]\s*вкл|/startup_on)\b", tl):
        return "STARTUP_ON", ""
    if re.search(r"\b(выключ[иь]\s*автозагрузк|удал[иь]\s*из\s*автозагрузк|автозагрузк[ау]\s*выкл|отключ[иь]\s*автозагрузк|/startup_off)\b", tl):
        return "STARTUP_OFF", ""
    if re.search(r"\b(статус\s*автозагрузк|провер[ь]?\s*автозагрузк|автозагрузк[ау]?|/startup)\b", tl):
        return "STARTUP_STATUS", ""

    # Выполнение команд CMD
    cmd_match = re.match(r"^(cmd:|терминал:|powershell:|команда:|/cmd\s+)(.*)$", t, flags=re.I)
    if cmd_match:
        return "CMD_RUN", cmd_match.group(2).strip()

    # Сообщение на экран ПК
    msg_match = re.match(r"^(сообщение на экран|уведомление|покажи на экране|напомни на экране)[:\s]+(.*)$", t, flags=re.I)
    if msg_match:
        return "SHOW_MSG", msg_match.group(2).strip()

    # Скриншот
    if re.search(r"\b(скрин|скриншот|снимок\s*экран|покажи\s*экран|пришли\s*экран|экран|screenshot)\b", tl):
        return "SCREENSHOT", ""

    # Монитор / Экран
    if re.search(r"\b(выключ[ии]?\s*монитор|погаси\s*экран|выключ[ии]?\s*экран|потуши\s*экран|выключ[ии]?\s*дисплей)\b", tl):
        return "SCREEN_OFF", ""

    # Окна
    if re.search(r"\b(сверни\s*вс[её]|сверни\s*все\s*окна|рабочий\s*стол|показать\s*рабочий\s*стол)\b", tl):
        return "MINIMIZE_ALL", ""
    if re.search(r"\b(закрой\s*окно|alt\+f4|закрыть\s*окно)\b", tl):
        return "CLOSE_WINDOW", ""

    # Статус ПК и мониторинг
    if re.search(r"\b(статус\s*пк|температур|состоян|железо|нагрузк|монитор\s*пк)\b", tl):
        return "PC_STATUS", ""
    if re.search(r"\b(диск[и]?|память|свободное\s*место|место\s*на\s*диске|накопител|hdd|ssd)\b", tl):
        return "DISKS", ""
    if re.search(r"\b(сеть|мой\s*ip|сетевой\s*статус|какой\s*ip|интернет)\b", tl):
        return "NETWORK", ""
    if re.search(r"\b(батаре|аккумулятор|зарядк|заряд\s*батареи)\b", tl):
        return "BATTERY", ""

    # Топ процессов
    if re.search(r"\b(топ\s*процессов\s*по\s*памяти|топ\s*ram|процессы\s*по\s*памяти)\b", tl):
        return "TOP_RAM", ""
    if re.search(r"\b(топ\s*процессов|тяжелые\s*процессы|процесс[ы]?|топ\s*cpu)\b", tl):
        return "TOP_CPU", ""

    # Завершение по PID
    pid_match = re.search(r"\b(убей\s*pid|заверши\s*pid|kill\s*pid)\s+(\d+)\b", tl)
    if pid_match:
        return "KILL_PID", pid_match.group(2)

    # Звук и Мультимедиа
    if re.search(r"\b(громче|сделай\s*громче|прибавь\s*звук|добавь\s*громкость|звук\s*вверх)\b", tl):
        return "VOLUME_UP", ""
    if re.search(r"\b(тише|сделай\s*тише|убавь\s*звук|уменьши\s*громкость|звук\s*вниз)\b", tl):
        return "VOLUME_DOWN", ""
    if re.search(r"\b(выключ[ии]?\s*звук|включ[ии]?\s*звук|мут|без\s*звука|заглуши|mute)\b", tl):
        return "VOLUME_MUTE", ""
    if re.search(r"\b(след(ующий)?\s*трек|след(ующая)?\s*песня|трек\s*вперед|next\s*track)\b", tl):
        return "MEDIA_NEXT", ""
    if re.search(r"\b(пред(ыдущий)?\s*трек|пред(ыдущая)?\s*песня|трек\s*назад|prev\s*track)\b", tl):
        return "MEDIA_PREV", ""
    if re.search(r"\b(стоп\s*музык[ау]|останови\s*воспроизведение|stop\s*music)\b", tl):
        return "MEDIA_STOP", ""
    if re.search(r"\b(пауза|плей|play|pause|продолжи\s*музыку|возобнови)\b", tl):
        return "MEDIA_PLAY_PAUSE", ""

    # Буфер обмена
    set_clip_match = re.match(r"^(скопируй|в\s*буфер|закинь\s*в\s*буфер)\s+(.*)$", t, flags=re.I)
    if set_clip_match:
        return "CLIPBOARD_SET", set_clip_match.group(2).strip()
    if re.search(r"\b(буфер\s*обмена|что\s*в\s*буфере|покажи\s*буфер|буфер)\b", tl):
        return "CLIPBOARD_GET", ""

    # Очистка корзины
    if re.search(r"\b(очист[иь]\s*корзину|почисти\s*корзину|пустая\s*корзина)\b", tl):
        return "EMPTY_RECYCLE", ""

    # Браузер и ссылки
    search_match = re.match(r"^(найди\s*в\s*гугле|погугли|найди\s*в\s*интернете|поиск)\s+(.*)$", t, flags=re.I)
    if search_match:
        return "SEARCH_WEB", search_match.group(2).strip()
    url_match = re.match(r"^(открой\s*ссылку|перейди\s*по\s*ссылке|ссылка)\s+(.*)$", t, flags=re.I)
    if url_match:
        return "OPEN_URL", url_match.group(2).strip()
    if re.match(r"^https?://[^\s]+$", t):
        return "OPEN_URL", t.strip()

    # Файлы
    if re.search(r"\b(файлы\s*в\s*загрузках|загрузки)\b", tl):
        return "LIST_FILES", "downloads"
    if re.search(r"\b(файлы\s*на\s*рабочем\s*столе|рабочий\s*стол\s*файлы)\b", tl):
        return "LIST_FILES", "desktop"
    list_files_match = re.match(r"^(список\s*файлов|файлы\s*в)\s+(.*)$", t, flags=re.I)
    if list_files_match:
        return "LIST_FILES", list_files_match.group(2).strip()
    send_file_match = re.match(r"^(пришли\s*файл|отправь\s*файл|скачай\s*файл|файл)\s+(.*)$", t, flags=re.I)
    if send_file_match:
        return "SEND_FILE", send_file_match.group(2).strip()

    # Питание
    if re.search(r"\b(заблокируй\s*компьютер|заблокируй\s*пк|заблокируй\s*экран|lock\s*pc|заблокируй)\b", tl):
        return "LOCK_PC", ""
    if re.search(r"\b(спящий\s*режим|в\s*сон|усни|сон\s*пк|спать)\b", tl):
        return "SLEEP_PC", ""
    if re.search(r"\b(перезагруз[иь]\s*пк|перезагруз[иь]\s*компьютер|перезагрузка|reboot|restart)\b", tl):
        return "RESTART_PC", ""
    if re.search(r"\b(выключ[иь]\s*пк|выключ[иь]\s*компьютер|выключить|shutdown)\b", tl):
        return "SHUTDOWN_PC", ""

    # Открытие и закрытие программ
    close_match = re.match(r"^(закр[оы]й|заверши|убей|останови|закрыть|завершить|kill|stop)\s+(.*)$", t, flags=re.I)
    if close_match:
        return "APP_CLOSE", close_match.group(2).strip()

    open_match = re.match(r"^(открой|запусти|открыть|запустить|start|open|запуск)\s+(.*)$", t, flags=re.I)
    if open_match:
        return "APP_OPEN", open_match.group(2).strip()

    return "UNKNOWN", ""

def get_best_telegram_proxy():
    """
    Автоматически определяет доступность локальных прокси-шлюзов (xray, sing-box, clash)
    на портах 10808 (SOCKS5) или 10809 (HTTP). Если прокси активен — возвращает кортеж для Telethon.
    """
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
#  9. ОСНОВНОЙ КЛАСС USERBOT
# ─────────────────────────────────────────────────────────────────────────────

class PCAssistantUserbot:
    """Telegram Userbot v4.5 — расширенное управление ПК, автозагрузка, консоль."""

    def __init__(self):
        proxy_cfg = get_best_telegram_proxy()
        if proxy_cfg:
            log.info(f"[PROXY] Подключение Telegram через локальный шлюз: {proxy_cfg}")
        self.client = TelegramClient(
            SESSION_NAME,
            TELEGRAM_API_ID,
            TELEGRAM_API_HASH,
            device_model=DEVICE_MODEL,
            system_version=SYSTEM_VERSION,
            app_version=APP_VERSION,
            lang_code=LANG_CODE,
            proxy=proxy_cfg,
        )
        self.authorized_chats: set[int] = set()
        self.authorized_users: set[int] = self._load_authorized_users()
        self.pending_commands: dict[int, tuple[int, str, any]] = {}  # chat_id -> (sender_id, text, event_or_media)
        self.pending_by_user: dict[int, tuple[int, str, any]] = {}   # sender_id -> (chat_id, text, event_or_media)
        self.shutdown_pending: set[int] = set()
        self.bot_username: str = "noiralimai"
        self.bot_user_id: int | None = None
        try:
            cfg_p = BASE_DIR.parent / "Assistant" / "integrations_config.json"
            if cfg_p.exists():
                cfg_d = json.loads(cfg_p.read_text(encoding="utf-8"))
                self.bot_username = cfg_d.get("telegram_bot", {}).get("bot_username", "noiralimai")
        except Exception:
            pass

    def _load_authorized_users(self) -> set[int]:
        users = set()
        if AUTH_USERS_FILE.exists():
            try:
                data = json.loads(AUTH_USERS_FILE.read_text(encoding="utf-8"))
                for u in data.get("users", []):
                    users.add(int(u))
            except Exception:
                pass
        return users

    def is_user_authorized(self, sender_id: int, chat_id: int) -> bool:
        """Динамически проверяет, авторизован ли пользователь по актуальному файлу authorized_users.json."""
        self.authorized_users = self._load_authorized_users()
        return (sender_id in self.authorized_users) or (chat_id in self.authorized_chats)

    def _save_authorized_users(self):
        try:
            AUTH_USERS_FILE.write_text(
                json.dumps({"users": sorted(list(self.authorized_users))}, indent=2),
                encoding="utf-8"
            )
        except Exception as e:
            log.warning(f"Не удалось сохранить authorized_users: {e}")

    # ── Выполнение команды управления ПК ─────────────────────────────────────
    async def _execute_pc_command(self, intent: str, arg: str, chat_id: int) -> str:
        # Автозагрузка Windows
        if intent == "STARTUP_ON":
            return set_startup(True)
        elif intent == "STARTUP_OFF":
            return set_startup(False)
        elif intent == "STARTUP_STATUS":
            status = "ВКЛЮЧЕНА ✅" if is_startup_enabled() else "ВЫКЛЮЧЕНА ❌"
            cmd = get_startup_command()
            return f"🚀 *Автозагрузка Windows:* {status}\nКоманда запуска:\n`{cmd}`"

        # Экран и окна
        elif intent == "SCREENSHOT":
            result = await take_screenshot(self.client, chat_id)
            return result or "📸 Скриншот успешно отправлен!"
        elif intent == "SCREEN_OFF":
            return turn_off_screen()
        elif intent == "MINIMIZE_ALL":
            return minimize_all_windows()
        elif intent == "CLOSE_WINDOW":
            return close_active_window()

        # Звук и мультимедиа
        elif intent == "VOLUME_UP":
            return volume_change("up")
        elif intent == "VOLUME_DOWN":
            return volume_change("down")
        elif intent == "VOLUME_MUTE":
            return volume_mute()
        elif intent == "MEDIA_PLAY_PAUSE":
            return media_control("play_pause")
        elif intent == "MEDIA_NEXT":
            return media_control("next")
        elif intent == "MEDIA_PREV":
            return media_control("prev")
        elif intent == "MEDIA_STOP":
            return media_control("stop")

        # Мониторинг и статус
        elif intent == "PC_STATUS":
            loop = asyncio.get_event_loop()
            return await loop.run_in_executor(None, get_pc_status)
        elif intent == "DISKS":
            loop = asyncio.get_event_loop()
            return await loop.run_in_executor(None, get_disk_info)
        elif intent == "NETWORK":
            loop = asyncio.get_event_loop()
            return await loop.run_in_executor(None, get_network_info)
        elif intent == "BATTERY":
            loop = asyncio.get_event_loop()
            return await loop.run_in_executor(None, get_battery_info)
        elif intent == "TOP_CPU":
            loop = asyncio.get_event_loop()
            return await loop.run_in_executor(None, get_top_processes, "cpu")
        elif intent == "TOP_RAM":
            loop = asyncio.get_event_loop()
            return await loop.run_in_executor(None, get_top_processes, "ram")
        elif intent == "KILL_PID":
            try:
                pid_num = int(arg)
                return kill_pid(pid_num)
            except ValueError:
                return f"❓ Некорректный PID: {arg}"

        # Буфер обмена
        elif intent == "CLIPBOARD_GET":
            loop = asyncio.get_event_loop()
            return await loop.run_in_executor(None, get_clipboard)
        elif intent == "CLIPBOARD_SET":
            loop = asyncio.get_event_loop()
            return await loop.run_in_executor(None, set_clipboard, arg)

        # Очистка корзины
        elif intent == "EMPTY_RECYCLE":
            return empty_recycle_bin()

        # Браузер и ссылки
        elif intent == "SEARCH_WEB":
            return open_url_or_search(arg, is_search=True)
        elif intent == "OPEN_URL":
            return open_url_or_search(arg, is_search=False)

        # Сообщение на экране и терминал
        elif intent == "SHOW_MSG":
            return show_screen_message(arg)
        elif intent == "CMD_RUN":
            loop = asyncio.get_event_loop()
            return await loop.run_in_executor(None, run_shell_command, arg)

        # Файлы
        elif intent == "LIST_FILES":
            loop = asyncio.get_event_loop()
            return await loop.run_in_executor(None, list_files_in_dir, arg)
        elif intent == "SEND_FILE":
            file_path = Path(arg.strip("\"'"))
            if not file_path.exists() or not file_path.is_file():
                return f"❓ Файл не найден: `{file_path}`"
            try:
                await self.client.send_file(chat_id, str(file_path), caption=f"📄 Файл: `{file_path.name}`")
                DialogBridge.send_command("send_file", {"path": str(file_path)})
                return ""
            except Exception as e:
                return f"❌ Ошибка отправки файла: {e}"

        # Питание
        elif intent == "LOCK_PC":
            return lock_pc()
        elif intent == "SLEEP_PC":
            return sleep_pc()
        elif intent == "SHUTDOWN_PC":
            self.shutdown_pending.add(chat_id)
            return shutdown_pc()
        elif intent == "RESTART_PC":
            self.shutdown_pending.add(chat_id)
            return restart_pc()
        elif intent == "CANCEL":
            self.shutdown_pending.discard(chat_id)
            return cancel_shutdown()
        elif intent == "LOCK_SESSION":
            self.authorized_chats.discard(chat_id)
            return "🔒 Сессия заблокирована. Доступ к ПК закрыт."

        # Программы
        elif intent == "APP_CLOSE":
            if not arg:
                return "❓ Укажите программу для закрытия. Пример: `Закрой Chrome`"
            loop = asyncio.get_event_loop()
            return await loop.run_in_executor(None, close_app, arg)
        elif intent == "APP_OPEN":
            if not arg:
                return "❓ Укажите программу для запуска. Пример: `Открой Блокнот`"
            loop = asyncio.get_event_loop()
            return await loop.run_in_executor(None, open_app, arg)

        return ""

    # ── Проверка триггера в группе ───────────────────────────────────────────
    async def _is_group_trigger(self, event) -> tuple[bool, str]:
        text = (event.raw_text or "").strip()
        if not text:
            return False, ""
        tl = text.lower()

        bot_user = (self.bot_username or "").lower()

        # 1. Если сообщение содержит упоминание @username:
        # Проверяем, к кому обращаются.
        mentions = re.findall(r"@([a-zA-Z0-9_]{3,32})", text)
        if mentions:
            # Если есть упоминания, но среди них НЕТ имени нашего бота — это 100% обращение к другому человеку в группе!
            if not bot_user or not any(m.lower() == bot_user for m in mentions):
                return False, text

            # Если упомянут именно наш бот — очищаем его @username и триггеримся
            clean = re.sub(rf"@{re.escape(self.bot_username)}\b", "", text, flags=re.I).strip()
            clean = re.sub(r"^[:,\s\-]+", "", clean).strip()
            return True, clean

        # 2. Ответ на сообщение (reply)
        # В группе триггеримся ТОЛЬКО если пользователь отвечает именно на сообщение НАШЕГО бота!
        if event.reply_to_msg_id:
            try:
                reply_msg = await event.get_reply_message()
                if reply_msg and self.bot_user_id and reply_msg.sender_id == self.bot_user_id:
                    return True, text
            except Exception:
                pass
            # Ответ другому участнику группы — игнорируем!
            return False, text

        # 3. Префиксы обращения к боту по имени
        for trigger in GROUP_TRIGGERS:
            if tl.startswith(trigger):
                clean_text = text[len(trigger):].strip()
                clean_text = re.sub(r"^[:,\s\-]+", "", clean_text).strip()
                return True, clean_text

        return False, text

    # ── Главный обработчик сообщений ─────────────────────────────────────────
    async def handle_message(self, event):
        sender_id = event.sender_id
        chat_id   = event.chat_id
        is_group  = event.is_group or event.is_channel

        # Проверяем, прикреплен ли файл/документ/фото
        has_media = bool(event.message.media)
        raw_text = (event.raw_text or "").strip()

        if not raw_text and not has_media:
            return

        if is_group:
            triggered, text = await self._is_group_trigger(event)
            if not triggered:
                return
        else:
            text = raw_text

        log.info(f"📩 [{chat_id}/{sender_id}] text: '{text[:80]}' | media: {has_media}")

        # ── Ввод мастер-пароля в Telegram (в ЛС или группе) ───────────────────
        current_pw = get_current_master_password()
        if current_pw and text == current_pw:
            try:
                await event.delete()
            except Exception:
                pass
            self.authorized_chats.add(chat_id)
            self.authorized_users.add(sender_id)
            self._save_authorized_users()
            log.info(f"✅ Пользователь {sender_id} (чат {chat_id}) успешно авторизован через ввод мастер-пароля.")
            global_tg_activity_logger.log_auth(f"ID: {sender_id} (чат {chat_id})", "Успешная авторизация по мастер-паролю", status="success")

            # Проверяем, была ли отложенная команда у этого пользователя (в группе или ЛС)
            pending_item = self.pending_by_user.pop(sender_id, None)
            if not pending_item and chat_id in self.pending_commands:
                pending_item = self.pending_commands.pop(chat_id, None)

            if pending_item:
                target_chat, pending_text, pending_event = pending_item
                self.pending_commands.pop(target_chat, None)

                if target_chat != chat_id:
                    # Пользователь ввел пароль в ЛС, а команда была в группе!
                    await event.respond("✅ **Доступ к управлению ПК успешно открыт!**\nВаш аккаунт подтвержден как владелец. Ваша команда в группе выполняется... 🚀")
                    await self.client.send_message(target_chat, "✅ **Доступ к ПК подтвержден владельцем через ЛС!**")
                else:
                    await event.respond("✅ **Доступ к управлению ПК успешно открыт!**")

                await self._execute_and_respond(target_chat, pending_text, pending_event)
            else:
                await event.respond(
                    "✅ **Доступ к управлению ПК успешно открыт!**\n"
                    "Ваш аккаунт подтвержден как владелец. Теперь вы можете отправлять любые команды как в личке, так и в группах."
                )
            return

        # ── Обработка входящего медиафайла (прием файла на ПК) ────────────────
        if has_media:
            # БЕЗОПАСНОСТЬ: В групповых чатах НИКОГДА не скачивать медиа автоматически!
            # В группах участники часто пересылают фото, видео, мемы, стикеры.
            # Скачивание файла в группе разрешено ТОЛЬКО при явной текстовой команде.
            caption_l = (text or "").lower()
            save_triggers = ["сохрани файл", "скачай файл", "сохрани на пк", "скачай на пк", "сохрани в загрузки", "сохрани это", "скачай это", "save file", "download file"]
            has_explicit_save_cmd = any(st in caption_l for st in save_triggers)

            if is_group and not has_explicit_save_cmd:
                # В группе без явной команды на сохранение:
                # Если текста нет вовсе (просто фото/видео) — безопасно игнорируем!
                if not text:
                    return
                # Если есть текст (например, команда с картинкой) — продолжаем дальше как обычный текст, НЕ трогая медиа!
            else:
                # Либо ЛС без текста, либо явная команда сохранить файл
                if (not is_group and not text) or has_explicit_save_cmd:
                    is_authorized = self.is_user_authorized(sender_id, chat_id)
                    if not is_authorized:
                        if is_group:
                            bot_user = f"@{self.bot_username}" if self.bot_username else "боту"
                            await event.respond(
                                f"🔒 **Доступ к сохранению файлов на ПК закрыт.**\n\n"
                                f"⚠️ **В целях безопасности НЕ отправляйте пароль в группу!**\n"
                                f"Отправьте мастер-пароль {bot_user} в **личные сообщения (ЛС)** или подтвердите доступ на ПК."
                            )
                        else:
                            self.pending_commands[chat_id] = (sender_id, "[Прием входящего файла]", event)
                            self.pending_by_user[sender_id] = (chat_id, "[Прием входящего файла]", event)
                            await event.respond("🔒 Доступ к управлению ПК закрыт. Введите мастер-пароль:")
                        return

                    saved_path = await event.message.download_media(file=str(DOWNLOADS_DIR))
                    file_name = Path(saved_path).name if saved_path else "файл"
                    DialogBridge.send_command("download_incoming_file", {"saved_to": str(saved_path)})
                    await event.respond(f"📥 Файл успешно сохранен на ПК в Загрузки:\n`{file_name}`")
                    return

        # ── Классификация текстового намерения ────────────────────────────────
        intent, arg = classify_intent(text)
        log.info(f"🎯 intent={intent} arg='{arg}'")

        # Справка доступна всегда
        if intent == "HELP":
            await event.respond(_HELP_TEXT)
            return

        # Отмена таймера доступна всегда
        if intent == "CANCEL" and chat_id in self.shutdown_pending:
            self.shutdown_pending.discard(chat_id)
            await event.respond(cancel_shutdown())
            return

        # Блокировка доступа сессии доступна всегда
        if intent == "LOCK_SESSION":
            self.authorized_chats.discard(chat_id)
            self.authorized_users.discard(sender_id)
            self._save_authorized_users()
            await event.respond("🔒 Сессия заблокирована. Доступ к ПК закрыт.")
            return

        # Удаленное выключение / деактивация бота
        if intent == "SHUTDOWN_BOT":
            is_authorized = self.is_user_authorized(sender_id, chat_id)
            if not is_authorized:
                if is_group:
                    bot_user = f"@{self.bot_username}" if self.bot_username else "боту"
                    await event.respond(f"🔒 **Для выключения бота требуется авторизация!**\nОтправьте мастер-пароль {bot_user} в ЛС.")
                else:
                    self.pending_commands[chat_id] = (sender_id, text, event)
                    self.pending_by_user[sender_id] = (chat_id, text, event)
                    await event.respond("🔒 Введите мастер-пароль для выключения бота:")
                return

            try:
                cfg_path = Path(__file__).resolve().parent.parent / "Assistant" / "integrations_config.json"
                if cfg_path.exists():
                    cdata = json.loads(cfg_path.read_text(encoding="utf-8"))
                    if "telegram_bot" not in cdata:
                        cdata["telegram_bot"] = {}
                    cdata["telegram_bot"]["user_stopped"] = True
                    cfg_path.write_text(json.dumps(cdata, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception:
                pass

            await event.respond(
                "🛑 **Бот NoiraLimai деактивирован.**\n\n"
                "Фоновый процесс бота успешно остановлен удаленно.\n"
                "Чтобы включить бота снова, запустите его на ПК в приложении NoiraLimai (раздел «Интеграции»)."
            )
            log.info(f"🛑 Получена команда {text} от {sender_id}. Завершение процесса бота...")
            import os
            await self.client.disconnect()
            os._exit(0)

        # ── Проверка авторизации на команды ПК ───────────────────────────────
        is_authorized = self.is_user_authorized(sender_id, chat_id)
        if not is_authorized:
            self.pending_commands[chat_id] = (sender_id, text, event)
            self.pending_by_user[sender_id] = (chat_id, text, event)
            current_pw = get_current_master_password()
            if not current_pw:
                await event.respond("🔒 Доступ к управлению ПК закрыт.\n⚠️ Мастер-пароль подтверждения доступа еще не установлен на ПК. Установите пароль в приложении NoiraLimai (раздел «Интеграции»).")
                return

            chat_title = getattr(event.chat, "title", "Группа") if is_group else "Личные сообщения"
            DialogBridge.send_command(
                "access_requested",
                {
                    "chat_id": chat_id,
                    "sender_id": sender_id,
                    "command": text,
                    "is_group": is_group,
                    "chat_title": chat_title,
                },
                status="pending"
            )

            if not IS_BACKGROUND:
                print(
                    f"\n{'='*60}\n"
                    f"[⚡ ЗАПРОС ДОСТУПА] От: {sender_id} | Чат: {chat_id} ({chat_title})\n"
                    f"   Команда: \"{text}\"\n"
                    f">>> Введите мастер-пароль прямо здесь в консоль и нажмите Enter:\n"
                    f"{'='*60}"
                )

            if is_group:
                bot_user = f"@{self.bot_username}" if self.bot_username else "боту"
                await event.respond(
                    f"🔒 **Доступ к управлению ПК закрыт.**\n\n"
                    f"⚠️ **Внимание: НЕ отправляйте пароль сюда в группу!**\n"
                    f"Чтобы никто в группе не узнал мастер-пароль:\n"
                    f"1️⃣ Напишите мастер-пароль {bot_user} в **личные сообщения (ЛС)**.\n"
                    f"2️⃣ Либо нажмите кнопку «Разрешить доступ» на ПК в приложении NoiraLimai.\n\n"
                    f"После ввода пароля в ЛС ваша команда выполнится здесь автоматически! 🚀"
                )
            else:
                await event.respond("🔒 Доступ к управлению ПК закрыт. Введите мастер-пароль (сообщение с паролем будет сразу удалено):")
            return

        # ── Передача сообщения в диалог NoiraLimai (бот выступает посредником) ──
        await self._forward_to_noiralimai_and_respond(chat_id, sender_id, text, event)

    async def _forward_to_noiralimai_and_respond(self, chat_id: int, sender_id: int, text: str, event: any):
        """Передает входящее сообщение в диалог NoiraLimai (через tg_incoming.json)
        и ожидает результат выполнения из tg_responses.json."""
        if not text:
            return

        sender_name = "Telegram"
        sender_username = ""
        if event:
            try:
                sender = await event.get_sender()
                if sender:
                    sender_username = getattr(sender, "username", "") or ""
                    fname = getattr(sender, "first_name", "") or ""
                    lname = getattr(sender, "last_name", "") or ""
                    sender_name = f"{fname} {lname}".strip() or sender_username or "Telegram"
            except Exception:
                pass

        req_id = f"tg_{int(time.time() * 1000)}_{sender_id}"
        req_entry = {
            "id": req_id,
            "chat_id": chat_id,
            "sender_id": sender_id,
            "sender_username": sender_username,
            "sender_name": sender_name,
            "text": text,
            "status": "pending",
            "created_at": datetime.now().isoformat()
        }

        # 1. Записываем в tg_incoming.json для NoiraLimai
        try:
            incoming_list = []
            if TG_INCOMING_FILE.exists():
                try:
                    incoming_list = json.loads(TG_INCOMING_FILE.read_text(encoding="utf-8"))
                    if isinstance(incoming_list, dict):
                        incoming_list = [incoming_list]
                    elif not isinstance(incoming_list, list):
                        incoming_list = []
                except Exception:
                    incoming_list = []
            incoming_list.append(req_entry)
            TG_INCOMING_FILE.write_text(json.dumps(incoming_list, ensure_ascii=False, indent=2), encoding="utf-8")
            log.info(f"📤 Сообщение перенаправлено в диалог NoiraLimai: req_id={req_id}, text='{text[:60]}'")
        except Exception as e:
            log.error(f"Ошибка записи в tg_incoming.json: {e}")
            await self.client.send_message(chat_id, f"❌ Ошибка отправки команды в NoiraLimai: {e}")
            return

        # 2. Ожидаем ответ из tg_responses.json (до 30 секунд)
        start_wait = time.time()
        timeout_seconds = 30.0
        response_found = None

        while time.time() - start_wait < timeout_seconds:
            await asyncio.sleep(0.3)
            if not TG_RESPONSES_FILE.exists():
                continue
            try:
                responses = json.loads(TG_RESPONSES_FILE.read_text(encoding="utf-8"))
                if isinstance(responses, dict):
                    responses = [responses]
                elif not isinstance(responses, list):
                    continue
                for r in responses:
                    if r.get("req_id") == req_id:
                        response_found = r
                        break
                if response_found:
                    remaining = [r for r in responses if r.get("req_id") != req_id]
                    try:
                        TG_RESPONSES_FILE.write_text(json.dumps(remaining, ensure_ascii=False, indent=2), encoding="utf-8")
                    except Exception:
                        pass
                    break
            except Exception:
                pass

        if not response_found:
            await self.client.send_message(
                chat_id,
                "⚠️ **Приложение NoiraLimai на ПК не ответило вовремя.**\n"
                "Убедитесь, что окно NoiraLimai открыто и работает на компьютере."
            )
            return

        reply_text = response_found.get("reply_text", "")
        media_path = response_found.get("media_path")

        # 3. Отправляем ответ в Telegram
        try:
            if media_path and Path(media_path).exists():
                caption = reply_text if len(reply_text) <= 1024 else reply_text[:1000] + "..."
                await self.client.send_file(chat_id, str(media_path), caption=caption)
                if len(reply_text) > 1024:
                    await self.client.send_message(chat_id, reply_text)
            elif reply_text:
                await self.client.send_message(chat_id, reply_text)
            global_tg_activity_logger.log_command(text, user=f"{sender_name} (ID: {sender_id})", details=f"Ответ: {reply_text[:80]}", status="success")
        except Exception as e:
            log.error(f"Ошибка отправки ответа в Telegram: {e}")
            try:
                await self.client.send_message(chat_id, reply_text)
            except Exception:
                pass

    async def _execute_and_respond(self, chat_id: int, pending_text: str, pending_event: any):
        """Выполняет отложенную команду через NoiraLimai и отправляет ответ в целевой чат."""
        if pending_event and pending_event.message.media:
            saved_path = await pending_event.message.download_media(file=str(DOWNLOADS_DIR))
            await self.client.send_message(chat_id, f"📥 Файл успешно сохранен на ПК в Загрузки:\n`{saved_path}`")
        elif pending_text:
            sender_id = getattr(pending_event, "sender_id", chat_id) if pending_event else chat_id
            await self._forward_to_noiralimai_and_respond(chat_id, sender_id, pending_text, pending_event)

    # ── Авторизация через консоль PowerShell / NoiraLimai ─────────────────────
    async def _grant_access_from_console(self):
        """Авторизует ожидающий чат из консоли / NoiraLimai и исполняет отложенное действие."""
        if not self.pending_commands and not self.pending_by_user:
            if not IS_BACKGROUND:
                print("[ℹ️]  Нет запросов, ожидающих авторизации.")
            return

        chat_id = None
        pending_item = None
        if self.pending_commands:
            chat_id, (sender_id, pending_text, pending_event) = next(reversed(self.pending_commands.items()))
            del self.pending_commands[chat_id]
            self.pending_by_user.pop(sender_id, None)
            self.authorized_chats.add(chat_id)
            self.authorized_users.add(sender_id)
            self._save_authorized_users()
            pending_item = (sender_id, pending_text, pending_event)
        elif self.pending_by_user:
            sender_id, (target_chat, pending_text, pending_event) = next(reversed(self.pending_by_user.items()))
            del self.pending_by_user[sender_id]
            chat_id = target_chat
            self.authorized_users.add(sender_id)
            self.authorized_chats.add(chat_id)
            self._save_authorized_users()
            pending_item = (sender_id, pending_text, pending_event)

        log.info(f"[✅ ДОСТУП РАЗРЕШЕН] Чат {chat_id} успешно авторизован.")
        if not IS_BACKGROUND:
            print(f"[✅ ДОСТУП РАЗРЕШЕН] Чат {chat_id} успешно авторизован.")
        await self.client.send_message(chat_id, "✅ Доступ к ПК открыт!")

        if pending_item:
            _, pending_text, pending_event = pending_item
            await self._execute_and_respond(chat_id, pending_text, pending_event)

    async def bridge_listener(self):
        """Слушает входящие сигналы подтверждения доступа из NoiraLimai или консоли."""
        while True:
            try:
                if CONTROL_BRIDGE_FILE.exists():
                    raw = CONTROL_BRIDGE_FILE.read_text(encoding="utf-8").strip()
                    if raw:
                        try:
                            data = json.loads(raw)
                        except Exception:
                            data = {"action": "grant_access"}

                        try:
                            CONTROL_BRIDGE_FILE.unlink(missing_ok=True)
                        except Exception:
                            pass

                        act = data.get("action", "grant_access")
                        if act == "grant_access":
                            await self._grant_access_from_console()
                        elif act == "authorize_user":
                            uid = data.get("user_id")
                            if uid:
                                self.authorized_users.add(int(uid))
                                self._save_authorized_users()
                                log.info(f"[🔑] Пользователь {uid} авторизован через NoiraLimai.")
                                global_tg_activity_logger.log_auth(f"ID: {uid}", "Авторизован через приложение NoiraLimai", status="success")
                                if uid in self.pending_by_user:
                                    t_chat, p_text, p_ev = self.pending_by_user.pop(uid)
                                    self.pending_commands.pop(t_chat, None)
                                    await self._execute_and_respond(t_chat, p_text, p_ev)
                        elif act == "lock":
                            self.authorized_users.clear()
                            self.authorized_chats.clear()
                            self._save_authorized_users()
                            log.info("[🔒 LOCK] Сброшены все авторизованные доступы.")
                            global_tg_activity_logger.log_auth("Все пользователи", "Сброшены все авторизованные доступы через NoiraLimai", status="warning")
                        elif act == "send_message":
                            t_chat = data.get("chat_id")
                            t_msg = data.get("text", "")
                            t_media = data.get("media")
                            t_username = data.get("username", "")
                            if isinstance(t_chat, str) and t_chat.strip().lstrip("-").isdigit():
                                t_chat = int(t_chat.strip())
                            if not t_chat and self.authorized_chats:
                                t_chat = list(self.authorized_chats)[0]
                            elif not t_chat and self.authorized_users:
                                t_chat = list(self.authorized_users)[0]
                            if not t_chat and t_username:
                                t_chat = t_username
                            if t_chat:
                                try:
                                    if t_media and Path(t_media).exists():
                                        caption = t_msg if len(t_msg) <= 1024 else t_msg[:1000] + "..."
                                        await self.client.send_file(t_chat, str(t_media), caption=caption)
                                        if len(t_msg) > 1024:
                                            await self.client.send_message(t_chat, t_msg)
                                    elif t_msg:
                                        await self.client.send_message(t_chat, t_msg)
                                    log.info(f"[📤 BRIDGE] Отправлено сообщение в чат {t_chat}: {t_msg[:60]}")
                                    global_tg_activity_logger.log_bridge("Отправка сообщения", details=f"Чат: {t_chat} | {t_msg[:60]}", status="success")
                                except Exception as err:
                                    log.error(f"Ошибка отправки через bridge в {t_chat}: {err}")
                                    if t_username and str(t_chat) != str(t_username):
                                        try:
                                            await self.client.send_message(t_username, t_msg)
                                            log.info(f"[📤 BRIDGE] Отправлено сообщение по запасному username {t_username}")
                                        except Exception:
                                            pass
            except Exception as e:
                log.warning(f"Ошибка в bridge_listener: {e}")

            await asyncio.sleep(0.5)

    # ── Неблокирующий слушатель консоли ───────────────────────────────────────
    async def console_listener(self):
        """
        Фоновый цикл чтения стандартного ввода sys.stdin:
        Если запущен в фоновом режиме (--hidden или pythonw) — безопасно спит, не нагружая CPU.
        """
        has_console = sys.stdin is not None and hasattr(sys.stdin, "readline") and not IS_BACKGROUND
        if not has_console:
            # В фоновом пассивном режиме просто удерживаем таску
            while True:
                await asyncio.sleep(3600)

        print("[🖥️  КОНСОЛЬ АКТИВНА] Введите пароль здесь или команду (lock / status / help).\n")
        loop = asyncio.get_event_loop()
        while True:
            try:
                line = await loop.run_in_executor(None, sys.stdin.readline)
                if not line:
                    await asyncio.sleep(0.5)
                    continue

                line = line.strip()
                if not line:
                    continue

                current_pw = get_current_master_password()
                if current_pw and line == current_pw:
                    await self._grant_access_from_console()

                elif line.lower() in ("lock", "/lock"):
                    n = len(self.authorized_chats)
                    self.authorized_chats.clear()
                    print(f"[🔒 LOCK] Сброшено {n} активных авторизованных сессий.")

                elif line.lower() == "status":
                    print(f"[📋 STATUS] Авторизованные чаты ({len(self.authorized_chats)}): {sorted(self.authorized_chats)}")
                    if self.pending_commands:
                        print(f"   Ожидают подтверждения ({len(self.pending_commands)}): {list(self.pending_commands.keys())}")

                elif line.lower() == "help":
                    print("Доступные команды в консоли:")
                    print("  <мастер-пароль> — авторизовать ожидающий чат и выполнить команду")
                    print("  lock / /lock    — сбросить все выданные доступы")
                    print("  status          — показать текущие авторизованные чаты")

                else:
                    print(f"[❓] Неизвестная команда консоли: '{line}'. Введите пароль или 'help'.")

            except (EOFError, KeyboardInterrupt):
                break
            except Exception as e:
                log.error(f"Ошибка в console_listener: {e}")
                await asyncio.sleep(1)

    # ── Регистрация Telethon Event Handlers ──────────────────────────────────
    def setup_handlers(self):
        @self.client.on(events.NewMessage(
            incoming=True,
            func=lambda e: e.is_private or e.is_group or e.is_channel,
        ))
        async def on_message(event):
            try:
                await self.handle_message(event)
            except Exception as e:
                log.error(f"Ошибка обработки сообщения: {e}", exc_info=True)
                try:
                    await event.respond(f"❌ Ошибка обработки: {e}")
                except Exception:
                    pass

    # ── Запуск Userbot ────────────────────────────────────────────────────────
    async def start(self):
        if not IS_BACKGROUND:
            print("\n" + "═"*60)
            print("   PC Assistant Userbot v4.5  |  Telegram Desktop API")
            print("═"*60)
            print(f"   API ID       : {TELEGRAM_API_ID} (Telegram Desktop, встроенный)")
            print(f"   Session      : {SESSION_NAME}.session")
            print(f"   Автозагрузка : {'ВКЛЮЧЕНА ✅' if is_startup_enabled() else 'ВЫКЛЮЧЕНА ❌'}")
            print(f"   psutil       : {'✅' if PSUTIL_OK else '❌'}")
            print(f"   Pillow       : {'✅' if PIL_OK else '❌'}")
            print(f"   PyGetWindow  : {'✅' if PYGETWINDOW_OK else '❌'}")
            print(f"   WMI          : {'✅' if WMI_OK else '❌'}")
            print(f"   Команд ПК    : 30+ (звук, медиа, файлы, экран, сеть, cmd)")
            print("═"*60)
            print("  При первом запуске введите номер телефона (+7...)  ")
            print("  и одноразовый код подтверждения из Telegram.       ")
            print("═"*60 + "\n")

        self.setup_handlers()
        await self.client.start()

        me = await self.client.get_me()
        self.bot_user_id = me.id
        self.bot_username = me.username or self.bot_username or "noiralimai"
        global_tg_activity_logger.log(
            "system",
            f"Telegram-бот запущен: {me.first_name} (@{me.username})",
            details=f"ID: {me.id} | Сессия: {SESSION_NAME}",
            status="success"
        )
        if not IS_BACKGROUND:
            print(f"✅ Авторизован как: {me.first_name} (@{me.username})")
            print(f"   ID: {me.id}")
            print(f"\n🤖 Userbot запущен! Нажмите Ctrl+C для завершения.\n")
        else:
            log.info(f"Userbot запущен в фоновом пассивном режиме. Авторизован как {me.first_name} (@{me.username})")

        await asyncio.gather(
            self.client.run_until_disconnected(),
            self.console_listener(),
            self.bridge_listener(),
        )

# ─────────────────────────────────────────────────────────────────────────────
#  ТОЧКА ВХОДА (CLI PARSER & APP LAUNCHER)
# ─────────────────────────────────────────────────────────────────────────────

def main():
    global IS_BACKGROUND

    args = sys.argv[1:]

    # Управление автозагрузкой из командной строки
    if "--install-startup" in args:
        print(set_startup(True))
        sys.exit(0)

    if "--uninstall-startup" in args:
        print(set_startup(False))
        sys.exit(0)

    if "--status-startup" in args:
        status = "ВКЛЮЧЕНА ✅" if is_startup_enabled() else "ВЫКЛЮЧЕНА ❌"
        print(f"Автозагрузка Windows: {status}\nКоманда: {get_startup_command()}")
        sys.exit(0)

    # Фоновый запуск без окна консоли
    if "--hidden" in args or "--background" in args or "-b" in args:
        IS_BACKGROUND = True
        hide_console_window()

    bot = PCAssistantUserbot()
    try:
        asyncio.run(bot.start())
    except KeyboardInterrupt:
        if not IS_BACKGROUND:
            print("\n[⛔] Userbot остановлен пользователем.")


if __name__ == "__main__":
    main()
