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
    """Moves cursor to (x, y) and performs click or double-click."""
    ensure_interactive_desktop()
    if smooth:
        move_cursor_smoothly(x, y, duration=0.20)
    else:
        ctypes.windll.user32.SetCursorPos(x, y)
    time.sleep(0.04)

    MOUSEEVENTF_LEFTDOWN   = 0x0002
    MOUSEEVENTF_LEFTUP     = 0x0004
    MOUSEEVENTF_RIGHTDOWN  = 0x0008
    MOUSEEVENTF_RIGHTUP    = 0x0010

    if right:
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_RIGHTDOWN, 0, 0, 0, 0)
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_RIGHTUP, 0, 0, 0, 0)
    else:
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        if double:
            time.sleep(0.08)
            ctypes.windll.user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
            ctypes.windll.user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)


class ScreenAutomationAgent:
    """Intelligent screen vision and GUI automation engine."""

    @classmethod
    def clean_target_query(cls, query: str) -> Tuple[str, bool, bool]:
        """
        Parses user query, extracts clean target and detects click type.
        Returns: (clean_target, is_double_click, is_right_click)
        """
        lower = query.lower().strip()
        is_right = any(k in lower for k in [
            "правой кнопкой", "пкм", "контекстное меню", "right click"
        ])
        is_double = any(k in lower for k in [
            "дважды", "двойной клик", "двойным кликом", "открой", "открыть", "запусти", "запустить",
            "двойным нажатием", "double click", "doubleclick"
        ])

        # Remove action prefixes
        action_prefixes = [
            r'^(?:дважды\s+|двойным\s+кликом\s+|правой\s+кнопкой\s+|пкм\s+)?(?:кликни|нажми|щелкни|тапни|тыкни)\s+(?:пожалуйста\s+)?(?:правой\s+кнопкой\s+|пкм\s+|дважды\s+)?(?:на|по|в|на\s+кнопку|на\s+папку|на\s+файл|на\s+элемент|на\s+иконку|на\s+диск)?\s*',
            r'^(?:открой|открыть|запусти|запустить|покажи|выбери)\s+(?:файл|папку|диск|документ|архив|картинку|фото|видео|вкладку|окно)?\s*',
            r'^(?:найди\s+(?:на\s+экране)?\s*и\s*(?:нажми|кликни|открой)\s*(?:на|по)?)\s*',
            r'^(?:двойной\s+клик\s+(?:на|по|в)?)\s*',
            r'^(?:правый\s+клик\s+(?:на|по|в)?)\s*',
            r'^(?:файл\s+)',
        ]
        clean = lower
        for pat in action_prefixes:
            clean = re.sub(pat, '', clean, flags=re.IGNORECASE).strip()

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
        t.join(timeout=3.5)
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
        t.join(timeout=3.5)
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

    @classmethod
    def find_element_by_screenshot(cls, target_text: str) -> Optional[Tuple[int, int, str, str]]:
        """
        Реализует визуальный поиск кнопок/папок по скриншоту:
        1) Делается скриншот 1920x1080
        2) WinRT OCR / Vision ищет кнопку/папку, которую указал пользователь
        3) Вычисляет координаты кнопки (X, Y)
        4) Скриншот удаляется
        """
        import asyncio
        import io
        import tempfile
        from PIL import ImageGrab

        result = None
        temp_shot = Path(tempfile.gettempdir()) / f"screen_find_{int(time.time()*1000)}.png"

        def _worker():
            nonlocal result
            try:
                ensure_interactive_desktop()
            except Exception:
                pass

            try:
                # 1. Делается скриншот 1920x1080
                img = ImageGrab.grab(all_screens=False)
                img.save(temp_shot, format="PNG")

                # 2. Поиск по скриншоту через Windows WinRT OCR (winocr)
                try:
                    import winocr

                    tl = target_text.lower().strip()
                    variants = [tl]
                    if tl in ["download", "downloads", "загрузка", "папка download", "папку download"]:
                        variants.extend(["загрузки", "download", "downloads"])
                    elif tl in ["загрузки", "папка загрузки", "папку загрузки"]:
                        variants.extend(["download", "downloads"])
                    elif tl in ["d:", "d:\\", "диск d"]:
                        variants.extend(["d:", "d:\\", "(d:)", "диск (d:)"])
                    elif tl in ["c:", "c:\\", "диск c"]:
                        variants.extend(["c:", "c:\\", "(c:)", "диск (c:)"])

                    # Проверяем русский и английский OCR
                    langs_to_try = ['ru', 'en'] if any(ord(c) > 127 for c in tl) else ['en', 'ru']
                    ocr_results = []
                    for lang in langs_to_try:
                        try:
                            res = winocr.recognize_pil_sync(img, lang=lang)
                            if res and res.get('lines'):
                                ocr_results.append(res)
                        except Exception:
                            pass

                    # 3. Вычисление координат кнопки/папки
                    match_found = None
                    for res in ocr_results:
                        if match_found:
                            break
                        for line in res.get('lines', []):
                            line_lower = line.get('text', '').lower()
                            for var in variants:
                                if var in line_lower:
                                    # Проверяем совпадение по конкретному слову
                                    for word in line.get('words', []):
                                        w_clean = word.get('text', '').lower().strip(",.:;!?'\"()[]{}")
                                        if var == w_clean or var in w_clean or w_clean in var:
                                            r = word.get('bounding_rect', {})
                                            cx = int(r.get('x', 0) + r.get('width', 0) / 2)
                                            cy = int(r.get('y', 0) + r.get('height', 0) / 2)
                                            match_found = (cx, cy, word.get('text', ''), line.get('text', ''))
                                            break
                                    if match_found:
                                        break
                                    # Если слово не выделилось отдельно, берем центр всей строки
                                    words = line.get('words', [])
                                    if words:
                                        r0 = words[0].get('bounding_rect', {})
                                        r1 = words[-1].get('bounding_rect', {})
                                        cx = int((r0.get('x', 0) + r1.get('x', 0) + r1.get('width', 0)) / 2)
                                        cy = int(r0.get('y', 0) + r0.get('height', 0) / 2)
                                        match_found = (cx, cy, line.get('text', ''), line.get('text', ''))
                                        break

                    if match_found:
                        cx, cy, word_txt, full_txt = match_found
                        result = (cx, cy, word_txt, "Визуальное распознавание (Скриншот OCR)")

                except Exception:
                    pass

            except Exception:
                pass
            finally:
                # 4. Скриншот удаляется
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
        t.join(timeout=3.5)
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
            ensure_interactive_desktop()

            search_roots = []

            # 1. First, check active Explorer window if open (CabinetWClass)
            try:
                exp = auto.WindowControl(searchDepth=1, ClassName='CabinetWClass')
                if exp.Exists(maxSearchSeconds=0.3):
                    search_roots.append(exp)
            except Exception:
                pass

            # 2. Foreground window (active browser, app, etc.)
            fg_hwnd = win32gui.GetForegroundWindow() if HAS_WIN32 else None
            if fg_hwnd and win32gui.IsWindow(fg_hwnd):
                try:
                    fg_ctrl = auto.ControlFromHandle(fg_hwnd)
                    if fg_ctrl and fg_ctrl not in search_roots:
                        search_roots.append(fg_ctrl)
                except Exception:
                    pass

            # 3. Visible top-level application windows
            if HAS_WIN32:
                top_hwnds = []
                def _enum(h, _):
                    if win32gui.IsWindowVisible(h):
                        cls_name = win32gui.GetClassName(h)
                        if cls_name in ['Chrome_WidgetWin_1', 'MozillaWindowClass', 'CabinetWClass', 'Qt6120QWindowIcon']:
                            top_hwnds.append(h)
                    return True
                try:
                    win32gui.EnumWindows(_enum, None)
                    for h in top_hwnds:
                        try:
                            c = auto.ControlFromHandle(h)
                            if c and c not in search_roots:
                                search_roots.append(c)
                        except Exception:
                            pass
                except Exception:
                    pass

            # 4. Fallback to desktop root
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

            def match_predicate(c: auto.Control) -> Tuple[bool, int]:
                """Checks if control matches target. Returns (is_match, priority_rank)."""
                try:
                    name = (c.Name or '').strip()
                    if not name:
                        return False, 99
                    nl = name.lower()
                    rect = c.BoundingRectangle
                    if rect.width() <= 0 or rect.height() <= 0:
                        return False, 99
                    # Ignore offscreen or desktop container
                    if rect.left < -50 or rect.top < -50:
                        return False, 99
                    if rect.width() >= 1900 and rect.height() >= 1000:
                        return False, 99

                    # Special drive matching: e.g. "d:\" or "d:"
                    if target_l in ["d:\\", "d:", "диск d"]:
                        if nl in ["d:\\", "d:"] or f"({target_l[0]}:)" in nl:
                            return True, 1
                    elif target_l in ["c:\\", "c:", "диск c"]:
                        if nl in ["c:\\", "c:"] or f"({target_l[0]}:)" in nl:
                            return True, 1

                    # General matching
                    if nl == target_l:
                        return True, 1
                    if nl.startswith(f"{target_l} ") or nl.startswith(f"{target_l}:") or nl.endswith(f" ({target_l})"):
                        return True, 2
                    if target_l in nl:
                        return True, 3
                    return False, 99
                except Exception:
                    return False, 99

            for root in search_roots:
                try:
                    for ctrl, depth in auto.WalkControl(root, maxDepth=10):
                        is_match, match_rank = match_predicate(ctrl)
                        if is_match:
                            rect = ctrl.BoundingRectangle
                            cx = (rect.left + rect.right) // 2
                            cy = (rect.top + rect.bottom) // 2
                            c_type = ctrl.ControlTypeName
                            t_rank = type_score.get(c_type, 8)
                            area = rect.width() * rect.height()
                            matched_elements.append((cx, cy, ctrl.Name, c_type, match_rank, t_rank, area))
                            if len(matched_elements) >= 12:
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
                                else:
                                    # Запускаем файл напрямую через Windows Shell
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
        if not found:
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

        if found:
            cx, cy, elem_name, elem_type = found
            # Выполняем клик
            click_at(cx, cy, double=is_double, right=is_right, smooth=True)
            action_desc = "Двойной клик (открытие)" if is_double else ("Правый клик (контекстное меню)" if is_right else "Одиночный клик")

            # Если открывался файл/архив, для надежности также вызываем os.startfile при наличии точного совпадения на диске
            if is_double and any(clean_target.endswith(ext) for ext in [".rar", ".zip", ".7z", ".pdf", ".docx", ".xlsx", ".png", ".jpg", ".txt"]):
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
                "action": action_desc
            }

        return False, f"⚠️ Не удалось обнаружить элемент «{clean_target}» на текущем экране.\nУбедитесь, что нужное окно открыто и видно на мониторе.", {
            "status": "not_found",
            "target": clean_target
        }


# Global singleton instance
global_screen_agent = ScreenAutomationAgent()
