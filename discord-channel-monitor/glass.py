"""Liquid-glass look: palette, app icon drawing, glass painting and small custom widgets."""
import os
import re

from PyQt6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import (QBrush, QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath,
                         QPalette, QPen, QPixmap, QRadialGradient)
from PyQt6.QtWidgets import QApplication, QPushButton, QToolTip, QWidget

ASSETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
ICON_ICO = os.path.join(ASSETS_DIR, "app_icon.ico")
ICONS_DIR = os.path.join(ASSETS_DIR, "icons")
# Selectable app icons (cropped by tools/crop_icons.py): key -> label.
ICON_CHOICES = {
    "01_pulse": "波形监控 Pulse",
    "02_radar": "雷达扫描 Radar",
    "03_hud": "视窗监控 HUD",
    "04_telemetry": "数据监视屏 Telemetry",
    "a_liquid_glass": "液态玻璃 Liquid Glass",
    "b_dark_titanium": "暗黑钛 Dark Titanium",
    "c_sapphire_lens": "蓝宝石镜头 Sapphire Lens",
    "d_frosted_ceramic": "磨砂陶瓷 Frosted Ceramic",
}
DEFAULT_ICON = "01_pulse"
_current_icon = DEFAULT_ICON


def icon_files(key):
    """(png, ico) paths of a selectable icon."""
    return os.path.join(ICONS_DIR, f"{key}.png"), os.path.join(ICONS_DIR, f"{key}.ico")


def set_icon_choice(key):
    global _current_icon
    _current_icon = key if key in ICON_CHOICES else DEFAULT_ICON
    return _current_icon


def icon_choice():
    return _current_icon


def current_icon_ico():
    """.ico for window/taskbar/shortcuts: the chosen icon, else the built-in one."""
    _png, ico = icon_files(_current_icon)
    return ico if os.path.exists(ico) else ICON_ICO

UI_FONT_FAMILIES = ["Segoe UI Variable Text", "Segoe UI Variable Display", "Segoe UI",
                    "Microsoft YaHei UI", "PingFang SC", "sans-serif"]
UI_FONT_CSS = "'Segoe UI Variable Text', 'Segoe UI', 'Microsoft YaHei UI', sans-serif"
MONO_FONT_CSS = "'Cascadia Mono', Consolas, 'Microsoft YaHei UI', monospace"

BRAND_A = "#5865F2"
BRAND_B = "#7C5CFF"
LIVE_GREEN = "#22C55E"

# Theme accent presets: key -> (label, primary, secondary). Drive button highlights,
# border glow, focus rings and header accents via accent_colors().
ACCENTS = {
    "discord": ("Discord 蓝紫", "#5865F2", "#7C5CFF"),
    "aurora": ("极光青蓝", "#06B6D4", "#3B82F6"),
    "emerald": ("翡翠绿", "#10B981", "#14B8A6"),
    "twilight": ("暮光紫", "#8B5CF6", "#C026D3"),
    "rose": ("玫瑰粉", "#F43F5E", "#EC4899"),
    "amber": ("琥珀金", "#F59E0B", "#F97316"),
}
DEFAULT_ACCENT = "discord"
_current_accent = DEFAULT_ACCENT


def set_accent(key):
    global _current_accent
    _current_accent = key if key in ACCENTS else DEFAULT_ACCENT
    return _current_accent


def accent_key():
    return _current_accent


def accent_colors(key=None):
    """(primary, secondary) hex colours of the given or current accent."""
    _label, a, b = ACCENTS.get(key or _current_accent, ACCENTS[DEFAULT_ACCENT])
    return a, b


class ThemeBus(QObject):
    """App-wide appearance signal: every glass surface (main window, pop-up, settings
    dialog, edge tab) listens and restyles itself immediately."""
    changed = pyqtSignal(str)   # theme ("dark" / "light"); accent / icon read from module state


_bus = None


def theme_bus() -> ThemeBus:
    global _bus
    if _bus is None:
        _bus = ThemeBus()
    return _bus

