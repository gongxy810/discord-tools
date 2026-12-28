"""Liquid-glass look: palette, app icon drawing, glass painting and small custom widgets."""
import os

from PyQt6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import (QBrush, QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath,
                         QPalette, QPen, QPixmap, QRadialGradient)
from PyQt6.QtWidgets import QApplication, QFrame, QPushButton, QToolTip, QWidget

import wallpaper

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

# One flat see-through glass language; light and dark only swap the colour scale.
PALETTE = {
    "dark": {
        "text": "#F1F5F9", "muted": "#CBD5E1", "subtle": "#94A3B8",
        "control": "rgba(255, 255, 255, 0.05)", "control_hover": "rgba(255, 255, 255, 0.11)",
        "control_border": "rgba(255, 255, 255, 0.09)",
        "popup": "#161B27", "dialog": "#10141E", "input": "rgba(255, 255, 255, 0.05)",
        "shadow": QColor(0, 0, 0, 150), "glyph": QColor("#F1F5F9"),
    },
    "light": {
        "text": "#0B1220", "muted": "#0F172A", "subtle": "#1E293B",
        "control": "rgba(255, 255, 255, 0.60)", "control_hover": "rgba(255, 255, 255, 0.88)",
        "control_border": "rgba(15, 23, 42, 0.10)",
        "popup": "#FFFFFF", "dialog": "#F8FAFC", "input": "rgba(255, 255, 255, 0.75)",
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
# iOS notification glass: blurred wallpaper (wallpaper.py), a sheer tint and a 1px
# specular rim, bright top-left and fading bottom-right. Light = the same glass by day.
RADIUS = 20.0                                   # floating cards and windows
INNER_RADIUS = 14.0                             # rows nested inside a card
GLASS_LAYERS = {
    "dark": {
        "base": QColor(18, 20, 26),
        "window_fill": {True: QColor(255, 255, 255, 18),   # over the blurred wallpaper: 0.07
                        False: QColor(18, 20, 26, 247)},   # without it: 0.97
        "hairline": QColor(255, 255, 255, 26),          # 0.10, outermost edge
        "card": QColor(255, 255, 255, 12),              # 0.045
        "card_hover": QColor(255, 255, 255, 20),        # 0.08
        "card_border": QColor(255, 255, 255, 20),       # 0.08
        "row": QColor(255, 255, 255, 12),               # rows inside a card
        "button": QColor(255, 255, 255, 13), "button_hover": QColor(255, 255, 255, 28),
        "button_border": QColor(255, 255, 255, 23),
        "tint_fill": 0.14, "tint_border": 0.42,
    },
    "light": {
        "base": QColor(248, 250, 252),                  # #F8FAFC
        "window_fill": {True: QColor(255, 255, 255, 20), False: QColor(248, 250, 252, 247)},
        "hairline": QColor(15, 23, 42, 26),             # 0.10
        "card": QColor(255, 255, 255, 140),             # 0.55
        "card_hover": QColor(255, 255, 255, 200),       # 0.78
        "card_border": QColor(15, 23, 42, 20),          # 0.08
        "row": QColor(15, 23, 42, 10),                  # 0.04
        "button": QColor(255, 255, 255, 153), "button_hover": QColor(255, 255, 255, 225),
        "button_border": QColor(15, 23, 42, 26),
        "tint_fill": 0.10, "tint_border": 0.40,
    },
}


def glass_layers(theme) -> dict:
    return GLASS_LAYERS["light" if theme == "light" else "dark"]


def _alpha(color, a: float) -> QColor:
    c = QColor(color)
    c.setAlphaF(max(0.0, min(1.0, a)))
    return c


def paint_rim(painter: QPainter, rect: QRectF, radius: float):
    """1px specular edge: bright on the top-left, faint on the bottom-right."""
    shine = QLinearGradient(rect.topLeft(), rect.bottomRight())
    shine.setColorAt(0.0, QColor(255, 255, 255, 122))      # 0.48
    shine.setColorAt(0.45, QColor(255, 255, 255, 46))
    shine.setColorAt(1.0, QColor(255, 255, 255, 31))       # 0.12
    painter.setPen(QPen(QBrush(shine), 1.0))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), radius - 0.5, radius - 0.5)


