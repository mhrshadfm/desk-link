"""Windows control helpers: mouse/keyboard injection, window list, icons,
clipboard and keep-awake. Pure ctypes (plus pywin32 for clipboard/version info)."""
import ctypes
import ctypes.wintypes as wt
import io
import base64
import os
import threading
import time

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")

ULONG_PTR = ctypes.c_size_t
LRESULT = ctypes.c_ssize_t


def set_dpi_aware():
    """Use physical pixels everywhere (capture, cursor, SendInput)."""
    try:
        # PER_MONITOR_AWARE_V2
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


# --------------------------------------------------------------------------
# SendInput structures
# --------------------------------------------------------------------------
class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.LONG),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0002, 0x0004
MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP = 0x0008, 0x0010
MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP = 0x0020, 0x0040
MOUSEEVENTF_WHEEL, MOUSEEVENTF_HWHEEL = 0x0800, 0x1000
MOUSEEVENTF_VIRTUALDESK, MOUSEEVENTF_ABSOLUTE = 0x4000, 0x8000
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE, KEYEVENTF_SCANCODE = 0x1, 0x2, 0x4, 0x8

user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wt.UINT
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.MapVirtualKeyW.argtypes = [wt.UINT, wt.UINT]
user32.MapVirtualKeyW.restype = wt.UINT
user32.VkKeyScanW.argtypes = [wt.WCHAR]
user32.VkKeyScanW.restype = ctypes.c_short


def _send(inputs):
    if not inputs:
        return 0
    arr = (INPUT * len(inputs))(*inputs)
    return user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))


def _mouse(flags, dx=0, dy=0, data=0):
    i = INPUT(type=INPUT_MOUSE)
    i.mi = MOUSEINPUT(dx, dy, data, flags, 0, 0)
    return i


def _key(vk=0, scan=0, flags=0):
    i = INPUT(type=INPUT_KEYBOARD)
    i.ki = KEYBDINPUT(vk, scan, flags, 0, 0)
    return i


def virtual_screen():
    return (user32.GetSystemMetrics(76), user32.GetSystemMetrics(77),
            user32.GetSystemMetrics(78), user32.GetSystemMetrics(79))


class POINT(ctypes.Structure):
    _fields_ = [("x", wt.LONG), ("y", wt.LONG)]


def cursor_pos():
    p = POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def _abs_move_input(x, y):
    left, top, w, h = virtual_screen()
    nx = int(round((x - left) * 65535 / max(1, w - 1)))
    ny = int(round((y - top) * 65535 / max(1, h - 1)))
    return _mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, nx, ny)


def clamp_to_screen(x, y):
    left, top, w, h = virtual_screen()
    return min(max(int(x), left), left + w - 1), min(max(int(y), top), top + h - 1)


def mouse_move(x, y):
    x, y = clamp_to_screen(x, y)
    _send([_abs_move_input(x, y)])
    # SetCursorPos afterwards guarantees pixel exact placement.
    user32.SetCursorPos(x, y)


def mouse_move_rel(dx, dy):
    x, y = cursor_pos()
    mouse_move(x + dx, y + dy)


_BTN = {
    "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
    "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
    "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
}


def _events(button):
    """The down and up event for a button. SendInput presses the physical one, before Windows swaps them for left-handers."""
    if button not in _BTN:
        button = "left"
    if user32.GetSystemMetrics(23):  # SM_SWAPBUTTON
        button = {"left": "right", "right": "left"}.get(button, button)
    return _BTN[button]


def mouse_button(button, down):
    d, u = _events(button)
    _send([_mouse(d if down else u)])


def mouse_click(button="left", count=1):
    d, u = _events(button)
    seq = []
    for _ in range(max(1, min(3, count))):
        seq += [_mouse(d), _mouse(u)]
    _send(seq)


def mouse_wheel(dy=0, dx=0):
    seq = []
    if dy:
        seq.append(_mouse(MOUSEEVENTF_WHEEL, data=int(dy)))
    if dx:
        seq.append(_mouse(MOUSEEVENTF_HWHEEL, data=int(dx)))
    _send(seq)


