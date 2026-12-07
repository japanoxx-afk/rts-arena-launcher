"""트레이 아이콘 (Windows 알림 영역) — 통합런처 창을 닫아도 계속 켜 두기.

추가 라이브러리 없이 Win32 API(ctypes)로 만든다. 아이콘은 자기 스레드의 숨은 창이 받는다:
  - 왼쪽 클릭·더블클릭 = on_open, 오른쪽 클릭 = 메뉴(menu_fn() → [(글, 함수, 체크 여부 또는 None)], 글이 None 이면 구분선),
    풍선 알림 클릭 = on_balloon.
  - 콜백은 트레이 스레드에서 불리므로 post(fn) 으로 화면 스레드에 넘긴다 (arena.py 는 events 큐).
  - 탐색기가 다시 시작되면(TaskbarCreated) 아이콘을 다시 넣는다.
  - 통합런처를 한 번 더 실행하면(find_and_show) 이미 켜진 창을 보여 주고 새 프로세스는 끝낸다 (트레이에 숨어 있든 아니든 —
    통합런처가 둘 뜨면 트레이 아이콘도 둘이 된다).
  - 아이콘은 고정 GUID(NIF_GUID)로 넣고, 넣기 전에 같은 GUID 를 지운다: 강제 종료·튕김·Windows 끄기로 지우지 못하고 끝난
    예전 프로세스의 아이콘(마우스를 올려야 사라지는 '유령')이 여러 개 쌓이지 않게 (2026-12-08 사용자 지시 '트레이 아이콘 한 개만').
    GUID 로 넣지 못하는 PC(다른 경로의 같은 GUID 가 등록된 경우 등)는 예전처럼 uID 로 넣는다.
Windows 가 아니면 available() 이 False 이고 아무 일도 하지 않는다.
"""
from __future__ import annotations

import ctypes
import logging
import os
import threading
import time

log = logging.getLogger("arena")

CLASS_NAME = "RTSArenaTrayWindow"
WM_DESTROY, WM_CLOSE, WM_NULL, WM_COMMAND, WM_APP = 0x0002, 0x0010, 0x0000, 0x0111, 0x8000
WM_TRAY = WM_APP + 1             # 아이콘에서 온 마우스 알림 (lParam = 마우스 메시지)
WM_SHOWME = WM_APP + 2           # 두 번째로 실행된 통합런처가 보냄: 숨어 있으면 창을 보여 주고 SHOWN 을 돌려줌
SHOWN = 0x52A
WM_LBUTTONUP, WM_LBUTTONDBLCLK, WM_RBUTTONUP, WM_CONTEXTMENU = 0x0202, 0x0203, 0x0205, 0x007B
NIN_BALLOONUSERCLICK = 0x0405
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO, NIF_GUID = 1, 2, 4, 0x10, 0x20
WM_QUERYENDSESSION, WM_ENDSESSION = 0x0011, 0x0016
ICON_GUID = (0x5D3A2C71, 0x9B4E, 0x4F2A, (0x8C, 0x61, 0x3E, 0x52, 0xA7, 0x19, 0xD0, 0x4B))   # 통합런처 트레이 아이콘
NIIF_INFO = 1
MF_STRING, MF_SEPARATOR, MF_CHECKED = 0, 0x800, 0x8
TPM_RIGHTBUTTON, TPM_NONOTIFY, TPM_RETURNCMD = 0x2, 0x80, 0x100


def available() -> bool:
    return os.name == "nt"


