"""Remember the last window position & size (remember_window_geometry)."""
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QRect
from PyQt6.QtGui import QGuiApplication

import i18n
import ui_window as ui

try:
    from test_sound import WindowCase
except ImportError:
    from tests.test_sound import WindowCase

PRIMARY = QRect(0, 0, 1920, 1040)              # available area of the main screen
SECOND = QRect(1920, 0, 2560, 1400)            # a monitor to the right


def centred(rect, area=PRIMARY):
    return abs(rect.center().x() - area.center().x()) <= 1 and abs(rect.center().y() - area.center().y()) <= 1


def geo(cfg, screens=(PRIMARY, SECOND)):
    return ui.initial_window_geometry(cfg, list(screens), PRIMARY)


class TestInitialGeometry(unittest.TestCase):
    def test_restores_saved_position_and_size(self):
        cfg = {"window_x": 2100, "window_y": 120, "window_width": 520, "window_height": 760}
        self.assertEqual(geo(cfg), QRect(2100, 120, 520, 760))

    def test_never_below_minimum_or_above_the_screen(self):
        g = geo({"window_x": 50, "window_y": 50, "window_width": 100, "window_height": 90})
        self.assertEqual((g.width(), g.height()), (ui.MIN_WINDOW_WIDTH, ui.MIN_WINDOW_HEIGHT))
        g = geo({"window_x": 0, "window_y": 0, "window_width": 5000, "window_height": 5000}, [PRIMARY])
        self.assertEqual((g.width(), g.height()), (1920, 1040))

    def test_unplugged_monitor_falls_back_to_primary_centre(self):
        cfg = {"window_x": 2100, "window_y": 120, "window_width": 520, "window_height": 760}
        g = geo(cfg, [PRIMARY])                                   # the right monitor is gone
        self.assertEqual((g.width(), g.height()), (520, 760))
        self.assertTrue(centred(g))
        self.assertTrue(PRIMARY.contains(g))

    def test_header_must_be_reachable(self):
        # only a sliver of the header on screen -> recentre; a reachable header -> keep
        self.assertTrue(centred(geo({"window_x": 1850, "window_y": 10, "window_width": 500}, [PRIMARY])))
        self.assertEqual(geo({"window_x": -300, "window_y": 10, "window_width": 500}, [PRIMARY]).x(), -300)
        self.assertTrue(centred(geo({"window_x": 100, "window_y": 1030, "window_width": 500}, [PRIMARY])))

    def test_switch_off_uses_default_size_centred(self):
        cfg = {"remember_window_geometry": False, "window_x": 2100, "window_y": 120,
               "window_width": 520, "window_height": 760}
        g = geo(cfg)
        self.assertEqual((g.width(), g.height()), ui.DEFAULT_WINDOW_SIZE)
        self.assertTrue(centred(g))

    def test_nothing_or_garbage_saved_centres(self):
        for cfg in ({}, {"window_x": "abc", "window_y": 5}, {"window_x": None, "window_y": None}):
            self.assertTrue(centred(geo(cfg)), cfg)

    def test_default_config_has_switch_on(self):
        with patch.object(ui.os.path, "exists", return_value=False):
            self.assertTrue(ui.load_config()["remember_window_geometry"])