PALETTE = {
    # Dark = Windows 11 Acrylic: deep blue-black tint, flat see-through layers, hairline edges.
    "dark": {
        "text": "#F1F5F9", "muted": "#CBD5E1", "subtle": "#94A3B8",
        "control": "rgba(255, 255, 255, 0.05)", "control_hover": "rgba(255, 255, 255, 0.11)",
        "control_border": "rgba(255, 255, 255, 0.09)", "control_rim": "rgba(255, 255, 255, 0.09)",
        "popup": "#161B27", "dialog": "#10141E", "input": "rgba(255, 255, 255, 0.05)",
        "shadow": QColor(0, 0, 0, 150), "glyph": QColor("#F1F5F9"),
    },
    "light": {
        "glass_top": QColor(252, 253, 255, 214), "glass_bottom": QColor(240, 244, 252, 199),
        "rim": QColor(255, 255, 255, 235), "rim_top": QColor(255, 255, 255, 250),
        "outline": QColor(148, 163, 184, 90),
        "text": "#0B1220", "muted": "#334155", "subtle": "#475569",
        "control": "rgba(255, 255, 255, 0.70)", "control_hover": "rgba(255, 255, 255, 0.95)",
        "control_border": "rgba(148, 163, 184, 0.45)", "control_rim": "rgba(255, 255, 255, 0.95)",
        "popup": "#FFFFFF", "dialog": "#F4F6FB", "input": "rgba(255, 255, 255, 0.85)",
        "shadow": QColor(15, 23, 42, 60), "glyph": QColor(51, 65, 85),
    },
}


def pal(theme):
    return PALETTE.get(theme, PALETTE["dark"])


def rgba(color, alpha):
    c = QColor(color)
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha})"


def ui_font(point_size=9.5, weight=QFont.Weight.Normal):
    font = QFont()
    font.setFamilies(UI_FONT_FAMILIES)
    font.setPointSizeF(point_size)
    font.setWeight(weight)
    return font


# ---------------------------------------------------------------- app icon
def draw_app_icon(painter: QPainter, size: float):
    """Rounded brand-gradient tile, white radar/signal waves, green live dot (top-right)."""
    s = size / 256.0
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    tile = QRectF(8 * s, 8 * s, 240 * s, 240 * s)
    grad = QLinearGradient(tile.topLeft(), tile.bottomRight())
    grad.setColorAt(0.0, QColor(BRAND_A))
    grad.setColorAt(1.0, QColor(BRAND_B))
    path = QPainterPath()
    path.addRoundedRect(tile, 56 * s, 56 * s)
    painter.fillPath(path, QBrush(grad))
    # glassy top sheen
    sheen = QLinearGradient(tile.topLeft(), QPointF(tile.left(), tile.center().y()))
    sheen.setColorAt(0.0, QColor(255, 255, 255, 46))
    sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
    painter.fillPath(path, QBrush(sheen))
    if size >= 24:
        painter.setPen(QPen(QColor(255, 255, 255, 90), max(1.0, 3 * s)))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(tile.adjusted(1.5 * s, 1.5 * s, -1.5 * s, -1.5 * s), 55 * s, 55 * s)

    # radar: centre dot + symmetric signal arcs
    cx, cy = 128 * s, 146 * s
    white = QColor(255, 255, 255)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(white)
    painter.drawEllipse(QPointF(cx, cy), 17 * s, 17 * s)
    arcs = [(48, 42, 15)] if size < 24 else [(48, 42, 14), (78, 34, 14)]
    for radius, half_span, width in arcs:
        pen = QPen(white, max(1.4, width * s))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        r = radius * s
        box = QRectF(cx - r, cy - r, 2 * r, 2 * r)
        painter.drawArc(box, int(-half_span * 16), int(2 * half_span * 16))          # right waves
        painter.drawArc(box, int((180 - half_span) * 16), int(2 * half_span * 16))  # left waves
    # stem: monitor/antenna base
    pen = QPen(white, max(1.4, 14 * s))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    painter.drawLine(QPointF(cx, cy + 26 * s), QPointF(cx, 206 * s))

    # live dot with ring
    dot_c = QPointF(200 * s, 56 * s)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(255, 255, 255))
    painter.drawEllipse(dot_c, 30 * s, 30 * s)
    painter.setBrush(QColor(LIVE_GREEN))
    painter.drawEllipse(dot_c, 21 * s, 21 * s)
    painter.restore()


def app_icon_pixmap(size: int, key=None) -> QPixmap:
    png, _ico = icon_files(key or _current_icon)
    if os.path.exists(png):
        loaded = QPixmap(png)
        if not loaded.isNull():
            return loaded.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    draw_app_icon(painter, size)
    painter.end()
    return pixmap