# --------------------------------------------------------------------------
# Keyboard
# --------------------------------------------------------------------------
VK = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "shift": 0x10, "ctrl": 0x11,
    "alt": 0x12, "pause": 0x13, "capslock": 0x14, "esc": 0x1B, "space": 0x20,
    "pageup": 0x21, "pagedown": 0x22, "end": 0x23, "home": 0x24, "left": 0x25,
    "up": 0x26, "right": 0x27, "down": 0x28, "printscreen": 0x2C, "insert": 0x2D,
    "delete": 0x2E, "win": 0x5B, "apps": 0x5D, "numlock": 0x90, "scrolllock": 0x91,
    "volumemute": 0xAD, "volumedown": 0xAE, "volumeup": 0xAF, "medianext": 0xB0,
    "mediaprev": 0xB1, "mediastop": 0xB2, "playpause": 0xB3,
}
for _i in range(1, 25):
    VK["f%d" % _i] = 0x6F + _i
EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2C, 0x2D, 0x2E,
            0x5B, 0x5C, 0x5D, 0x90, 0xAD, 0xAE, 0xAF, 0xB0, 0xB1, 0xB2, 0xB3}
MODIFIERS = ("ctrl", "shift", "alt", "win")


def _vk_for(name):
    name = (name or "").lower()
    if name in VK:
        return VK[name]
    if len(name) == 1:
        if "a" <= name <= "z":
            return ord(name.upper())
        if "0" <= name <= "9":
            return ord(name)
        r = user32.VkKeyScanW(name)
        if r != -1:
            return r & 0xFF
    return None


def _key_input(vk, up):
    flags = KEYEVENTF_KEYUP if up else 0
    if vk in EXTENDED:
        flags |= KEYEVENTF_EXTENDEDKEY
    scan = user32.MapVirtualKeyW(vk, 0) & 0xFF
    return _key(vk, scan, flags)


def key_event(name, down):
    vk = _vk_for(name)
    if vk is not None:
        _send([_key_input(vk, not down)])


def key_tap(name, mods=()):
    vk = _vk_for(name)
    if vk is None:
        return False
    mods = [m for m in MODIFIERS if m in (mods or ())]
    seq = [_key_input(VK[m], False) for m in mods]
    seq += [_key_input(vk, False), _key_input(vk, True)]
    seq += [_key_input(VK[m], True) for m in reversed(mods)]
    _send(seq)
    return True


def type_text(text):
    seq = []
    for ch in text:
        if ch == "\n":
            seq += [_key_input(0x0D, False), _key_input(0x0D, True)]
            continue
        if ch == "\t":
            seq += [_key_input(0x09, False), _key_input(0x09, True)]
            continue
        data = ch.encode("utf-16-le")
        for k in range(0, len(data), 2):
            unit = int.from_bytes(data[k:k + 2], "little")
            seq.append(_key(0, unit, KEYEVENTF_UNICODE))
            seq.append(_key(0, unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
    # chunk to keep each SendInput call reasonable
    for k in range(0, len(seq), 200):
        _send(seq[k:k + 200])


def release_all():
    """Safety: release buttons and modifiers (e.g. phone disconnected mid-drag)."""
    seq = []
    for b in ("left", "right", "middle"):
        if user32.GetAsyncKeyState({"left": 1, "right": 2, "middle": 4}[b]) & 0x8000:
            seq.append(_mouse(_BTN[b][1]))
    for m in MODIFIERS:
        vk = VK[m]
        if user32.GetAsyncKeyState(vk) & 0x8000:
            seq.append(_key_input(vk, True))
    _send(seq)


# --------------------------------------------------------------------------
# Cursor shape
# --------------------------------------------------------------------------
class CURSORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("flags", wt.DWORD), ("hCursor", wt.HANDLE),
                ("ptScreenPos", POINT)]


user32.LoadCursorW.argtypes = [wt.HINSTANCE, ctypes.c_void_p]
user32.LoadCursorW.restype = wt.HANDLE
_CURSOR_IDS = {32512: "arrow", 32513: "text", 32514: "wait", 32515: "cross",
               32642: "nwse", 32643: "nesw", 32644: "ew", 32645: "ns",
               32646: "move", 32648: "no", 32649: "hand", 32650: "progress"}
_cursor_handles = {}


def cursor_info():
    """Returns (x, y, visible, shape)."""
    if not _cursor_handles:
        for cid, name in _CURSOR_IDS.items():
            h = user32.LoadCursorW(None, ctypes.c_void_p(cid))
            if h:
                _cursor_handles[h] = name
    ci = CURSORINFO()
    ci.cbSize = ctypes.sizeof(CURSORINFO)
    if not user32.GetCursorInfo(ctypes.byref(ci)):
        x, y = cursor_pos()
        return x, y, True, "arrow"
    return (ci.ptScreenPos.x, ci.ptScreenPos.y, bool(ci.flags & 1),
            _cursor_handles.get(ci.hCursor, "arrow"))


# --------------------------------------------------------------------------
# Windows (taskbar apps)
# --------------------------------------------------------------------------
WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
user32.EnumWindows.argtypes = [WNDENUMPROC, wt.LPARAM]
user32.EnumChildWindows.argtypes = [wt.HWND, WNDENUMPROC, wt.LPARAM]
user32.GetWindowTextLengthW.argtypes = [wt.HWND]
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.IsIconic.argtypes = [wt.HWND]
user32.IsZoomed.argtypes = [wt.HWND]
user32.IsWindow.argtypes = [wt.HWND]
user32.GetWindow.argtypes = [wt.HWND, wt.UINT]
user32.GetWindow.restype = wt.HWND
user32.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = ctypes.c_long
user32.GetForegroundWindow.restype = wt.HWND
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.SendMessageTimeoutW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM, wt.UINT,
                                       wt.UINT, ctypes.POINTER(ULONG_PTR)]
