"""Filters live in a drop-down under the header's funnel button."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import ui_window as ui

try:
    from test_sound import WindowCase
except ImportError:
    from tests.test_sound import WindowCase


class TestFilterPopup(WindowCase):
    def test_filters_are_not_in_the_main_layout(self):
        w = self.make_window()
        w.show()
        self.assertIn(w.filter_btn, w.header_buttons)
        for widget in (w.member_filter_combo, w.server_filter_combo, w.search_input, w.signals_only_btn):
            self.assertIs(widget.window(), w.filter_popup)
        self.assertFalse(w.filter_popup.isVisible())

    def test_button_toggles_popup_and_badge_follows_filters(self):
        w = self.make_window()
        w.show()
        w.toggle_filter_popup()
        self.assertTrue(w.filter_popup.isVisible())
        self.assertTrue(w.filter_btn.isChecked())
        self.assertFalse(w.filter_btn.badge)
        self.assertFalse(w.filter_reset_btn.isEnabled())
        w.signals_only_btn.setChecked(True)
        self.assertTrue(w.filter_btn.badge)
        self.assertTrue(w.filter_reset_btn.isEnabled())
        w.toggle_filter_popup()
        self.assertFalse(w.filter_popup.isVisible())
        self.assertFalse(w.filter_btn.isChecked())

    def test_reset_clears_everything(self):
        w = self.make_window()
        w.show()
        w.search_input.setText("SPX")
        w.signals_only_btn.setChecked(True)
        w.reset_filters()
        self.assertEqual(w.search_input.text(), "")
        self.assertFalse(w.signals_only_btn.isChecked())
        self.assertEqual((w.member_filter, w.server_filter), ("ALL", "ALL"))
        self.assertFalse(w.filter_btn.badge)

    def test_rapid_toggles_collapse_into_one_pass(self):
        w = self.make_window()
        w.show()
        calls = []
        w._filter_apply_timer.timeout.disconnect()
        w._filter_apply_timer.timeout.connect(lambda: calls.append(1))
        for _ in range(10):
            w.signals_only_btn.toggle()
        self.assertEqual(calls, [])                     # nothing ran per click
        self.assertTrue(w._filter_apply_timer.isActive())
        w._filter_apply_timer.timeout.emit()
        self.assertEqual(calls, [1])

    def test_popup_is_glass_not_plain_white(self):
        w = self.make_window()
        w.show()
        w.toggle_filter_popup()
        self.assertTrue(w.filter_popup.testAttribute(ui.Qt.WidgetAttribute.WA_TranslucentBackground))
        self.assertEqual(w.filter_popup.theme, w.theme)
        self.assertIn("border-radius: 12px", w.search_input.styleSheet())
        self.assertIn("border-radius: 12px", w.filter_reset_btn.styleSheet())

    def test_logo_follows_font_scale_within_bounds(self):
        w = self.make_window()
        w.show()
        base = w.header_icon.width()
        for _ in range(3):
            w.step_font_scale(+1)
        grown = w.header_icon.width()
        self.assertGreater(grown, base)
        self.assertLessEqual(grown, w.header_icon.MAX_SIDE + 2)
        for _ in range(20):
            w.step_font_scale(-1)
        self.assertGreaterEqual(w.header_icon.width(), w.header_icon.MIN_SIDE + 2)
        self.assertLess(w.header_icon.width(), grown)


if __name__ == "__main__":
    unittest.main()
