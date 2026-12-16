import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import struct
import unittest

from PyQt6.QtWidgets import QApplication

import glass


class TestGlassAssetsAndWidgets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_icon_assets_exist_with_all_ico_sizes(self):
        for name in ("app_icon.svg", "app_icon.png", "app_icon.ico"):
            self.assertTrue(os.path.exists(os.path.join(glass.ASSETS_DIR, name)), name)
        with open(glass.ICON_ICO, "rb") as f:
            data = f.read()
        _, kind, count = struct.unpack("<HHH", data[:6])
        sizes = sorted((data[6 + 16 * i] or 256) for i in range(count))
        self.assertEqual((kind, sizes), (1, [16, 32, 48, 64, 128, 256]))
        self.assertFalse(glass.app_icon().isNull())

    def test_edge_tab_badge_fits_and_reports_state(self):
        tab = glass.EdgeTab()
        tab.configure("light", True, unread=0, connected=True)
        self.assertEqual(tab.badge_text(), "")            # no unread -> no badge
        tab.configure("dark", False, unread=250, connected=True, paused=True)
        self.assertEqual(tab.badge_text(), "99+")
        self.assertTrue(tab.paused)
        self.assertFalse(tab.grab().isNull())

    def test_icon_buttons_render_every_kind(self):
        for kind in glass.GlassIconButton.KINDS:
            for theme in ("dark", "light"):
                self.assertFalse(glass.GlassIconButton(kind, theme=theme).grab().isNull())


class TestNativeBlurFallback(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_offscreen_degrades_silently_and_keeps_painted_radius(self):
        import win_glass
        from PyQt6.QtWidgets import QWidget
        w = QWidget()
        self.assertFalse(win_glass.apply(w, "dark"))
        self.assertFalse(win_glass.is_blurred(w))
        self.assertEqual(win_glass.outer_radius(w, 20.0), 20.0)
        win_glass.set_moving(w, True)   # no-op, no error
        w.setProperty(win_glass.PROPERTY, True)
        self.assertEqual(win_glass.outer_radius(w, 20.0), 20.0)   # any radius: no native clip


if __name__ == "__main__":
    unittest.main()