user32.SendMessageTimeoutW.restype = LRESULT
user32.GetClassLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
user32.GetClassLongPtrW.restype = ULONG_PTR
user32.ShowWindowAsync.argtypes = [wt.HWND, ctypes.c_int]
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.BringWindowToTop.argtypes = [wt.HWND]
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, wt.BOOL]
user32.SwitchToThisWindow.argtypes = [wt.HWND, wt.BOOL]
user32.SwitchToThisWindow.restype = None
user32.MonitorFromWindow.argtypes = [wt.HWND, wt.DWORD]
user32.MonitorFromWindow.restype = wt.HANDLE
kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR,
                                                ctypes.POINTER(wt.DWORD)]
kernel32.CloseHandle.argtypes = [wt.HANDLE]
dwmapi.DwmGetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]
kernel32.SetThreadExecutionState.argtypes = [wt.DWORD]
kernel32.SetThreadExecutionState.restype = wt.DWORD
kernel32.GetCurrentThreadId.restype = wt.DWORD

GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW, WS_EX_APPWINDOW, WS_EX_NOACTIVATE = 0x80, 0x40000, 0x08000000
GW_OWNER = 4
SKIP_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
                "Windows.UI.Core.CoreWindow", "XamlExplorerHostIslandWindow"}
_OWN_PID = os.getpid()


def _text(hwnd):
    n = user32.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _class(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def _pid(hwnd):
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _exe_of_pid(pid):
    h = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        size = wt.DWORD(1024)
        buf = ctypes.create_unicode_buffer(1024)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        kernel32.CloseHandle(h)


def _is_cloaked(hwnd):
    val = ctypes.c_int(0)
    try:
        dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(val), ctypes.sizeof(val))
    except Exception:
        return False
    return val.value != 0


def _uwp_real_exe(hwnd, frame_pid):
    found = []

    def cb(child, _):
        p = _pid(child)
        if p != frame_pid:
            found.append(p)
            return False
        return True

    user32.EnumChildWindows(hwnd, WNDENUMPROC(cb), 0)
    return _exe_of_pid(found[0]) if found else ""


_desc_cache = {}


def _app_name(exe):
    if not exe:
        return ""
    if exe in _desc_cache:
        return _desc_cache[exe]
    name = os.path.splitext(os.path.basename(exe))[0]
    try:
        import win32api
        langs = win32api.GetFileVersionInfo(exe, "\\VarFileInfo\\Translation")
        if langs:
            lang, cp = langs[0]
            d = win32api.GetFileVersionInfo(
                exe, "\\StringFileInfo\\%04x%04x\\FileDescription" % (lang, cp))
            if d and d.strip():
                name = d.strip()
    except Exception:
        pass
    _desc_cache[exe] = name
    return name


