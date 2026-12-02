"""Vài lệnh Windows: ghim cửa sổ trên cùng, cho chuột bấm xuyên qua, phím tắt toàn hệ thống."""
import ctypes
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, wintypes.UINT]
user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]

HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_FRAMECHANGED = 0x1, 0x2, 0x10, 0x20
GWL_EXSTYLE = -20
WS_EX_TRANSPARENT, WS_EX_LAYERED = 0x20, 0x80000
MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x1, 0x2, 0x4000
WM_HOTKEY = 0x0312
HOTKEY_ID = 0x5A11


def set_topmost(hwnd, on):
    user32.SetWindowPos(int(hwnd), HWND_TOPMOST if on else HWND_NOTOPMOST, 0, 0, 0, 0,
                        SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE)


def set_click_through(hwnd, on):
    """Chuột bấm xuyên qua cửa sổ. Cửa sổ phải đang trong suốt (setWindowOpacity < 1)."""
    hwnd = int(hwnd)
    style = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    style = (style | WS_EX_TRANSPARENT | WS_EX_LAYERED) if on else (style & ~WS_EX_TRANSPARENT)
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, style)
    user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE | SWP_FRAMECHANGED | 0x4)


def register_hotkey(hwnd, key="X"):
    """Ctrl + Alt + <key> toàn hệ thống. Trả về False nếu app khác đã giữ tổ hợp này."""
    return bool(user32.RegisterHotKey(int(hwnd), HOTKEY_ID, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, ord(key)))


def unregister_hotkey(hwnd):
    user32.UnregisterHotKey(int(hwnd), HOTKEY_ID)


WM_SIZING = 0x0214
WMSZ_LEFT, WMSZ_RIGHT, WMSZ_TOP, WMSZ_TOPLEFT, WMSZ_TOPRIGHT, WMSZ_BOTTOM, WMSZ_BOTTOMLEFT, WMSZ_BOTTOMRIGHT = range(1, 9)
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]


def keep_aspect_on_sizing(message, aspect):
    """Đang kéo mép / góc đổi cỡ cửa sổ: sửa khung kéo cho đúng tỉ lệ rộng / cao của video.
    Kéo mép trái / phải thì chiều cao chạy theo, kéo mép trên / dưới thì chiều rộng chạy theo.
    Trả về True nếu đã sửa."""
    try:
        msg = wintypes.MSG.from_address(int(message))
    except (TypeError, ValueError):
        return False
    if msg.message != WM_SIZING or not msg.lParam or not aspect:
        return False
    rect = wintypes.RECT.from_address(msg.lParam)
    edge = int(msg.wParam)
    w, h = rect.right - rect.left, rect.bottom - rect.top
    if edge in (WMSZ_LEFT, WMSZ_RIGHT):
        by_height = False
    elif edge in (WMSZ_TOP, WMSZ_BOTTOM):
        by_height = True
    else:  # kéo góc: chiều nào chuột kéo nhiều hơn thì theo chiều đó
        cur = wintypes.RECT()
        user32.GetWindowRect(msg.hWnd, ctypes.byref(cur))
        dw = abs(w - (cur.right - cur.left))
        dh = abs(h - (cur.bottom - cur.top))
        by_height = dh * aspect > dw
    if by_height:
        new_w = round(h * aspect)
        if edge in (WMSZ_LEFT, WMSZ_TOPLEFT, WMSZ_BOTTOMLEFT):
            rect.left = rect.right - new_w
        else:
            rect.right = rect.left + new_w
    else:
        new_h = round(w / aspect)
        if edge in (WMSZ_TOP, WMSZ_TOPLEFT, WMSZ_TOPRIGHT):
            rect.top = rect.bottom - new_h
        else:
            rect.bottom = rect.top + new_h
    return True


def is_hotkey_message(message):
    try:
        msg = wintypes.MSG.from_address(int(message))
    except (TypeError, ValueError):
        return False
    return msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID
