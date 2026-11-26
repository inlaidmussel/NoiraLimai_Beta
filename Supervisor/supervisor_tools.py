"""
supervisor_tools.py - Модуль автоматизации рабочего стола Windows, окон и взаимодействия с Gemini в Chrome.
Создан для роли Начальника & QA Lead.
"""

import os
import sys
import time
import io
import ctypes
from typing import Optional, Tuple, List
from PIL import Image
import mss
import pyautogui
import pyperclip
import win32service
import win32con
import win32clipboard
import win32api
import win32gui
import win32process

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

class RECT(ctypes.Structure):
    _fields_ = [
        ('left', ctypes.c_long),
        ('top', ctypes.c_long),
        ('right', ctypes.c_long),
        ('bottom', ctypes.c_long)
    ]

def switch_to_interactive_desktop():
    """Переключает поток на интерактивный рабочий стол 'default' (WinSta0\\default)."""
    try:
        hDesk = win32service.OpenDesktop('default', 0, False, win32con.GENERIC_ALL)
        user32.SetThreadDesktop(int(hDesk))
        return True
    except Exception as e:
        print(f"[!] switch_to_interactive_desktop error: {e}")
        return False

# Инициализируем рабочий стол при импорте
switch_to_interactive_desktop()

def find_windows_by_title(substring: str) -> List[Tuple[int, str]]:
    """Находит все видимые окна, содержащие подстроку в заголовке."""
    switch_to_interactive_desktop()
    found = []
    
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_int, ctypes.c_int)
    def enum_cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = buf.value
                if substring.lower() in title.lower():
                    found.append((hwnd, title))
        return True
    
    user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
    return found

def focus_window(hwnd: int) -> bool:
    """Надежно переводит окно на передний план."""
    switch_to_interactive_desktop()
    try:
        cur_thread = win32api.GetCurrentThreadId()
        win_thread, _ = win32process.GetWindowThreadProcessId(hwnd)
        user32.AttachThreadInput(cur_thread, win_thread, True)
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        user32.BringWindowToTop(hwnd)
        user32.AttachThreadInput(cur_thread, win_thread, False)
        time.sleep(0.3)
        return True
    except Exception as e:
        print(f"[!] focus_window error: {e}")
        return False

def capture_window(title_or_hwnd, output_path: str = "latest_build.png") -> Optional[str]:
    """Делает скриншот конкретного окна и сохраняет в output_path."""
    switch_to_interactive_desktop()
    hwnd = None
    if isinstance(title_or_hwnd, int):
        hwnd = title_or_hwnd
    else:
        matches = find_windows_by_title(str(title_or_hwnd))
        if matches:
            hwnd = matches[0][0]
    
    if not hwnd:
        print(f"[!] Window '{title_or_hwnd}' not found. Taking primary monitor screenshot.")
        with mss.MSS() as sct:
            img = sct.grab(sct.monitors[1])
            pil_img = Image.frombytes('RGB', img.size, img.bgra, 'raw', 'BGRX')
            pil_img.save(output_path)
            return output_path

    focus_window(hwnd)
    time.sleep(0.5)

    rect = RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    left, top, right, bottom = rect.left, rect.top, rect.right, rect.bottom
    w = max(right - left, 10)
    h = max(bottom - top, 10)

    with mss.MSS() as sct:
        monitor = {"left": max(0, left), "top": max(0, top), "width": w, "height": h}
        img = sct.grab(monitor)
        pil_img = Image.frombytes('RGB', img.size, img.bgra, 'raw', 'BGRX')
        pil_img.save(output_path)
        print(f"[+] Saved window screenshot to {output_path} ({w}x{h})")
        return output_path

def copy_image_to_clipboard(image_path: str) -> bool:
    """Копирует изображение в системный буфер обмена Windows в формате CF_DIB."""
    switch_to_interactive_desktop()
    try:
        image = Image.open(image_path)
        output = io.BytesIO()
        image.convert("RGB").save(output, "BMP")
        data = output.getvalue()[14:]  # Пропускаем 14 байт заголовка BMP файла для формата CF_DIB
        output.close()

        win32clipboard.OpenClipboard()
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32clipboard.CF_DIB, data)
        win32clipboard.CloseClipboard()
        print(f"[+] Image {image_path} successfully copied to clipboard.")
        return True
    except Exception as e:
        print(f"[!] copy_image_to_clipboard error: {e}")
        return False

def find_minesweeper_window() -> Optional[int]:
    """Находит окно игры 'Сапер 20×20 | Minesweeper', исключая вкладки Chrome."""
    switch_to_interactive_desktop()
    found = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_int, ctypes.c_int)
    def enum_cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                t = buf.value
                if ("minesweeper" in t.lower() or "сапер 20" in t.lower()) and "chrome" not in t.lower():
                    found.append(hwnd)
        return True
    user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
    return found[0] if found else None

def focus_gemini_in_chrome() -> Optional[int]:
    """Находит окно Chrome с Gemini и переводит на передний план."""
    switch_to_interactive_desktop()
    chrome_windows = find_windows_by_title("Google Chrome")
    target_hwnd = None
    for hwnd, title in chrome_windows:
        if "gemini" in title.lower():
            target_hwnd = hwnd
            break
    
    if not target_hwnd and chrome_windows:
        target_hwnd = chrome_windows[0][0]

    if target_hwnd:
        focus_window(target_hwnd)
        print(f"[+] Focused Chrome window [{target_hwnd}]")
        return target_hwnd
    else:
        print("[!] Chrome window with Gemini tab not found!")
        return None