def paint_glass(painter: QPainter, rect: QRectF, radius: float, theme: str, tint: QColor = None,
                blurred: bool = False, surface="window", hover=False, widget=None):
    """One glass layer. surface="window": a floating piece of glass; `blurred` = the wallpaper
    is drawn behind it (needs `widget`, to know where it is on the desktop), so the tint stays
    sheer. "card": a sub-card (faint veil, brighter on hover, 1px border). `tint` colours it."""
    g = glass_layers(theme)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    floating = surface == "window" and blurred
    if floating and widget is not None:
        wallpaper.paint(painter, widget, path, theme)
    if surface == "window":
        painter.fillPath(path, g["window_fill"][bool(blurred)])
        if hover:
            painter.fillPath(path, g["card"] if theme != "light" else QColor(255, 255, 255, 30))
        if tint is not None:
            painter.fillPath(path, _alpha(tint, g["tint_fill"]))
    elif tint is not None:
        painter.fillPath(path, _alpha(tint, g["tint_fill"] + (0.04 if hover else 0.0)))
    else:
        painter.fillPath(path, g["card_hover"] if hover else g["card"])
    if floating:
        paint_rim(painter, rect, radius)
    if tint is not None or not floating:
        edge = (_alpha(tint, g["tint_border"]) if tint is not None
                else g["hairline"] if surface == "window" else g["card_border"])
        painter.setPen(QPen(edge, 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, radius, radius)
    painter.restore()


class GlassPill(QFrame):
    """A row of controls on its own floating glass; invisible inside a solid panel."""

    def __init__(self, parent=None, theme="dark"):
        super().__init__(parent)
        self.setObjectName("GlassPill")
        self.theme = theme
        self.setMouseTracking(True)
        self.setStyleSheet("QFrame#GlassPill { background: transparent; border: none; }")

    def set_theme(self, theme):
        self.theme = theme
        self.update()

    def paintEvent(self, event):
        from win_glass import is_floating
        if not is_floating(self):
            return
        painter = QPainter(self)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        paint_glass(painter, rect, min(RADIUS, rect.height() / 2), self.theme, blurred=True, widget=self)
        painter.end()


# ---------------------------------------------------------------- widgets
class GlassIconButton(QPushButton):
    """Round translucent glass button with a monochrome vector glyph."""
    KINDS = ("clear", "read", "pin", "settings", "minimize", "close", "sun", "moon", "plus", "text",
             "sound_on", "sound_off", "filter")

    def __init__(self, kind: str, text: str = "", tooltip: str = "", parent=None, theme="dark", size=26):
        super().__init__(text, parent)
        self.kind = kind
        self.badge = False             # small accent dot (e.g. a filter is active)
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
        if not self.isEnabled():
            painter.setOpacity(0.4)
        danger = self.kind == "close" and self._hover
        active = self.isCheckable() and self.isChecked()
        g = glass_layers(self.theme)
        if danger:
            bg = QColor(244, 63, 94, 225)
        elif active:
            bg = QColor(accent_colors()[0])
            bg.setAlpha(70 if dark else 55)
        else:
            bg = g["button_hover"] if self._hover else g["button"]
        painter.setPen(QPen(g["button_border"], 1.0))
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
        elif k == "filter":
            # funnel
            funnel = QPainterPath()
            funnel.moveTo(c.x() - 5.5 * u, c.y() - 4.5 * u)
            funnel.lineTo(c.x() + 5.5 * u, c.y() - 4.5 * u)
            funnel.lineTo(c.x() + 1.2 * u, c.y() + 0.5 * u)
            funnel.lineTo(c.x() + 1.2 * u, c.y() + 5.0 * u)
            funnel.lineTo(c.x() - 1.2 * u, c.y() + 3.6 * u)
            funnel.lineTo(c.x() - 1.2 * u, c.y() + 0.5 * u)
            funnel.closeSubpath()
            painter.drawPath(funnel)
            if self.badge:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(accent_colors()[0]))
                painter.drawEllipse(QPointF(r.right() - 3.5 * u, r.top() + 3.5 * u), 3.0 * u, 3.0 * u)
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
        self.dot_color = self.UNREAD_RED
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

    def configure(self, theme, left_dock, unread=0, connected=False, paused=False, avatar=None, initial="",
                  dot_color=None):
        """`dot_color`: the light while not connected; None = red (rejected / failed / disconnected)."""
        self.dot_color = dot_color or self.UNREAD_RED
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
        from win_glass import is_blurred
        paint_glass(painter, rect, rect.width() / 2, self.theme, blurred=is_blurred(self),
                    widget=self)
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
            # Not connected: prominent dot with glow; red = invalid / failed / disconnected / paused.
            dot = QColor(self.dot_color)
            glow = QRadialGradient(c, 10)
            g0 = QColor(dot)
            g0.setAlpha(140)
            g1 = QColor(dot)
            g1.setAlpha(0)
            glow.setColorAt(0.35, g0)
            glow.setColorAt(1.0, g1)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(glow))
            painter.drawEllipse(c, 10, 10)
            painter.setBrush(dot)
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
_tooltip_filter = None