def list_windows():
    """Top-level windows the way the taskbar / Alt+Tab shows them."""
    hwnds = []

    def cb(hwnd, _):
        hwnds.append(hwnd)
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    fg = user32.GetForegroundWindow()
    out = []
    for h in hwnds:
        if not user32.IsWindowVisible(h):
            continue
        title = _text(h)
        if not title:
            continue
        ex = user32.GetWindowLongW(h, GWL_EXSTYLE)
        appwin = bool(ex & WS_EX_APPWINDOW)
        if (ex & WS_EX_TOOLWINDOW) and not appwin:
            continue
        if (ex & WS_EX_NOACTIVATE) and not appwin:
            continue
        if user32.GetWindow(h, GW_OWNER) and not appwin:
            continue
        cls = _class(h)
        if cls in SKIP_CLASSES or _is_cloaked(h):
            continue
        pid = _pid(h)
        exe = _exe_of_pid(pid)
        if exe.lower().endswith("applicationframehost.exe"):
            exe = _uwp_real_exe(h, pid) or exe
        out.append({
            "h": int(h),
            "title": title,
            "app": _app_name(exe) or title,
            "exe": exe,
            "min": bool(user32.IsIconic(h)),
            "max": bool(user32.IsZoomed(h)),
            "act": h == fg,
            "own": pid == _OWN_PID,
            "mon": int(user32.MonitorFromWindow(h, 2) or 0),
        })
    return out


def _ensure_msg_queue():
    msg = wt.MSG()
    user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)


def focus_window(hwnd):
    hwnd = wt.HWND(hwnd)
    if not user32.IsWindow(hwnd):
        return False
    _ensure_msg_queue()
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    fg = user32.GetForegroundWindow()
    cur = kernel32.GetCurrentThreadId()
    fg_thread = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    attached = False
    if fg_thread and fg_thread != cur:
        attached = bool(user32.AttachThreadInput(cur, fg_thread, True))
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(cur, fg_thread, False)
    if user32.GetForegroundWindow() != hwnd.value:
        user32.SwitchToThisWindow(hwnd, True)
    return True


def window_action(hwnd, action):
    h = wt.HWND(hwnd)
    if not user32.IsWindow(h):
        return False
    if action == "focus":
        return focus_window(hwnd)
    if action == "min":
        user32.ShowWindowAsync(h, 6)
    elif action == "max":
        user32.ShowWindowAsync(h, 3)
        focus_window(hwnd)
    elif action == "restore":
        user32.ShowWindowAsync(h, 9)
        focus_window(hwnd)
    elif action == "close":
        user32.PostMessageW(h, 0x0010, 0, 0)
    return True


# --------------------------------------------------------------------------
# Icons -> PNG data URLs
# --------------------------------------------------------------------------
class ICONINFO(ctypes.Structure):
    _fields_ = [("fIcon", wt.BOOL), ("xHotspot", wt.DWORD), ("yHotspot", wt.DWORD),
                ("hbmMask", wt.HBITMAP), ("hbmColor", wt.HBITMAP)]


class BITMAP(ctypes.Structure):
    _fields_ = [("bmType", wt.LONG), ("bmWidth", wt.LONG), ("bmHeight", wt.LONG),
                ("bmWidthBytes", wt.LONG), ("bmPlanes", wt.WORD), ("bmBitsPixel", wt.WORD),
                ("bmBits", ctypes.c_void_p)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG),
                ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]


user32.GetIconInfo.argtypes = [wt.HICON, ctypes.POINTER(ICONINFO)]
user32.DestroyIcon.argtypes = [wt.HICON]
user32.GetDC.argtypes = [wt.HWND]
user32.GetDC.restype = wt.HDC
user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
gdi32.GetObjectW.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p]
gdi32.GetDIBits.argtypes = [wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT, ctypes.c_void_p,
                            ctypes.c_void_p, wt.UINT]
gdi32.DeleteObject.argtypes = [wt.HANDLE]
user32.PrivateExtractIconsW.argtypes = [wt.LPCWSTR, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                        ctypes.POINTER(wt.HICON), ctypes.POINTER(wt.UINT),
                                        wt.UINT, wt.UINT]
user32.PrivateExtractIconsW.restype = wt.UINT


def _bitmap_bits(hdc, hbm, w, h):
    bmi = BITMAPINFOHEADER()
    bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.biWidth, bmi.biHeight = w, -h
    bmi.biPlanes, bmi.biBitCount, bmi.biCompression = 1, 32, 0
    buf = ctypes.create_string_buffer(w * h * 4)
    if not gdi32.GetDIBits(hdc, hbm, 0, h, buf, ctypes.byref(bmi), 0):
        return None
    return buf.raw


