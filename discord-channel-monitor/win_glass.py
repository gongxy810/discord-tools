"""Native Windows backdrop blur for frameless, translucent Qt windows.

Qt renders frameless + WA_TranslucentBackground windows as layered windows. On those:

* the Windows 11 system backdrop (DWMWA_SYSTEMBACKDROP_TYPE) has no effect, and
* SetWindowRgn does not clip the compositor blur,

but the compositor accent policy (SetWindowCompositionAttribute +
ACCENT_ENABLE_ACRYLICBLURBEHIND) does blur them live, and Windows 11's
DWMWA_WINDOW_CORNER_PREFERENCE = ROUND rounds the blurred window (system radius ~8px,
plus the native hairline border and shadow). Painted glass therefore uses NATIVE_RADIUS
for the outer shape whenever the native blur is active.

While a window is dragged the accent switches to plain blur (acrylic can lag during moves).
Everything is a no-op (returns False) off Windows or under QT_QPA_PLATFORM=offscreen.
"""
import ctypes
import sys
from ctypes import wintypes

from PyQt6.QtGui import QGuiApplication

WCA_ACCENT_POLICY = 19
ACCENT_ENABLE_BLURBEHIND = 3
ACCENT_ENABLE_ACRYLICBLURBEHIND = 4
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWCP_ROUND = 2

NATIVE_RADIUS = 8.0          # Windows 11 rounded-corner radius (logical px)
PROPERTY = "liquidGlassBlur"
# Tint the compositor puts under the blur (A, R, G, B); the Qt paint layer adds the glass on top.
# Dark = Windows 11 Acrylic: deep cool blue-black #10141E at ~0.55, so the blurred wallpaper
# shows through; the painted layer (glass.paint_acrylic) adds ~0.16 more for legible text.
TINTS = {"dark": (0x8C, 16, 20, 30), "light": (0x70, 245, 248, 255)}


class _AccentPolicy(ctypes.Structure):
    _fields_ = [("AccentState", ctypes.c_int), ("AccentFlags", ctypes.c_int),
                ("GradientColor", ctypes.c_uint), ("AnimationId", ctypes.c_int)]


class _CompositionData(ctypes.Structure):
    _fields_ = [("Attribute", ctypes.c_int), ("Data", ctypes.c_void_p), ("SizeOfData", ctypes.c_size_t)]


def supported() -> bool:
    if sys.platform != "win32":
        return False
    try:
        return QGuiApplication.platformName() == "windows"
    except Exception:
        return False


def _user32():
    """64-bit-safe signatures: window handles must not be truncated to C int."""
    lib = ctypes.WinDLL("user32", use_last_error=True)
    lib.SetWindowCompositionAttribute.argtypes = [wintypes.HWND, ctypes.POINTER(_CompositionData)]
    lib.SetWindowCompositionAttribute.restype = wintypes.BOOL
    return lib


def _set_dwm_int(hwnd, attribute, value) -> bool:
    try:
        dwm = ctypes.WinDLL("dwmapi")
        dwm.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        data = ctypes.c_int(value)
        return dwm.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(data), ctypes.sizeof(data)) == 0
    except Exception:
        return False


def _abgr(theme):
    a, r, g, b = TINTS.get(theme, TINTS["dark"])
    return (a << 24) | (b << 16) | (g << 8) | r


def _set_accent(hwnd, state, theme) -> bool:
    try:
        func = _user32().SetWindowCompositionAttribute
    except AttributeError:
        return False
    policy = _AccentPolicy(state, 0, _abgr(theme), 0)
    data = _CompositionData(WCA_ACCENT_POLICY, ctypes.cast(ctypes.pointer(policy), ctypes.c_void_p),
                            ctypes.sizeof(policy))
    return bool(func(hwnd, ctypes.byref(data)))


def apply(widget, theme="dark") -> bool:
    """Enable live acrylic blur + rounded corners behind `widget`'s window.
    Returns True when the system accepted it; False (silently) when unsupported."""
    if not supported():
        widget.setProperty(PROPERTY, False)
        return False
    try:
        hwnd = int(widget.winId())
        ok = _set_accent(hwnd, ACCENT_ENABLE_ACRYLICBLURBEHIND, theme)
        if ok:
            # Rounded corners are what make the rectangular blur match the glass shape.
            ok = _set_dwm_int(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_ROUND)
            if not ok:   # pre-Windows 11: no rounding -> keep the painted (non-blurred) look
                _set_accent(hwnd, 0, theme)
            else:
                _set_dwm_int(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, 1 if theme == "dark" else 0)
        widget.setProperty(PROPERTY, ok)
        widget.setProperty("liquidGlassTheme", theme)
        return ok
    except Exception:
        widget.setProperty(PROPERTY, False)
        return False


def set_moving(widget, moving: bool):
    """Light blur while dragging (smooth), acrylic again when the move ends."""
    if not supported() or not widget.property(PROPERTY):
        return
    try:
        state = ACCENT_ENABLE_BLURBEHIND if moving else ACCENT_ENABLE_ACRYLICBLURBEHIND
        _set_accent(int(widget.winId()), state, widget.property("liquidGlassTheme") or "dark")
    except Exception:
        pass


def is_blurred(widget) -> bool:
    window = widget.window() if widget is not None else None
    return bool(window is not None and window.property(PROPERTY))


def outer_radius(widget, default: float) -> float:
    """Radius for a shape that fills its window: the system corner radius when blurred."""
    return NATIVE_RADIUS if is_blurred(widget) else default