def tooltip_colors(theme) -> dict:
    return TOOLTIP_COLORS["light" if theme == "light" else "dark"]


# Set once: colours come from the tool-tip palette, so a theme switch only swaps the palette
# (replacing the application style sheet would re-polish every widget: the old switch lag).
TOOLTIP_QSS = ("QToolTip { background-color: palette(tool-tip-base); color: palette(tool-tip-text); "
               "border: 1px solid palette(mid); border-radius: 6px; padding: 5px 10px; }")


def tooltip_palette(theme) -> QPalette:
    c = tooltip_colors(theme)
    palette = QPalette(QToolTip.palette())
    for role, key in ((QPalette.ColorRole.ToolTipBase, "background"), (QPalette.ColorRole.ToolTipText, "text"),
                      (QPalette.ColorRole.Window, "background"), (QPalette.ColorRole.WindowText, "text"),
                      (QPalette.ColorRole.Mid, "border")):
        palette.setColor(role, QColor(c[key]))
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
    """Opaque, themed tool tips for every window (main panel, settings, edge tab, cards,
    pop-ups). The QToolTip rule is added to the application style sheet once; afterwards a
    theme switch only sets the tool-tip palette (and the palette of a tip already open)."""
    global _tooltip_filter
    app = QApplication.instance()
    if app is None:
        return
    palette = tooltip_palette(theme)
    QToolTip.setPalette(palette)
    if TOOLTIP_QSS not in (app.styleSheet() or ""):
        sheet = app.styleSheet() or ""
        app.setStyleSheet((sheet + "\n" if sheet.strip() else "") + TOOLTIP_QSS)
    if _tooltip_filter is None:
        _tooltip_filter = _TooltipStyler(app)
        app.installEventFilter(_tooltip_filter)
    for widget in app.topLevelWidgets():
        if widget.metaObject().className() == "QTipLabel":    # a tip still alive: re-resolve palette()
            widget.setPalette(palette)
            widget.style().unpolish(widget)
            widget.style().polish(widget)