def find_gemini_input_coordinates(chrome_hwnd: int) -> Tuple[int, int]:
    """Автоматически находит экранные координаты (X, Y) поля ввода в Gemini."""
    switch_to_interactive_desktop()
    focus_window(chrome_hwnd)
    time.sleep(0.3)

    rect = RECT()
    user32.GetWindowRect(chrome_hwnd, ctypes.byref(rect))
    w = rect.right - rect.left
    h = rect.bottom - rect.top

    with mss.MSS() as sct:
        monitor = {"left": max(0, rect.left), "top": max(0, rect.top), "width": w, "height": h}
        img = sct.grab(monitor)
        pil_img = Image.frombytes('RGB', img.size, img.bgra, 'raw', 'BGRX')

    center_x = w // 2
    candidates = []
    # Сканируем снизу вверх или по вертикали, чтобы найти темную полосу поля ввода Gemini
    for y in range(h - 40, 200, -2):
        p = pil_img.getpixel((center_x, y))
        # Темно-серый цвет инпута (dark theme: ~30,31,32)
        if 20 <= p[0] <= 45 and 20 <= p[1] <= 45 and 20 <= p[2] <= 45:
            candidates.append(y)
            if len(candidates) >= 15:
                break

    if candidates:
        median_y = sum(candidates) // len(candidates)
        click_x = rect.left + center_x
        click_y = rect.top + median_y
        print(f"[+] Found Gemini input at screen coordinates: ({click_x}, {click_y})")
        return click_x, click_y
    else:
        # Резервные координаты: центр по горизонтали, 100px от нижнего края
        click_x = rect.left + center_x
        click_y = rect.bottom - 100
        print(f"[!] Using fallback input coordinates: ({click_x}, {click_y})")
        return click_x, click_y

def send_review_request_to_gemini(image_path: str, frontend_tz_path: str):
    """
    Отправляет скриншот и ТЗ фронтенда в чат Gemini в Chrome.
    """
    switch_to_interactive_desktop()
    
    # 1. Читаем ТЗ
    tz_text = ""
    if os.path.exists(frontend_tz_path):
        with open(frontend_tz_path, "r", encoding="utf-8") as f:
            tz_text = f.read()
    else:
        tz_text = "(ТЗ не найдено на диске)"

    prompt_question = (
        "Вот скриншот текущей сборки программы и ТЗ того, что должен был сделать фронтенд.\n\n"
        "--- ТЗ ФРОНТЕНДА ---\n"
        f"{tz_text}\n"
        "--------------------\n\n"
        "Оцени визуальную красоту, ровность верстки и синергию дизайна. "
        "Скажи прямо: что здесь нужно добавить, что убрать, какие есть визуальные косяки "
        "и какие элементы/функции мне стоит протестировать в первую очередь? "
        "Если дизайн и соответствие ТЗ идеальны и ничего менять не нужно — напиши в конце ВЕРДИКТ: ОДОБРЕНО."
    )

    # 2. Активируем Chrome
    hwnd = focus_gemini_in_chrome()
    if not hwnd:
        raise RuntimeError("Chrome с вкладкой Gemini не найден!")

    time.sleep(0.8)

    # 3. Находим координаты поля ввода
    target_x, target_y = find_gemini_input_coordinates(hwnd)

    print(f"[*] Clicking prompt area at ({target_x}, {target_y})...")
    pyautogui.click(target_x, target_y)
    time.sleep(0.5)

    # 4. Копируем скриншот в буфер и вставляем
    print(f"[*] Pasting image {image_path}...")
    copy_image_to_clipboard(image_path)
    time.sleep(0.3)
    pyautogui.hotkey('ctrl', 'v')
    time.sleep(1.5)  # Даем время Chrome отобразить прикрепленную картинку

    # 5. Копируем текст промпта и вставляем
    print("[*] Pasting prompt text and TZ...")
    pyperclip.copy(prompt_question)
    time.sleep(0.3)
    pyautogui.hotkey('ctrl', 'v')
    time.sleep(0.8)

    # 6. Отправляем запрос (Enter)
    print("[*] Sending message to Gemini (Enter)...")
    pyautogui.press('enter')
    time.sleep(2.0)
    print("[+] Prompt sent to Gemini!")

def capture_gemini_screen(output_path: str = "gemini_response.png") -> str:
    """Снимает скриншот окна Chrome с Gemini для визуального анализа ответа."""
    switch_to_interactive_desktop()
    chrome_hwnd = focus_gemini_in_chrome()
    time.sleep(0.5)
    return capture_window(chrome_hwnd, output_path)

if __name__ == "__main__":
    print("Testing supervisor_tools...")
    chrome_list = find_windows_by_title("Chrome")
    print("Found Chrome windows:", chrome_list)
    print("All visible windows:")
    for h, t in find_windows_by_title("")[:10]:
        print(f"  [{h}] {t}")
