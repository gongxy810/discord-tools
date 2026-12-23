"""Message text scale (A- / A+)."""
import unittest

import font_scale

try:
    from window_case import FAV, MessageWindowCase, msg
except ImportError:
    from tests.window_case import FAV, MessageWindowCase, msg
import ui_window as ui
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QLabel

LEFT = Qt.MouseButton.LeftButton


class TestScaleValue(unittest.TestCase):
    def tearDown(self):
        font_scale.set_scale(1.0)

    def test_normalize(self):
        for raw, want in ((1, 1.0), ("1.2", 1.2), (1.26, 1.3), (0.1, 0.8), (9, 1.6), (None, 1.0), ("x", 1.0),
                          (float("nan"), 1.0), (float("inf"), 1.6), ([], 1.0)):
            self.assertEqual(font_scale.normalize(raw), want, raw)

    def test_ten_percent_steps_cover_the_range(self):
        value, seen = font_scale.set_scale(0.8), []
        while value not in seen:
            seen.append(value)
            value = font_scale.set_scale(value + font_scale.STEP)
        self.assertEqual(seen, [0.8, 0.9, 1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6])


class TestScaleInWindow(MessageWindowCase):
    def px(self, label):
        label.ensurePolished()
        return label.font().pixelSize()

    def test_buttons_scale_messages_not_toolbar_and_save(self):
        w = self.window()
        w.resize(520, 760)
        w.handle_incoming_signal(msg(1, content="BTO SPX 7000c @ 2.10 " * 8))
        w.handle_incoming_signal(msg(2, channel=FAV))
        w.show()
        card, fav = self.cards(w)[0], w.favorites_section.cards[FAV]
        sizes = [b.size() for b in w.header_buttons]
        title = self.px(w.title_lbl)
        height, margin = card.sizeHint().height(), card.layout().contentsMargins().top()
        for _ in range(6):
            w.font_up_btn.click()
        self.assertEqual(w.config["font_scale"], 1.6)
        w.flush_config()
        self.assertLess(len(self.saved), 6)      # debounced: not one write per click
        self.assertEqual(self.saved[-1]["font_scale"], 1.6)
        self.assertEqual([self.px(x) for x in (card.body_label, card.where_label, card.time_label, card.author_label)],
                         [19, 16, 16, 19])
        self.assertEqual(self.px(fav.pin_bar.body), 21)
        self.assertEqual(w.filter_labels[0].font().pixelSize(), 19)      # 12px × 1.6, as in Settings
        self.assertGreater(card.sizeHint().height(), height)
        self.assertGreater(card.layout().contentsMargins().top(), margin)
        self.assertEqual([b.size() for b in w.header_buttons], sizes)
        self.assertEqual(self.px(w.title_lbl), title)
        self.assertFalse(w.font_up_btn.isEnabled())
        self.assertIn("160", w.font_down_btn.toolTip())
        w.font_down_btn.click()
        self.assertTrue(w.font_up_btn.isEnabled())
        self.assertEqual(w.config["font_scale"], 1.5)

    def test_saved_scale_is_restored_and_bad_values_are_ignored(self):
        w = self.window(font_scale=1.4)
        w.handle_incoming_signal(msg(1))
        self.assertEqual(self.px(self.cards(w)[0].body_label), 17)
        self.window(font_scale="broken")
        self.assertEqual(font_scale.scale(), 1.0)

    def test_nothing_is_cut_off_at_any_scale(self):
        w = self.window()
        w.resize(w.minimumWidth(), 760)
        w.handle_incoming_signal(msg(1, content="BTO SPX 7000c @ 2.10, stop below 1.60, small size " * 4))
        w.handle_incoming_signal(msg(2, channel=FAV, content="BTO SPX 7000c @ 2.10, stop below 1.60 " * 4))
        w.show()
        for value in (0.8, 1.0, 1.3, 1.6):
            font_scale.set_scale(value - 0.1 if value > 0.8 else 0.9)
            w.step_font_scale(1 if value > 0.8 else -1)
            for _ in range(5):
                QApplication.processEvents()
            self.assertLessEqual(self.cards(w)[0].width(), w.scroll.viewport().width())
            for label in w.signals_container.findChildren(QLabel) + w.favorites_section.findChildren(QLabel):
                if label.isVisible() and label.text() and not isinstance(label, ui.ImageThumb):
                    need = label.heightForWidth(label.width()) if label.wordWrap() else label.fontMetrics().height()
                    self.assertGreaterEqual(label.height(), need, (value, label.text()[:30]))


if __name__ == "__main__":
    unittest.main()