def _hicon_to_png(hicon):
    from PIL import Image
    info = ICONINFO()
    if not user32.GetIconInfo(hicon, ctypes.byref(info)):
        return None
    try:
        if not info.hbmColor:
            return None
        bm = BITMAP()
        gdi32.GetObjectW(info.hbmColor, ctypes.sizeof(BITMAP), ctypes.byref(bm))
        w, h = bm.bmWidth, bm.bmHeight
        if w <= 0 or h <= 0 or w > 512:
            return None
        hdc = user32.GetDC(None)
        try:
            color = _bitmap_bits(hdc, info.hbmColor, w, h)
            mask = _bitmap_bits(hdc, info.hbmMask, w, h) if info.hbmMask else None
        finally:
            user32.ReleaseDC(None, hdc)
        if color is None:
            return None
        img = Image.frombuffer("RGBA", (w, h), color, "raw", "BGRA", 0, 1).copy()
        if img.getchannel("A").getextrema() == (0, 0):
            # No alpha channel: derive transparency from the AND mask.
            if mask is not None:
                m = Image.frombuffer("RGBA", (w, h), mask, "raw", "BGRA", 0, 1).convert("L")
                img.putalpha(m.point(lambda v: 0 if v > 128 else 255))
            else:
                img.putalpha(255)
        if w != 64:
            img = img.resize((64, 64), Image.LANCZOS)
        out = io.BytesIO()
        img.save(out, "PNG", optimize=True)
        return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()
    finally:
        if info.hbmColor:
            gdi32.DeleteObject(info.hbmColor)
        if info.hbmMask:
            gdi32.DeleteObject(info.hbmMask)


_icon_cache = {}
_icon_lock = threading.Lock()


def icon_key(win):
    return (win.get("exe") or "").lower() or ("hwnd:%d" % win["h"])


def get_icon(win):
    """PNG data URL for the window's app icon (cached per exe)."""
    key = icon_key(win)
    with _icon_lock:
        if key in _icon_cache:
            return _icon_cache[key]
    data = None
    exe = win.get("exe")
    if exe and os.path.exists(exe) and not exe.lower().endswith("applicationframehost.exe"):
        hicon = wt.HICON()
        try:
            n = user32.PrivateExtractIconsW(exe, 0, 64, 64, ctypes.byref(hicon), None, 1, 0)
            if n and n != 0xFFFFFFFF and hicon:
                data = _hicon_to_png(hicon)
        finally:
            if hicon:
                user32.DestroyIcon(hicon)
    if data is None:
        hwnd = wt.HWND(win["h"])
        res = ULONG_PTR(0)
        for which in (1, 2, 0):  # ICON_BIG, ICON_SMALL2, ICON_SMALL
            if user32.SendMessageTimeoutW(hwnd, 0x7F, which, 0, 0x2, 80, ctypes.byref(res)) and res.value:
                data = _hicon_to_png(wt.HICON(res.value))
                if data:
                    break
        if data is None:
            for idx in (-14, -34):  # GCLP_HICON, GCLP_HICONSM
                hi = user32.GetClassLongPtrW(hwnd, idx)
                if hi:
                    data = _hicon_to_png(wt.HICON(hi))
                    if data:
                        break
    with _icon_lock:
        _icon_cache[key] = data or ""
    return data or ""


# --------------------------------------------------------------------------
# Clipboard
# --------------------------------------------------------------------------
def clipboard_get():
    import win32clipboard as cb
    for _ in range(10):
        try:
            cb.OpenClipboard()
            try:
                if cb.IsClipboardFormatAvailable(13):  # CF_UNICODETEXT
                    return cb.GetClipboardData(13)
                return ""
            finally:
                cb.CloseClipboard()
        except Exception:
            time.sleep(0.05)
    return ""


def clipboard_set(text):
    import win32clipboard as cb
    for _ in range(10):
        try:
            cb.OpenClipboard()
            try:
                cb.EmptyClipboard()
                cb.SetClipboardData(13, text)
                return True
            finally:
                cb.CloseClipboard()
        except Exception:
            time.sleep(0.05)
    return False


# --------------------------------------------------------------------------
# Keep the PC awake while a phone is connected
# --------------------------------------------------------------------------
class KeepAwake:
    """SetThreadExecutionState is per-thread, so a dedicated thread owns it."""

    def __init__(self):
        self._want = False
        self._evt = threading.Event()
        threading.Thread(target=self._run, daemon=True, name="keep-awake").start()

    def set(self, on):
        on = bool(on)
        if on != self._want:
            self._want = on
            self._evt.set()

    def _run(self):
        ES_CONTINUOUS, ES_SYSTEM, ES_DISPLAY = 0x80000000, 0x1, 0x2
        while True:
            self._evt.wait()
            self._evt.clear()
            if self._want:
                kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM | ES_DISPLAY)
            else:
                kernel32.SetThreadExecutionState(ES_CONTINUOUS)
