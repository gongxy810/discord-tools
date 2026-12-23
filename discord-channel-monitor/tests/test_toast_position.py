"""Pop-ups stay on top and dock beside the main panel."""
import unittest
from unittest import mock

try:
    from window_case import MessageWindowCase
except ImportError:
    from tests.window_case import MessageWindowCase
import ui_window as ui


class TestToastsStayOnTop(MessageWindowCase):
    def test_toast_flags_and_reraise_on_activation(self):
        from PyQt6.QtCore import Qt
        w = self.window()
        toast = ui.MessageToast(w, {"author": "A", "content": "hi", "channel_id": "1"}, "10:00", persistent=True)
        flags = toast.windowFlags()
        for f in (Qt.WindowType.WindowStaysOnTopHint, Qt.WindowType.Tool, Qt.WindowType.WindowDoesNotAcceptFocus):
            self.assertTrue(flags & f)
        w._favorite_toasts["1"] = toast
        toast.show()
        self.addCleanup(toast.close)
        with mock.patch.object(toast, "raise_") as raised:
            w.raise_toasts()
        raised.assert_called_once()


class TestToastColumn(unittest.TestCase):
    A = ui.QRect(0, 0, 1920, 1040)

    def test_left_first_with_gap(self):
        x, w = ui.toast_column(ui.QRect(1000, 50, 470, 800), self.A, 372)
        self.assertEqual((x, w), (1000 - 10 - 372, 372))

    def test_right_when_left_has_no_room(self):
        x, w = ui.toast_column(ui.QRect(100, 50, 470, 800), self.A, 372)
        self.assertEqual((x, w), (100 + 470 + 10, 372))

    def test_squeezed_inside_screen(self):
        small = ui.QRect(0, 0, 700, 800)
        x, w = ui.toast_column(ui.QRect(150, 0, 400, 800), small, 372)
        self.assertGreaterEqual(x, 0)
        self.assertLessEqual(x + w, 700)
        self.assertGreaterEqual(w, ui.TOAST_MIN_WIDTH)
        self.assertLess(w, 372)


if __name__ == "__main__":
    unittest.main()
