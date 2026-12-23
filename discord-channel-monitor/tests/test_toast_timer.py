"""How long ordinary pop-ups stay."""
import unittest

try:
    from window_case import WindowCase
except ImportError:
    from tests.window_case import WindowCase
import ui_window as ui
from PyQt6.QtWidgets import QApplication


class TestToastDuration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_duration_helper(self):
        self.assertEqual(ui.toast_duration_ms({}), 3 * 60_000)              # default 3 minutes
        self.assertEqual(ui.toast_duration_ms({"toast_duration": 1}), 60_000)
        self.assertEqual(ui.toast_duration_ms({"toast_duration": 0}), 0)    # 一直常驻
        self.assertEqual(ui.toast_duration_ms({"toast_duration": "x"}), 3 * 60_000)


class TestToastTimer(WindowCase):
    def test_new_message_restarts_countdown_and_persistent_mode(self):
        w = self.make_window(toast_duration=5, active_hours_enabled=False)
        w.show_toast_popup({"content": "a", "author_name": "x", "channel_name": "c"}, "")
        first = w._active_toast
        self.assertTrue(first.hide_timer.isActive())
        self.assertEqual(first.hide_timer.interval(), 5 * 60_000)
        w.show_toast_popup({"content": "b", "author_name": "x", "channel_name": "c"}, "")
        second = w._active_toast
        self.assertIsNot(first, second)
        self.assertTrue(second.hide_timer.isActive())
        self.assertGreater(second.hide_timer.remainingTime(), 5 * 60_000 - 2000)   # fresh countdown
        second.hide_timer.timeout.emit()
        self.assertFalse(second.isVisible())
        w.config["toast_duration"] = 0
        w.show_toast_popup({"content": "c", "author_name": "x", "channel_name": "c"}, "")
        self.assertFalse(w._active_toast.hide_timer.isActive())
        self.addCleanup(w._active_toast.close)

    def test_settings_duration_choices(self):
        w = self.make_window()
        dlg = ui.SettingsDialog(w, w.config)
        self.addCleanup(dlg.close)
        items = [dlg.toast_duration_combo.itemText(i) for i in range(dlg.toast_duration_combo.count())]
        self.assertEqual(items, ["1 分钟", "3 分钟（默认）", "5 分钟", "15 分钟", "一直常驻", "自定义（分钟）"])
        self.assertEqual(dlg.toast_duration_combo.currentData(), 3)
        self.assertTrue(dlg.toast_custom_spin.isHidden())
        dlg.toast_duration_combo.setCurrentIndex(dlg.toast_duration_combo.findData("custom"))
        self.assertFalse(dlg.toast_custom_spin.isHidden())
        dlg.toast_custom_spin.setValue(30)
        self.assertEqual(dlg.get_settings()["toast_duration"], 30)
        dlg.toast_duration_combo.setCurrentIndex(dlg.toast_duration_combo.findData(0))
        self.assertEqual(dlg.get_settings()["toast_duration"], 0)
        # A saved custom value re-opens as "自定义" with the number filled in.
        dlg2 = ui.SettingsDialog(w, dict(w.config, toast_duration=10))
        self.addCleanup(dlg2.close)
        self.assertEqual(dlg2.toast_duration_combo.currentData(), "custom")
        self.assertEqual(dlg2.toast_custom_spin.value(), 10)


if __name__ == "__main__":
    unittest.main()