def app_icon() -> QIcon:
    ico = current_icon_ico()
    if os.path.exists(ico):
        icon = QIcon(ico)
        if not icon.isNull():
            return icon
    icon = QIcon()
    for size in (16, 32, 48, 64, 128, 256):
        icon.addPixmap(app_icon_pixmap(size))
    return icon


# ---------------------------------------------------------------- glass painting
# Dark mode (Windows 11 Acrylic): the compositor's tint (win_glass.TINTS, #10141E at ~0.55)
# carries the depth and the blur; the painted layers are flat and see-through, edged by a
# 1px cool-white hairline. No gradients, sheen or rims.
ACRYLIC_BASE = QColor(16, 20, 30)                 # #10141E
ACRYLIC_WINDOW_ALPHA = {True: 0.16, False: 0.94}  # over the native blur / without blur (opaque enough to read)
ACRYLIC_HAIRLINE = QColor(255, 255, 255, 26)      # 0.10, outermost window edge
ACRYLIC_CARD = QColor(255, 255, 255, 12)          # 0.045
ACRYLIC_CARD_HOVER = QColor(255, 255, 255, 20)    # 0.08
ACRYLIC_CARD_BORDER = QColor(255, 255, 255, 20)   # 0.08
ACRYLIC_TINT_FILL = 0.14                          # coloured dark glass (member / signal colours)
ACRYLIC_TINT_BORDER = 0.42

# Light mode: fill opacity multiplier when a native blur sits behind (it supplies the frost).
LIGHT_BLURRED_FILL_SCALE = 0.58


def _scaled(color, k):
    c = QColor(color)
    c.setAlpha(max(0, min(255, int(c.alpha() * k))))
    return c


def _alpha(color, a: float) -> QColor:
    c = QColor(color)
    c.setAlphaF(max(0.0, min(1.0, a)))
    return c


