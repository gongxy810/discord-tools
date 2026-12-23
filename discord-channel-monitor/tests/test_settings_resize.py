"""The Settings dialog can be resized and remembers its size."""
import unittest
from unittest.mock import patch

try:
    from window_case import WindowCase
except ImportError:
    from tests.window_case import WindowCase
import ui_window as ui
from PyQt6.QtCore import QPoint, Qt


class TestSettingsResize(WindowCase):
    def test_resizable_with_minimum_and_remembered_size(self):
        w = self.make_window(settings_width=700, settings_height=820)
        dlg = ui.SettingsDialog(w, w.config)
        self.addCleanup(dlg.close)
        self.assertEqual((dlg.width(), dlg.height()), (700, 820))
        self.assertEqual((dlg.minimumWidth(), dlg.minimumHeight()), ui.SETTINGS_MIN_SIZE)
        self.assertGreater(dlg.maximumWidth(), 2000)
        self.assertTrue(dlg.hasMouseTracking())
        # 8-direction hit zones + cursors, same logic as the main window
        dlg.resize(600, 700)
        self.assertEqual(dlg.resize_edges_at(QPoint(2, 2)), Qt.Edge.LeftEdge | Qt.Edge.TopEdge)
        self.assertEqual(dlg.resize_edges_at(QPoint(597, 350)), Qt.Edge.RightEdge)
        self.assertEqual(dlg.resize_edges_at(QPoint(300, 697)), Qt.Edge.BottomEdge)
        self.assertEqual(dlg.resize_edges_at(QPoint(300, 350)), Qt.Edge(0))
        dlg._update_resize_cursor(QPoint(597, 697))
        self.assertEqual(dlg.cursor().shape(), Qt.CursorShape.SizeFDiagCursor)
        # Manual fallback clamps to the minimum
        dlg.setGeometry(100, 100, 600, 700)
        with patch.object(dlg, "windowHandle", return_value=None):
            self.assertFalse(dlg.start_resize(Qt.Edge.RightEdge | Qt.Edge.BottomEdge, QPoint(700, 800)))
        geo = dlg.manual_resize_geometry(QPoint(0, 0))
        self.assertEqual((geo.width(), geo.height()), ui.SETTINGS_MIN_SIZE)
        # Size is saved by the main window whether the dialog was saved or cancelled.
        dlg.resize(640, 720)
        with patch.object(ui, "SettingsDialog", return_value=dlg), patch.object(dlg, "exec", return_value=False):
            w.show_settings()
        self.assertEqual((w.config["settings_width"], w.config["settings_height"]), (640, 720))
        self.assertEqual(self.saved[-1]["settings_width"], 640)

    def test_settings_size_helper(self):
        self.assertEqual(ui.settings_size_from_config({}), ui.SETTINGS_DEFAULT_SIZE)
        self.assertEqual(ui.settings_size_from_config({"settings_width": 10, "settings_height": 10}),
                         ui.SETTINGS_MIN_SIZE)


if __name__ == "__main__":
    unittest.main()
