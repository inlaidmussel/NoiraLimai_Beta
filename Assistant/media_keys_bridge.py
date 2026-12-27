"""
media_keys_bridge.py - Глобальный перехват мультимедиа-клавиш Windows (Fn+F6/F7/F8,
VK_MEDIA_*, HID Consumer Control Raw Input, RegisterHotKey, WM_APPCOMMAND и SMTC).

Архитектура для надёжной работы даже в полноэкранных играх:
- Выделенный высокоприоритетный Win32-поток со своим циклом сообщений (GetMessageW)
  и скрытым message-only окном (HWND_MESSAGE), полностью изолированный от Qt UI.
- 3 одновременных канала на уровне ОС:
  1. WH_KEYBOARD_LL (низкоуровневый хук с кэшированным флагом активности, <0.01 мс);
  2. RegisterRawInputDevices (RIDEV_INPUTSINK) для клавиатуры (0x01/0x06) и
     HID Consumer Control (0x0C/0x01 — мультимедийные Fn-клавиши, гарнитуры, макросы);
  3. RegisterHotKey (MOD_NOREPEAT) как ядерный резервный маршрут.
- Потокобезопасная очередь SimpleQueue + дедупликация 180 мс на команду, чтобы
  несколько каналов никогда не вызывали двойное переключение трека.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import logging
import os
import queue
import threading
import time
from typing import Any, Callable, Dict, Optional

from PySide6.QtCore import QCoreApplication, QObject, QTimer, Signal

logger = logging.getLogger("NoiraLimai.MediaKeys")


VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_PLAY_PAUSE = 0xB3

WM_DESTROY = 0x0002
WM_QUIT = 0x0012
WM_INPUT = 0x00FF
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_HOTKEY = 0x0312
WM_APPCOMMAND = 0x0319

MOD_NOREPEAT = 0x4000

RIM_TYPEKEYBOARD = 1
RIM_TYPEHID = 2
RID_INPUT = 0x10000003
RIDEV_INPUTSINK = 0x00000100
RIDEV_REMOVE = 0x00000001
RI_KEY_BREAK = 0x0001

HWND_MESSAGE = ctypes.wintypes.HWND(-3)
THREAD_PRIORITY_ABOVE_NORMAL = 1

APPCOMMAND_MEDIA_NEXTTRACK = 11
APPCOMMAND_MEDIA_PREVIOUSTRACK = 12
APPCOMMAND_MEDIA_PLAY_PAUSE = 14

HID_USAGE_CONSUMER_NEXT = 0x00B5
HID_USAGE_CONSUMER_PREV = 0x00B6
HID_USAGE_CONSUMER_PLAY_PAUSE = 0x00CD

_VK_TO_CMD: Dict[int, str] = {
    VK_MEDIA_PREV_TRACK: "prev",
    VK_MEDIA_PLAY_PAUSE: "play_pause",
    VK_MEDIA_NEXT_TRACK: "next",
}

_HOTKEY_ID_TO_CMD: Dict[int, str] = {
    0x4E10: "prev",
    0x4E11: "play_pause",
    0x4E12: "next",
}

_HID_USAGE_TO_CMD: Dict[int, str] = {
    HID_USAGE_CONSUMER_PREV: "prev",
    HID_USAGE_CONSUMER_PLAY_PAUSE: "play_pause",
    HID_USAGE_CONSUMER_NEXT: "next",
}


def parse_wm_appcommand(lparam: int) -> Optional[str]:
    """Извлекает медиа-команду из lParam сообщения WM_APPCOMMAND (0x0319)."""
    cmd = (int(lparam) >> 16) & 0x0FFF
    if cmd == APPCOMMAND_MEDIA_PREVIOUSTRACK:
        return "prev"
    if cmd == APPCOMMAND_MEDIA_PLAY_PAUSE:
        return "play_pause"
    if cmd == APPCOMMAND_MEDIA_NEXTTRACK:
        return "next"
    return None


def parse_hid_consumer_usage(usage_id: int) -> Optional[str]:
    """Сопоставляет HID Consumer Control Usage ID (страница 0x0C) с медиа-командой."""
    return _HID_USAGE_TO_CMD.get(int(usage_id))


def parse_hid_consumer_report(raw: bytes) -> Optional[str]:
    """Извлекает медиа-команду из сырого HID Consumer Control репорта."""
    if not raw or len(raw) < 2:
        return None
    if len(raw) == 2:
        usage = raw[0] | (raw[1] << 8)
        return parse_hid_consumer_usage(usage)
    # 3+ байт: чаще всего [report_id, usage_lo, usage_hi, ...];
    # если первый байт 0x00 или usage в [1:3] нулевой, проверим и [0:2].
    usage_with_id = raw[1] | (raw[2] << 8)
    cmd = parse_hid_consumer_usage(usage_with_id)
    if cmd:
        return cmd
    if raw[0] != 0:
        usage_direct = raw[0] | (raw[1] << 8)
        return parse_hid_consumer_usage(usage_direct)
    return None


class _KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", ctypes.wintypes.DWORD),
        ("scanCode", ctypes.wintypes.DWORD),
        ("flags", ctypes.wintypes.DWORD),
        ("time", ctypes.wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [
        ("usUsagePage", ctypes.c_ushort),
        ("usUsage", ctypes.c_ushort),
        ("dwFlags", ctypes.wintypes.DWORD),
        ("hwndTarget", ctypes.wintypes.HWND),
    ]


class _RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [
        ("dwType", ctypes.wintypes.DWORD),
        ("dwSize", ctypes.wintypes.DWORD),
        ("hDevice", ctypes.wintypes.HANDLE),
        ("wParam", ctypes.wintypes.WPARAM),
    ]


class _RAWKEYBOARD(ctypes.Structure):
    _fields_ = [
        ("MakeCode", ctypes.c_ushort),
        ("Flags", ctypes.c_ushort),
        ("Reserved", ctypes.c_ushort),
        ("VKey", ctypes.c_ushort),
        ("Message", ctypes.wintypes.UINT),
        ("ExtraInformation", ctypes.wintypes.ULONG),
    ]


class _WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.wintypes.UINT),
        ("style", ctypes.wintypes.UINT),
        ("lpfnWndProc", ctypes.c_void_p),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", ctypes.wintypes.HINSTANCE),
        ("hIcon", ctypes.wintypes.HICON),
        ("hCursor", ctypes.wintypes.HANDLE),
        ("hbrBackground", ctypes.wintypes.HBRUSH),
        ("lpszMenuName", ctypes.wintypes.LPCWSTR),
        ("lpszClassName", ctypes.wintypes.LPCWSTR),
        ("hIconSm", ctypes.wintypes.HICON),
    ]


class GlobalMediaKeyHook(QObject):
    """Глобальный мульти-канальный перехватчик медиа-клавиш в выделенном Win32-потоке.

    Работает поверх полноэкранных игр (DirectInput / Raw Input / Exclusive Fullscreen),
    не зависит от зависаний или задержек главного Qt UI-потока.
    """

    prev_pressed = Signal()
    play_pause_pressed = Signal()
    next_pressed = Signal()

    DEBOUNCE_SEC = 0.18

    def __init__(
        self,
        is_active_cb: Optional[Callable[[], bool]] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._is_active_cb = is_active_cb
        self._active_flag: bool = bool(is_active_cb()) if callable(is_active_cb) else True
        self._swallowed_vks: set[int] = set()
        self._last_hid_cmd: Optional[str] = None
        self._last_cmd_ts: Dict[str, float] = {}

        self._thread: Optional[threading.Thread] = None
        self._thread_id: int = 0
        self._ready_event = threading.Event()
        self._stop_flag = False

        self.hook_active: bool = False
        self.raw_input_active: bool = False
        self.hotkey_active: bool = False
        self.last_error: int = 0

        self._cmd_q: "queue.SimpleQueue[str]" = queue.SimpleQueue()
        self._active_tick: int = 0
        self._drain_timer: Optional[QTimer] = None
        if QCoreApplication.instance() is not None:
            self._drain_timer = QTimer(self)
            self._drain_timer.setInterval(16)
            self._drain_timer.timeout.connect(self._drain_queue)

    def _enqueue_cmd(self, cmd: str) -> None:
        if cmd in ("prev", "play_pause", "next"):
            self._cmd_q.put(cmd)

    def _refresh_active_flag(self) -> None:
        if callable(self._is_active_cb):
            try:
                self._active_flag = bool(self._is_active_cb())
            except Exception:
                pass
        else:
            self._active_flag = True

    def _drain_queue(self) -> None:
        # Периодически обновляем кэшированный флаг на главном потоке Qt (в Win32-потоке Qt не трогаем!)
        self._active_tick = (self._active_tick + 1) % 10
        if self._active_tick == 0:
            self._refresh_active_flag()

        now = time.monotonic()
        for _ in range(16):
            try:
                cmd = self._cmd_q.get_nowait()
            except queue.Empty:
                break
            prev_ts = self._last_cmd_ts.get(cmd, -10.0)
            if (now - prev_ts) < self.DEBOUNCE_SEC:
                continue
            self._last_cmd_ts[cmd] = now
            try:
                if cmd == "prev":
                    self.prev_pressed.emit()
                elif cmd == "play_pause":
                    self.play_pause_pressed.emit()
                elif cmd == "next":
                    self.next_pressed.emit()
            except Exception as exc:
                logger.debug(f"Media key dispatch error ({cmd}): {exc}")

    def _win32_worker_loop(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        LRESULT = ctypes.c_ssize_t

        HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, ctypes.wintypes.WPARAM, ctypes.wintypes.LPARAM)
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.wintypes.HWND, ctypes.wintypes.UINT, ctypes.wintypes.WPARAM, ctypes.wintypes.LPARAM)

        kernel32.GetCurrentThread.argtypes = []
        kernel32.GetCurrentThread.restype = ctypes.wintypes.HANDLE
        kernel32.GetCurrentThreadId.argtypes = []
        kernel32.GetCurrentThreadId.restype = ctypes.wintypes.DWORD
        kernel32.SetThreadPriority.argtypes = [ctypes.wintypes.HANDLE, ctypes.c_int]
        kernel32.SetThreadPriority.restype = ctypes.wintypes.BOOL
        kernel32.GetModuleHandleW.argtypes = [ctypes.wintypes.LPCWSTR]
        kernel32.GetModuleHandleW.restype = ctypes.wintypes.HMODULE

        user32.DefWindowProcW.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.UINT, ctypes.wintypes.WPARAM, ctypes.wintypes.LPARAM]
        user32.DefWindowProcW.restype = LRESULT
        user32.RegisterClassExW.argtypes = [ctypes.POINTER(_WNDCLASSEXW)]
        user32.RegisterClassExW.restype = ctypes.wintypes.ATOM
        user32.UnregisterClassW.argtypes = [ctypes.wintypes.LPCWSTR, ctypes.wintypes.HINSTANCE]
        user32.UnregisterClassW.restype = ctypes.wintypes.BOOL
        user32.CreateWindowExW.argtypes = [
            ctypes.wintypes.DWORD, ctypes.wintypes.LPCWSTR, ctypes.wintypes.LPCWSTR, ctypes.wintypes.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            ctypes.wintypes.HWND, ctypes.wintypes.HMENU, ctypes.wintypes.HINSTANCE, ctypes.c_void_p,
        ]
        user32.CreateWindowExW.restype = ctypes.wintypes.HWND
        user32.DestroyWindow.argtypes = [ctypes.wintypes.HWND]
        user32.DestroyWindow.restype = ctypes.wintypes.BOOL
        user32.RegisterRawInputDevices.argtypes = [ctypes.POINTER(_RAWINPUTDEVICE), ctypes.wintypes.UINT, ctypes.wintypes.UINT]
        user32.RegisterRawInputDevices.restype = ctypes.wintypes.BOOL
        user32.GetRawInputData.argtypes = [
            ctypes.wintypes.HANDLE, ctypes.wintypes.UINT, ctypes.c_void_p,
            ctypes.POINTER(ctypes.wintypes.UINT), ctypes.wintypes.UINT,
        ]
        user32.GetRawInputData.restype = ctypes.wintypes.UINT
        user32.RegisterHotKey.argtypes = [ctypes.wintypes.HWND, ctypes.c_int, ctypes.wintypes.UINT, ctypes.wintypes.UINT]
        user32.RegisterHotKey.restype = ctypes.wintypes.BOOL
        user32.UnregisterHotKey.argtypes = [ctypes.wintypes.HWND, ctypes.c_int]
        user32.UnregisterHotKey.restype = ctypes.wintypes.BOOL
        user32.CallNextHookEx.argtypes = [ctypes.wintypes.HHOOK, ctypes.c_int, ctypes.wintypes.WPARAM, ctypes.wintypes.LPARAM]
        user32.CallNextHookEx.restype = LRESULT
        user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, ctypes.wintypes.HINSTANCE, ctypes.wintypes.DWORD]
        user32.SetWindowsHookExW.restype = ctypes.wintypes.HHOOK
        user32.UnhookWindowsHookEx.argtypes = [ctypes.wintypes.HHOOK]
        user32.UnhookWindowsHookEx.restype = ctypes.wintypes.BOOL
        user32.GetMessageW.argtypes = [ctypes.POINTER(ctypes.wintypes.MSG), ctypes.wintypes.HWND, ctypes.wintypes.UINT, ctypes.wintypes.UINT]
        user32.GetMessageW.restype = ctypes.wintypes.BOOL
        user32.TranslateMessage.argtypes = [ctypes.POINTER(ctypes.wintypes.MSG)]
        user32.DispatchMessageW.argtypes = [ctypes.POINTER(ctypes.wintypes.MSG)]

        try:
            kernel32.SetThreadPriority(kernel32.GetCurrentThread(), THREAD_PRIORITY_ABOVE_NORMAL)
        except Exception:
            pass

        self._thread_id = int(kernel32.GetCurrentThreadId())
        h_inst = kernel32.GetModuleHandleW(None)
        class_name = f"NoiraMediaKeysWin_{self._thread_id}"
        hwnd = None
        hook_handle = None
        registered_hk_ids: list[int] = []
        hdr_size = ctypes.sizeof(_RAWINPUTHEADER)
        kbd_offset = hdr_size

        def _handle_raw_input(lParam: int) -> None:
            if not self._active_flag:
                return
            size = ctypes.wintypes.UINT(0)
            res = user32.GetRawInputData(ctypes.wintypes.HANDLE(lParam), RID_INPUT, None, ctypes.byref(size), hdr_size)
            if res != 0 or size.value < hdr_size or size.value > 4096:
                return
            buf = ctypes.create_string_buffer(size.value)
            copied = user32.GetRawInputData(ctypes.wintypes.HANDLE(lParam), RID_INPUT, buf, ctypes.byref(size), hdr_size)
            if copied == 0xFFFFFFFF or copied < hdr_size:
                return
            hdr = _RAWINPUTHEADER.from_buffer_copy(buf.raw[:hdr_size])
            if hdr.dwType == RIM_TYPEKEYBOARD and len(buf.raw) >= kbd_offset + ctypes.sizeof(_RAWKEYBOARD):
                rk = _RAWKEYBOARD.from_buffer_copy(buf.raw[kbd_offset : kbd_offset + ctypes.sizeof(_RAWKEYBOARD)])
                if not (rk.Flags & RI_KEY_BREAK):
                    cmd = _VK_TO_CMD.get(int(rk.VKey))
                    if cmd:
                        self._enqueue_cmd(cmd)
            elif hdr.dwType == RIM_TYPEHID and len(buf.raw) > kbd_offset + 8:
                dw_size_hid = int.from_bytes(buf.raw[kbd_offset : kbd_offset + 4], "little")
                dw_count = int.from_bytes(buf.raw[kbd_offset + 4 : kbd_offset + 8], "little")
                data_start = kbd_offset + 8
                if 2 <= dw_size_hid <= 64 and 1 <= dw_count <= 8:
                    found_cmd: Optional[str] = None
                    for i in range(dw_count):
                        s = data_start + i * dw_size_hid
                        e = s + dw_size_hid
                        if e <= len(buf.raw):
                            c = parse_hid_consumer_report(buf.raw[s:e])
                            if c:
                                found_cmd = c
                                break
                    if found_cmd and found_cmd != self._last_hid_cmd:
                        self._last_hid_cmd = found_cmd
                        self._enqueue_cmd(found_cmd)
                    elif not found_cmd:
                        self._last_hid_cmd = None

        def _wnd_proc(hWnd: Any, msg: int, wParam: int, lParam: int) -> int:
            try:
                if msg == WM_INPUT:
                    _handle_raw_input(int(lParam))
                    return 0
                if msg == WM_HOTKEY:
                    if self._active_flag:
                        cmd = _HOTKEY_ID_TO_CMD.get(int(wParam))
                        if cmd:
                            self._enqueue_cmd(cmd)
                    return 0
                if msg == WM_APPCOMMAND:
                    if self._active_flag:
                        cmd = parse_wm_appcommand(int(lParam))
                        if cmd:
                            self._enqueue_cmd(cmd)
                            return 1
            except Exception:
                pass
            return int(user32.DefWindowProcW(hWnd, msg, wParam, lParam))

        wnd_proc_ref = WNDPROC(_wnd_proc)
        cls = _WNDCLASSEXW()
        cls.cbSize = ctypes.sizeof(_WNDCLASSEXW)
        cls.lpfnWndProc = ctypes.cast(wnd_proc_ref, ctypes.c_void_p).value
        cls.hInstance = h_inst
        cls.lpszClassName = class_name
        atom = user32.RegisterClassExW(ctypes.byref(cls))
        if atom:
            hwnd = user32.CreateWindowExW(
                0, class_name, "NoiraMediaKeys", 0,
                0, 0, 0, 0,
                HWND_MESSAGE, None, h_inst, None,
            )

        # Канал 2: Global Raw Input (RIDEV_INPUTSINK) — Keyboard + HID Consumer Control
        if hwnd:
            rids = (_RAWINPUTDEVICE * 2)()
            rids[0].usUsagePage = 0x01  # Generic Desktop
            rids[0].usUsage = 0x06      # Keyboard
            rids[0].dwFlags = RIDEV_INPUTSINK
            rids[0].hwndTarget = hwnd
            rids[1].usUsagePage = 0x0C  # Consumer Control (Fn/headset media keys)
            rids[1].usUsage = 0x01
            rids[1].dwFlags = RIDEV_INPUTSINK
            rids[1].hwndTarget = hwnd
            self.raw_input_active = bool(user32.RegisterRawInputDevices(rids, 2, ctypes.sizeof(_RAWINPUTDEVICE)))
            if not self.raw_input_active:
                # Fallback: зарегистрируем хотя бы клавиатуру
                self.raw_input_active = bool(user32.RegisterRawInputDevices(rids, 1, ctypes.sizeof(_RAWINPUTDEVICE)))

            # Канал 3: RegisterHotKey (MOD_NOREPEAT) как ядерный резервный маршрут
            for hk_id, vk in ((0x4E10, VK_MEDIA_PREV_TRACK), (0x4E11, VK_MEDIA_PLAY_PAUSE), (0x4E12, VK_MEDIA_NEXT_TRACK)):
                if user32.RegisterHotKey(hwnd, hk_id, MOD_NOREPEAT, vk):
                    registered_hk_ids.append(hk_id)
            self.hotkey_active = bool(registered_hk_ids)

        # Канал 1: WH_KEYBOARD_LL в выделенном высокоприоритетном потоке (никогда не таймаутится Qt!)
        def _low_level_proc(nCode: int, wParam: int, lParam: int) -> int:
            try:
                if nCode >= 0 and lParam:
                    kb = _KBDLLHOOKSTRUCT.from_address(int(lParam))
                    vk = int(kb.vkCode)
                    cmd = _VK_TO_CMD.get(vk)
                    if cmd is not None:
                        if wParam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                            if self._active_flag:
                                self._swallowed_vks.add(vk)
                                self._enqueue_cmd(cmd)
                                return 1
                        elif wParam in (WM_KEYUP, WM_SYSKEYUP):
                            if vk in self._swallowed_vks:
                                self._swallowed_vks.discard(vk)
                                return 1
            except Exception:
                pass
            return int(user32.CallNextHookEx(hook_handle, nCode, wParam, lParam))

        hook_proc_ref = HOOKPROC(_low_level_proc)
        ctypes.set_last_error(0)
        hook_handle = user32.SetWindowsHookExW(13, hook_proc_ref, None, 0)
        if not hook_handle:
            ctypes.set_last_error(0)
            hook_handle = user32.SetWindowsHookExW(13, hook_proc_ref, h_inst, 0)
        self.hook_active = bool(hook_handle)
        self.last_error = 0 if (self.hook_active or self.raw_input_active or self.hotkey_active) else int(ctypes.get_last_error())

        # Сигнализируем главному потоку о завершении инициализации
        self._ready_event.set()

        try:
            msg = ctypes.wintypes.MSG()
            while not self._stop_flag:
                gm = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if gm <= 0:
                    break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            if hook_handle:
                try:
                    user32.UnhookWindowsHookEx(hook_handle)
                except Exception:
                    pass
            if hwnd:
                for hk_id in registered_hk_ids:
                    try:
                        user32.UnregisterHotKey(hwnd, hk_id)
                    except Exception:
                        pass
                if self.raw_input_active:
                    try:
                        rem = (_RAWINPUTDEVICE * 2)()
                        rem[0].usUsagePage = 0x01
                        rem[0].usUsage = 0x06
                        rem[0].dwFlags = RIDEV_REMOVE
                        rem[0].hwndTarget = None
                        rem[1].usUsagePage = 0x0C
                        rem[1].usUsage = 0x01
                        rem[1].dwFlags = RIDEV_REMOVE
                        rem[1].hwndTarget = None
                        user32.RegisterRawInputDevices(rem, 2, ctypes.sizeof(_RAWINPUTDEVICE))
                    except Exception:
                        pass
                try:
                    user32.DestroyWindow(hwnd)
                except Exception:
                    pass
            if atom:
                try:
                    user32.UnregisterClassW(class_name, h_inst)
                except Exception:
                    pass
            # Держим ссылки на коллбэки до конца cleanup
            _ = (hook_proc_ref, wnd_proc_ref)
            self.hook_active = False
            self.raw_input_active = False
            self.hotkey_active = False
            self._thread_id = 0

    def install(self) -> bool:
        if os.name != "nt":
            return False
        if self._thread is not None and self._thread.is_alive():
            return self.hook_active or self.raw_input_active or self.hotkey_active
        try:
            self._refresh_active_flag()
            self._stop_flag = False
            self._ready_event.clear()
            self._thread = threading.Thread(
                target=self._win32_worker_loop,
                name="NoiraMediaKeysWin32",
                daemon=True,
            )
            self._thread.start()
            self._ready_event.wait(timeout=2.0)

            ok = self.hook_active or self.raw_input_active or self.hotkey_active
            if ok:
                if self._drain_timer is None and QCoreApplication.instance() is not None:
                    self._drain_timer = QTimer(self)
                    self._drain_timer.setInterval(16)
                    self._drain_timer.timeout.connect(self._drain_queue)
                if self._drain_timer is not None and not self._drain_timer.isActive():
                    self._drain_timer.start()
            return ok
        except Exception as exc:
            self.last_error = -1
            logger.warning(f"GlobalMediaKeyHook install error: {exc}")
            return False

    def uninstall(self) -> None:
        self._stop_flag = True
        if self._drain_timer is not None:
            try:
                self._drain_timer.stop()
            except Exception:
                pass
        if os.name == "nt" and self._thread_id:
            try:
                user32 = ctypes.windll.user32
                user32.PostThreadMessageW.argtypes = [
                    ctypes.wintypes.DWORD, ctypes.wintypes.UINT,
                    ctypes.wintypes.WPARAM, ctypes.wintypes.LPARAM,
                ]
                user32.PostThreadMessageW.restype = ctypes.wintypes.BOOL
                user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            except Exception:
                pass
        if self._thread is not None:
            try:
                self._thread.join(timeout=1.5)
            except Exception:
                pass
            self._thread = None
        self._swallowed_vks.clear()
        self._last_hid_cmd = None


class WindowsSMTCBridge(QObject):
    """Опциональный мост Windows System Media Transport Controls (если установлен winrt.windows.media.playback)."""

    prev_requested = Signal()
    play_pause_requested = Signal()
    next_requested = Signal()

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._mp: Any = None
        self._smtc: Any = None
        self._available = False
        self._cmd_q: "queue.SimpleQueue[str]" = queue.SimpleQueue()
        self._drain_timer: Optional[QTimer] = None
        self._init_smtc()
        if self._available and QCoreApplication.instance() is not None:
            self._drain_timer = QTimer(self)
            self._drain_timer.setInterval(20)
            self._drain_timer.timeout.connect(self._drain_queue)
            self._drain_timer.start()

    def _drain_queue(self) -> None:
        for _ in range(16):
            try:
                cmd = self._cmd_q.get_nowait()
            except queue.Empty:
                break
            try:
                if cmd == "prev":
                    self.prev_requested.emit()
                elif cmd == "play_pause":
                    self.play_pause_requested.emit()
                elif cmd == "next":
                    self.next_requested.emit()
            except Exception:
                pass

    def _init_smtc(self) -> None:
        if os.name != "nt":
            return
        try:
            import winrt.windows.media.playback as wmp  # type: ignore
            import winrt.windows.media as wm  # type: ignore

            self._mp = wmp.MediaPlayer()
            self._mp.command_manager.is_enabled = False
            self._smtc = self._mp.system_media_transport_controls
            self._smtc.is_enabled = True
            self._smtc.is_play_enabled = True
            self._smtc.is_pause_enabled = True
            self._smtc.is_next_enabled = True
            self._smtc.is_previous_enabled = True

            def _on_btn(_sender: Any, args: Any) -> None:
                try:
                    btn = args.button
                    if btn == wm.SystemMediaTransportControlsButton.PLAY or btn == wm.SystemMediaTransportControlsButton.PAUSE:
                        self._cmd_q.put("play_pause")
                    elif btn == wm.SystemMediaTransportControlsButton.NEXT:
                        self._cmd_q.put("next")
                    elif btn == wm.SystemMediaTransportControlsButton.PREVIOUS:
                        self._cmd_q.put("prev")
                except Exception:
                    pass

            self._smtc.add_button_pressed(_on_btn)
            self._available = True
        except Exception:
            self._available = False

    def update_state(self, status: str, title: str = "", artist: str = "", cover_url: str = "") -> None:
        if not self._available or self._smtc is None:
            return
        try:
            import winrt.windows.media as wm  # type: ignore

            st = str(status or "idle").lower()
            if st == "playing":
                self._smtc.playback_status = wm.MediaPlaybackStatus.PLAYING
            elif st == "paused":
                self._smtc.playback_status = wm.MediaPlaybackStatus.PAUSED
            else:
                self._smtc.playback_status = wm.MediaPlaybackStatus.STOPPED

            upd = self._smtc.display_updater
            upd.type = wm.MediaPlaybackType.MUSIC
            upd.music_properties.title = title or "NoiraMusic"
            upd.music_properties.artist = artist or "NoiraLimai"
            if cover_url and cover_url.startswith("http"):
                try:
                    from winrt.windows.foundation import Uri  # type: ignore
                    from winrt.windows.storage.streams import RandomAccessStreamReference  # type: ignore
                    upd.thumbnail = RandomAccessStreamReference.create_from_uri(Uri(cover_url))
                except Exception:
                    pass
            upd.update()
        except Exception:
            pass
