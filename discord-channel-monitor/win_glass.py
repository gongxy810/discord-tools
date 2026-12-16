"""Which windows are floating glass, and keeping their wallpaper backdrop current.

The backdrop itself is drawn by glass.paint_glass from wallpaper.py. Everything is a no-op
(returns False) off Windows or under QT_QPA_PLATFORM=offscreen.
"""
from PyQt6.QtCore import QEvent, QObject, QTimer
from PyQt6.QtWidgets import QApplication

import wallpaper

PROPERTY = "liquidGlassBlur"
CUSTOM_BACKGROUND = "customBackground"


class _Follower(QObject):
    """A moved or resized window shows another part of the wallpaper: repaint it."""

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Type.Move, QEvent.Type.Resize):
            obj.update()
        return False


_follower = None
_timer = None
_seen = None


def _check_wallpaper():
    global _seen
    current = wallpaper.signature()
    if current != _seen:
        _seen = current
        for widget in QApplication.topLevelWidgets():
            widget.update()


def apply(widget, theme="dark") -> bool:
    """Make `widget`'s window floating glass. False (silently) when there is no wallpaper."""
    global _follower, _timer, _seen
    if not wallpaper.supported() or not wallpaper.monitors():
        widget.setProperty(PROPERTY, False)
        return False
    if _follower is None:
        _follower = _Follower(QApplication.instance())
        _seen = wallpaper.signature()
        _timer = QTimer(QApplication.instance())     # slideshow / new wallpaper
        _timer.timeout.connect(_check_wallpaper)
        _timer.start(5000)
    widget.installEventFilter(_follower)
    widget.setProperty(PROPERTY, True)
    widget.update()
    return True


def set_moving(widget, moving: bool):
    widget.update()


def is_blurred(widget) -> bool:
    window = widget.window() if widget is not None else None
    return bool(window is not None and window.property(PROPERTY))


def is_floating(widget) -> bool:
    """Glass pills with see-through gaps: not when the user chose a background picture."""
    return is_blurred(widget) and not widget.window().property(CUSTOM_BACKGROUND)


def outer_radius(widget, default: float) -> float:
    return default
