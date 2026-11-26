"""
app_manager.py - Умный диспетчер запуска и завершения приложений для ПК-Помощника.
Поддерживает:
1. Распознавание кириллических названий программ (стим -> steam, эпик геймс -> epic games, тонкипер -> tonkeeper).
2. Поиск программ на всех дисках (C:, D: и др.), в ярлыках меню «Пуск», на Рабочем столе и реестре.
3. Полное закрытие программ (taskkill tree + psutil kill).
"""

import os
import sys
import re
import glob
import json
import time
import stat
import shutil
import psutil
import subprocess
import string
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Any
from difflib import SequenceMatcher

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from shared.process_utils import (
    build_shutdown_args,
    open_with_os,
    resolve_windows_unquoted_executable,
    split_command_args,
)
from shared.system_event_hub import emit_event, emit_probe

try:
    import winreg
    HAS_WINREG = True
except ImportError:
    HAS_WINREG = False

try:
    import ctypes
    from ctypes import wintypes
    import win32api
    import win32con
    import win32gui
    import win32process
    import win32service
    HAS_WIN32 = True
except ImportError:
    HAS_WIN32 = False

if HAS_WIN32:
    class STARTUPINFOW(ctypes.Structure):
        _fields_ = [
            ('cb', wintypes.DWORD),
            ('lpReserved', wintypes.LPWSTR),
            ('lpDesktop', wintypes.LPWSTR),
            ('lpTitle', wintypes.LPWSTR),
            ('dwX', wintypes.DWORD),
            ('dwY', wintypes.DWORD),
            ('dwXSize', wintypes.DWORD),
            ('dwYSize', wintypes.DWORD),
            ('dwXCountChars', wintypes.DWORD),
            ('dwYCountChars', wintypes.DWORD),
            ('dwFillAttribute', wintypes.DWORD),
            ('dwFlags', wintypes.DWORD),
            ('wShowWindow', wintypes.WORD),
            ('cbReserved2', wintypes.WORD),
            ('lpReserved2', ctypes.c_char_p),
            ('hStdInput', wintypes.HANDLE),
            ('hStdOutput', wintypes.HANDLE),
            ('hStdError', wintypes.HANDLE),
        ]

    class PROCESS_INFORMATION(ctypes.Structure):
        _fields_ = [
            ('hProcess', wintypes.HANDLE),
            ('hThread', wintypes.HANDLE),
            ('dwProcessId', wintypes.DWORD),
            ('dwThreadId', wintypes.DWORD),
        ]

def _resolve_antigravity_executable() -> str:
    """Динамически определяет путь к Antigravity.exe без привязки к имени пользователя."""
    env_path = os.environ.get("NOIRA_ANTIGRAVITY_PATH", "").strip().strip('"')
    if env_path:
        return os.path.expandvars(env_path)

    local_appdata = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    default_exe = local_appdata / "Programs" / "antigravity" / "Antigravity.exe"
    if default_exe.exists():
        return str(default_exe)

    which_exe = shutil.which("antigravity") or shutil.which("Antigravity")
    if which_exe:
        return which_exe
    return str(default_exe)


def _get_candidate_download_dirs() -> List[Path]:
    """Возвращает список переносимых каталогов пользователя (с опциональным NOIRA_DOWNLOADS_DIR)."""
    dirs: List[Path] = []
    custom_dir = os.environ.get("NOIRA_DOWNLOADS_DIR", "").strip().strip('"')
    if custom_dir:
        dirs.append(Path(os.path.expandvars(custom_dir)))
    for sub in ("Downloads", "Desktop", "Documents"):
        p = Path.home() / sub
        if p not in dirs:
            dirs.append(p)
    return dirs


def ensure_interactive_desktop():
    """Привязывает текущий поток к интерактивному рабочему столу пользователя WinSta0\\default."""
    if not HAS_WIN32:
        return None
    try:
        hDesk = win32service.OpenDesktop('default', 0, False, win32con.GENERIC_ALL)
        ctypes.windll.user32.SetThreadDesktop(int(hDesk))
        return hDesk
    except Exception:
        return None

def launch_interactive_native(target_path: str, args: str = "", work_dir: str = "") -> bool:
    """
    Гарантированно запускает исполняемый файл или ярлык на интерактивном рабочем столе WinSta0\\default,
    делает окно видимым и разворачивает его на передний план.
    """
    ensure_interactive_desktop()
    p_path = Path(target_path).resolve() if os.path.exists(target_path) else Path(target_path)
    if not work_dir or not os.path.exists(work_dir):
        work_dir = str(p_path.parent) if p_path.exists() else os.environ.get("USERPROFILE", "")

    final_target = str(p_path)
    final_args = args or ""

    # Если передан ярлык .lnk — извлекаем реальные свойства
    if str(p_path).lower().endswith(".lnk") and os.path.exists(p_path):
        try:
            import win32com.client
            shell = win32com.client.Dispatch("WScript.Shell")
            sc = shell.CreateShortCut(str(p_path))
            if sc.TargetPath and os.path.exists(sc.TargetPath):
                final_target = sc.TargetPath
            if sc.Arguments:
                final_args = f"{sc.Arguments} {final_args}".strip()
            if sc.WorkingDirectory and os.path.exists(sc.WorkingDirectory):
                work_dir = sc.WorkingDirectory
        except Exception:
            pass

    # Squirrel / Electron updater fix (Discord, Slack, Tonkeeper):
    if "appdata\\local" in final_target.lower():
        parent_dir = os.path.dirname(final_target)
        exe_basename = os.path.basename(final_target)
        app_folders = glob.glob(os.path.join(parent_dir, "app-*"))
        if app_folders:
            app_folders.sort(reverse=True)
            newest_dir = app_folders[0]
            real_binary = os.path.join(newest_dir, exe_basename)
            if os.path.exists(real_binary):
                if not final_args or "--processstart" not in final_args.lower():
                    final_args = f"--processStart {exe_basename}"
                work_dir = newest_dir

    # Специфический фикс для Discord: сброс IS_MINIMIZED: false
    if "discord" in final_target.lower():
        settings_file = os.path.expandvars(r"%APPDATA%\discord\settings.json")
        if os.path.exists(settings_file):
            try:
                with open(settings_file, "r", encoding="utf-8") as sf:
                    s_data = json.load(sf)
                if s_data.get("IS_MINIMIZED", False):
                    s_data["IS_MINIMIZED"] = False
                    with open(settings_file, "w", encoding="utf-8") as sf:
                        json.dump(s_data, sf, indent=2)
            except Exception:
                pass

    started = False

    # Метод 1: Win32 CreateProcessW с явным указанием lpDesktop = 'WinSta0\\default'
    if HAS_WIN32:
        try:
            si = STARTUPINFOW()
            si.cb = ctypes.sizeof(STARTUPINFOW)
            si.lpDesktop = "WinSta0\\default"
            si.dwFlags = 1  # STARTF_USESHOWWINDOW
            si.wShowWindow = 1  # SW_SHOWNORMAL

            pi = PROCESS_INFORMATION()
            cmd_line = f'"{final_target}" {final_args}'.strip()

            for flags in [0x00000008, 0, 0x00000200]:
                ret = ctypes.windll.kernel32.CreateProcessW(
                    None,
                    cmd_line,
                    None,
                    None,
                    False,
                    flags,
                    None,
                    work_dir,
                    ctypes.byref(si),
                    ctypes.byref(pi)
                )
                if ret:
                    ctypes.windll.kernel32.CloseHandle(pi.hProcess)
                    ctypes.windll.kernel32.CloseHandle(pi.hThread)
                    started = True
                    break
        except Exception:
            pass

    # Метод 2: ShellExecute
    if not started and HAS_WIN32:
        try:
            launch_file = str(p_path) if str(p_path).lower().endswith(".lnk") else final_target
            launch_prms = "" if str(p_path).lower().endswith(".lnk") else final_args
            ret_s = win32api.ShellExecute(0, "open", launch_file, launch_prms, work_dir, win32con.SW_SHOWNORMAL)
            if ret_s > 32:
                started = True
        except Exception:
            pass

    # Метод 3: os.startfile
    if not started:
        try:
            os.startfile(str(p_path))
            started = True
        except Exception:
            pass

    # Метод 4: subprocess с STARTUPINFO
    if not started:
        try:
            sinfo = subprocess.STARTUPINFO()
            sinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            sinfo.wShowWindow = win32con.SW_SHOWNORMAL if HAS_WIN32 else 1
            arg_list = split_command_args(final_args)
            if os.name == "nt" and final_target.lower().endswith((".bat", ".cmd")):
                cmd_list = ["cmd.exe", "/c", final_target] + arg_list
            else:
                cmd_list = [final_target] + arg_list
            subprocess.Popen(cmd_list, cwd=work_dir, startupinfo=sinfo, shell=False)
            started = True
        except Exception:
            pass

    # Фокусировка и вывод на передний план появившегося окна
    if started and HAS_WIN32:
        hDesk = ensure_interactive_desktop()
        app_name_lower = os.path.splitext(os.path.basename(final_target))[0].lower()
        for _ in range(6):
            time.sleep(0.5)
            found_hwnds = []
            def cb_check(hwnd, _):
                if win32gui.IsWindow(hwnd) and win32gui.IsWindowVisible(hwnd):
                    title = win32gui.GetWindowText(hwnd)
                    rect = win32gui.GetWindowRect(hwnd)
                    w = rect[2] - rect[0]
                    h = rect[3] - rect[1]
                    if w > 100 and h > 100:
                        try:
                            _, pid = win32process.GetWindowThreadProcessId(hwnd)
                            p = psutil.Process(pid)
                            if app_name_lower in p.name().lower() or (title and app_name_lower in title.lower()):
                                found_hwnds.append((hwnd, title, rect))
                        except Exception:
                            pass
                return True
            if hDesk:
                win32gui.EnumDesktopWindows(int(hDesk), cb_check, 0)
            else:
                win32gui.EnumWindows(cb_check, 0)

            if found_hwnds:
                try:
                    win32gui.ShowWindow(found_hwnds[0][0], win32con.SW_RESTORE)
                    win32gui.ShowWindow(found_hwnds[0][0], win32con.SW_SHOW)
                    ctypes.windll.user32.AllowSetForegroundWindow(-1)
                    win32gui.SetForegroundWindow(found_hwnds[0][0])
                except Exception:
                    pass
                break

    return started

