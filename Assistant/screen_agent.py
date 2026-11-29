"""
Screen Automation Agent for NoiraLimai
Provides computer vision and UI Automation capabilities:
- Locating elements on screen by text/name (folders, buttons, links, inputs, tabs)
- Smooth cursor movement and clicking (single-click, double-click, right-click)
- Works across File Explorer, Web Browsers (Chrome, Edge), and Desktop Applications.
"""

import os
import re
import time
import threading
import ctypes
import ctypes.wintypes
from pathlib import Path
from typing import Tuple, Optional, Dict, Any, List

try:
    import win32gui
    import win32con
    import win32process
    import win32service
    HAS_WIN32 = True
except ImportError:
    HAS_WIN32 = False


def _get_candidate_user_dirs() -> List[Path]:
    """Возвращает стандартные каталоги пользователя и опциональный NOIRA_DOWNLOADS_DIR из окружения."""
    dirs: List[Path] = []
    custom_dir = os.environ.get("NOIRA_DOWNLOADS_DIR", "").strip().strip('"')
    if custom_dir:
        dirs.append(Path(custom_dir))
    for sub in ("Downloads", "Desktop"):
        p = Path.home() / sub
        if p not in dirs:
            dirs.append(p)
    return dirs


def ensure_interactive_desktop():
    """Binds calling thread and process to active interactive desktop WinSta0\\default."""
    if not HAS_WIN32:
        return None
    try:
        try:
            hWinsta = win32service.OpenWindowStation('WinSta0', False, win32con.GENERIC_ALL)
            ctypes.windll.user32.SetProcessWindowStation(int(hWinsta))
        except Exception:
            pass
        hDesk = win32service.OpenDesktop('default', 0, False, win32con.GENERIC_ALL)
        ctypes.windll.user32.SetThreadDesktop(int(hDesk))
        return hDesk
    except Exception:
        return None


# Bind desktop immediately before importing GUI / UI Automation libraries
ensure_interactive_desktop()

try:
    import uiautomation as auto
    HAS_UIA = True
except ImportError:
    HAS_UIA = False


