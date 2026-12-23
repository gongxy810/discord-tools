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


class TestToastsLeaveRoomForThePanel(MessageWindowCase):
    """The edge tab's pop-ups sit where the panel opens: they must move when it does."""
    def check(self, edge):
        w = self.window(fixed_expanded=False, auto_hide=True, dock_edge=edge, window_width=400)
        w.show()
        w.collapse_panel()
        self.assertTrue(w._compact)
        for i, persistent in enumerate((True, True, False)):
            w.show_toast_popup({"author_name": "A", "content": "hi", "channel_id": str(i)}, "10:00",
                               force=True, persistent=persistent)
        beside_tab = [t.target_pos.x() for t in w.toast_stack()]
        self.assertEqual(len(beside_tab), 3)
        with mock.patch.object(w, "isActiveWindow", return_value=False):   # Windows may refuse the focus
            w.expand_panel()
        self.assertFalse(w._compact)
        for t in w.toast_stack():
            self.assertFalse(ui.QRect(t.target_pos, t.size()).intersects(w.frameGeometry()))
        w._pinned = False
        w.collapse_panel()
        self.assertEqual([t.target_pos.x() for t in w.toast_stack()], beside_tab)

    def test_right_edge(self):
        self.check("right")

    def test_left_edge(self):
        self.check("left")


if __name__ == "__main__":
    unittest.main()
