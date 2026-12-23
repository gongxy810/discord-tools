"""The message list's scroll area: the mouse wheel glides, and long lists lay out quickly."""
from PyQt6.QtCore import QEasingCurve, QVariantAnimation, Qt
from PyQt6.QtWidgets import QApplication, QScrollArea, QWidget

DURATION_MS = 160


class ListContent(QWidget):
    """The widget holding a long list in a scroll area. Qt asks for its size hint on every
    change, and by default wraps the text of every row at the hint's width just to answer (then
    again at the real width): ~30 ms per new message for 300 cards. The scroll area only needs
    a rough hint; the real height still comes from heightForWidth()."""

    def sizeHint(self):
        layout = self.layout()
        return layout.sizeHint() if layout is not None else super().sizeHint()


class SmoothScrollArea(QScrollArea):
    """Same distance per wheel notch as Qt, spread over a few frames; further notches add up.
    Touchpads (fine steps), scroll-bar drags and programmatic jumps stay immediate."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._start = self._target = 0.0
        self._last = None                  # the value the animation set last
        self._glide = QVariantAnimation(self)
        self._glide.setStartValue(0.0)
        self._glide.setEndValue(1.0)
        self._glide.setDuration(DURATION_MS)
        self._glide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._glide.valueChanged.connect(self._step)

    def gliding(self) -> bool:
        return self._glide.state() == QVariantAnimation.State.Running

    def wheelEvent(self, event):
        delta, lines, bar = event.angleDelta().y(), QApplication.wheelScrollLines(), self.verticalScrollBar()
        if abs(delta) < 120 or lines < 1 or event.modifiers() != Qt.KeyboardModifier.NoModifier:
            self._glide.stop()
            super().wheelEvent(event)
            return
        distance = -delta / 120 * lines * bar.singleStep()
        now = bar.value()
        same_way = self.gliding() and (self._target - now) * distance > 0
        target = min(max((self._target if same_way else now) + distance, bar.minimum()), bar.maximum())
        if target == now:                  # already at the end: the parent may scroll instead
            self._glide.stop()
            super().wheelEvent(event)
            return
        self._glide.stop()
        self._start, self._target, self._last = float(now), float(target), now
        self._glide.start()
        event.accept()

    def _step(self, progress):
        bar = self.verticalScrollBar()
        if self._last is None:
            return
        if bar.value() != self._last:      # dragged or moved by something else: let it be
            self._last = None
            self._glide.stop()
            return
        bar.setValue(round(self._start + (self._target - self._start) * progress))
        self._last = bar.value()

    def shift(self, offset: int):
        """Content was added above: move along with it, also in the middle of a glide."""
        bar = self.verticalScrollBar()
        in_glide = self.gliding() and self._last == bar.value()
        bar.setValue(bar.value() + offset)
        if in_glide:
            self._start += offset
            self._target += offset
            self._last = bar.value()