class TestWindowGeometry(WindowCase):
    def screen_area(self):
        return QGuiApplication.primaryScreen().availableGeometry()

    def test_startup_restores_saved_geometry(self):
        area = self.screen_area()
        x, y = area.x() + 30, area.y() + 20
        w = self.make_window(window_x=x, window_y=y, window_width=500, window_height=620)
        self.assertEqual(w.geometry(), QRect(x, y, 500, 620))

    def test_startup_off_is_default_and_centred(self):
        area = self.screen_area()
        w = self.make_window(remember_window_geometry=False, window_x=area.x() + 30, window_y=area.y() + 20,
                             window_width=500, window_height=620)
        expected_w = min(ui.DEFAULT_WINDOW_SIZE[0], area.width())
        self.assertEqual(w.width(), max(ui.MIN_WINDOW_WIDTH, expected_w))
        self.assertLessEqual(abs(w.geometry().center().x() - area.center().x()), 1)

    def test_startup_off_screen_position_is_recentred(self):
        area = self.screen_area()
        w = self.make_window(window_x=area.right() + 3000, window_y=area.y() + 20)
        self.assertTrue(area.intersects(w.geometry()))
        self.assertLessEqual(abs(w.geometry().center().x() - area.center().x()), 1)

    def test_move_and_resize_are_saved_after_debounce(self):
        w = self.make_window()
        w.show()
        self.assertEqual(w._size_save_timer.interval(), 400)
        self.saved.clear()
        w.setGeometry(40, 50, 600, 700)
        self.app.processEvents()
        self.assertTrue(w._size_save_timer.isActive())
        self.assertEqual(self.saved, [])                          # not yet: debounced
        w._size_save_timer.timeout.emit()
        self.assertEqual({k: self.saved[-1][k] for k in ("window_x", "window_y", "window_width", "window_height")},
                         {"window_x": 40, "window_y": 50, "window_width": 600, "window_height": 700})
        count = len(self.saved)
        w._size_save_timer.timeout.emit()
        self.assertEqual(len(self.saved), count)                  # unchanged -> no rewrite

    def test_edge_tab_never_overwrites_the_panel_size(self):
        w = self.make_window(auto_hide=True)
        w.show()
        w.set_pinned(False)
        w.setGeometry(60, 70, 600, 640)
        w.save_window_geometry()
        w.collapse_panel()
        self.assertTrue(w._compact)
        self.assertEqual(w.width(), ui.EdgeTab.WIDTH)
        self.app.processEvents()
        w._size_save_timer.timeout.emit()
        self.assertFalse(w.save_window_geometry())
        w.close()                                                 # exiting while tucked in
        self.assertEqual((w.config["window_x"], w.config["window_y"],
                          w.config["window_width"], w.config["window_height"]), (60, 70, 600, 640))

    def test_minimised_is_not_saved(self):
        w = self.make_window()
        w.setGeometry(60, 70, 600, 640)
        w.save_window_geometry()
        w.setGeometry(0, 0, 160, 30)
        with patch.object(w, "isMinimized", return_value=True):
            self.assertFalse(w.save_window_geometry())
        self.assertEqual(w.config["window_width"], 600)

    def test_exit_saves_immediately(self):
        w = self.make_window()
        w.show()
        w.setGeometry(90, 80, 600, 610)
        self.saved.clear()
        w.close()
        self.assertEqual((self.saved[-1]["window_x"], self.saved[-1]["window_width"]), (90, 600))
        self.assertFalse(w._size_save_timer.isActive())

    def test_settings_checkbox(self):
        w = self.make_window(remember_window_geometry=False)
        dlg = self.dialog(w)
        self.assertFalse(dlg.remember_geometry_check.isChecked())
        self.assertEqual(dlg.remember_geometry_check.text(), "记住上一次的窗口位置与大小")
        dlg.remember_geometry_check.setChecked(True)
        self.assertTrue(dlg.get_settings()["remember_window_geometry"])
        w.set_ui_language("en")
        self.assertEqual(dlg.remember_geometry_check.text(), "Remember last window position & size")
        w.set_ui_language("fr")
        self.assertEqual(dlg.remember_geometry_check.text(),
                         "Mémoriser la dernière position et taille de la fenêtre")


class TestI18n(unittest.TestCase):
    def test_keys_consistent(self):
        zh = set(i18n.STRINGS["zh"])
        self.assertEqual(set(i18n.STRINGS["en"]), zh)
        self.assertEqual(set(i18n.STRINGS["fr"]), zh)
        for key in ("settings.remember_geometry", "settings.row.remember_geometry"):
            for lang in ("zh", "en", "fr"):
                self.assertTrue(i18n.STRINGS[lang][key].strip())


if __name__ == "__main__":
    unittest.main()
