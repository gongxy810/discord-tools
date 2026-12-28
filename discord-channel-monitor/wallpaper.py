"""The blurred desktop wallpaper behind a glass surface.

Windows' own backdrop blur only clips to ~8px corners and fills the whole window, so large
rounded corners and see-through gaps are impossible with it. Instead every glass surface draws
the part of the (blurred) wallpaper that lies behind it, at any radius. Only the wallpaper is
blurred: other windows behind a surface are not visible through it.
"""
import ctypes
import os
import sys
import time
from ctypes import wintypes
from itertools import accumulate

from PyQt6.QtCore import QPointF, QRect, QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter

SHRINK = 8                   # blur on a 1/8 copy: cheap, and soft when scaled back up
BLUR_RADIUS, BLUR_PASSES = 1, 3
# Wallpaper channel value 0-255 -> value behind the glass, so the text stays readable. Light only
# lifts what is too dark for dark text; the rest keeps the wallpaper's own colour. Dark dims the
# whole picture for white text, like iOS does behind notifications, so colours and detail stay.
LIGHT_FLOOR, DARK_CEILING = 118, 100
TONE = {"light": bytes(round(min(255.0, (v ** 6 + LIGHT_FLOOR ** 6) ** (1 / 6))) for v in range(256)),
        "dark": bytes(round(DARK_CEILING * (v / 255) ** 0.8) for v in range(256))}
POSITIONS = ("center", "tile", "stretch", "fit", "fill", "span")


class _GUID(ctypes.Structure):
    _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]


def _guid(text):
    guid = _GUID()
    ctypes.windll.ole32.CLSIDFromString(text, ctypes.byref(guid))
    return guid


def _query():
    """[(monitor rect (l, t, r, b) in physical px, wallpaper path, position, background rgb)]."""
    ole32 = ctypes.windll.ole32
    ole32.CoInitialize(None)
    clsid = _guid("{C2CF3110-460E-4FC1-B9D0-8A1C0C9CC4BD}")
    iid = _guid("{B92B56A9-8B55-4E14-9A89-0199BBB6F93B}")
    obj = ctypes.c_void_p()
    if ole32.CoCreateInstance(ctypes.byref(clsid), None, 0x17, ctypes.byref(iid), ctypes.byref(obj)):
        return []
    table = ctypes.cast(ctypes.cast(obj, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))

    def method(index, *argtypes):
        proto = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)
        func = proto(table[index])
        return lambda *args: func(obj, *args)

    def string(call, arg):
        pointer = ctypes.c_void_p()
        if call(arg, ctypes.byref(pointer)) or not pointer.value:
            return ""
        value = ctypes.wstring_at(pointer.value)
        ole32.CoTaskMemFree(pointer)
        return value

    text_out = ctypes.POINTER(ctypes.c_void_p)
    get_wallpaper = method(4, wintypes.LPCWSTR, text_out)
    get_id = method(5, wintypes.UINT, text_out)
    get_count = method(6, ctypes.POINTER(wintypes.UINT))
    get_rect = method(7, wintypes.LPCWSTR, ctypes.POINTER(wintypes.RECT))
    get_color = method(9, ctypes.POINTER(wintypes.DWORD))
    get_position = method(11, ctypes.POINTER(ctypes.c_int))
    try:
        count, color, position = wintypes.UINT(), wintypes.DWORD(), ctypes.c_int(4)
        get_count(ctypes.byref(count))
        get_color(ctypes.byref(color))
        get_position(ctypes.byref(position))
        rgb = (color.value & 255, color.value >> 8 & 255, color.value >> 16 & 255)
        monitors = []
        for i in range(count.value):
            ident, rect = string(get_id, i), wintypes.RECT()
            if get_rect(ident, ctypes.byref(rect)) or rect.right <= rect.left:
                continue                                        # a detached monitor
            monitors.append(((rect.left, rect.top, rect.right, rect.bottom),
                             string(get_wallpaper, ident), POSITIONS[position.value], rgb))
        return monitors
    finally:
        method(2)()                                             # IUnknown::Release


_state = {"checked": 0.0, "monitors": []}
_cache = {}


def supported() -> bool:
    return sys.platform == "win32" and os.environ.get("QT_QPA_PLATFORM") != "offscreen"


def monitors(max_age=3.0):
    """Current monitors and wallpapers, re-read at most every `max_age` seconds."""
    if time.monotonic() - _state["checked"] > max_age:
        _state["checked"] = time.monotonic()
        try:
            _state["monitors"] = _query()
        except Exception:
            _state["monitors"] = []
    return _state["monitors"]


def signature():
    """Changes when the wallpaper, its placement or the monitor layout does."""
    out = []
    for rect, path, position, color in monitors(0):
        try:
            stamp = os.path.getmtime(path)
        except OSError:
            stamp = 0
        out.append((rect, path, stamp, position, color))
    return tuple(out)