# -----------------------------------------------------------------------------
# Словарь синонимов и кириллических названий
# -----------------------------------------------------------------------------
APP_ALIASES = {
    # Игровые платформы и лаунчеры
    "стим": "steam",
    "stim": "steam",
    "steam": "steam",
    "эпик": "epic games launcher",
    "эпик геймс": "epic games launcher",
    "эпикгеймс": "epic games launcher",
    "егс": "epic games launcher",
    "epic": "epic games launcher",
    "epic games": "epic games launcher",
    "epic games launcher": "epic games launcher",
    "epicgames": "epic games launcher",
    "батлнет": "battle.net",
    "баттлнет": "battle.net",
    "battle net": "battle.net",
    "battlenet": "battle.net",
    "близзард": "battle.net",
    "юплей": "ubisoft connect",
    "юбисофт": "ubisoft connect",
    "ubisoft": "ubisoft connect",
    "гог": "gog galaxy",
    "gog": "gog galaxy",

    # Крипто и кошельки
    "тонкипер": "tonkeeper",
    "тон кипер": "tonkeeper",
    "тон-кипер": "tonkeeper",
    "тон": "tonkeeper",
    "tonkeeper": "tonkeeper",
    "метамаск": "metamask",

    # Браузеры
    "браузер": "google chrome",
    "хром": "google chrome",
    "гугл хром": "google chrome",
    "chrome": "google chrome",
    "интернет": "google chrome",
    "яндекс браузер": "yandex",
    "яндекс": "yandex",
    "файрфокс": "firefox",
    "мозилла": "firefox",
    "эдж": "msedge",
    "edge": "msedge",
    "опера": "opera",
    "opera": "opera",

    # Мессенджеры и соцсети
    "дискорд": "discord",
    "диск": "discord",
    "discord": "discord",
    "телеграм": "telegram",
    "телега": "telegram",
    "тг": "telegram",
    "telegram": "telegram",
    "ватсап": "whatsapp",
    "вотсап": "whatsapp",
    "whatsapp": "whatsapp",

    # Мультимедиа
    "яндекс музыка": "яндекс музыка",
    "яндекс музыку": "яндекс музыка",
    "музыка яндекс": "яндекс музыка",
    "музыка": "яндекс музыка",
    "музыку": "яндекс музыка",
    "спотифай": "spotify",
    "споти": "spotify",
    "spotify": "spotify",
    "влц": "vlc",
    "vlc": "vlc",
    "плеер": "media player",

    # Разработка и системные утилиты
    "вс код": "code",
    "вскод": "code",
    "vscode": "code",
    "вижуал студио код": "code",
    "код": "code",
    "блокнот": "notepad",
    "notepad": "notepad",
    "калькулятор": "calc",
    "calc": "calc",
    "диспетчер задач": "taskmgr",
    "диспетчер": "taskmgr",
    "taskmgr": "taskmgr",
    "проводник": "explorer",
    "explorer": "explorer",
    "терминал": "wt",
    "консоль": "cmd",
    "командная строка": "cmd",
    "cmd": "cmd",
    "павершел": "powershell",
    "повершелл": "powershell",
    "powershell": "powershell",

    # Игры и приложения пользователя
    "counter-strike 2": "counter-strike 2",
    "counter strike 2": "counter-strike 2",
    "conter strike 2": "counter-strike 2",
    "counter-strike": "counter-strike 2",
    "counter strike": "counter-strike 2",
    "conter strike": "counter-strike 2",
    "counterstrike 2": "counter-strike 2",
    "counterstrike": "counter-strike 2",
    "cs2": "counter-strike 2",
    "cs 2": "counter-strike 2",
    "cs": "counter-strike 2",
    "csgo": "counter-strike 2",
    "cs go": "counter-strike 2",
    "cs:go": "counter-strike 2",
    "кс2": "counter-strike 2",
    "кс 2": "counter-strike 2",
    "кс": "counter-strike 2",
    "ксго": "counter-strike 2",
    "кс го": "counter-strike 2",
    "контер страйк 2": "counter-strike 2",
    "контер страйк": "counter-strike 2",
    "контр страйк 2": "counter-strike 2",
    "контр страйк": "counter-strike 2",
    "контра 2": "counter-strike 2",
    "контра": "counter-strike 2",
    "ксочка": "counter-strike 2",
    "ксочку": "counter-strike 2",
    "сапер": "сапер 20х20",
    "сапёр": "сапер 20х20",
    "сапер 20х20": "сапер 20х20",
    "сапер 20x20": "сапер 20х20",
    "minesweeper": "сапер 20х20",
    "дота": "dota 2",
    "дота 2": "dota 2",
    "доту": "dota 2",
    "dota": "dota 2",
    "dota 2": "dota 2",
    "фар край": "far cry 5",
    "фар край 5": "far cry 5",
    "far cry": "far cry 5",
    "far cry 5": "far cry 5",
    "фар край 3": "far cry® 3",
    "far cry 3": "far cry® 3",
    "роблокс": "roblox player",
    "roblox": "roblox player",
    "геометри даш": "geometry dash",
    "геометрия даш": "geometry dash",
    "geometry dash": "geometry dash",
    "хои": "hearts of iron iv",
    "хойка": "hearts of iron iv",
    "хой 4": "hearts of iron iv",
    "hearts of iron": "hearts of iron iv",
    "hearts of iron iv": "hearts of iron iv",
    "сонс оф зе форест": "sons of the forest",
    "sons of the forest": "sons of the forest",
    "саундпад": "soundpad",
    "саунд пад": "soundpad",
    "soundpad": "soundpad",
    "томб райдер": "tomb raider",
    "tomb raider": "tomb raider",
    "лариска": "tomb raider",
    "кэпкат": "capcut",
    "капкат": "capcut",
    "capcut": "capcut",
    "чит энджин": "cheat engine",
    "чит": "cheat engine",
    "cheat engine": "cheat engine",
    "асус": "asus glidex",
    "glidex": "asus glidex",
    "мс ай": "msi center",
    "msi center": "msi center",
    "хойоверс": "hoyoplay",
    "хойоплей": "hoyoplay",
    "hoyoplay": "hoyoplay",
    "торрент": "utorrent",
    "юторрент": "utorrent",
    "кьюбитт": "qbittorrent",
    "qbittorrent": "qbittorrent",
    "обзор": "obs64",
    "обс": "obs64",
    "obs": "obs64",
    "аюграм": "ayugram",
    "аюграмм": "ayugram",
    "аюграма": "ayugram",
    "аюграму": "ayugram",
    "аюграме": "ayugram",
    "аюграмме": "ayugram",
    "аю грамм": "ayugram",
    "аю грам": "ayugram",
    "аю грэм": "ayugram",
    "аюгрэм": "ayugram",
    "аюуграм": "ayugram",
    "айюграм": "ayugram",
    "эйюграм": "ayugram",
    "эюграм": "ayugram",
    "июграм": "ayugram",
    "а ю грам": "ayugram",
    "а я грам": "ayugram",
    "ая грам": "ayugram",
    "ауграм": "ayugram",
    "ayugram": "ayugram",
    "ayugramm": "ayugram",
    "ayu gram": "ayugram",
    "ayougram": "ayugram",
    "augram": "ayugram",
    "iogram": "ayugram",
    "iugram": "ayugram",
    "ugram": "ayugram",
    "a u gram": "ayugram",
    "a you gram": "ayugram",
    "are you gram": "ayugram",
    "team fortress 2": "team fortress 2",
    "tf2": "team fortress 2",
    "тф2": "team fortress 2",
    "тим фортресс 2": "team fortress 2",
    "hello charlotte": "hello charlotte",
    "хэллоу шарлотта": "hello charlotte",
    "wallpaper engine": "wallpaper engine",
    "волпейпер энжин": "wallpaper engine",
    "gta 5": "gta 5",
    "gta v": "gta 5",
    "гта 5": "gta 5",
    "гта": "gta 5",
    "valorant": "valorant",
    "валорант": "valorant",
    "minecraft": "minecraft",
    "майнкрафт": "minecraft",
    "genshin impact": "genshin impact",
    "геншин": "genshin impact",
    "fortnite": "fortnite",
    "фортнайт": "fortnite",
    "pubg": "pubg",
    "пабг": "pubg",
    "apex legends": "apex legends",
    "апекс": "apex legends",
    "rust": "rust",
    "раст": "rust",
    "cyberpunk 2077": "cyberpunk 2077",
    "киберпанк": "cyberpunk 2077",
    "witcher 3": "witcher 3",
    "ведьмак 3": "witcher 3",
    "ведьмак": "witcher 3",
}

# Таблица транслитерации
CYRILLIC_TO_LATIN = {
    'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'д': 'd', 'е': 'e', 'ё': 'yo',
    'ж': 'zh', 'з': 'z', 'и': 'i', 'й': 'y', 'к': 'k', 'л': 'l', 'м': 'm',
    'н': 'n', 'о': 'o', 'п': 'p', 'р': 'r', 'с': 's', 'т': 't', 'у': 'u',
    'ф': 'f', 'х': 'h', 'ц': 'ts', 'ч': 'ch', 'ш': 'sh', 'щ': 'sch',
    'ъ': '', 'ы': 'y', 'ь': '', 'э': 'e', 'ю': 'yu', 'я': 'ya'
}

def transliterate(text: str) -> str:
    """Транслитерирует русские слова в латиницу."""
    res = []
    for ch in text.lower():
        res.append(CYRILLIC_TO_LATIN.get(ch, ch))
    return "".join(res)

def normalize_name(name: str) -> str:
    """Удаляет лишние символы и приводит к нижнему регистру."""
    return "".join(ch for ch in name.lower() if ch.isalnum() or ch in " _-").strip()