if available():
    from ctypes import wintypes

    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                    ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HANDLE),
                    ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HANDLE),
                    ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]

    class GUID(ctypes.Structure):
        _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]

    class NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
                    ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HANDLE),
                    ("szTip", wintypes.WCHAR * 128), ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
                    ("szInfo", wintypes.WCHAR * 256), ("uVersion", wintypes.UINT),
                    ("szInfoTitle", wintypes.WCHAR * 64), ("dwInfoFlags", wintypes.DWORD), ("guidItem", GUID),
                    ("hBalloonIcon", wintypes.HANDLE)]

    def _api():
        u, s, k = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("shell32", use_last_error=True), \
            ctypes.WinDLL("kernel32", use_last_error=True)
        H, U, W, L = wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
        sig = {
            (u, "DefWindowProcW"): (LRESULT, [H, U, W, L]),
            (u, "RegisterClassW"): (wintypes.ATOM, [ctypes.POINTER(WNDCLASSW)]),
            (u, "UnregisterClassW"): (wintypes.BOOL, [wintypes.LPCWSTR, wintypes.HINSTANCE]),
            (u, "CreateWindowExW"): (H, [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                         ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, H, wintypes.HANDLE,
                                         wintypes.HINSTANCE, wintypes.LPVOID]),
            (u, "DestroyWindow"): (wintypes.BOOL, [H]),
            (u, "GetMessageW"): (ctypes.c_int, [ctypes.POINTER(wintypes.MSG), H, U, U]),
            (u, "TranslateMessage"): (wintypes.BOOL, [ctypes.POINTER(wintypes.MSG)]),
            (u, "DispatchMessageW"): (LRESULT, [ctypes.POINTER(wintypes.MSG)]),
            (u, "PostMessageW"): (wintypes.BOOL, [H, U, W, L]),
            (u, "PostQuitMessage"): (None, [ctypes.c_int]),
            (u, "SendMessageTimeoutW"): (LRESULT, [H, U, W, L, U, U, ctypes.POINTER(ctypes.c_size_t)]),
            (u, "FindWindowW"): (H, [wintypes.LPCWSTR, wintypes.LPCWSTR]),
            (u, "RegisterWindowMessageW"): (U, [wintypes.LPCWSTR]),
            (u, "LoadImageW"): (wintypes.HANDLE, [wintypes.HINSTANCE, wintypes.LPCWSTR, U, ctypes.c_int,
                                                  ctypes.c_int, U]),
            (u, "LoadIconW"): (wintypes.HANDLE, [wintypes.HINSTANCE, wintypes.LPVOID]),
            (u, "DestroyIcon"): (wintypes.BOOL, [wintypes.HANDLE]),
            (u, "GetSystemMetrics"): (ctypes.c_int, [ctypes.c_int]),
            (u, "CreatePopupMenu"): (wintypes.HANDLE, []),
            (u, "AppendMenuW"): (wintypes.BOOL, [wintypes.HANDLE, U, ctypes.c_size_t, wintypes.LPCWSTR]),
            (u, "DestroyMenu"): (wintypes.BOOL, [wintypes.HANDLE]),
            (u, "TrackPopupMenu"): (wintypes.BOOL, [wintypes.HANDLE, U, ctypes.c_int, ctypes.c_int, ctypes.c_int, H,
                                                    wintypes.LPVOID]),
            (u, "GetCursorPos"): (wintypes.BOOL, [ctypes.POINTER(wintypes.POINT)]),
            (u, "SetForegroundWindow"): (wintypes.BOOL, [H]),
            (s, "Shell_NotifyIconW"): (wintypes.BOOL, [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]),
            (k, "GetModuleHandleW"): (wintypes.HMODULE, [wintypes.LPCWSTR]),
        }
        for (dll, name), (res, args) in sig.items():
            fn = getattr(dll, name)
            fn.restype, fn.argtypes = res, args
        return u, s, k


def find_and_show(timeout_ms: int = 1500) -> bool:
    """이미 켜져 트레이에 숨어 있는 통합런처가 있으면 그 창을 보여 주게 하고 True (새로 켠 쪽은 끝내면 된다)."""
    if not available():
        return False
    try:
        u, _s, _k = _api()
        hwnd = u.FindWindowW(CLASS_NAME, None)
        if not hwnd:
            return False
        out = ctypes.c_size_t(0)
        ok = u.SendMessageTimeoutW(hwnd, WM_SHOWME, 1, 0, 0x0002, timeout_ms, ctypes.byref(out))   # SMTO_ABORTIFHUNG
        return bool(ok) and out.value == SHOWN
    except Exception:  # noqa: BLE001
        return False