def _box_blur(channel, width, height, radius):
    size = 2 * radius + 1
    for start_step, count, step, lines in ((width, width, 1, height), (1, height, width, width)):
        for line in range(lines):
            start = line * start_step
            stop = start + count * step
            values = channel[start:stop:step]
            padded = values[:1] * (radius + 1) + values + values[-1:] * radius
            sums = list(accumulate(padded))
            channel[start:stop:step] = bytes((sums[i + size] - sums[i]) // size for i in range(count))


def soften(image: QImage, theme: str, blur=True) -> QImage:
    """Blur a small RGB image (`blur`), then keep its brightness readable for the theme."""
    image = image.convertToFormat(QImage.Format.Format_RGB32)
    w, h = image.width(), image.height()
    bits = image.constBits()
    bits.setsize(image.sizeInBytes())
    data = bytearray(bits)                                      # B, G, R, x per pixel
    if blur:
        for i in range(3):
            plane = data[i::4]
            for _ in range(BLUR_PASSES):
                _box_blur(plane, w, h, BLUR_RADIUS)
            data[i::4] = plane
    data = data.translate(TONE["light" if theme == "light" else "dark"])
    data[3::4] = b"\xff" * (w * h)                             # the unused byte must stay opaque
    return QImage(bytes(data), w, h, 4 * w, QImage.Format.Format_RGB32).copy()


def compose(source: QImage, position: str, color, monitor, desktop, shrink=SHRINK) -> QImage:
    """What `monitor` shows of the wallpaper, at 1/shrink size."""
    left, top, right, bottom = monitor
    canvas = QImage(max(1, (right - left) // shrink), max(1, (bottom - top) // shrink), QImage.Format.Format_RGB32)
    canvas.fill(QColor(*color))
    if source.isNull():
        return canvas
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.scale(1 / shrink, 1 / shrink)
    area = desktop if position == "span" else monitor
    aw, ah = area[2] - area[0], area[3] - area[1]
    ox, oy = area[0] - left, area[1] - top
    sw, sh = source.width(), source.height()
    if position == "tile":
        for x in range(0, right - left, sw):
            for y in range(0, bottom - top, sh):
                painter.drawImage(QPointF(x, y), source)
    else:
        if position == "stretch":
            w, h = aw, ah
        elif position == "center":
            w, h = sw, sh
        else:
            scale = (min if position == "fit" else max)(aw / sw, ah / sh)
            w, h = sw * scale, sh * scale
        smooth = source.scaled(max(1, int(w) // shrink), max(1, int(h) // shrink),
                               Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        painter.drawImage(QRectF(ox + (aw - w) / 2, oy + (ah - h) / 2, w, h), smooth)
    painter.end()
    return canvas


def _layer(entry, desktop, theme, blur) -> QImage:
    monitor, path, position, color = entry
    try:
        stamp = os.path.getmtime(path)
    except OSError:
        stamp = 0
    key = (monitor, path, stamp, position, color, desktop, theme, blur)
    if key not in _cache:
        source = QImage(path)
        if source.isNull():   # a format Qt cannot read: Windows keeps a JPEG copy
            source = QImage(os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows",
                                         "Themes", "TranscodedWallpaper"))
        if len(_cache) >= 12:
            _cache.clear()
        shrink = SHRINK if blur else 2 if monitor[2] - monitor[0] > 2560 else 1      # 4K: half size is sharp enough
        _cache[key] = soften(compose(source, position, color, monitor, desktop, shrink), theme, blur)
    return _cache[key]


def physical_rect(widget) -> QRect:
    """The widget's rectangle on the virtual desktop in physical pixels."""
    window = widget.window()
    ratio = window.devicePixelRatioF()
    rect = wintypes.RECT()
    ctypes.windll.user32.GetWindowRect(wintypes.HWND(int(window.winId())), ctypes.byref(rect))
    at = widget.mapTo(window, widget.rect().topLeft())
    return QRect(rect.left + round(at.x() * ratio), rect.top + round(at.y() * ratio),
                 round(widget.width() * ratio), round(widget.height() * ratio))


def paint(painter: QPainter, widget, path, theme: str, blur=True) -> bool:
    """Fill `path` (widget coordinates) with the wallpaper behind the widget, blurred or sharp."""
    entries = monitors()
    if not entries:
        return False
    desktop = (min(e[0][0] for e in entries), min(e[0][1] for e in entries),
               max(e[0][2] for e in entries), max(e[0][3] for e in entries))
    own = physical_rect(widget)
    if own.width() <= 0 or own.height() <= 0:
        return False
    sx, sy = widget.width() / own.width(), widget.height() / own.height()
    painter.save()
    painter.setClipPath(path, Qt.ClipOperation.IntersectClip)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.fillPath(path, QColor(*entries[0][3]))              # outside every monitor
    for entry in entries:
        left, top, right, bottom = entry[0]
        part = own.intersected(QRect(left, top, right - left, bottom - top))
        if part.isEmpty():
            continue
        image = _layer(entry, desktop, theme, blur)
        kx, ky = image.width() / (right - left), image.height() / (bottom - top)
        painter.drawImage(QRectF((part.x() - own.x()) * sx, (part.y() - own.y()) * sy,
                                 part.width() * sx, part.height() * sy), image,
                          QRectF((part.x() - left) * kx, (part.y() - top) * ky,
                                 part.width() * kx, part.height() * ky))
    painter.restore()
    return True