# -----------------------------------------------------------------------------
# Индексатор установленных приложений
# -----------------------------------------------------------------------------
class AppIndexer:
    """Индексирует ярлыки и исполняемые файлы на всех дисках."""

    INDEX_CACHE_FILE = Path(__file__).resolve().parent / "app_index.json"

    def __init__(self):
        self.apps: Dict[str, str] = {}
        self.load_cache()
        if not self.apps:
            self.refresh_index()

    def load_cache(self):
        if self.INDEX_CACHE_FILE.exists():
            try:
                with open(self.INDEX_CACHE_FILE, "r", encoding="utf-8") as f:
                    self.apps = json.load(f)
            except Exception:
                self.apps = {}

    def save_cache(self):
        try:
            self.INDEX_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
            with open(self.INDEX_CACHE_FILE, "w", encoding="utf-8") as f:
                json.dump(self.apps, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def get_available_drives(self) -> List[str]:
        """Возвращает список всех доступных дисков (C:, D: и т.д.)."""
        drives = []
        if os.name == "nt":
            for letter in string.ascii_uppercase:
                drive = f"{letter}:\\"
                if os.path.exists(drive):
                    drives.append(drive)
        else:
            drives.append("/")
        return drives

    def refresh_index(self):
        """Сканирует меню Пуск, Рабочий стол и стандартные папки на всех дисках."""
        index: Dict[str, str] = {}

        # 1. Меню «Пуск» и Рабочий стол (самый надежный и быстрый источник)
        user_profile = os.environ.get("USERPROFILE", "")
        prog_data = os.environ.get("ProgramData", "")
        app_data = os.environ.get("APPDATA", "")

        priority_dirs = [
            os.path.join(prog_data, r"Microsoft\Windows\Start Menu\Programs"),
            os.path.join(app_data, r"Microsoft\Windows\Start Menu\Programs"),
            os.path.join(user_profile, "Desktop"),
            r"C:\Users\Public\Desktop",
            os.path.join(user_profile, r"AppData\Local\Programs"),
        ]

        for p_dir in priority_dirs:
            if os.path.exists(p_dir):
                for ext in ["*.lnk", "*.exe", "*.url"]:
                    for f_path in glob.glob(os.path.join(p_dir, f"**/{ext}"), recursive=True):
                        base = Path(f_path).stem.lower().strip()
                        # Исключаем деинсталляторы и справку
                        if any(ign in base for ign in ["uninstall", "удалить", "unins", "readme", "help"]):
                            continue
                        if base not in index:
                            index[base] = f_path

        # 2. Сканирование Program Files на всех дисках (до глубины 3)
        for drive in self.get_available_drives():
            candidate_roots = [
                os.path.join(drive, "Program Files"),
                os.path.join(drive, "Program Files (x86)"),
                os.path.join(drive, "Games"),
                os.path.join(drive, "SteamLibrary"),
            ]
            for root_dir in candidate_roots:
                if os.path.exists(root_dir):
                    try:
                        for root, dirs, files in os.walk(root_dir):
                            # Ограничиваем глубину сканирования
                            rel = Path(root).relative_to(root_dir)
                            if len(rel.parts) > 3:
                                dirs.clear()
                                continue
                            for f in files:
                                if f.lower().endswith(".exe"):
                                    stem = Path(f).stem.lower().strip()
                                    if any(ign in stem for ign in ["uninstall", "unins", "setup", "helper", "crash", "reporter", "update"]):
                                        continue
                                    if stem not in index:
                                        index[stem] = os.path.join(root, f)
                    except Exception:
                        pass

        # 3. Стандартные системные утилиты Windows
        system32 = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
        system_tools = {
            "notepad": os.path.join(system32, "notepad.exe"),
            "calc": os.path.join(system32, "calc.exe"),
            "taskmgr": os.path.join(system32, "taskmgr.exe"),
            "cmd": os.path.join(system32, "cmd.exe"),
            "powershell": os.path.join(system32, r"WindowsPowerShell\v1.0\powershell.exe"),
            "explorer": os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "explorer.exe"),
            "cleanmgr": os.path.join(system32, "cleanmgr.exe"),
            "resmon": os.path.join(system32, "resmon.exe"),
            "devmgmt": os.path.join(system32, "devmgmt.msc"),
        }
        for k, v in system_tools.items():
            if os.path.exists(v):
                index[k] = v

        self.apps = index
        self.save_cache()
        return len(self.apps)

    def find_app_path(self, query: str) -> Optional[str]:
        """Ищет путь к приложению по русскому или английскому названию."""
        raw = query.lower().strip()

        # 1. Проверяем словарь алиасов
        target_name = APP_ALIASES.get(raw, raw)
        target_norm = normalize_name(target_name)
        translit_norm = normalize_name(transliterate(raw))

        # 2. Точное совпадение ключа в индексе
        for key in [raw, target_name, target_norm, translit_norm]:
            if key in self.apps:
                return self.apps[key]

        # 3. Подстрока в ключе индекса (целевое имя содержится в ключе приложения)
        for key, path in self.apps.items():
            if target_norm and (target_norm in key or (key in target_norm and len(key) >= 4 and len(key) >= len(target_norm) * 0.75)):
                return path
            if translit_norm and (translit_norm in key or (key in translit_norm and len(key) >= 4 and len(key) >= len(translit_norm) * 0.75)):
                return path

        # 4. Fuzzy matching (нечеткий поиск с порогом > 0.75)
        best_match = None
        best_ratio = 0.75
        for key, path in self.apps.items():
            r1 = SequenceMatcher(None, target_norm, key).ratio()
            r2 = SequenceMatcher(None, translit_norm, key).ratio()
            r = max(r1, r2)
            if r > best_ratio:
                best_ratio = r
                best_match = path

        if best_match:
            return best_match

        # 5. Быстрый поиск в стандартных папках программ при отсутствии в индексе
        return self._deep_drive_search(target_norm or translit_norm)

    def _deep_drive_search(self, name: str, max_depth: int = 2) -> Optional[str]:
        """Быстрый поиск только в стандартных каталогах программ с ограничением глубины (не блокирует систему)."""
        if not name or len(name) < 3:
            return None
        target_exe = f"{name}.exe"
        search_dirs = [
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
            os.path.expandvars(r"%LOCALAPPDATA%\Programs")
        ]
        for base in search_dirs:
            if not os.path.exists(base):
                continue
            try:
                for root, dirs, files in os.walk(base):
                    rel = os.path.relpath(root, base)
                    if rel != "." and len(Path(rel).parts) >= max_depth:
                        dirs.clear()
                    for f in files:
                        if f.lower() == target_exe:
                            full_path = os.path.join(root, f)
                            self.apps[name] = full_path
                            self.save_cache()
                            return full_path
            except Exception:
                pass
        return None


