"""Filters live in a drop-down under the header's funnel button."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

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


if __name__ == "__main__":
    unittest.main()