def _ensure_dpi_aware():
    """Включает Per-Monitor/System DPI awareness для точного совпадения координат скриншота и SetCursorPos."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def move_cursor_smoothly(target_x: int, target_y: int, duration: float = 0.22):
    """Smoothly moves cursor from current position to (target_x, target_y)."""
    pt = ctypes.wintypes.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
    start_x, start_y = pt.x, pt.y

    steps = max(5, int(duration * 60))
    delay = duration / steps
    for i in range(1, steps + 1):
        t = i / float(steps)
        # Ease-out cubic interpolation
        ease = 1 - pow(1 - t, 3)
        cur_x = int(start_x + (target_x - start_x) * ease)
        cur_y = int(start_y + (target_y - start_y) * ease)
        ctypes.windll.user32.SetCursorPos(cur_x, cur_y)
        time.sleep(delay)
    ctypes.windll.user32.SetCursorPos(target_x, target_y)


def click_at(x: int, y: int, double: bool = False, right: bool = False, smooth: bool = True):
    """Moves cursor to (x, y) and performs click, double-click, or right-click."""
    _ensure_dpi_aware()
    ensure_interactive_desktop()
    if smooth:
        move_cursor_smoothly(x, y, duration=0.20)
    else:
        ctypes.windll.user32.SetCursorPos(int(x), int(y))
    time.sleep(0.05)

    MOUSEEVENTF_LEFTDOWN   = 0x0002
    MOUSEEVENTF_LEFTUP     = 0x0004
    MOUSEEVENTF_RIGHTDOWN  = 0x0008
    MOUSEEVENTF_RIGHTUP    = 0x0010

    if right:
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_RIGHTDOWN, 0, 0, 0, 0)
        time.sleep(0.02)
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_RIGHTUP, 0, 0, 0, 0)
    else:
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        time.sleep(0.02)
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        if double:
            time.sleep(0.06)
            ctypes.windll.user32.SetCursorPos(int(x), int(y))
            ctypes.windll.user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
            time.sleep(0.02)
            ctypes.windll.user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)


class ScreenAutomationAgent:
    """Intelligent screen vision and GUI automation engine."""

    _RU_EN_UI_ALIASES: Dict[str, Tuple[str, ...]] = {
        "спотифай": ("spotify",),
        "спотифи": ("spotify",),
        "саундпад": ("soundpad",),
        "соундпад": ("soundpad",),
        "юбисофт": ("ubisoft", "ubisoft connect"),
        "юбисофт коннект": ("ubisoft connect",),
        "стим": ("steam",),
        "дискорд": ("discord",),
        "телеграм": ("telegram",),
        "телеграмм": ("telegram",),
        "аюграм": ("ayugram",),
        "хром": ("chrome", "google chrome"),
        "гугл хром": ("google chrome", "chrome"),
        "эдж": ("edge", "microsoft edge"),
        "обс": ("obs", "obs studio"),
        "эпик": ("epic games",),
        "эпик геймс": ("epic games", "epic games launcher"),
        "блокнот": ("notepad",),
        "калькулятор": ("calculator",),
        "проводник": ("explorer", "file explorer"),
        "корзина": ("recycle bin",),
        "загрузки": ("downloads", "download"),
        "рабочий стол": ("desktop",),
        "настройки": ("settings",),
        "принять": ("accept",),
        "играть": ("play",),
        "скачать": ("download",),
        "отмена": ("cancel",),
        "далее": ("next",),
        "закрыть": ("close",),
        "войти": ("sign in", "log in", "login"),
        "ворд": ("word",),
        "эксель": ("excel",),
        "майнкрафт": ("minecraft",),
        "роблокс": ("roblox",),
        "ноира": ("noiralimai",),
        "нойра": ("noiralimai",),
    }

    _CYR_TO_LAT_TABLE = str.maketrans({
        "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
        "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
        "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
        "ф": "f", "х": "h", "ц": "c", "ч": "ch", "ш": "sh", "щ": "sch",
        "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    })

    @classmethod
    def _is_own_window_hwnd(cls, hwnd: int) -> bool:
        if not HAS_WIN32 or not hwnd:
            return False
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid == os.getpid():
                return True
            title = (win32gui.GetWindowText(hwnd) or "").lower()
            return "noiralimai" in title and pid == os.getpid()
        except Exception:
            return False

    @classmethod
    def _is_own_window_point(cls, x: int, y: int) -> bool:
        if not HAS_WIN32:
            return False
        try:
            hwnd = win32gui.WindowFromPoint((int(x), int(y)))
            if not hwnd:
                return False
            root = win32gui.GetAncestor(hwnd, win32con.GA_ROOT) or hwnd
            return cls._is_own_window_hwnd(root)
        except Exception:
            return False

    @classmethod
    def expand_target_variants(cls, target: str) -> List[str]:
        """Генерирует поисковые варианты с учётом русско-английских брендов и фонетической транслитерации."""
        raw = (target or "").lower().replace("ё", "е").strip()
        if not raw:
            return []

        variants: List[str] = [raw]
        if raw in cls._RU_EN_UI_ALIASES:
            variants.extend(cls._RU_EN_UI_ALIASES[raw])
        for ru_k, en_vals in cls._RU_EN_UI_ALIASES.items():
            if ru_k in raw and ru_k != raw:
                variants.extend(en_vals)

        if raw in ("download", "downloads", "загрузка", "папка download", "папку download"):
            variants.extend(["загрузки", "download", "downloads"])
        elif raw in ("загрузки", "папка загрузки", "папку загрузки"):
            variants.extend(["download", "downloads"])
        elif raw in ("d:", "d:\\", "диск d"):
            variants.extend(["d:", "d:\\", "(d:)", "диск (d:)"])
        elif raw in ("c:", "c:\\", "диск c"):
            variants.extend(["c:", "c:\\", "(c:)", "диск (c:)"])

        # Автоматическая фонетическая латинизация кириллических слов (саундпад -> saundpad / soundpad)
        if any("а" <= ch <= "я" for ch in raw):
            lat = raw.translate(cls._CYR_TO_LAT_TABLE)
            if lat and lat not in variants:
                variants.append(lat)
            phon = lat
            for src_sub, dst_sub in (
                ("saund", "sound"),
                ("ay", "y"),
                ("ks", "x"),
                ("dzh", "j"),
                ("yu", "u"),
                ("yub", "ub"),
                ("stim", "steam"),
                ("spotifay", "spotify"),
            ):
                phon = phon.replace(src_sub, dst_sub)
            if phon and phon not in variants:
                variants.append(phon)

        seen = set()
        out: List[str] = []
        for v in variants:
            vn = v.strip()
            if vn and vn not in seen:
                seen.add(vn)
                out.append(vn)
        return out

    @staticmethod
    def _phonetic_match_ratio(a: str, b: str) -> float:
        """Возвращает сходство строк [0..1] для сопоставления русской транскрипции с английским UI."""
        from difflib import SequenceMatcher

        na = re.sub(r"[^0-9a-zа-яё]+", "", (a or "").lower().replace("ё", "е"))
        nb = re.sub(r"[^0-9a-zа-яё]+", "", (b or "").lower().replace("ё", "е"))
        if not na or not nb or min(len(na), len(nb)) < 4:
            return 0.0
        return SequenceMatcher(None, na, nb).ratio()

    _RIGHT_CLICK_MOD_RE = re.compile(
        r"(?:"
        r"(?:с\s+|по\s+)?(?:правой|правую|правом)\s+(?:кнопк[аоеуи]й?|клавиш(?:ей|[аеуи]))(?:\s+(?:мыш[иью]?|мышк[аиеу]й?))?"
        r"|правой\s+(?:мыш[иью]?|мышк[аиеу]й?)"
        r"|прав(?:ый|ым)\s+клик(?:ом)?(?:\s+(?:мыш[иью]?|мышк[аиеу]й?))?"
        r"|правое\s+нажатие"
        r"|\bright[\s-]*click\b"
        r"|\b(?:пкм|pkm)\b"
        r"|контекстн[оа-я]+\s+меню"
        r")",
        re.IGNORECASE,
    )

    _DOUBLE_CLICK_MOD_RE = re.compile(
        r"(?:"
        r"(?<!\w)(?:2|два)\s*раза(?:\s+подряд)?\b"
        r"|\b2раза\b"
        r"|\bпару\s+раз\b"
        r"|\bдважды\b"
        r"|\bдвойн(?:ой|ым|ое|ог[о]?)\s+(?:клик(?:ом)?|нажати(?:е|ем|я))\b"
        r"|\bдабл[\s-]*клик(?:ом)?\b"
        r"|\bdouble[\s-]*click\b"
        r"|\bdoubleclick\b"
        r")",
        re.IGNORECASE,
    )

    @classmethod
    def clean_target_query(cls, query: str) -> Tuple[str, bool, bool]:
        """
        Parses user query, extracts clean target and detects click type.
        Returns: (clean_target, is_double_click, is_right_click)
        """
        lower = re.sub(r"\s+", " ", (query or "").lower().strip())
        is_right = bool(cls._RIGHT_CLICK_MOD_RE.search(lower))
        has_explicit_double = bool(cls._DOUBLE_CLICK_MOD_RE.search(lower))
        has_open_double = any(k in lower for k in ["открой", "открыть", "запусти", "запустить"])
        is_double = has_explicit_double or (has_open_double and not is_right)

        # Сначала убираем модификаторы клика («2 раза», «правой кнопки мыши», «пкм» и др.) в любом месте фразы
        clean = cls._RIGHT_CLICK_MOD_RE.sub(" ", lower)
        clean = cls._DOUBLE_CLICK_MOD_RE.sub(" ", clean)
        clean = re.sub(r"\s+", " ", clean).strip(" ,")

        # Remove action prefixes
        action_prefixes = [
            r'^(?:пожалуйста\s+|плиз\s+)?(?:найди\s+(?:на\s+экране)?\s*и\s*)?(?:(?:сделай|выполни)\s+)?(?:умный\s+клик(?:\s+по\s+тексту)?|кликни\s+по\s+тексту|кликни|кликнуть|клик|нажми|нажать|нажатие|щелкни|щелкнуть|щелчок|тапни|тапнуть|тыкни|тыкнуть|жми)\s+(?:пожалуйста\s+|плиз\s+)?(?:по\s+тексту\s+)?(?:(?:на|по|в|к)\s+(?:кнопк[уеа]|папк[уеа]|файл|элемент|иконк[уеа]|знач[о]?к|ярлык|программ[уеа]|приложени[ея]|вкладк[уеа]|ссылк[уеа]|диск)(?=\s+\S)|на|по|в|к)?\s*',
            r'^(?:открой|открыть|запусти|запустить|покажи|выбери)\s+(?:файл|папку|диск|документ|архив|картинку|фото|видео|вкладку|окно)?\s*',
            r'^(?:найди\s+(?:на\s+экране)?\s*и\s*(?:нажми|кликни|открой)\s*(?:на|по)?)\s*',
            r'^(?:файл\s+)',
        ]
        prev = None
        while prev != clean:
            prev = clean
            for pat in action_prefixes:
                clean = re.sub(pat, '', clean, flags=re.IGNORECASE).strip()
        if is_right or has_explicit_double:
            clean = re.sub(r'^(?:(?:сделай|выполни)\s+)?(?:на|по|в|к)\s+(?=\S)', '', clean, flags=re.IGNORECASE).strip()
        clean = re.sub(r'^(?:кнопк[ауе]|ссылк[ауе]|вкладк[ауе]|иконк[ауе]|знач[о]?к|ярлык|элемент)\s+(?=\S)', '', clean, flags=re.IGNORECASE).strip()

        # Remove trailing contextual suffixes
        trailing_suffixes = [
            r'\s+(?:на\s+экране|на\s+мониторе|на\s+дисплее)$',
            r'\s+(?:из\s+проводника|в\s+проводнике|из\s+папки|в\s+папке|в\s+окне\s+проводника|из\s+окна\s+проводника)$',
            r'\s+(?:в\s+браузере|в\s+хроме|в\s+окне)$',
            r'\s+пожалуйста$',
        ]
        for pat in trailing_suffixes:
            clean = re.sub(pat, '', clean, flags=re.IGNORECASE).strip()

        clean = clean.strip(" :\"'`").strip()

        KNOWN_EXTS = (
            ".rar", ".zip", ".7z", ".tar", ".gz",
            ".txt", ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".csv",
            ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".mp3", ".mp4", ".mov"
        )
        if clean.endswith(KNOWN_EXTS) and not is_right:
            is_double = True

        # Handle drive shortcuts (e.g. "диск d", "папку диска d" -> "D:\")
        m_disk = re.match(r'^(?:папку\s+|папка\s+)?(?:диск[а-я]*\s+)?([a-zA-Zа-яА-Я]):?$', clean)
        if m_disk:
            letter = m_disk.group(1).upper()
            if letter == 'С': letter = 'C'
            clean = f"{letter}:\\"
            if not is_right:
                is_double = True

        return clean, is_double, is_right

    @classmethod
    def maximize_window(cls, app_query: Optional[str] = None) -> Tuple[bool, str]:
        """Публичный метод: разворачивает окно приложения в отдельном потоке с доступом к WinSta0\\default."""
        result = (False, "Не удалось развернуть окно.")
        import threading
        def _worker():
            nonlocal result
            try:
                ensure_interactive_desktop()
            except Exception:
                pass
            result = cls._maximize_window_internal(app_query)
        t = threading.Thread(target=_worker)
        t.start()
        t.join(timeout=5.0)
        return result

    @classmethod
    def _maximize_window_internal(cls, app_query: Optional[str] = None) -> Tuple[bool, str]:
        """Разворачивает окно приложения на весь экран (SW_MAXIMIZE + Win+Up)."""
        try:
            import win32gui
            import win32con
            target_hwnd = None
            if app_query:
                clean_q = app_query.lower().strip()
                def _cb(h, _):
                    nonlocal target_hwnd
                    if win32gui.IsWindowVisible(h):
                        t = win32gui.GetWindowText(h).lower()
                        c = win32gui.GetClassName(h).lower()
                        if clean_q in t or clean_q in c or (clean_q in ["проводник", "explorer"] and c in ['cabinetwclass', 'explorewclass']):
                            target_hwnd = h
                    return True
                win32gui.EnumWindows(_cb, None)

            if not target_hwnd:
                fg = win32gui.GetForegroundWindow()
                if fg and win32gui.IsWindow(fg) and win32gui.GetClassName(fg) not in ['Progman', 'WorkerW', 'Shell_TrayWnd']:
                    target_hwnd = fg

            # Если активное окно не найдено или это системный shell — берем верхнее видимое прикладное окно
            if not target_hwnd:
                def _top_cb(h, _):
                    nonlocal target_hwnd
                    if not target_hwnd and win32gui.IsWindowVisible(h):
                        c = win32gui.GetClassName(h)
                        t = win32gui.GetWindowText(h)
                        if t and c not in ['Progman', 'WorkerW', 'Shell_TrayWnd', 'Windows.UI.Core.CoreWindow']:
                            target_hwnd = h
                    return True
                win32gui.EnumWindows(_top_cb, None)

            if not target_hwnd or not win32gui.IsWindow(target_hwnd):
                return False, "Не удалось найти активное окно для разворачивания."

            title = win32gui.GetWindowText(target_hwnd) or "Текущее окно"
            try:
                win32gui.SetForegroundWindow(target_hwnd)
            except Exception:
                pass

            # Применяем SW_MAXIMIZE
            win32gui.ShowWindow(target_hwnd, win32con.SW_MAXIMIZE)

            # Системное сочетание Win+Up для надежности
            VK_LWIN = 0x5B
            VK_UP = 0x26
            KEYEVENTF_KEYUP = 0x0002
            ctypes.windll.user32.keybd_event(VK_LWIN, 0, 0, 0)
            ctypes.windll.user32.keybd_event(VK_UP, 0, 0, 0)
            ctypes.windll.user32.keybd_event(VK_UP, 0, KEYEVENTF_KEYUP, 0)
            ctypes.windll.user32.keybd_event(VK_LWIN, 0, KEYEVENTF_KEYUP, 0)

            return True, f"🗖 Окно «{title}» успешно развернуто на весь экран (1920x1080)."
        except Exception as e:
            return False, f"Ошибка при разворачивании окна: {e}"

    @classmethod
    def scroll_screen(cls, direction: str = "down", amount: int = 5) -> Tuple[bool, str]:
        """Публичный метод: выполняет прокрутку окна в отдельном потоке с привязкой к WinSta0\\default."""
        result = (False, "Не удалось выполнить прокрутку.")
        import threading
        def _worker():
            nonlocal result
            try:
                ensure_interactive_desktop()
            except Exception:
                pass
            result = cls._scroll_screen_internal(direction, amount)
        t = threading.Thread(target=_worker)
        t.start()
        t.join(timeout=5.0)
        return result

    @classmethod
    def _scroll_screen_internal(cls, direction: str = "down", amount: int = 5) -> Tuple[bool, str]:
        """Прокручивает окно Проводника или активного приложения вверх или вниз."""
        try:
            import win32gui
            import win32con
            target_hwnd = None
            def _cb(h, _):
                nonlocal target_hwnd
                if target_hwnd is None and win32gui.IsWindowVisible(h):
                    cls_name = win32gui.GetClassName(h)
                    if cls_name in ['CabinetWClass', 'ExploreWClass']:
                        if not win32gui.IsIconic(h):
                            target_hwnd = h
                return True
            win32gui.EnumWindows(_cb, None)
            if not target_hwnd:
                target_hwnd = win32gui.GetForegroundWindow()

            is_down = direction.lower() in ["down", "вниз", "ниже", "следующая", "след"]
            dir_ru = "вниз ⬇️" if is_down else "вверх ⬆️"

            if target_hwnd and win32gui.IsWindow(target_hwnd):
                # 1. Активируем окно
                try:
                    win32gui.ShowWindow(target_hwnd, win32con.SW_RESTORE)
                    win32gui.SetForegroundWindow(target_hwnd)
                except Exception:
                    pass

                # 2. Позиционируем курсор в области списка файлов (60% ширины, 50% высоты)
                rect = win32gui.GetWindowRect(target_hwnd)
                cx = rect[0] + int((rect[2] - rect[0]) * 0.6)
                cy = rect[1] + int((rect[3] - rect[1]) * 0.5)
                move_cursor_smoothly(cx, cy, duration=0.12)
                time.sleep(0.04)

                # 3. Аппаратная прокрутка колесиком мыши
                wheel_delta = -120 * amount if is_down else 120 * amount
                MOUSEEVENTF_WHEEL = 0x0800
                ctypes.windll.user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, wheel_delta, 0)

                # 4. Непосредственная посылка WM_VSCROLL в SHELLDLL_DefView (если это Проводник)
                def _find_defview(h, defviews):
                    if win32gui.GetClassName(h) == 'SHELLDLL_DefView':
                        defviews.append(h)
                    return True
                defviews = []
                try:
                    win32gui.EnumChildWindows(target_hwnd, _find_defview, defviews)
                    for dv in defviews:
                        WM_VSCROLL = 0x0115
                        sb_cmd = 3 if is_down else 2  # SB_PAGEDOWN=3, SB_PAGEUP=2
                        for _ in range(2):
                            win32gui.SendMessage(dv, WM_VSCROLL, sb_cmd, 0)
                except Exception:
                    pass

                # 5. Клавиши Page Down / Page Up для гарантированного скролла
                VK_KEY = 0x22 if is_down else 0x21  # VK_NEXT / VK_PRIOR
                KEYEVENTF_KEYUP = 0x0002
                ctypes.windll.user32.keybd_event(VK_KEY, 0, 0, 0)
                ctypes.windll.user32.keybd_event(VK_KEY, 0, KEYEVENTF_KEYUP, 0)

                return True, f"📜 Прокрутка {dir_ru} успешно выполнена в Проводнике / окне."
            else:
                move_cursor_smoothly(960, 540, duration=0.12)
                wheel_delta = -120 * amount if is_down else 120 * amount
                MOUSEEVENTF_WHEEL = 0x0800
                ctypes.windll.user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, wheel_delta, 0)
                return True, f"📜 Прокрутка {dir_ru} выполнена."
        except Exception as e:
            return False, f"Ошибка при прокрутке: {e}"

    @staticmethod
    def _normalize_ocr_text(text: str) -> str:
        return " ".join(re.findall(r"[0-9a-zа-яё:\\/._-]+", (text or "").lower().replace("ё", "е"))).strip()

    @classmethod
    def _match_ocr_results(
        cls,
        ocr_results: List[Dict[str, Any]],
        variants: List[str],
        ignore_point_fn=None,
    ) -> Optional[Tuple[int, int, str, str]]:
        """Оценивает совпадения WinOCR без ложных срабатываний на одиночные буквы и собственное окно NoiraLimai."""
        best_candidate: Optional[Tuple[int, int, int, int, str, str]] = None  # (-score, area, cx, cy, label, line)
        norm_variants = [v for v in (cls._normalize_ocr_text(x) for x in variants) if v]
        if not norm_variants:
            return None

        def _accept_point(cx: int, cy: int) -> bool:
            if ignore_point_fn is None:
                return True
            try:
                return not bool(ignore_point_fn(cx, cy))
            except Exception:
                return True

        for res in ocr_results:
            for line in res.get("lines", []) or []:
                line_raw = str(line.get("text") or "").strip()
                line_norm = cls._normalize_ocr_text(line_raw)
                if not line_norm:
                    continue
                words = [w for w in (line.get("words") or []) if isinstance(w, dict)]
                word_norms = [cls._normalize_ocr_text(str(w.get("text") or "")) for w in words]

                for var in norm_variants:
                    var_tokens = var.split()
                    if not var_tokens:
                        continue

                    # 1. Точное совпадение со всей строкой
                    if line_norm == var:
                        rects = [w.get("bounding_rect", {}) for w in words if w.get("bounding_rect")]
                        if rects:
                            x0 = min(r.get("x", 0) for r in rects)
                            y0 = min(r.get("y", 0) for r in rects)
                            x1 = max(r.get("x", 0) + r.get("width", 0) for r in rects)
                            y1 = max(r.get("y", 0) + r.get("height", 0) for r in rects)
                            cx, cy = int((x0 + x1) / 2), int((y0 + y1) / 2)
                            if _accept_point(cx, cy):
                                area = max(1, (x1 - x0) * (y1 - y0))
                                cand = (-100, area, cx, cy, line_raw, line_raw)
                                if best_candidate is None or cand < best_candidate:
                                    best_candidate = cand
                        continue

                    # 2. Точное, подстрочное (>=3) или фонетическое совпадение с отдельным словом
                    for idx, w in enumerate(words):
                        wn = word_norms[idx] if idx < len(word_norms) else ""
                        r = w.get("bounding_rect", {}) or {}
                        if not wn or r.get("width", 0) <= 0 or r.get("height", 0) <= 0:
                            continue
                        score = 0
                        if wn == var:
                            score = 95
                        elif len(var) >= 3 and var in wn:
                            score = 72
                        elif len(var_tokens) == 1:
                            ratio = cls._phonetic_match_ratio(wn, var)
                            if ratio >= 0.78:
                                score = int(round(65 + (ratio - 0.78) * 100))
                        if score > 0:
                            cx = int(r.get("x", 0) + r.get("width", 0) / 2)
                            cy = int(r.get("y", 0) + r.get("height", 0) / 2)
                            if not _accept_point(cx, cy):
                                continue
                            area = max(1, int(r.get("width", 1) * r.get("height", 1)))
                            cand = (-score, area, cx, cy, str(w.get("text") or line_raw), line_raw)
                            if best_candidate is None or cand < best_candidate:
                                best_candidate = cand

                    # 3. Совпадение последовательного участка слов внутри строки
                    if len(var_tokens) >= 2 and words:
                        k_len = len(var_tokens)
                        for start_i in range(max(1, len(words) - k_len + 1)):
                            span = word_norms[start_i:start_i + k_len]
                            span_txt = " ".join(s for s in span if s)
                            if not span_txt:
                                continue
                            ratio = cls._phonetic_match_ratio(span_txt, var) if span_txt != var else 1.0
                            if span_txt == var or (len(var) >= 4 and var in span_txt) or ratio >= 0.80:
                                span_rects = [w.get("bounding_rect", {}) for w in words[start_i:start_i + k_len] if w.get("bounding_rect")]
                                if span_rects:
                                    x0 = min(r.get("x", 0) for r in span_rects)
                                    y0 = min(r.get("y", 0) for r in span_rects)
                                    x1 = max(r.get("x", 0) + r.get("width", 0) for r in span_rects)
                                    y1 = max(r.get("y", 0) + r.get("height", 0) for r in span_rects)
                                    cx, cy = int((x0 + x1) / 2), int((y0 + y1) / 2)
                                    if _accept_point(cx, cy):
                                        area = max(1, (x1 - x0) * (y1 - y0))
                                        score = 92 if span_txt == var else (78 if var in span_txt else 74)
                                        cand = (-score, area, cx, cy, var, line_raw)
                                        if best_candidate is None or cand < best_candidate:
                                            best_candidate = cand

                    # 4. Фраза целиком входит в строку по границам слов
                    if re.search(rf"(?<!\w){re.escape(var)}(?!\w)", line_norm) and words:
                        matched_rects = [
                            words[i].get("bounding_rect", {})
                            for i, wn in enumerate(word_norms)
                            if wn and len(wn) >= 3 and wn in var_tokens and words[i].get("bounding_rect")
                        ]
                        if not matched_rects:
                            matched_rects = [w.get("bounding_rect", {}) for w in words if w.get("bounding_rect")]
                        if matched_rects:
                            x0 = min(r.get("x", 0) for r in matched_rects)
                            y0 = min(r.get("y", 0) for r in matched_rects)
                            x1 = max(r.get("x", 0) + r.get("width", 0) for r in matched_rects)
                            y1 = max(r.get("y", 0) + r.get("height", 0) for r in matched_rects)
                            cx, cy = int((x0 + x1) / 2), int((y0 + y1) / 2)
                            if _accept_point(cx, cy):
                                area = max(1, (x1 - x0) * (y1 - y0))
                                cand = (-84, area, cx, cy, line_raw, line_raw)
                                if best_candidate is None or cand < best_candidate:
                                    best_candidate = cand

        if best_candidate is not None:
            return best_candidate[2], best_candidate[3], best_candidate[4], best_candidate[5]
        return None

    @classmethod
    def find_element_by_screenshot(cls, target_text: str) -> Optional[Tuple[int, int, str, str]]:
        """
        Реализует визуальный поиск кнопок/папок по скриншоту:
        1) Делается скриншот экрана с учётом DPI
        2) WinRT OCR ищет кнопку/папку, которую указал пользователь (ранжированное совпадение)
        3) Вычисляет координаты центра совпавшего элемента (X, Y)
        """
        import tempfile
        from PIL import ImageGrab

        result = None
        temp_shot = Path(tempfile.gettempdir()) / f"screen_find_{int(time.time()*1000)}.png"

        def _worker():
            nonlocal result
            _ensure_dpi_aware()
            try:
                ensure_interactive_desktop()
            except Exception:
                pass

            try:
                img = ImageGrab.grab(all_screens=False)
                img.save(temp_shot, format="PNG")

                try:
                    import winocr

                    variants = cls.expand_target_variants(target_text)
                    langs_to_try = ['ru', 'en'] if any(ord(c) > 127 for c in target_text) else ['en', 'ru']
                    ocr_results = []
                    for lang in langs_to_try:
                        try:
                            res = winocr.recognize_pil_sync(img, lang=lang)
                            if res and res.get('lines'):
                                ocr_results.append(res)
                        except Exception:
                            pass

                    match_found = cls._match_ocr_results(
                        ocr_results,
                        variants,
                        ignore_point_fn=cls._is_own_window_point,
                    )
                    if match_found:
                        cx, cy, word_txt, _full_txt = match_found
                        result = (cx, cy, word_txt, "Визуальное распознавание (Скриншот OCR)")

                except Exception:
                    pass

            except Exception:
                pass
            finally:
                try:
                    if temp_shot.exists():
                        temp_shot.unlink()
                except Exception:
                    pass

        t = threading.Thread(target=_worker)
        t.start()
        t.join(timeout=6.0)
        return result

    @classmethod
    def find_element_uia(cls, target_text: str) -> Optional[Tuple[int, int, str, str]]:
        """
        Public entry point: executes UIA element search inside a dedicated thread with
        clean WinSta0\\default desktop attachment and COM initialization.
        """
        result = None
        import threading

        def _worker():
            nonlocal result
            try:
                ensure_interactive_desktop()
            except Exception:
                pass
            result = cls._find_element_uia_internal(target_text)

        t = threading.Thread(target=_worker)
        t.start()
        t.join(timeout=5.0)
        return result

    @classmethod
    def _find_element_uia_internal(cls, target_text: str) -> Optional[Tuple[int, int, str, str]]:
        """
        Searches for UI elements matching target_text using Windows UI Automation.
        Returns: (center_x, center_y, element_name, control_type) or None
        """
        if not HAS_UIA:
            return None

        target_l = target_text.lower().strip()
        if not target_l:
            return None

        need_uninit = False
        init_ctx = None
        try:
            import pythoncom
            pythoncom.CoInitialize()
            need_uninit = True
        except Exception:
            pass

        try:
            if HAS_UIA and hasattr(auto, 'UIAutomationInitializerInThread'):
                init_ctx = auto.UIAutomationInitializerInThread()
                init_ctx.__enter__()
        except Exception:
            init_ctx = None

        try:
            _ensure_dpi_aware()
            ensure_interactive_desktop()

            search_roots = []

            # 1. Активное окно (Foreground Window) — кроме собственного окна NoiraLimai!
            fg_hwnd = win32gui.GetForegroundWindow() if HAS_WIN32 else None
            if fg_hwnd and win32gui.IsWindow(fg_hwnd) and not win32gui.IsIconic(fg_hwnd) and not cls._is_own_window_hwnd(fg_hwnd):
                try:
                    fg_ctrl = auto.ControlFromHandle(fg_hwnd)
                    if fg_ctrl:
                        search_roots.append(fg_ctrl)
                except Exception:
                    pass

            # 2. Прочие видимые не свёрнутые окна сверху вниз по Z-order (кроме NoiraLimai)
            if HAS_WIN32:
                top_hwnds = []
                def _enum(h, _):
                    if win32gui.IsWindowVisible(h) and not win32gui.IsIconic(h) and not cls._is_own_window_hwnd(h):
                        cls_name = win32gui.GetClassName(h)
                        if cls_name not in ("Shell_TrayWnd", "Progman", "WorkerW", "Button"):
                            l, t_p, r, b = win32gui.GetWindowRect(h)
                            if (r - l) > 120 and (b - t_p) > 80:
                                top_hwnds.append(h)
                    return True
                try:
                    win32gui.EnumWindows(_enum, None)
                    for h in top_hwnds[:12]:
                        if h == fg_hwnd:
                            continue
                        try:
                            c = auto.ControlFromHandle(h)
                            if c and c not in search_roots:
                                search_roots.append(c)
                        except Exception:
                            pass
                except Exception:
                    pass

            # 3. Fallback на рабочий стол (кроме элементов собственного процесса NoiraLimai)
            try:
                search_roots.append(auto.GetRootControl())
            except Exception:
                pass

            # Priority dictionary for control types
            type_score = {
                'ListItemControl': 1,
                'TreeItemControl': 1,
                'ButtonControl': 1,
                'HyperlinkControl': 1,
                'MenuItemControl': 1,
                'TabItemControl': 1,
                'EditControl': 2,
                'TextControl': 3,
                'CustomControl': 4,
                'GroupControl': 5,
                'PaneControl': 6,
            }

            matched_elements = []

            sm_cx = ctypes.windll.user32.GetSystemMetrics(0) or 1920
            sm_cy = ctypes.windll.user32.GetSystemMetrics(1) or 1080
            own_pid = os.getpid()
            target_variants = cls.expand_target_variants(target_text)

            def match_predicate(c: auto.Control) -> Tuple[bool, int]:
                """Checks if control matches target (including Russian->English translit). Returns (is_match, priority_rank)."""
                try:
                    if getattr(c, "ProcessId", None) == own_pid:
                        return False, 99
                    name = (c.Name or '').strip()
                    if not name:
                        return False, 99
                    nl = name.lower().replace("ё", "е")
                    rect = c.BoundingRectangle
                    if rect.width() <= 0 or rect.height() <= 0:
                        return False, 99
                    if rect.left < -50 or rect.top < -50:
                        return False, 99
                    if rect.width() >= sm_cx - 40 and rect.height() >= sm_cy - 60:
                        return False, 99

                    # Special drive matching: e.g. "d:\" or "d:"
                    if target_l in ["d:\\", "d:", "диск d"]:
                        if nl in ["d:\\", "d:"] or "(d:)" in nl:
                            return True, 1
                    elif target_l in ["c:\\", "c:", "диск c"]:
                        if nl in ["c:\\", "c:"] or "(c:)" in nl:
                            return True, 1

                    best_rank = 99
                    for var in target_variants:
                        if nl == var:
                            return True, 1
                        if nl.startswith(f"{var} ") or nl.startswith(f"{var}:") or nl.endswith(f" ({var})"):
                            best_rank = min(best_rank, 2)
                        elif len(var) >= 3 and re.search(rf"(?<!\w){re.escape(var)}(?!\w)", nl):
                            best_rank = min(best_rank, 3)
                        elif len(var) >= 3 and var in nl:
                            best_rank = min(best_rank, 4)
                        elif cls._phonetic_match_ratio(nl, var) >= 0.78:
                            best_rank = min(best_rank, 5)
                    return (best_rank < 99), best_rank
                except Exception:
                    return False, 99

            for root in search_roots:
                try:
                    for ctrl, depth in auto.WalkControl(root, maxDepth=16):
                        is_match, match_rank = match_predicate(ctrl)
                        if is_match:
                            rect = ctrl.BoundingRectangle
                            cx = (rect.left + rect.right) // 2
                            cy = (rect.top + rect.bottom) // 2
                            c_type = ctrl.ControlTypeName
                            t_rank = type_score.get(c_type, 8)
                            area = rect.width() * rect.height()
                            matched_elements.append((cx, cy, ctrl.Name, c_type, match_rank, t_rank, area))
                            if len(matched_elements) >= 40:
                                break
                except Exception:
                    pass

                if matched_elements:
                    break

            if matched_elements:
                # Sort: 1) best match rank (exact vs substring), 2) best control type, 3) smaller area
                matched_elements.sort(key=lambda x: (x[4], x[5], x[6]))
                best = matched_elements[0]
                return best[0], best[1], best[2], best[3]

            return None
        finally:
            if init_ctx:
                try:
                    init_ctx.__exit__(None, None, None)
                except Exception:
                    pass
            if need_uninit:
                try:
                    import pythoncom
                    pythoncom.CoUninitialize()
                except Exception:
                    pass

    @classmethod
    def interact_with_screen(cls, query: str) -> Tuple[bool, str, Dict[str, Any]]:
        """
        Main entry point for screen interaction.
        Locates target element on screen and performs the requested click.
        """
        clean_target, is_double, is_right = cls.clean_target_query(query)
        if not clean_target:
            return False, "Не указан объект на экране для нажатия.", {}

        # 1. Поиск через UI Automation
        found = cls.find_element_uia(clean_target)

        # 2. Если не найдено, пробуем вариации (например, "d:" -> "d:\")
        if not found and ":" in clean_target and not clean_target.endswith("\\"):
            found = cls.find_element_uia(f"{clean_target}\\")

        if not found:
            # Если искали "d", пробуем "d:"
            if len(clean_target) == 1 and clean_target.isalpha():
                found = cls.find_element_uia(f"{clean_target}:")

        # 3. Визуальный поиск кнопки/папки по скриншоту (WinRT OCR + Vision)
        if not found:
            found = cls.find_element_by_screenshot(clean_target)

        # 4. Проверяем элементы открытого окна Проводника через Shell.Application (автопрокрутка к файлу)
        if not found:
            try:
                import win32com.client
                import win32con
                shell = win32com.client.Dispatch('Shell.Application')
                for w in shell.Windows():
                    try:
                        folder = w.Document.Folder
                        for item in folder.Items():
                            iname = item.Name.lower()
                            if clean_target == iname or clean_target in iname or iname in clean_target:
                                # Прокручиваем Проводник прямо к этому файлу!
                                try:
                                    w.Document.SelectItem(item, 1 | 4 | 8 | 16) # SVSI_SELECT | SVSI_FOCUSED | SVSI_ENSUREVISIBLE
                                    if HAS_WIN32:
                                        win32gui.ShowWindow(w.HWND, win32con.SW_RESTORE)
                                        win32gui.SetForegroundWindow(w.HWND)
                                    time.sleep(0.15)
                                except Exception:
                                    pass
                                # Теперь элемент в зоне видимости! Ищем его координаты
                                found = cls.find_element_uia(item.Name) or cls.find_element_by_screenshot(item.Name)
                                if found:
                                    break
                                elif not is_right:
                                    # Запускаем файл напрямую через Windows Shell (только если не запрашивался правый клик)
                                    import os
                                    os.startfile(item.Path)
                                    msg = (
                                        f"📂 **Файл найден в Проводнике и открыт:**\n\n"
                                        f"• **Файл:** `{item.Name}`\n"
                                        f"• **Путь:** `{item.Path}`\n\n"
                                        f"Проводник прокручен к файлу, и файл успешно запущен в ассоциированной программе."
                                    )
                                    return True, msg, {"status": "success", "file": item.Name, "path": item.Path}
                    except Exception:
                        pass
                    if found:
                        break
            except Exception:
                pass

        # 5. Проверяем стандартные каталоги (NOIRA_DOWNLOADS_DIR, Загрузки, Рабочий стол)
        if not found and not is_right:
            for cand_dir in _get_candidate_user_dirs():
                if cand_dir.exists():
                    try:
                        for f in cand_dir.iterdir():
                            fname = f.name.lower()
                            if clean_target == fname or clean_target in fname or fname in clean_target:
                                os.startfile(str(f))
                                msg = (
                                    f"📂 **Файл найден и открыт:**\n\n"
                                    f"• **Файл:** `{f.name}`\n"
                                    f"• **Каталог:** `{cand_dir}`\n\n"
                                    f"Файл успешно запущен в ассоциированной программе Windows."
                                )
                                return True, msg, {"status": "success", "file": f.name, "path": str(f)}
                    except Exception:
                        pass

        # 6. Резервный визуальный поиск через Gemini Vision (для графических кнопок/иконок без UIA/OCR)
        if not found:
            found = cls.find_element_by_gemini_vision(clean_target)

        if found:
            cx, cy, elem_name, elem_type = found
            # Выполняем клик
            effective_double = bool(is_double and not is_right)
            click_at(cx, cy, double=effective_double, right=is_right, smooth=True)
            if is_right:
                action_desc = "Правый клик (контекстное меню)"
            elif effective_double:
                action_desc = "Двойной клик (открытие)"
            else:
                action_desc = "Одиночный клик"

            # Если открывался файл/архив, для надежности также вызываем os.startfile при наличии точного совпадения на диске
            if effective_double and any(clean_target.endswith(ext) for ext in [".rar", ".zip", ".7z", ".pdf", ".docx", ".xlsx", ".png", ".jpg", ".txt"]):
                try:
                    for cand_dir in _get_candidate_user_dirs():
                        fpath = cand_dir / elem_name
                        if fpath.exists():
                            os.startfile(str(fpath))
                            break
                except Exception:
                    pass

            msg = (
                f"🎯 **Действие на экране выполнено!**\n\n"
                f"• **Объект:** `{elem_name}` ({elem_type})\n"
                f"• **Действие:** {action_desc}\n"
                f"• **Координаты:** `X: {cx}, Y: {cy}`\n\n"
                f"Курсор мыши перемещен и действие совершено успешно."
            )
            return True, msg, {
                "status": "success",
                "x": cx,
                "y": cy,
                "target": clean_target,
                "element_name": elem_name,
                "action": action_desc,
                "click_type": "right" if is_right else ("double" if effective_double else "single"),
                "clicks": 2 if effective_double else 1,
                "button": "right" if is_right else "left",
            }

        return False, f"⚠️ Не удалось обнаружить элемент «{clean_target}» на текущем экране.\nУбедитесь, что нужное окно открыто и видно на мониторе.", {
            "status": "not_found",
            "target": clean_target
        }

    @classmethod
    def find_element_by_gemini_vision(cls, target_desc: str, api_key: Optional[str] = None) -> Optional[Tuple[int, int, str, str]]:
        """
        Мультимодальный поиск произвольного элемента на скриншоте через Google Gemini Vision.
        Возвращает (x_px, y_px, описание, 'GeminiVision') или None.
        """
        desc = (target_desc or "").strip()
        if not desc:
            return None
        key = (api_key or "").strip()
        if not key:
            try:
                from app_helpers import load_env_gemini_key

                key = load_env_gemini_key() or ""
            except Exception:
                key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not key:
            return None

        try:
            import io
            import json as _json
            from PIL import ImageGrab
            from google import genai
            from google.genai import types

            ensure_interactive_desktop()
            img = ImageGrab.grab(all_screens=False)
            w, h = img.size
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            img_bytes = buf.getvalue()

            client = genai.Client(api_key=key)
            prompt = (
                f'Найди на скриншоте элемент интерфейса: "{desc}". Игнорируй окно чата NoiraLimai. '
                'Верни ТОЛЬКО JSON вида {"found": true, "x": <0..1000>, "y": <0..1000>} '
                'где x и y — нормализованные координаты центра элемента от 0 до 1000. '
                'Если элемент не виден, верни {"found": false}.'
            )
            resp = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=[prompt, types.Part.from_bytes(data=img_bytes, mime_type="image/png")],
            )
            raw = (getattr(resp, "text", "") or "").strip()
            m = re.search(r"\{[\s\S]*\}", raw)
            if not m:
                return None
            obj = _json.loads(m.group(0))
            if not obj.get("found"):
                return None
            nx = max(0.0, min(1000.0, float(obj.get("x", 0))))
            ny = max(0.0, min(1000.0, float(obj.get("y", 0))))
            px = int(round(nx / 1000.0 * w))
            py = int(round(ny / 1000.0 * h))
            if cls._is_own_window_point(px, py):
                return None
            return px, py, desc, "GeminiVision"
        except Exception:
            return None

    @classmethod
    def smart_click(
        cls,
        target_desc: str,
        *,
        clicks: int = 1,
        right: bool = False,
        gemini_api_key: Optional[str] = None,
    ) -> Tuple[bool, str]:
        """Умный клик по UI Automation / WinOCR и резервно через Gemini Vision."""
        found = cls.find_element_uia(target_desc) or cls.find_element_by_screenshot(target_desc)
        if not found:
            found = cls.find_element_by_gemini_vision(target_desc, api_key=gemini_api_key)
        if not found:
            return False, f"Элемент «{target_desc}» не найден на экране (UIA/OCR/Vision)."
        cx, cy, name, src = found
        click_at(cx, cy, double=(clicks >= 2 and not right), right=right, smooth=True)
        click_label = "Правый клик" if right else ("Двойной клик" if clicks >= 2 else "Умный клик")
        return True, f"{click_label} ({src}) по «{name}» ({cx}, {cy})."


# Global singleton instance
global_screen_agent = ScreenAutomationAgent()