def paint_acrylic(painter: QPainter, rect: QRectF, radius: float, surface="window", blurred=False,
                  tint: QColor = None, hover=False):
    """Dark Acrylic layer. surface="window": the outer glass of a window (deep base + 1px
    hairline); "card": a sub-card (faint white veil, brighter on hover, 0.08 hairline).
    `tint` turns a card into coloured dark glass (fill 0.14, clear border)."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    if surface == "window":
        fill, edge = _alpha(ACRYLIC_BASE, ACRYLIC_WINDOW_ALPHA[bool(blurred)]), ACRYLIC_HAIRLINE
    elif tint is not None:
        fill = _alpha(tint, ACRYLIC_TINT_FILL + (0.04 if hover else 0.0))
        edge = _alpha(tint, ACRYLIC_TINT_BORDER)
    else:
        fill, edge = (ACRYLIC_CARD_HOVER if hover else ACRYLIC_CARD), ACRYLIC_CARD_BORDER
    painter.fillPath(path, fill)
    painter.setPen(QPen(edge, 1.0))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRoundedRect(rect, radius, radius)
    painter.restore()


def paint_glass(painter: QPainter, rect: QRectF, radius: float, theme: str, tint: QColor = None,
                tint_strength: float = 0.0, blurred: bool = False, surface="window", hover=False):
    """Glass layer for `theme`. Dark: flat Acrylic (paint_acrylic). Light: layered
    translucent fill + specular rim + thin outline (`blurred` = native blur behind)."""
    if theme != "light":
        paint_acrylic(painter, rect, radius, surface, blurred, tint if tint_strength > 0 else None, hover)
        return
    p = pal(theme)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    fill = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    top, bottom = QColor(p["glass_top"]), QColor(p["glass_bottom"])
    if tint is not None and tint_strength > 0:
        def mix(base, k):
            t = QColor(tint)
            return QColor(int(base.red() * (1 - k) + t.red() * k), int(base.green() * (1 - k) + t.green() * k),
                          int(base.blue() * (1 - k) + t.blue() * k), base.alpha())
        top, bottom = mix(top, tint_strength), mix(bottom, tint_strength * 0.6)
    if blurred:
        top, bottom = _scaled(top, LIGHT_BLURRED_FILL_SCALE), _scaled(bottom, LIGHT_BLURRED_FILL_SCALE)
    fill.setColorAt(0.0, top)
    fill.setColorAt(1.0, bottom)
    painter.fillPath(path, QBrush(fill))
    # inner sheen on upper half
    sheen = QLinearGradient(rect.topLeft(), QPointF(rect.left(), rect.top() + min(rect.height(), 90)))
    sheen.setColorAt(0.0, QColor(255, 255, 255, 120))
    sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
    painter.fillPath(path, QBrush(sheen))
    # outline + specular rim
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(p["outline"], 1.0))
    painter.drawRoundedRect(rect, radius, radius)
    # Specular rim: diagonal light from the top-left, fading to a faint edge at the bottom-right.
    rim = QLinearGradient(rect.topLeft(), QPointF(rect.right() * 0.6 + rect.left() * 0.4, rect.bottom()))
    rim.setColorAt(0.0, p["rim_top"])
    rim.setColorAt(0.30, p["rim"])
    rim.setColorAt(1.0, _scaled(p["rim"], 0.30))
    painter.setPen(QPen(QBrush(rim), 1.2))
    inner = rect.adjusted(1, 1, -1, -1)
    painter.drawRoundedRect(inner, max(0.0, radius - 1), max(0.0, radius - 1))
    # Highlight band hugging the top edge (glass thickness).
    band = QPainterPath()
    band.addRoundedRect(rect.adjusted(1.5, 1.5, -1.5, -rect.height() * 0.55), max(0.0, radius - 1.5), max(0.0, radius - 1.5))
    shine = QLinearGradient(rect.topLeft(), QPointF(rect.left(), rect.top() + 14))
    shine.setColorAt(0.0, QColor(255, 255, 255, 150))
    shine.setColorAt(1.0, QColor(255, 255, 255, 0))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(shine))
    painter.drawPath(band.intersected(path))
    # Soft glint in the top-left corner.
    glint = QRadialGradient(QPointF(rect.left() + radius * 0.9, rect.top() + radius * 0.5), max(radius * 2.2, 24))
    glint.setColorAt(0.0, QColor(255, 255, 255, 90))
    glint.setColorAt(1.0, QColor(255, 255, 255, 0))
    painter.setBrush(QBrush(glint))
    painter.drawPath(path)
    painter.restore()


# ---------------------------------------------------------------- widgets
class GlassIconButton(QPushButton):
    """Round translucent glass button with a monochrome vector glyph."""
    KINDS = ("clear", "read", "pin", "settings", "minimize", "close", "sun", "moon", "plus", "text",
             "sound_on", "sound_off")

    def __init__(self, kind: str, text: str = "", tooltip: str = "", parent=None, theme="dark", size=26):
        super().__init__(text, parent)
        self.kind = kind
        self.theme = theme
        self._hover = False
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tooltip)
        self.setFlat(True)

    def set_theme(self, theme):
        self.theme = theme
        self.update()

    def set_kind(self, kind):
        self.kind = kind
        self.update()

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        p = pal(self.theme)
        dark = self.theme == "dark"
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        danger = self.kind == "close" and self._hover
        active = self.isCheckable() and self.isChecked()
        if danger:
            bg = QColor(244, 63, 94, 225)
        elif active:
            bg = QColor(accent_colors()[0])
            bg.setAlpha(70 if dark else 55)
        else:
            bg = QColor(255, 255, 255, (28 if self._hover else 13) if dark else (245 if self._hover else 170))
        painter.setPen(QPen(QColor(255, 255, 255, 23 if dark else 230), 1.0))
        painter.setBrush(bg)
        painter.drawEllipse(r)
        glyph = QColor("#FFFFFF") if danger else (QColor(accent_colors()[1]).lighter(150 if dark else 100) if active else QColor(p["glyph"]))
        pen = QPen(glyph, 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        c = r.center()
        u = r.width() / 26.0
        k = self.kind
        if k == "close":
            painter.drawLine(QPointF(c.x() - 4.5 * u, c.y() - 4.5 * u), QPointF(c.x() + 4.5 * u, c.y() + 4.5 * u))
            painter.drawLine(QPointF(c.x() + 4.5 * u, c.y() - 4.5 * u), QPointF(c.x() - 4.5 * u, c.y() + 4.5 * u))
        elif k == "minimize":
            painter.drawLine(QPointF(c.x() - 5 * u, c.y()), QPointF(c.x() + 5 * u, c.y()))
        elif k == "read":
            # double check mark ✓✓
            for dx in (-2.2 * u, 2.2 * u):
                check = QPainterPath()
                check.moveTo(c.x() - 4.6 * u + dx, c.y() + 0.2 * u)
                check.lineTo(c.x() - 2.0 * u + dx, c.y() + 2.8 * u)
                check.lineTo(c.x() + 3.0 * u + dx, c.y() - 3.0 * u)
                painter.drawPath(check)
        elif k == "plus":
            painter.drawLine(QPointF(c.x() - 5 * u, c.y()), QPointF(c.x() + 5 * u, c.y()))
            painter.drawLine(QPointF(c.x(), c.y() - 5 * u), QPointF(c.x(), c.y() + 5 * u))
        elif k == "settings":
            painter.drawEllipse(c, 2.6 * u, 2.6 * u)
            painter.drawEllipse(c, 6 * u, 6 * u)
        elif k == "pin":
            painter.drawEllipse(QPointF(c.x(), c.y() - 2.5 * u), 3.2 * u, 3.2 * u)
            painter.drawLine(QPointF(c.x(), c.y() + 0.8 * u), QPointF(c.x(), c.y() + 6 * u))
            if active:
                painter.setBrush(glyph)
                painter.drawEllipse(QPointF(c.x(), c.y() - 2.5 * u), 1.6 * u, 1.6 * u)
        elif k == "clear":
            # trash can
            painter.drawLine(QPointF(c.x() - 5.5 * u, c.y() - 3.5 * u), QPointF(c.x() + 5.5 * u, c.y() - 3.5 * u))
            painter.drawLine(QPointF(c.x() - 1.8 * u, c.y() - 5.5 * u), QPointF(c.x() + 1.8 * u, c.y() - 5.5 * u))
            body = QPainterPath()
            body.moveTo(c.x() - 4.2 * u, c.y() - 3.5 * u)
            body.lineTo(c.x() - 3.4 * u, c.y() + 5.5 * u)
            body.lineTo(c.x() + 3.4 * u, c.y() + 5.5 * u)
            body.lineTo(c.x() + 4.2 * u, c.y() - 3.5 * u)
            painter.drawPath(body)
        elif k == "sun":
            painter.drawEllipse(c, 3 * u, 3 * u)
            for i in range(8):
                from math import cos, sin, pi
                a = i * pi / 4
                painter.drawLine(QPointF(c.x() + cos(a) * 5.2 * u, c.y() + sin(a) * 5.2 * u),
                                 QPointF(c.x() + cos(a) * 6.8 * u, c.y() + sin(a) * 6.8 * u))
        elif k == "text":
            # short label (e.g. the language code 中 / EN / FR)
            f = painter.font()
            f.setPixelSize(max(8, int(r.width() * (0.42 if len(self.text()) <= 1 else 0.36))))
            f.setBold(True)
            painter.setFont(f)
            painter.drawText(r, Qt.AlignmentFlag.AlignCenter, self.text())
        elif k in ("sound_on", "sound_off"):
            # speaker: box + cone, then sound waves (on) or a slash (muted)
            speaker = QPainterPath()
            speaker.moveTo(c.x() - 6.0 * u, c.y() - 2.0 * u)
            speaker.lineTo(c.x() - 3.6 * u, c.y() - 2.0 * u)
            speaker.lineTo(c.x() - 0.4 * u, c.y() - 5.0 * u)
            speaker.lineTo(c.x() - 0.4 * u, c.y() + 5.0 * u)
            speaker.lineTo(c.x() - 3.6 * u, c.y() + 2.0 * u)
            speaker.lineTo(c.x() - 6.0 * u, c.y() + 2.0 * u)
            speaker.closeSubpath()
            painter.drawPath(speaker)
            if k == "sound_on":
                for radius in (3.0 * u, 5.6 * u):
                    painter.drawArc(QRectF(c.x() - 0.4 * u - radius, c.y() - radius, 2 * radius, 2 * radius),
                                    -45 * 16, 90 * 16)
            else:
                painter.drawLine(QPointF(c.x() + 1.8 * u, c.y() - 2.6 * u), QPointF(c.x() + 6.6 * u, c.y() + 2.6 * u))
                painter.drawLine(QPointF(c.x() + 6.6 * u, c.y() - 2.6 * u), QPointF(c.x() + 1.8 * u, c.y() + 2.6 * u))
        elif k == "moon":
            moon = QPainterPath()
            moon.addEllipse(c, 5.5 * u, 5.5 * u)
            cut = QPainterPath()
            cut.addEllipse(QPointF(c.x() + 3 * u, c.y() - 2.5 * u), 4.6 * u, 4.6 * u)
            painter.setBrush(glyph)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawPath(moon.subtracted(cut))
        painter.end()


class StatusDot(QWidget):
    """Coloured dot with a soft radial glow."""
    def __init__(self, parent=None, color="#64748B", size=14):
        super().__init__(parent)
        self.color = QColor(color)
        self.setFixedSize(size, size)

    def set_color(self, color):
        self.color = QColor(color)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QPointF(self.width() / 2, self.height() / 2)
        glow = QRadialGradient(c, self.width() / 2)
        g0 = QColor(self.color)
        g0.setAlpha(120)
        g1 = QColor(self.color)
        g1.setAlpha(0)
        glow.setColorAt(0.35, g0)
        glow.setColorAt(1.0, g1)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(glow))
        painter.drawEllipse(c, self.width() / 2, self.height() / 2)
        painter.setBrush(self.color)
        painter.drawEllipse(c, self.width() * 0.2, self.height() * 0.2)
        painter.end()


class EdgeTab(QWidget):
    """Collapsed vertical glass capsule: app icon (top), status light (middle), count badge (bottom)."""
    WIDTH = 36
    HEIGHT = 132

    UNREAD_RED = "#FA5151"
    AVATAR_SIZE = 24

    def __init__(self, parent=None):
        super().__init__(parent)
        self.theme = "dark"
        self.left_dock = True
        self.unread = 0
        self.connected = False
        self.paused = False
        self.avatar = None          # QPixmap of the logged-in user (None until downloaded)
        self.initial = ""           # placeholder letter while the avatar downloads
        self._icon = app_icon_pixmap(48)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(self.WIDTH, self.HEIGHT)

    def refresh_icon(self):
        self._icon = app_icon_pixmap(48)
        self.update()

    def badge_text(self):
        """WeChat-style unread badge text; "" = badge hidden."""
        if self.unread <= 0:
            return ""
        return "99+" if self.unread > 99 else str(self.unread)

    def configure(self, theme, left_dock, unread=0, connected=False, paused=False, avatar=None, initial=""):
        self.theme, self.left_dock = theme, left_dock
        self.unread, self.connected, self.paused = max(0, int(unread)), bool(connected), bool(paused)
        self.avatar = avatar if avatar is not None and not avatar.isNull() else None
        self.initial = (initial or "")[:1].upper()
        self.update()

    @property
    def shows_avatar(self) -> bool:
        return self.connected and not self.paused

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        from win_glass import is_blurred, outer_radius
        paint_glass(painter, rect, outer_radius(self, rect.width() / 2), self.theme, blurred=is_blurred(self))
        w = rect.width()
        # app icon
        icon_size = 24
        painter.drawPixmap(QRectF((self.width() - icon_size) / 2, 9, icon_size, icon_size), self._icon,
                           QRectF(self._icon.rect()))
        c = QPointF(self.width() / 2, self.height() / 2 + 2)
        if self.shows_avatar:
            # logged-in account: round avatar (or initial placeholder) with a fine highlight rim
            r = self.AVATAR_SIZE / 2
            circle = QPainterPath()
            circle.addEllipse(c, r, r)
            if self.avatar is not None:
                painter.save()
                painter.setClipPath(circle)
                painter.drawPixmap(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r), self.avatar, QRectF(self.avatar.rect()))
                painter.restore()
            else:
                painter.fillPath(circle, QColor(accent_colors()[0]))
                painter.setPen(QColor("#FFFFFF"))
                painter.setFont(ui_font(8.5, QFont.Weight.DemiBold))
                painter.drawText(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r), Qt.AlignmentFlag.AlignCenter,
                                 self.initial or "?")
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(255, 255, 255, 200 if self.theme == "dark" else 255), 1.2))
            painter.drawEllipse(c, r, r)
            painter.setPen(QPen(QColor(0, 0, 0, 40), 0.8))
            painter.drawEllipse(c, r + 0.9, r + 0.9)
        else:
            # no token / invalid / failed / disconnected / paused: prominent red dot with glow
            red = QColor(self.UNREAD_RED)
            glow = QRadialGradient(c, 10)
            g0 = QColor(red)
            g0.setAlpha(140)
            g1 = QColor(red)
            g1.setAlpha(0)
            glow.setColorAt(0.35, g0)
            glow.setColorAt(1.0, g1)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(glow))
            painter.drawEllipse(c, 10, 10)
            painter.setBrush(red)
            painter.drawEllipse(c, 4.5, 4.5)
        # WeChat-style red unread badge; hidden when there is nothing unread
        text = self.badge_text()
        if text:
            painter.setFont(ui_font(7.5, QFont.Weight.Bold))
            tw = painter.fontMetrics().horizontalAdvance(text)
            bh = 17.0
            bw = min(max(bh, tw + 10.0), w - 4)
            badge = QRectF((self.width() - bw) / 2, self.height() - 12 - bh, bw, bh)
            painter.setPen(QPen(QColor(255, 255, 255, 230), 1.2))
            painter.setBrush(QColor(self.UNREAD_RED))
            painter.drawRoundedRect(badge, bh / 2, bh / 2)
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, text)
        painter.end()

    def sizeHint(self):
        return QSize(self.WIDTH, self.HEIGHT)


# ---------------------------------------------------------------- tool tips
# Opaque hex colours only: on Windows a translucent (rgba) tool-tip background is drawn black.
TOOLTIP_COLORS = {
    "light": {"background": "#FFFFFF", "border": "#CBD5E1", "text": "#0F172A"},
    "dark": {"background": "#1E293B", "border": "#475569", "text": "#F8FAFC"},
}
_tooltip_theme = "dark"
_tooltip_filter = None


def tooltip_colors(theme) -> dict:
    return TOOLTIP_COLORS["light" if theme == "light" else "dark"]


def tooltip_qss(theme) -> str:
    c = tooltip_colors(theme)
    return (f"QToolTip {{ background-color: {c['background']}; color: {c['text']}; "
            f"border: 1px solid {c['border']}; border-radius: 6px; padding: 5px 10px; }}")


def _tooltip_palette(theme):
    c = tooltip_colors(theme)
    palette = QToolTip.palette()
    for role, value in ((QPalette.ColorRole.ToolTipBase, c["background"]), (QPalette.ColorRole.ToolTipText, c["text"]),
                        (QPalette.ColorRole.Window, c["background"]), (QPalette.ColorRole.WindowText, c["text"])):
        palette.setColor(role, QColor(value))
    return palette


class _TooltipStyler(QObject):
    """App-wide tool-tip handler. Qt styles a tool tip with the style sheet of the widget it
    belongs to, so ancestor rules such as `background: transparent` / rgba backgrounds leaked
    in and Windows drew the tip black. The tip is therefore shown without an owner widget:
    only the application's QToolTip rule and palette apply. It hides when the mouse leaves
    the widget (Qt itself still hides it on click, key press, wheel and timeout)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.owner = None

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind == QEvent.Type.ToolTip:
            text = obj.toolTip() if isinstance(obj, QWidget) else ""
            if text:
                QToolTip.showText(event.globalPos(), text, None)
                self.owner = obj
                return True
        elif obj is self.owner and kind in (QEvent.Type.Leave, QEvent.Type.Hide):
            QToolTip.hideText()
            self.owner = None
        return False