# -----------------------------------------------------------------------------
# Менеджер процессов: полное закрытие
# -----------------------------------------------------------------------------
class ProcessManager:
    """Находит и полностью завершает запущенные процессы."""

    _steam_installdirs_cache: Dict[str, List[str]] = {}
    _steam_cache_ts: float = 0.0

    _SYSTEM_PROTECTED_EXES = {
        "explorer.exe",
        "csrss.exe",
        "lsass.exe",
        "winlogon.exe",
        "dwm.exe",
        "services.exe",
        "smss.exe",
        "pcassistant.exe",
        "python.exe",
        "pythonw.exe",
    }

    _BROWSER_EXES = {
        "chrome.exe",
        "msedge.exe",
        "firefox.exe",
        "opera.exe",
        "yandex.exe",
        "browser.exe",
        "brave.exe",
    }

    @staticmethod
    def _clean_process_query(app_query: str) -> str:
        raw = (app_query or "").strip()
        raw = re.sub(r"(?:\.exe|\s+exe)$", "", raw, flags=re.IGNORECASE).strip()
        return raw

    @classmethod
    def _get_steam_installdirs(cls) -> Dict[str, List[str]]:
        """Кэширует соответствие названий игр Steam -> имена папок установки для поиска любых .exe игр."""
        now = time.monotonic()
        if cls._steam_installdirs_cache and (now - cls._steam_cache_ts) < 30.0:
            return cls._steam_installdirs_cache

        mapping: Dict[str, List[str]] = {}
        vdf_candidates = [
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Steam" / "steamapps" / "libraryfolders.vdf",
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Steam" / "steamapps" / "libraryfolders.vdf",
        ]
        lib_dirs: List[Path] = []
        for vdf in vdf_candidates:
            if not vdf.exists():
                continue
            try:
                txt = vdf.read_text(encoding="utf-8", errors="ignore")
                for p in re.findall(r'"path"\s+"([^"]+)"', txt):
                    steamapps = Path(p.replace("\\\\", "\\")) / "steamapps"
                    if steamapps.exists() and steamapps not in lib_dirs:
                        lib_dirs.append(steamapps)
            except Exception:
                pass
            if vdf.parent.exists() and vdf.parent not in lib_dirs:
                lib_dirs.append(vdf.parent)

        for lib in lib_dirs:
            try:
                for acf in lib.glob("appmanifest_*.acf"):
                    atxt = acf.read_text(encoding="utf-8", errors="ignore")
                    nm = re.search(r'"name"\s+"([^"]+)"', atxt)
                    ins = re.search(r'"installdir"\s+"([^"]+)"', atxt)
                    if nm and ins:
                        gname = normalize_name(nm.group(1))
                        idir = ins.group(1).strip().lower()
                        if gname and idir:
                            mapping.setdefault(gname, [])
                            if idir not in mapping[gname]:
                                mapping[gname].append(idir)
            except Exception:
                continue

        cls._steam_installdirs_cache = mapping
        cls._steam_cache_ts = now
        return mapping

    @staticmethod
    def resolve_process_names(app_query: str) -> List[str]:
        """Преобразует название программы в возможные имена исполняемых файлов."""
        cleaned = ProcessManager._clean_process_query(app_query)
        lower = cleaned.lower().strip()
        canonical = APP_ALIASES.get(lower, lower)
        canonical_no_space = canonical.replace(" ", "")
        trans = transliterate(lower)

        candidates = {
            canonical,
            canonical_no_space,
            canonical.replace("-", ""),
            canonical.replace(" ", "").replace("-", ""),
            trans,
            trans.replace(" ", ""),
            lower,
            lower.replace(" ", ""),
        }

        # Специфические системные процессы и крупные игры
        specific_maps = {
            "antigravity": ["antigravity.exe"],
            "антигравити": ["antigravity.exe"],
            "dota 2": ["dota2.exe"],
            "dota2": ["dota2.exe"],
            "дота": ["dota2.exe"],
            "дота 2": ["dota2.exe"],
            "доту": ["dota2.exe"],
            "counter-strike 2": ["cs2.exe", "csgo.exe"],
            "counter strike 2": ["cs2.exe", "csgo.exe"],
            "cs2": ["cs2.exe", "csgo.exe"],
            "hearts of iron iv": ["hoi4.exe", "dowser.exe"],
            "hoi4": ["hoi4.exe", "dowser.exe"],
            "team fortress 2": ["tf_win64.exe", "tf.exe"],
            "tf2": ["tf_win64.exe", "tf.exe"],
            "sons of the forest": ["sonsoftheforest.exe"],
            "geometry dash": ["geometrydash.exe"],
            "tomb raider": ["tombraider.exe"],
            "hello charlotte": ["game.exe", "game_original.exe"],
            "wallpaper engine": ["wallpaper64.exe", "wallpaper32.exe"],
            "soundpad": ["soundpad.exe"],
            "ayugram": ["ayugram.exe"],
            "ayugramm": ["ayugram.exe"],
            "ayu gram": ["ayugram.exe"],
            "аюграм": ["ayugram.exe"],
            "аюграмм": ["ayugram.exe"],
            "аю грамм": ["ayugram.exe"],
            "gta 5": ["gta5.exe", "gta5_enhanced.exe", "playgtav.exe"],
            "gta v": ["gta5.exe", "gta5_enhanced.exe", "playgtav.exe"],
            "valorant": ["valorant-win64-shipping.exe", "valorant.exe"],
            "minecraft": ["javaw.exe", "minecraft.exe", "minecraftlauncher.exe"],
            "genshin impact": ["genshinimpact.exe", "yuanshen.exe"],
            "roblox": ["robloxplayerbeta.exe", "robloxplayerlauncher.exe"],
            "fortnite": ["fortniteclient-win64-shipping.exe"],
            "pubg": ["tslgame.exe"],
            "apex legends": ["r5apex.exe", "r5apex_dx12.exe"],
            "rust": ["rustclient.exe", "rust.exe"],
            "cyberpunk 2077": ["cyberpunk2077.exe"],
            "witcher 3": ["witcher3.exe"],
            "steam": ["steam.exe", "steamwebhelper.exe"],
            "epic": ["epicgameslauncher.exe", "epicwebhelper.exe"],
            "epic games": ["epicgameslauncher.exe", "epicwebhelper.exe"],
            "epic games launcher": ["epicgameslauncher.exe", "epicwebhelper.exe"],
            "tonkeeper": ["tonkeeper.exe"],
            "chrome": ["chrome.exe"],
            "google chrome": ["chrome.exe"],
            "discord": ["discord.exe"],
            "telegram": ["telegram.exe"],
            "яндекс музыка": ["яндекс музыка.exe", "yandexmusic.exe", "music.exe"],
            "spotify": ["spotify.exe"],
            "code": ["code.exe"],
            "notepad": ["notepad.exe"],
            "calc": ["calculatorapp.exe", "calc.exe"],
            "taskmgr": ["taskmgr.exe"],
        }

        exe_names = []
        for cand in list(candidates):
            if cand in specific_maps:
                exe_names.extend(specific_maps[cand])
            if cand:
                exe_names.append(f"{cand}.exe")

        return list(dict.fromkeys(exe_names))

    @staticmethod
    def _is_user_admin() -> bool:
        if os.name != "nt":
            return False
        try:
            import ctypes

            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False

    @classmethod
    def _elevated_kill_pids(cls, pids: List[int]) -> bool:
        """Штатный запрос UAC (`ShellExecuteExW` с verb `runas`) для завершения процессов с правами администратора."""
        if os.name != "nt" or not pids or os.environ.get("PYTEST_CURRENT_TEST"):
            return False
        try:
            import ctypes
            from ctypes import wintypes

            class _SHELLEXECUTEINFOW(ctypes.Structure):
                _fields_ = [
                    ("cbSize", wintypes.DWORD),
                    ("fMask", wintypes.ULONG),
                    ("hwnd", wintypes.HWND),
                    ("lpVerb", wintypes.LPCWSTR),
                    ("lpFile", wintypes.LPCWSTR),
                    ("lpParameters", wintypes.LPCWSTR),
                    ("lpDirectory", wintypes.LPCWSTR),
                    ("nShow", ctypes.c_int),
                    ("hInstApp", wintypes.HINSTANCE),
                    ("lpIDList", ctypes.c_void_p),
                    ("lpClass", wintypes.LPCWSTR),
                    ("hkeyClass", wintypes.HKEY),
                    ("dwHotKey", wintypes.DWORD),
                    ("hIconOrMonitor", wintypes.HANDLE),
                    ("hProcess", wintypes.HANDLE),
                ]

            params = "/F /T " + " ".join(f"/PID {int(pid)}" for pid in pids)
            sei = _SHELLEXECUTEINFOW()
            sei.cbSize = ctypes.sizeof(_SHELLEXECUTEINFOW)
            sei.fMask = 0x00000040  # SEE_MASK_NOCLOSEPROCESS
            sei.lpVerb = "runas"
            sei.lpFile = "taskkill.exe"
            sei.lpParameters = params
            sei.nShow = 0  # SW_HIDE

            if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(sei)):
                return False
            if sei.hProcess:
                ctypes.windll.kernel32.WaitForSingleObject(sei.hProcess, 15000)
                ctypes.windll.kernel32.CloseHandle(sei.hProcess)
            return True
        except Exception:
            return False

    @classmethod
    def kill_application(cls, app_query: str) -> Tuple[bool, str, int]:
        """
        Полностью завершает работу приложения или игры:
        1. Ищет процессы по имени .exe, папке установки (включая Steam installdir) и заголовкам окон.
        2. Отправляет WM_CLOSE видимым окнам цели, затем taskkill /F (/T и точечно по PID) + psutil.kill.
        3. При «Отказано в доступе» (игра/лаунчер запущены от имени администратора) предлагает штатный UAC.
        4. Проверяет реальное завершение процессов и никогда не рапортует успех, если процесс выжил.
        """
        cleaned_query = cls._clean_process_query(app_query)
        lower_q = cleaned_query.lower().strip()
        canonical_q = APP_ALIASES.get(lower_q, lower_q)
        possible_exes = [name.lower() for name in cls.resolve_process_names(cleaned_query)]
        clean_query = normalize_name(cleaned_query)
        clean_canonical = normalize_name(canonical_q)
        compact_terms = {
            t.replace(" ", "").replace("-", "")
            for t in (clean_query, clean_canonical, normalize_name(transliterate(lower_q)))
            if len(t.replace(" ", "").replace("-", "")) >= 3
        }
        installdir_terms = set()
        steam_dirs = cls._get_steam_installdirs()
        for key in (clean_query, clean_canonical):
            if key in steam_dirs:
                for idir in steam_dirs[key]:
                    installdir_terms.add(f"\\common\\{idir}\\")

        own_pid = os.getpid()
        target_pids = set()
        matched_names = set()
        is_explicit_applet = any(w in lower_q for w in ("applet", "lghub", "интеграц"))

        for proc in psutil.process_iter(['pid', 'name', 'exe']):
            try:
                pid = int(proc.info['pid'])
                if pid == own_pid:
                    continue
                p_name = (proc.info['name'] or '').lower()
                p_exe = (proc.info['exe'] or '').lower()

                if p_name in cls._SYSTEM_PROTECTED_EXES:
                    continue
                if not is_explicit_applet and ("\\lghub\\integrations\\" in p_exe or p_name == "dota2arxapplet.exe"):
                    continue

                # 1. Точное совпадение .exe
                if p_name in possible_exes:
                    target_pids.add(pid)
                    matched_names.add(p_name)
                    continue

                # 2. Совпадение по папке установленной игры Steam (например dota 2 beta / Hello Charlotte)
                if p_exe and installdir_terms and any(term in p_exe for term in installdir_terms):
                    if not any(ig in p_name for ig in ("crashhandler", "crashreporter", "unins")):
                        target_pids.add(pid)
                        matched_names.add(p_name)
                        continue

                # 3. Компактное/подстрочное совпадение по имени процесса и пути
                p_name_compact = Path(p_name).stem.replace(" ", "").replace("-", "")
                p_exe_compact = p_exe.replace(" ", "").replace("-", "")
                if any(term in p_name_compact or term in p_exe_compact for term in compact_terms):
                    target_pids.add(pid)
                    matched_names.add(p_name)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        # 4. Дополнительно ищем по заголовку видимых окон (актуально для игр с нестандартным .exe вроде Game.exe)
        window_hwnds_by_pid: Dict[int, List[int]] = {}
        query_targets_browser = any(b.replace(".exe", "") in lower_q or k in lower_q for b in cls._BROWSER_EXES for k in ("chrome", "хром", "edge", "эдж", "firefox", "файрфокс", "opera", "опера", "браузер", "browser", "yandex"))
        search_phrases = {t for t in (lower_q, clean_query, clean_canonical, canonical_q) if len(t) >= 3}

        if HAS_WIN32:
            try:
                ensure_interactive_desktop()

                def _enum_match(hwnd, _):
                    try:
                        if not win32gui.IsWindow(hwnd) or not win32gui.IsWindowVisible(hwnd):
                            return True
                        title = (win32gui.GetWindowText(hwnd) or "").strip()
                        if not title:
                            return True
                        _, pid = win32process.GetWindowThreadProcessId(hwnd)
                        if pid == own_pid:
                            return True
                        if pid in target_pids:
                            window_hwnds_by_pid.setdefault(pid, []).append(hwnd)
                            return True
                        title_l = title.lower()
                        title_compact = re.sub(r"[\s\-]+", "", title_l)
                        if any(sp in title_l for sp in search_phrases) or any(ct in title_compact for ct in compact_terms):
                            p = psutil.Process(pid)
                            p_name = (p.name() or "").lower()
                            if p_name in cls._SYSTEM_PROTECTED_EXES:
                                return True
                            if p_name in cls._BROWSER_EXES and not query_targets_browser:
                                return True
                            target_pids.add(pid)
                            matched_names.add(p_name)
                            window_hwnds_by_pid.setdefault(pid, []).append(hwnd)
                    except Exception:
                        pass
                    return True

                win32gui.EnumWindows(_enum_match, None)
            except Exception:
                pass

        if not target_pids:
            return False, f"Приложение «{app_query}» в данный момент не запущено.", 0

        # Шаг А: Мягкое закрытие окон через WM_CLOSE (если есть видимые окна)
        posted_wm_close = False
        if HAS_WIN32 and window_hwnds_by_pid:
            for hwnds in window_hwnds_by_pid.values():
                for hwnd in hwnds:
                    try:
                        if win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0):
                            posted_wm_close = True
                    except Exception:
                        pass
            if posted_wm_close:
                time.sleep(0.25)

        # Шаг Б: Принудительное снятие оставшихся PID через taskkill (в CP866/OEM!) и psutil
        saw_access_denied = False
        for pid in list(target_pids):
            if not psutil.pid_exists(pid):
                continue
            killed_this = False
            for args in (
                ["taskkill.exe", "/F", "/T", "/PID", str(pid)],
                ["taskkill.exe", "/F", "/PID", str(pid)],
            ):
                try:
                    res = subprocess.run(
                        args,
                        capture_output=True,
                        text=True,
                        encoding="oem",
                        errors="replace",
                        timeout=5,
                    )
                    out_txt = ((res.stdout or "") + " " + (res.stderr or "")).lower()
                    if "отказано в доступе" in out_txt or "access is denied" in out_txt:
                        saw_access_denied = True
                    if res.returncode == 0 or not psutil.pid_exists(pid):
                        killed_this = True
                        break
                except Exception:
                    pass
            if not killed_this and psutil.pid_exists(pid):
                try:
                    p = psutil.Process(pid)
                    p.kill()
                except psutil.AccessDenied:
                    saw_access_denied = True
                except psutil.NoSuchProcess:
                    pass
                except Exception:
                    pass

        time.sleep(0.2)
        surviving = [pid for pid in target_pids if psutil.pid_exists(pid)]

        # Шаг В: Если игра/процесс запущен от имени администратора (High IL) — пробуем штатный UAC
        if surviving and saw_access_denied and not cls._is_user_admin():
            if cls._elevated_kill_pids(surviving):
                time.sleep(0.25)
                surviving = [pid for pid in target_pids if psutil.pid_exists(pid)]

        names_str = ", ".join(sorted(matched_names)) if matched_names else app_query
        closed_count = len(target_pids) - len(surviving)

        if surviving:
            if saw_access_denied:
                msg = (
                    f"Не удалось закрыть «{app_query}» ({names_str}): "
                    f"процесс запущен с правами администратора (отказано в доступе). "
                    f"Подтвердите UAC или запустите NoiraLimai от имени администратора."
                )
            else:
                msg = f"Не удалось полностью закрыть «{app_query}» ({names_str}): активных процессов осталось {len(surviving)}."
            emit_event("noira", "WARNING", "AppManager", msg)
            return False, msg, closed_count

        msg = f"Программа «{app_query}» ({names_str}) успешно и полностью закрыта (завершено процессов: {len(target_pids)})."
        return True, msg, len(target_pids)

    @classmethod
    def find_and_restore_window(cls, app_query: str) -> bool:
        """Ищет уже открытое или скрытое в трее окно запущенной программы и выводит его на передний план."""
        if not HAS_WIN32:
            return False
        clean_query = normalize_name(app_query)

        # Проводник Windows является системной оболочкой рабочего стола (explorer.exe всегда запущен).
        # Для него не восстанавливаем системный рабочий стол Program Manager.
        if clean_query in ["explorer", "проводник", "проводник windows", "мой компьютер", "этот компьютер"]:
            return False

        hDesk = ensure_interactive_desktop()
        possible_exes = [name.lower() for name in cls.resolve_process_names(app_query)]
        running_pids = set()

        for proc in psutil.process_iter(['pid', 'name', 'exe']):
            try:
                p_name = (proc.info['name'] or '').lower()
                p_exe = (proc.info['exe'] or '').lower()
                exe_name = Path(p_exe).name.lower() if p_exe else ""

                # Игнорируем внутренние фоновые процессы бота и вспомогательные скрипты
                if p_name in ["pcassistant.exe", "python.exe", "pythonw.exe"]:
                    continue

                if p_name in possible_exes or exe_name in possible_exes or (clean_query and len(clean_query) >= 3 and (clean_query in p_name or clean_query in exe_name)):
                    running_pids.add(proc.info['pid'])
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        if not running_pids:
            return False

        found_hwnds = []
        def cb(hwnd, _):
            if win32gui.IsWindow(hwnd):
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                try:
                    p = psutil.Process(pid)
                    p_name = p.name().lower()
                    title = win32gui.GetWindowText(hwnd).strip()
                    title_l = title.lower()

                    # Пропускаем служебные скрытые окна фреймворков, системного десктопа и PyInstaller
                    if not title or "pyinstaller" in title_l or "hidden window" in title_l or "olemainthreadwndname" in title_l or "program manager" in title_l or title_l in ["progman", "workerw", "start"]:
                        return True

                    rect = win32gui.GetWindowRect(hwnd)
                    w = rect[2] - rect[0]
                    h = rect[3] - rect[1]
                    matches_pid = (pid in running_pids)
                    matches_kw = (clean_query and clean_query in p_name) or (clean_query and title and clean_query in title.lower())
                    if matches_pid or matches_kw:
                        if w > 50 and h > 50:
                            found_hwnds.append((hwnd, title, p_name, rect))
                except Exception:
                    pass
            return True

        if hDesk:
            win32gui.EnumDesktopWindows(int(hDesk), cb, 0)
        else:
            win32gui.EnumWindows(cb, 0)

        if not found_hwnds:
            return False

        found_hwnds.sort(key=lambda item: (1 if item[1] else 0, (item[3][2]-item[3][0]) * (item[3][3]-item[3][1])), reverse=True)
        top_hwnd = found_hwnds[0][0]
        try:
            win32gui.ShowWindow(top_hwnd, win32con.SW_RESTORE)
            win32gui.ShowWindow(top_hwnd, win32con.SW_SHOW)
            ctypes.windll.user32.AllowSetForegroundWindow(-1)
            win32gui.SetForegroundWindow(top_hwnd)
            return True
        except Exception:
            return True


