"""Active / quiet hours."""
import unittest
from datetime import datetime

from active_hours import ET, is_active, schedule_text, status_label, toasts_allowed


def et(h, m=0):
    return datetime(2026, 12, 10, h, m, tzinfo=ET)


class TestActiveHours(unittest.TestCase):
    CFG = {"active_hours_enabled": True, "active_start": "08:00", "active_end": "17:00", "quiet_hide_toast": True}

    def test_window_and_toasts(self):
        self.assertTrue(is_active(self.CFG, et(8)))
        self.assertTrue(is_active(self.CFG, et(16, 59)))
        self.assertFalse(is_active(self.CFG, et(17)))
        self.assertFalse(toasts_allowed(self.CFG, et(22)))
        self.assertTrue(toasts_allowed(dict(self.CFG, quiet_hide_toast=False), et(22)))
        self.assertEqual(status_label(self.CFG, et(9)), "监听中")
        self.assertEqual(status_label(self.CFG, et(23)), "静默监听")
        self.assertIn("休眠时段 08:00–17:00 ET", schedule_text(self.CFG, et(23)))

    def test_disabled_means_always_active_and_overnight_wraps(self):
        self.assertTrue(is_active(dict(self.CFG, active_hours_enabled=False), et(3)))
        night = dict(self.CFG, active_start="20:00", active_end="04:00")
        self.assertTrue(is_active(night, et(23)))
        self.assertTrue(is_active(night, et(2)))
        self.assertFalse(is_active(night, et(12)))


if __name__ == "__main__":
    unittest.main()