def apply_tooltip_theme(theme):
    """Tool tips of every window (main panel, settings, edge tab, cards, pop-ups) in the
    theme's opaque colours: application style sheet + QToolTip palette, tips shown without
    an owner widget (see _TooltipStyler). Call again on every theme switch."""
    global _tooltip_theme, _tooltip_filter
    _tooltip_theme = "light" if theme == "light" else "dark"
    app = QApplication.instance()
    if app is None:
        return
    sheet = re.sub(r"QToolTip \{[^}]*\}\s*", "", app.styleSheet() or "")
    wanted = (sheet + "\n" if sheet.strip() else "") + tooltip_qss(_tooltip_theme)
    if app.styleSheet() != wanted:        # re-setting would re-polish every widget
        app.setStyleSheet(wanted)
    QToolTip.setPalette(_tooltip_palette(_tooltip_theme))
    if _tooltip_filter is None:
        _tooltip_filter = _TooltipStyler(app)
        app.installEventFilter(_tooltip_filter)


# ---------------------------------------------------------------- stylesheet helpers
def combo_qss(theme):
    p = pal(theme)
    return f"""
        QComboBox {{ background: {p['control']}; color: {p['text']}; border: 1px solid {p['control_border']};
                     border-top: 1px solid {p['control_rim']}; border-radius: 13px; padding: 0 12px;
                     font-family: {UI_FONT_CSS}; font-size: 11px; min-height: 24px; }}
        QComboBox:hover {{ background: {p['control_hover']}; }}
        QComboBox:focus, QComboBox:on {{ border: 1px solid {accent_colors()[0]}; }}
        QComboBox::drop-down {{ border: none; width: 18px; }}
        QComboBox QAbstractItemView {{ background: {p['popup']}; color: {p['text']}; border: 1px solid {p['control_border']};
                     border-radius: 10px; padding: 4px; outline: none;
                     selection-background-color: {accent_colors()[0]}; selection-color: #FFFFFF; }}
        QComboBox QAbstractItemView::item {{ background: transparent; color: {p['text']}; min-height: 22px;
                     padding: 2px 8px; border-radius: 6px; }}
        QComboBox QAbstractItemView::item:hover, QComboBox QAbstractItemView::item:selected {{
                     background: {accent_colors()[0]}; color: #FFFFFF; }}
    """