# -----------------------------------------------------------------------------
# Менеджер удаления файлов и приложений (с приоритетным поиском uninstaller)
# -----------------------------------------------------------------------------
class DeletionManager:
    """
    Управляет удалением файлов, папок и приложений на ПК.
    Принцип работы:
    1. Находит целевой объект (файл, папку, установленную программу или ярлык).
    2. Ищет в корневой папке объекта деинсталлятор (unins*.exe, *uninstall*.exe, uninst*.exe и др.).
       Также проверяет системный реестр Windows (UninstallString).
    3. Если деинсталлятор НАЙДЕН:
       - Завершает активные процессы приложения.
       - Запускает найденный uninstaller для корректной деинсталляции.
    4. Если деинсталлятор НЕ НАЙДЕН:
       - Выполняет прямое удаление файла или папки с диска.
       - Защищает критические системные каталоги Windows.
    """

    UNINSTALLER_PATTERNS = [
        "unins*.exe", "*uninstall*.exe", "*uninstaller*.exe", "uninst*.exe",
        "uninstall*.bat", "uninstall*.cmd", "uninstaller*.bat", "uninstaller*.cmd",
        "*remove*.exe"
    ]

    GENERIC_ROOT_NAMES = {
        "desktop", "downloads", "documents", "temp", "tmp", "windows", "system32", "users"
    }

    @classmethod
    def is_critical_path(cls, path: Path) -> bool:
        try:
            resolved = path.resolve()
        except Exception:
            return True

        if str(resolved).rstrip("\\/") in [f"{c}:" for c in string.ascii_uppercase] or len(resolved.parts) <= 1:
            return True

        lower = str(resolved).lower()
        userprofile = os.environ.get("USERPROFILE", "").lower()
        systemroot = os.environ.get("SystemRoot", r"c:\windows").lower()
        prog_files = os.environ.get("ProgramFiles", r"c:\program files").lower()
        prog_files_x86 = os.environ.get("ProgramFiles(x86)", r"c:\program files (x86)").lower()

        if lower in [systemroot, prog_files, prog_files_x86, userprofile, r"c:\windows\system32", r"c:\windows"]:
            return True
        return False

    @classmethod
    def find_uninstaller_in_dir(cls, directory: Path) -> Optional[Path]:
        if not directory.exists() or not directory.is_dir():
            return None

        if directory.name.lower() in cls.GENERIC_ROOT_NAMES:
            return None

        for pattern in cls.UNINSTALLER_PATTERNS:
            try:
                matches = list(directory.glob(pattern))
                if matches:
                    for m in matches:
                        if m.is_file():
                            return m
            except Exception:
                continue
        return None

    @classmethod
    def find_registry_uninstaller(cls, app_name_or_dir: str) -> Optional[Dict[str, str]]:
        if not HAS_WINREG:
            return None

        roots = [
            (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall")
        ]
        query = str(app_name_or_dir).lower().strip()
        if not query or len(query) < 3:
            return None

        # Защита от случайного совпадения тестовых и служебных слов с именами программ
        DANGEROUS_GENERIC_WORDS = {
            "test", "temp", "tmp", "new", "folder", "dir", "file", "app", "txt", "exe",
            "папка", "файл", "документ", "программа", "тест", "проект"
        }
        if query in DANGEROUS_GENERIC_WORDS:
            return None

        # Check if query is a path or an app name
        is_path_query = ("\\" in query or "/" in query or ":" in query)

        for root, subkey in roots:
            try:
                with winreg.OpenKey(root, subkey) as k:
                    num_subkeys = winreg.QueryInfoKey(k)[0]
                    for i in range(num_subkeys):
                        try:
                            sub = winreg.EnumKey(k, i)
                            with winreg.OpenKey(k, sub) as ak:
                                try:
                                    d_name, _ = winreg.QueryValueEx(ak, "DisplayName")
                                except OSError:
                                    d_name = ""
                                try:
                                    u_str, _ = winreg.QueryValueEx(ak, "UninstallString")
                                except OSError:
                                    u_str = ""
                                try:
                                    loc, _ = winreg.QueryValueEx(ak, "InstallLocation")
                                except OSError:
                                    loc = ""

                                if not u_str:
                                    continue

                                matched = False
                                if is_path_query and loc:
                                    try:
                                        if Path(loc).resolve() == Path(query).resolve():
                                            matched = True
                                    except Exception:
                                        pass
                                elif not is_path_query:
                                    d_lower = d_name.lower()
                                    sub_lower = sub.lower()
                                    words = set(re.findall(r'[a-zA-Z0-9_\-\u0400-\u04FF]+', d_lower))
                                    # Точное совпадение или начало названия, либо целое отдельное слово
                                    if query == d_lower or query == sub_lower:
                                        matched = True
                                    elif d_lower.startswith(query + " ") or sub_lower.startswith(query + " "):
                                        matched = True
                                    elif len(query) >= 4 and query in words:
                                        matched = True

                                if matched:
                                    return {
                                        "display_name": d_name or sub,
                                        "uninstall_string": u_str,
                                        "install_location": loc
                                    }
                        except OSError:
                            pass
            except OSError:
                pass
        return None

    @classmethod
    def resolve_target(cls, query: str, indexer: AppIndexer) -> Tuple[Optional[Path], str, Optional[Path]]:
        cleaned = query.strip()
        strip_words = [
            "удали", "удалить", "удаление", "сотри", "стереть", "снеси", "снести",
            "деинсталлируй", "деинсталлировать", "деинсталляция", "uninstall", "delete", "remove",
            "файл", "папку", "программу", "приложение", "утилиту",
            "на рабочем столе", "с рабочего стола", "на десктопе", "с десктопа",
            "пожалуйста", "плиз", "быстро", "сейчас"
        ]
        for w in strip_words:
            cleaned = re.sub(r'(^|\s)' + re.escape(w) + r'(\s|$)', ' ', cleaned, flags=re.IGNORECASE)
        cleaned = cleaned.strip("\"' ")

        if not cleaned:
            return None, query, None

        desktop = Path(os.environ.get("USERPROFILE", os.path.expanduser("~"))) / "Desktop"
        downloads = Path(os.environ.get("USERPROFILE", os.path.expanduser("~"))) / "Downloads"
        documents = Path(os.environ.get("USERPROFILE", os.path.expanduser("~"))) / "Documents"

        # 1. Direct path exists?
        p = Path(cleaned)
        if p.exists():
            return p.resolve(), p.name, None

        # 2. Check Desktop
        p_desk = desktop / cleaned
        if p_desk.exists():
            return p_desk.resolve(), p_desk.name, None

        # 2.1 Check Desktop with extensions
        for ext in [".txt", ".png", ".jpg", ".log", ".exe", ".lnk", ".zip"]:
            if (desktop / f"{cleaned}{ext}").exists():
                p_found = desktop / f"{cleaned}{ext}"
                return p_found.resolve(), p_found.name, None

        # 3. Check Downloads & Documents
        if (downloads / cleaned).exists():
            return (downloads / cleaned).resolve(), cleaned, None
        if (documents / cleaned).exists():
            return (documents / cleaned).resolve(), cleaned, None

        # 4. Check shortcuts on Desktop matching name
        if desktop.exists():
            for item in desktop.glob("*.lnk"):
                stem_lower = item.stem.lower()
                if cleaned.lower() in stem_lower or stem_lower in cleaned.lower():
                    try:
                        import win32com.client
                        shell = win32com.client.Dispatch("WScript.Shell")
                        sc = shell.CreateShortCut(str(item))
                        if sc.TargetPath:
                            if "python" in sc.TargetPath.lower() and sc.Arguments:
                                arg_path = Path(sc.Arguments.split()[0].strip("\"'"))
                                if arg_path.exists():
                                    return arg_path.resolve(), item.stem, item
                            if sc.WorkingDirectory and Path(sc.WorkingDirectory).exists():
                                return Path(sc.WorkingDirectory).resolve(), item.stem, item
                            if Path(sc.TargetPath).exists():
                                return Path(sc.TargetPath).resolve(), item.stem, item
                    except Exception:
                        pass
                    return item.resolve(), item.name, item

        # 5. Check if user requested a specific file or folder (not an application)
        is_file_or_folder_query = any(w in query.lower() for w in ["файл", "папк", "документ", "архив", "картинк"])
        is_data_ext = any(cleaned.lower().endswith(ext) for ext in [
            ".txt", ".png", ".jpg", ".jpeg", ".pdf", ".doc", ".docx", ".xls", ".xlsx",
            ".zip", ".rar", ".7z", ".json", ".csv", ".log", ".mp3", ".mp4", ".wav", ".ico"
        ])

        if not is_file_or_folder_query and not is_data_ext:
            # Check App Indexer
            app_path = indexer.find_app_path(cleaned)
            if app_path:
                p_app = Path(app_path)
                if p_app.exists():
                    return p_app.resolve(), cleaned, None

            # Check Windows Registry uninstaller
            reg_info = cls.find_registry_uninstaller(cleaned)
            if reg_info and reg_info.get("install_location"):
                p_loc = Path(reg_info["install_location"])
                if p_loc.exists():
                    return p_loc.resolve(), reg_info["display_name"], None

        return None, cleaned, None

    @classmethod
    def execute_delete_or_uninstall(cls, query: str, indexer: AppIndexer) -> Dict[str, Any]:
        target_path, display_name, shortcut_path = cls.resolve_target(query, indexer)

        reg_uninst = None
        if not target_path:
            is_file_or_folder_query = any(w in query.lower() for w in ["файл", "папк", "документ", "архив", "картинк"])
            if not is_file_or_folder_query:
                reg_uninst = cls.find_registry_uninstaller(display_name)
            if not reg_uninst:
                return {
                    "success": False,
                    "action": "not_found",
                    "display_name": display_name,
                    "message": f"Не удалось найти файл, папку или программу «{display_name}» на ПК. Проверены рабочий стол, папки пользователя и программы.",
                    "details": {"query": query}
                }

        if target_path and cls.is_critical_path(target_path):
            return {
                "success": False,
                "action": "protected",
                "display_name": display_name,
                "message": f"Удаление системного каталога «{target_path}» заблокировано встроенной защитой безопасности Windows.",
                "details": {"path": str(target_path)}
            }

        # 1. Search for uninstaller in root folder
        uninstaller_path = None
        root_dir = None

        if target_path:
            if target_path.is_file():
                root_dir = target_path.parent
                # Only look for an uninstaller if target is an executable or script application
                is_executable = target_path.suffix.lower() in [".exe", ".msi", ".bat", ".cmd", ".app"]
                if is_executable:
                    sub_names = ["bin", "app", "release", "x64", "x86", "build", "win64", "win32"]
                    if root_dir.name.lower() in sub_names or root_dir.name.lower().startswith("app-"):
                        parent_root = root_dir.parent
                    else:
                        parent_root = None

                    uninstaller_path = cls.find_uninstaller_in_dir(root_dir)
                    if not uninstaller_path and parent_root:
                        uninstaller_path = cls.find_uninstaller_in_dir(parent_root)
                        if uninstaller_path:
                            root_dir = parent_root
            else:
                root_dir = target_path
                uninstaller_path = cls.find_uninstaller_in_dir(root_dir)

        # Check registry uninstaller only for applications/directories (not for plain data files)
        is_plain_data_file = (target_path and target_path.is_file() and target_path.suffix.lower() not in [".exe", ".msi", ".bat", ".cmd"])
        if not uninstaller_path and not is_plain_data_file:
            if not reg_uninst and root_dir and root_dir.name.lower() not in cls.GENERIC_ROOT_NAMES:
                reg_uninst = cls.find_registry_uninstaller(str(root_dir)) or cls.find_registry_uninstaller(display_name)
            elif not reg_uninst:
                reg_uninst = cls.find_registry_uninstaller(display_name)

        # Case A: Uninstaller IS Found (Официальная деинсталляция)
        if uninstaller_path or (reg_uninst and reg_uninst.get("uninstall_string")):
            ProcessManager.kill_application(display_name)
            uninst_name = uninstaller_path.name if uninstaller_path else reg_uninst.get("display_name", "Официальный деинсталлятор")
            uninst_cmd = str(uninstaller_path) if uninstaller_path else reg_uninst["uninstall_string"]

            try:
                if uninstaller_path:
                    if os.name == "nt" and uninstaller_path.suffix.lower() != ".exe":
                        open_with_os(str(uninstaller_path))
                    else:
                        subprocess.Popen([str(uninstaller_path)], shell=False)
                else:
                    uninst_args = resolve_windows_unquoted_executable(split_command_args(uninst_cmd))
                    if not uninst_args:
                        raise ValueError("Пустая строка команды деинсталляции.")
                    if os.name == "nt" and uninst_args[0].lower().endswith((".bat", ".cmd")):
                        uninst_args = ["cmd.exe", "/c"] + uninst_args
                    subprocess.Popen(uninst_args, shell=False)

                return {
                    "success": True,
                    "action": "uninstall",
                    "uninstaller_found": True,
                    "display_name": display_name,
                    "uninstaller_name": uninst_name,
                    "target": str(target_path) if target_path else display_name,
                    "root_dir": str(root_dir) if root_dir else reg_uninst.get("install_location", ""),
                    "message": f"В корневой папке обнаружен деинсталлятор «{uninst_name}».\nЗапущен официальный процесс деинсталляции для безопасного удаления «{display_name}»."
                }
            except Exception as e:
                return {
                    "success": False,
                    "action": "uninstall_error",
                    "display_name": display_name,
                    "message": f"Ошибка запуска деинсталлятора «{uninst_name}»: {e}"
                }

        # Case B: NO Uninstaller -> Direct Deletion (Удалять напрямую)
        if target_path and target_path.exists():
            ProcessManager.kill_application(display_name)
            try:
                if target_path.is_file():
                    target_path.chmod(stat.S_IWRITE)
                    target_path.unlink()
                elif target_path.is_dir():
                    def handle_remove_readonly(func, path, exc_info):
                        try:
                            os.chmod(path, stat.S_IWRITE)
                            func(path)
                        except Exception:
                            pass
                    shutil.rmtree(target_path, onerror=handle_remove_readonly)

                if shortcut_path and shortcut_path.exists():
                    try:
                        shortcut_path.unlink()
                    except Exception:
                        pass

                return {
                    "success": True,
                    "action": "direct_delete",
                    "uninstaller_found": False,
                    "display_name": display_name,
                    "target": str(target_path),
                    "root_dir": str(root_dir) if root_dir else "",
                    "message": f"Деинсталлятор в корневой папке не обнаружен.\nВыполнено прямое удаление объекта «{display_name}» ({target_path})."
                }
            except Exception as e:
                return {
                    "success": False,
                    "action": "direct_delete_error",
                    "display_name": display_name,
                    "message": f"Ошибка прямого удаления «{target_path}»: {e}"
                }

        return {
            "success": False,
            "action": "error",
            "display_name": display_name,
            "message": f"Не удалось выполнить удаление для «{query}»."
        }


# -----------------------------------------------------------------------------
# Единый контроллер приложений
# -----------------------------------------------------------------------------
class ApplicationController:
    """Главный контроллер: запуск, закрытие и удаление/деинсталляция программ и файлов."""

    def __init__(self):
        self.indexer = AppIndexer()
        self.proc_mgr = ProcessManager()
        self.deletion_mgr = DeletionManager()

    def _find_messenger_executable(self, client: str) -> Optional[str]:
        """Ищет установленный исполняемый файл Telegram Desktop или AyuGram."""
        norm = str(client or "").strip().lower()
        appdata = os.environ.get("APPDATA", "")
        local_appdata = os.environ.get("LOCALAPPDATA", "")
        candidates: List[str] = []
        if norm == "ayugram":
            candidates.extend([
                os.path.join(appdata, "AyuGram Desktop", "AyuGram.exe"),
                os.path.join(local_appdata, "AyuGram Desktop", "AyuGram.exe"),
                os.path.join(appdata, "AyuGram", "AyuGram.exe"),
                os.path.join(local_appdata, "AyuGram", "AyuGram.exe"),
                os.path.join(local_appdata, "Programs", "AyuGram Desktop", "AyuGram.exe"),
                os.path.join(local_appdata, "Programs", "AyuGram", "AyuGram.exe"),
            ])
        elif norm == "telegram":
            candidates.extend([
                os.path.join(appdata, "Telegram Desktop", "Telegram.exe"),
                os.path.join(local_appdata, "Telegram Desktop", "Telegram.exe"),
                os.path.join(local_appdata, "Programs", "Telegram Desktop", "Telegram.exe"),
            ])
        for cand in candidates:
            if cand and os.path.exists(cand):
                return cand
        indexed = self.indexer.find_app_path(norm)
        if indexed and os.path.exists(indexed):
            return indexed
        return None

    def has_installed_client(self, client: str) -> bool:
        return self._find_messenger_executable(client) is not None

    def launch(self, app_query: str) -> Tuple[bool, str]:
        """Находит и гарантированно запускает программу, игру, утилиту или системную папку на интерактивном рабочем столе."""
        ensure_interactive_desktop()
        cleaned = app_query.lower().strip()
        cleaned = re.sub(r'^(мне|нам|быстро|пожалуйста|плиз|сейчас|программу|приложение|утилиту|игру|запусти|запустить|открой|открыть|включи|включить)\s+', '', cleaned).strip()
        cleaned = re.sub(r'\s+(пожалуйста|плиз|сейчас|быстро)$', '', cleaned).strip()
        if not cleaned:
            return False, "Не указано имя программы для запуска."
        emit_event("noira", "INFO", "AppManager", f"Запрос запуска приложения: {cleaned}")

        # 0. Системные команды управления питанием
        if cleaned.startswith("shutdown") or cleaned == "reboot" or cleaned == "poweroff":
            try:
                cmd_args = build_shutdown_args(cleaned)
                subprocess.Popen(cmd_args, shell=False)
                return True, f"Системная команда «{' '.join(cmd_args)}» запущена."
            except Exception as e:
                return False, f"Ошибка выполнения команды: {e}"

        # 0.05 Специальная обработка Проводника Windows (File Explorer с папками)
        is_explorer_target = cleaned in [
            "проводник", "explorer", "проводник windows", "мой компьютер", "этот компьютер",
            "файловый менеджер", "explorer.exe", "папки", "папка", "открой проводник"
        ] or cleaned.startswith("проводник ") or cleaned.startswith("explorer ")
        if is_explorer_target:
            sub_folder = ""
            if cleaned.startswith("проводник "):
                sub_folder = cleaned[len("проводник "):].strip()
            elif cleaned.startswith("explorer "):
                sub_folder = cleaned[len("explorer "):].strip()

            try:
                if sub_folder:
                    target_dir = None
                    if sub_folder in ["диск c", "диск c:", "диск с", "диск с:", "c:", "c", "с:", "с"]:
                        target_dir = "C:\\"
                    elif sub_folder in ["диск d", "диск d:", "d:", "d"]:
                        target_dir = "D:\\"
                    elif sub_folder in ["загрузки", "downloads"]:
                        target_dir = str(Path.home() / "Downloads")
                    elif sub_folder in ["рабочий стол", "десктоп", "desktop"]:
                        target_dir = str(Path.home() / "Desktop")
                    elif sub_folder in ["документы", "documents"]:
                        target_dir = str(Path.home() / "Documents")
                    elif os.path.exists(sub_folder):
                        target_dir = sub_folder

                    if target_dir and os.path.exists(target_dir):
                        launch_interactive_native("explorer.exe", f'"{target_dir}"')
                        return True, f"Папка «{sub_folder}» успешно открыта в Проводнике."

                # Гарантированно запускаем интерактивное окно Проводника (Папки / Этот компьютер)
                ok = launch_interactive_native("explorer.exe", "shell:MyComputerFolder")
                if not ok:
                    subprocess.Popen(["explorer.exe", "shell:MyComputerFolder"])
                return True, "Проводник Windows (Файловый менеджер с папками) успешно открыт."
            except Exception:
                try:
                    subprocess.Popen(["explorer.exe", "shell:MyComputerFolder"])
                    return True, "Проводник Windows успешно открыт."
                except Exception as ex:
                    return False, f"Не удалось открыть Проводник: {ex}"

        # 0.1 Проверяем, не запущена ли программа уже (в фоне или трее)
        if self.proc_mgr.find_and_restore_window(cleaned):
            return True, f"Программа «{app_query}» уже запущена и выведена на экран."

        # 1. Системные папки Windows
        system_folders = {
            "загрузки": str(Path.home() / "Downloads"),
            "downloads": str(Path.home() / "Downloads"),
            "рабочий стол": str(Path.home() / "Desktop"),
            "десктоп": str(Path.home() / "Desktop"),
            "desktop": str(Path.home() / "Desktop"),
            "документы": str(Path.home() / "Documents"),
            "documents": str(Path.home() / "Documents"),
            "изображения": str(Path.home() / "Pictures"),
            "картинки": str(Path.home() / "Pictures"),
            "pictures": str(Path.home() / "Pictures"),
            "видео": str(Path.home() / "Videos"),
            "videos": str(Path.home() / "Videos"),
            "музыка": str(Path.home() / "Music"),
            "music": str(Path.home() / "Music"),
            "диск c": "C:\\",
            "диск c:": "C:\\",
            "диск с": "C:\\",
            "диск с:": "C:\\",
            "c:": "C:\\",
            "c": "C:\\",
            "с:": "C:\\",
            "с": "C:\\",
            "диск d": "D:\\",
            "диск d:": "D:\\",
            "d:": "D:\\",
            "d": "D:\\",
        }
        for f_name, f_path in system_folders.items():
            if cleaned == f_name or cleaned == f"папка {f_name}" or cleaned == f"папку {f_name}":
                if os.path.exists(f_path):
                    try:
                        os.startfile(f_path)
                        return True, f"Папка «{f_name}» открыта в Проводнике."
                    except Exception as e:
                        return False, f"Ошибка открытия папки «{f_name}»: {e}"

        # 2. Прямые системные утилиты
        direct_tools = {
            "antigravity": _resolve_antigravity_executable(),
            "антигравити": _resolve_antigravity_executable(),
            "блокнот": "notepad.exe",
            "notepad": "notepad.exe",
            "калькулятор": "calc.exe",
            "calc": "calc.exe",
            "диспетчер задач": "taskmgr.exe",
            "диспетчер": "taskmgr.exe",
            "taskmgr": "taskmgr.exe",
            "проводник": "explorer.exe",
            "explorer": "explorer.exe",
            "командная строка": "cmd.exe",
            "консоль": "cmd.exe",
            "cmd": "cmd.exe",
            "powershell": "powershell.exe",
            "павершел": "powershell.exe",
            "терминал": "wt.exe",
            "параметры": "ms-settings:",
            "настройки": "ms-settings:",
            "панель управления": "control.exe",
        }
        for t_key, t_cmd in direct_tools.items():
            if cleaned == t_key or cleaned == f"утилита {t_key}":
                if t_cmd.endswith(".exe"):
                    p_sys = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", t_cmd)
                    if not os.path.exists(p_sys):
                        p_sys = t_cmd
                    ok = launch_interactive_native(p_sys)
                    if ok:
                        return True, f"Системная утилита «{t_key}» успешно запущена."
                else:
                    try:
                        os.startfile(t_cmd)
                        return True, f"Системная утилита «{t_key}» успешно запущена."
                    except Exception:
                        pass

        # 3. Специальные ярлыки (например, Discord Inc\Discord.lnk, Spotify)
        if any(d in cleaned for d in ["дискорд", "discord"]):
            special_sc = os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs\Discord Inc\Discord.lnk")
            if os.path.exists(special_sc):
                ok = launch_interactive_native(special_sc)
                if ok:
                    return True, "Программа «дискорд» успешно запущена и выведена на экран."

        if cleaned in ("spotify", "спотифай", "споти"):
            sp_exe = os.path.expandvars(r"%APPDATA%\Spotify\Spotify.exe")
            if os.path.exists(sp_exe):
                emit_probe("Запуск Spotify.exe", "start", f"Путь: {sp_exe}", component="AppManager")
                ok = launch_interactive_native(sp_exe)
                if ok:
                    emit_probe("Запуск Spotify.exe", "success", "Spotify запущен", component="AppManager")
                    return True, "Программа «Spotify» успешно запущена и выведена на экран."

        # 3b. Прямой запуск мессенджеров (Telegram Desktop / AyuGram)
        canonical_messenger = APP_ALIASES.get(cleaned, cleaned)
        if canonical_messenger in ("telegram", "ayugram"):
            msg_exe = self._find_messenger_executable(canonical_messenger)
            if msg_exe and os.path.exists(msg_exe):
                display_lbl = "AyuGram" if canonical_messenger == "ayugram" else "Telegram"
                emit_probe(f"Запуск {Path(msg_exe).name}", "start", f"Путь: {msg_exe}", component="AppManager")
                ok = launch_interactive_native(msg_exe)
                if ok:
                    emit_probe(f"Запуск {display_lbl}", "success", f"{display_lbl} запущен", component="AppManager")
                    return True, f"Программа «{display_lbl}» успешно запущена и выведена на экран."

        # 4. Поиск через AppIndexer (ярлыки .lnk, программы .exe, игры .url на всех дисках)
        path = self.indexer.find_app_path(cleaned)
        if not path and cleaned in APP_ALIASES:
            path = self.indexer.find_app_path(APP_ALIASES[cleaned])

        # Если не найдено сразу — обновляем индекс и проверяем снова
        if not path:
            self.indexer.refresh_index()
            path = self.indexer.find_app_path(cleaned)
            if not path and cleaned in APP_ALIASES:
                path = self.indexer.find_app_path(APP_ALIASES[cleaned])

        if path and os.path.exists(path):
            emit_probe(f"Запуск {Path(path).name}", "start", f"Путь: {path}", component="AppManager")
            ok = launch_interactive_native(str(path))
            if ok:
                emit_probe(f"Запуск {Path(path).name}", "success", "Приложение запущено", component="AppManager")
                return True, f"Программа «{app_query}» успешно запущена ({Path(path).name})."
            emit_probe(f"Запуск {Path(path).name}", "error", "Система не смогла запустить процесс", component="AppManager")

        # 5. Протокольные лаунчеры (Steam, Epic, Spotify, Store)
        if any(k in cleaned for k in ["spotify", "спотифай", "споти"]) and HAS_WINREG:
            for hive, subkey in (
                (winreg.HKEY_CURRENT_USER, r"Software\Classes\spotify"),
                (winreg.HKEY_CLASSES_ROOT, "spotify"),
            ):
                try:
                    with winreg.OpenKey(hive, subkey):
                        os.startfile("spotify:")
                        return True, "Spotify запущен через системный протокол."
                except OSError:
                    continue

        if any(k in cleaned for k in ["steam", "стим"]):
            try:
                os.startfile("steam://open/main")
                return True, "Платформа Steam запущена через системный протокол."
            except Exception:
                pass

        if any(k in cleaned for k in ["epic", "эпик"]):
            try:
                os.startfile("com.epicgames.launcher://")
                return True, "Epic Games Launcher запущен через системный протокол."
            except Exception:
                pass

        # 6. Проверка: если это файл, документ или архив на диске — запускаем через системную ассоциацию
        clean_file_query = cleaned
        for pfx in ["файл ", "документ ", "архив "]:
            if clean_file_query.startswith(pfx):
                clean_file_query = clean_file_query[len(pfx):].strip()
                break

        for cand_dir in _get_candidate_download_dirs():
            if cand_dir.exists():
                try:
                    exact_cand = cand_dir / clean_file_query
                    if exact_cand.exists():
                        os.startfile(str(exact_cand))
                        return True, f"Файл «{exact_cand.name}» успешно открыт в ассоциированной программе ({cand_dir})."

                    for item in cand_dir.iterdir():
                        iname = item.name.lower()
                        if clean_file_query in iname or iname in clean_file_query:
                            os.startfile(str(item))
                            return True, f"Файл «{item.name}» успешно открыт в ассоциированной программе ({cand_dir})."
                except Exception:
                    pass

        emit_event("noira", "WARNING", "AppManager", f"Приложение «{app_query}» не найдено на ПК")
        return False, f"Не удалось найти программу «{app_query}» на компьютере (проверены все диски, рабочий стол, меню Пуск и системные каталоги)."

    def close_explorer_windows(self) -> Tuple[bool, str]:
        """
        Безопасно закрывает окна папок Проводника (CabinetWClass / ExploreWClass),
        не завершая системный процесс explorer.exe, сохраняя панель задач, рабочий стол и меню Пуск.
        """
        closed_count = 0
        try:
            import win32gui
            import win32con
            import win32service
            import ctypes
            import threading

            def _do_close():
                nonlocal closed_count
                try:
                    hDesk = win32service.OpenDesktop('default', 0, False, win32con.GENERIC_ALL)
                    ctypes.windll.user32.SetThreadDesktop(int(hDesk))
                except Exception:
                    pass

                def _enum(hwnd, _):
                    nonlocal closed_count
                    try:
                        if win32gui.IsWindow(hwnd) and win32gui.IsWindowVisible(hwnd):
                            cls = win32gui.GetClassName(hwnd)
                            if cls in ['CabinetWClass', 'ExploreWClass']:
                                win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
                                closed_count += 1
                    except Exception:
                        pass
                    return True

                win32gui.EnumWindows(_enum, None)

            t = threading.Thread(target=_do_close)
            t.start()
            t.join(timeout=3.0)

            if closed_count > 0:
                return True, f"Окна Проводника успешно закрыты ({closed_count} шт.). Интерфейс Windows сохранен."
            else:
                return True, "Окна Проводника уже были закрыты. Рабочий стол и панель задач активны."
        except Exception as e:
            return False, f"Ошибка при закрытии окон Проводника: {e}"

    def close_all_windows(self, exclude_pids: Optional[set] = None) -> Tuple[bool, str]:
        """
        Безопасно закрывает все открытые пользовательские окна (WM_CLOSE),
        сохраняя системную оболочку Windows (рабочий стол, панель задач) и окно NoiraLimai.
        """
        if not HAS_WIN32:
            return False, "Управление окнами недоступно (требуется pywin32)."

        closed_titles: List[str] = []
        excluded = {os.getpid()}
        if exclude_pids:
            excluded.update(int(p) for p in exclude_pids)

        shell_classes = {
            "Progman",
            "WorkerW",
            "Shell_TrayWnd",
            "Shell_SecondaryTrayWnd",
            "NotifyIconOverflowWindow",
            "TopLevelWindowForOverflowXamlIsland",
            "Windows.UI.Core.CoreWindow",
            "ForegroundStaging",
            "MultitaskingViewFrame",
            "TaskListThumbnailWnd",
        }

        try:
            import ctypes
            import threading

            dwmapi = getattr(ctypes.windll, "dwmapi", None)

            def _is_cloaked(hwnd: int) -> bool:
                if dwmapi is None:
                    return False
                try:
                    cloaked = ctypes.c_int(0)
                    res = dwmapi.DwmGetWindowAttribute(
                        hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
                    )
                    return res == 0 and cloaked.value != 0
                except Exception:
                    return False

            def _do_close_all():
                ensure_interactive_desktop()

                def _enum(hwnd, _):
                    try:
                        if not win32gui.IsWindow(hwnd) or not win32gui.IsWindowVisible(hwnd):
                            return True
                        cls = win32gui.GetClassName(hwnd)
                        if cls in shell_classes:
                            return True
                        ex_style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
                        if ex_style & win32con.WS_EX_TOOLWINDOW:
                            return True
                        title = (win32gui.GetWindowText(hwnd) or "").strip()
                        if not title or _is_cloaked(hwnd):
                            return True
                        _, pid = win32process.GetWindowThreadProcessId(hwnd)
                        if pid in excluded:
                            return True
                        win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
                        closed_titles.append(title)
                    except Exception:
                        pass
                    return True

                win32gui.EnumWindows(_enum, None)

            t = threading.Thread(target=_do_close_all)
            t.start()
            t.join(timeout=4.0)

            count = len(closed_titles)
            if count > 0:
                emit_event(
                    "noira",
                    "SUCCESS",
                    "AppManager",
                    f"Отправлен WM_CLOSE всем окнам ({count} шт.)",
                    ", ".join(closed_titles[:6]),
                )
                return True, f"Закрытие всех открытых окон выполнено ({count} шт.). Рабочий стол и NoiraLimai сохранены."
            return True, "Открытых пользовательских окон не обнаружено."
        except Exception as e:
            return False, f"Ошибка при закрытии всех окон: {e}"

    def close(self, app_query: str) -> Tuple[bool, str]:
        """Полностью закрывает программу или папки Проводника."""
        clean = normalize_name(app_query)
        if clean in ["explorer", "проводник", "проводник windows", "папки", "папка", "файловый менеджер", "мой компьютер", "этот компьютер"]:
            return self.close_explorer_windows()
        success, msg, _ = self.proc_mgr.kill_application(app_query)
        return success, msg

    def delete_or_uninstall(self, query: str) -> Dict[str, Any]:
        """Удаляет файл, папку или деинсталлирует программу с приоритетным поиском uninstaller."""
        return self.deletion_mgr.execute_delete_or_uninstall(query, self.indexer)