class Tray:
    def __init__(self, icon_path, tooltip, on_open, menu_fn, post, on_balloon=None):
        self.icon_path, self.tooltip = str(icon_path), tooltip
        self.on_open, self.on_balloon, self.menu_fn, self.post = on_open, on_balloon or on_open, menu_fn, post
        self.hwnd = None
        self.visible = False             # 아이콘이 떠 있나 = 통합런처 창이 트레이에 숨어 있나
        self._temp, self._temp_until = False, 0.0   # 창이 열린 채 알림(@멘션)만 하려고 잠깐 띄운 아이콘
        self._thread = None
        self._ready = threading.Event()
        self._proc = None                # WNDPROC 을 살려 둔다 (GC 되면 죽는다)
        self._icon = None
        self._guid = True                # 고정 GUID 로 넣는다 (안 되면 False → uID)
        self.closing = False             # 끝나는 중: 새로 켠 통합런처가 이 창을 띄우려 하지 않게

    # ── 숨은 창 (트레이 스레드) ───────────────────────────
    def start(self, wait: float = 3.0) -> bool:
        if not available() or self._thread is not None:
            return bool(self.hwnd)
        self._thread = threading.Thread(target=self._run, name="tray", daemon=True)
        self._thread.start()
        self._ready.wait(wait)
        return bool(self.hwnd)

    def _run(self):
        try:
            u, s, k = self._u, self._s, self._k = _api()
            inst = k.GetModuleHandleW(None)
            self._proc = WNDPROC(self._wndproc)
            self._taskbar = u.RegisterWindowMessageW("TaskbarCreated")
            wc = WNDCLASSW()
            wc.lpfnWndProc, wc.hInstance, wc.lpszClassName = self._proc, inst, CLASS_NAME
            u.RegisterClassW(ctypes.byref(wc))
            size = u.GetSystemMetrics(49) or 16                                        # SM_CXSMICON
            self._icon = (u.LoadImageW(None, self.icon_path, 1, size, size, 0x10)        # IMAGE_ICON, LR_LOADFROMFILE
                          or u.LoadIconW(None, ctypes.c_void_p(32512)))                  # IDI_APPLICATION
            self.hwnd = u.CreateWindowExW(0, CLASS_NAME, "RTS-Arena", 0, 0, 0, 0, 0, None, None, inst, None)
        except Exception:  # noqa: BLE001
            log.exception("트레이 아이콘 창을 만들지 못했습니다")
            self.hwnd = None
        self._ready.set()
        if not self.hwnd:
            return
        msg = wintypes.MSG()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            u.TranslateMessage(ctypes.byref(msg))
            u.DispatchMessageW(ctypes.byref(msg))
        try:
            u.UnregisterClassW(CLASS_NAME, inst)
            if self._icon:
                u.DestroyIcon(self._icon)
        except Exception:  # noqa: BLE001
            pass

    def _call(self, fn):
        if fn:
            try:
                self.post(fn)
            except Exception:  # noqa: BLE001
                log.exception("트레이 동작 실패")

    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_TRAY:
                event = lparam & 0xFFFF
                if event in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                    self._call(self.on_open)
                elif event == NIN_BALLOONUSERCLICK:
                    self._call(self.on_balloon)
                elif event in (WM_RBUTTONUP, WM_CONTEXTMENU):
                    self._menu(hwnd)
                return 0
            if msg == WM_SHOWME:          # wParam 1 = 창이 열려 있어도 앞으로 (새 버전), 0 = 숨어 있을 때만 (옛 버전)
                if self.visible or (wparam == 1 and not self.closing):
                    self._call(self.on_open)
                    return SHOWN
                return 0
            if msg == WM_ENDSESSION and wparam:                         # Windows 를 끄거나 로그아웃 → 아이콘을 지우고 끝남
                self.hide()
                return 0
            if msg == getattr(self, "_taskbar", -1) and (self.visible or self._temp):     # 탐색기가 다시 시작됨
                self._add()
                return 0
            if msg == WM_CLOSE:
                self._u.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                self._u.PostQuitMessage(0)
                return 0
        except Exception:  # noqa: BLE001
            log.exception("트레이 메시지 처리 실패")
        return self._u.DefWindowProcW(hwnd, msg, wparam, lparam)

    def build_menu(self, items):
        """[(글, 함수, 체크)] → (HMENU, {번호: 함수})."""
        u = self._u
        menu, table = u.CreatePopupMenu(), {}
        for i, item in enumerate(items, 1):
            label, fn, checked = (tuple(item) + (None, None))[:3]
            if label is None:
                u.AppendMenuW(menu, MF_SEPARATOR, 0, None)
                continue
            u.AppendMenuW(menu, MF_STRING | (MF_CHECKED if checked else 0), i, str(label))
            table[i] = fn
        return menu, table

    def _menu(self, hwnd):
        u = self._u
        menu, table = self.build_menu(self.menu_fn() or [])
        pt = wintypes.POINT()
        u.GetCursorPos(ctypes.byref(pt))
        u.SetForegroundWindow(hwnd)                    # 메뉴 밖을 누르면 닫히게
        chosen = u.TrackPopupMenu(menu, TPM_RIGHTBUTTON | TPM_NONOTIFY | TPM_RETURNCMD, pt.x, pt.y, 0, hwnd, None)
        u.PostMessageW(hwnd, WM_NULL, 0, 0)
        u.DestroyMenu(menu)
        self._call(table.get(chosen))

    # ── 아이콘 (어느 스레드에서든) ─────────────────────────
    def _data(self, flags):
        d = NOTIFYICONDATAW()
        d.cbSize, d.hWnd, d.uID, d.uFlags = ctypes.sizeof(NOTIFYICONDATAW), self.hwnd, 1, flags
        d.uCallbackMessage, d.hIcon, d.szTip = WM_TRAY, self._icon, self.tooltip[:127]
        if self._guid:
            d.uFlags |= NIF_GUID
            a, b, c, rest = ICON_GUID
            d.guidItem.a, d.guidItem.b, d.guidItem.c = a, b, c
            d.guidItem.d[:] = rest
        return d

    def _add(self) -> bool:
        """아이콘 넣기. 같은 GUID 의 남은 아이콘(유령)을 먼저 지운다. GUID 로 안 되면 uID 로."""
        if not self.hwnd:
            return False
        if self._guid:
            self._notify(NIM_DELETE, self._data(0))
            if self._notify(NIM_ADD):
                return True
            log.info("트레이 아이콘을 GUID 로 넣지 못해 예전 방식으로 넣습니다")
            self._guid = False
        return self._notify(NIM_ADD)

    def _notify(self, action, data=None) -> bool:
        if not self.hwnd:
            return False
        d = data or self._data(NIF_MESSAGE | NIF_ICON | NIF_TIP)
        return bool(self._s.Shell_NotifyIconW(action, ctypes.byref(d)))

    def show(self) -> bool:
        """아이콘을 띄운다. 띄우지 못하면 False (그때는 창을 숨기면 안 된다)."""
        if self.visible:
            return True
        if self._temp:                   # 알림용으로 이미 떠 있다 → 그대로 트레이 아이콘이 된다
            self._temp, self.visible = False, True
            return True
        self.visible = self._add()
        return self.visible

    def hide(self):
        if self.visible or self._temp:
            self._notify(NIM_DELETE)
            self.visible = self._temp = False

    def set_tooltip(self, text):
        if text != self.tooltip:
            self.tooltip = text
            if self.visible:
                self._notify(NIM_MODIFY)

    def notify(self, title, text, keep=15.0) -> bool:
        """창이 열려 있어도 트레이에서 알린다 (@멘션): 아이콘이 없으면 잠깐 띄워 풍선을 보이고 keep 초 뒤 거둔다."""
        if self.visible:
            return self.balloon(title, text)
        if not self.hwnd:
            return False
        if not self._temp:
            if not self._add():
                return False
            self._temp = True
        d = self._data(NIF_MESSAGE | NIF_ICON | NIF_TIP | NIF_INFO)
        d.szInfoTitle, d.szInfo, d.dwInfoFlags = str(title)[:63], str(text)[:255], NIIF_INFO
        shown = self._notify(NIM_MODIFY, d)
        self._temp_until = time.monotonic() + keep
        timer = threading.Timer(keep + 0.5, self._drop_temp)
        timer.daemon = True
        timer.start()
        return shown

    def _drop_temp(self):
        if self._temp and not self.visible and time.monotonic() >= self._temp_until:
            self._notify(NIM_DELETE)
            self._temp = False

    def balloon(self, title, text) -> bool:
        """풍선 알림 (아이콘이 떠 있을 때만)."""
        if not self.visible:
            return False
        d = self._data(NIF_MESSAGE | NIF_ICON | NIF_TIP | NIF_INFO)
        d.szInfoTitle, d.szInfo, d.dwInfoFlags = str(title)[:63], str(text)[:255], NIIF_INFO
        return self._notify(NIM_MODIFY, d)

    def stop(self):
        self.closing = True
        if not self.hwnd:
            return
        self.hide()
        try:
            self._u.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
        except Exception:  # noqa: BLE001
            pass
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(2)
        self.hwnd = None