def style_combo_popup(combo, theme):
    """Glass drop-down for one combo: the same look as every other combo, set on the combo
    itself (so no ancestor style such as `background: transparent` leaks into the popup) and
    an opaque popup container in the theme's popup colour."""
    p = pal(theme)
    combo.setStyleSheet(combo_qss(theme))
    view = combo.view()
    view.setStyleSheet(f"background: {p['popup']}; color: {p['text']};")
    container = view.parentWidget()
    if container is not None:
        container.setStyleSheet(f"background: {p['popup']}; border: none;")


def capsule_button_qss(theme, primary=False):
    p = pal(theme)
    a, b = accent_colors()
    if primary:
        return f"""
            QPushButton {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {a}, stop:1 {b});
                           color: #FFFFFF; border: 1px solid rgba(255,255,255,0.35); border-radius: 15px;
                           padding: 6px 20px; font-family: {UI_FONT_CSS}; font-size: 12px; font-weight: 600; }}
            QPushButton:hover {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {QColor(a).lighter(112).name()}, stop:1 {QColor(b).lighter(112).name()}); }}
        """
    return f"""
        QPushButton {{ background: {p['control']}; color: {p['text']}; border: 1px solid {p['control_border']};
                       border-top: 1px solid {p['control_rim']}; border-radius: 15px; padding: 6px 18px;
                       font-family: {UI_FONT_CSS}; font-size: 12px; font-weight: 500; }}
        QPushButton:hover {{ background: {p['control_hover']}; }}
    """