# ---------------------------------------------------------------- stylesheet helpers
def combo_qss(theme):
    p = pal(theme)
    return f"""
        QComboBox {{ background: {p['control']}; color: {p['text']}; border: 1px solid {p['control_border']};
                     border-radius: 12px; padding: 0 12px;
                     font-family: {UI_FONT_CSS}; font-size: 11px; min-height: 24px; }}
        QComboBox:hover {{ background: {p['control_hover']}; }}
        QComboBox:focus, QComboBox:on {{ border: 1px solid {accent_colors()[0]}; }}
        QComboBox::drop-down {{ border: none; width: 18px; }}
        QComboBox QAbstractItemView {{ background: {p['popup']}; color: {p['text']}; border: 1px solid {p['control_border']};
                     border-radius: 12px; padding: 4px; outline: none;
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
    """Flat glass button (primary = flat accent fill); 12px corners, 1px edge, both themes."""
    p = pal(theme)
    a = accent_colors()[0]
    if primary:
        return f"""
            QPushButton {{ background: {a}; color: #FFFFFF; border: 1px solid {rgba(a, 0.60)}; border-radius: 12px;
                           padding: 6px 20px; font-family: {UI_FONT_CSS}; font-size: 12px; font-weight: 600; }}
            QPushButton:hover {{ background: {QColor(a).lighter(110).name()}; }}
        """
    return f"""
        QPushButton {{ background: {p['control']}; color: {p['text']}; border: 1px solid {p['control_border']};
                       border-radius: 12px; padding: 6px 18px;
                       font-family: {UI_FONT_CSS}; font-size: 12px; font-weight: 500; }}
        QPushButton:hover {{ background: {p['control_hover']}; }}
    """


def dialog_qss(theme):
    p = pal(theme)
    accent = accent_colors()[0]
    return f"""
        QDialog {{ background: {p['dialog']};
                   color: {p['text']}; font-family: {UI_FONT_CSS}; }}
        QLabel {{ color: {p['text']}; font-size: 12px; background: transparent; }}
        QLineEdit {{ background: {p['input']}; color: {p['text']}; border: 1px solid {p['control_border']};
                     border-radius: 12px; padding: 4px 10px; font-size: 12px; min-height: 22px; }}
        QLineEdit:focus {{ border: 1px solid {accent}; }}
        QSpinBox, QTimeEdit {{ background: {p['input']}; color: {p['text']}; border: 1px solid {p['control_border']};
                     border-radius: 12px; padding: 3px 8px; font-size: 12px; min-height: 22px; }}
        QSpinBox:focus, QTimeEdit:focus {{ border: 1px solid {accent}; }}
        QSpinBox::up-button, QSpinBox::down-button, QTimeEdit::up-button, QTimeEdit::down-button {{
                     width: 16px; border: none; background: transparent; }}
        QCheckBox {{ color: {p['text']}; font-size: 12px; spacing: 8px; }}
        QFrame#GlassSection {{ background: {p['control']}; border: 1px solid {p['control_border']};
                     border-radius: 12px; }}
        QSlider::groove:horizontal {{ height: 4px; background: {p['control_border']}; border-radius: 2px; }}
        QSlider::sub-page:horizontal {{ background: {accent}; border-radius: 2px; }}
        QSlider::handle:horizontal {{ background: #FFFFFF; border: 1px solid #CBD5E1; width: 16px;
                     margin: -6px 0; border-radius: 8px; }}
    """ + combo_qss(theme)


SCROLL_AREA_QSS = "QScrollArea { border: none; background: transparent; }"


def scrollbar_qss(theme):
    handle = "rgba(255, 255, 255, 0.18)" if theme == "dark" else "rgba(15, 23, 42, 0.18)"
    return f"""
        QScrollBar:vertical {{ width: 6px; background: transparent; margin: 2px; }}
        QScrollBar::handle:vertical {{ background: {handle}; min-height: 28px; border-radius: 3px; }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
    """


def style_scroll_area(area, theme):
    """Theme the scroll bar only. A style sheet on the scroll area itself would re-polish
    every card inside it on each theme switch, so its theme-independent rule is set once."""
    if area.styleSheet() != SCROLL_AREA_QSS:
        area.setStyleSheet(SCROLL_AREA_QSS)
    area.verticalScrollBar().setStyleSheet(scrollbar_qss(theme))