def dialog_qss(theme):
    p = pal(theme)
    accent = accent_colors()[0]
    return f"""
        QDialog {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {p['dialog']}, stop:1 {p['dialog']});
                   color: {p['text']}; font-family: {UI_FONT_CSS}; }}
        QLabel {{ color: {p['text']}; font-size: 12px; background: transparent; }}
        QLineEdit {{ background: {p['input']}; color: {p['text']}; border: 1px solid {p['control_border']};
                     border-top: 1px solid {p['control_rim']}; border-radius: 10px; padding: 4px 10px; font-size: 12px; min-height: 22px; }}
        QLineEdit:focus {{ border: 1px solid {accent}; }}
        QSpinBox, QTimeEdit {{ background: {p['input']}; color: {p['text']}; border: 1px solid {p['control_border']};
                     border-top: 1px solid {p['control_rim']}; border-radius: 10px; padding: 3px 8px; font-size: 12px; min-height: 22px; }}
        QSpinBox:focus, QTimeEdit:focus {{ border: 1px solid {accent}; }}
        QSpinBox::up-button, QSpinBox::down-button, QTimeEdit::up-button, QTimeEdit::down-button {{
                     width: 16px; border: none; background: transparent; }}
        QCheckBox {{ color: {p['text']}; font-size: 12px; spacing: 8px; }}
        QFrame#GlassSection {{ background: {p['control']}; border: 1px solid {p['control_border']};
                     border-top: 1px solid {p['control_rim']}; border-radius: 14px; }}
        QSlider::groove:horizontal {{ height: 4px; background: {p['control_border']}; border-radius: 2px; }}
        QSlider::sub-page:horizontal {{ background: {accent}; border-radius: 2px; }}
        QSlider::handle:horizontal {{ background: #FFFFFF; border: 1px solid #CBD5E1; width: 16px;
                     margin: -6px 0; border-radius: 8px; }}
    """ + combo_qss(theme)


def scrollbar_qss(theme):
    handle = "rgba(255, 255, 255, 0.18)" if theme == "dark" else "rgba(15, 23, 42, 0.18)"
    return f"""
        QScrollArea {{ border: none; background: transparent; }}
        QScrollBar:vertical {{ width: 6px; background: transparent; margin: 2px; }}
        QScrollBar::handle:vertical {{ background: {handle}; min-height: 28px; border-radius: 3px; }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
    """
