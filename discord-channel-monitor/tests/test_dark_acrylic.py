"""Dark mode = Windows 11 Acrylic: deep see-through tint, flat layers, hairline edges."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPoint, QRectF
from PyQt6.QtGui import QColor, QImage, QPainter, QRegion
from PyQt6.QtWidgets import QApplication, QWidget

import glass
import win_glass
import ui_window as ui


def render(paint, w=120, h=80, under=QColor(255, 255, 255)):
    """Paint onto an opaque background (white = worst case: a light desktop behind)."""
    image = QImage(w, h, QImage.Format.Format_ARGB32)
    image.fill(under)
    painter = QPainter(image)
    paint(painter, QRectF(0.5, 0.5, w - 1, h - 1))
    painter.end()
    return image


def px(image, x, y):
    return QColor(image.pixel(x, y))


class TestNativeTint(unittest.TestCase):
    def test_dark_tint_is_deep_blue_black_and_see_through(self):
        a, r, g, b = win_glass.TINTS["dark"]
        self.assertTrue(0.45 <= a / 255 <= 0.60, a / 255)
        self.assertEqual((r, g, b), (16, 20, 30))                     # #10141E
        self.assertEqual(win_glass.TINTS["light"], (0x70, 245, 248, 255))   # light unchanged

    def test_abgr_packing(self):
        self.assertEqual(win_glass._abgr("dark"), (0x8C << 24) | (30 << 16) | (20 << 8) | 16)


class TestDarkPalette(unittest.TestCase):
    def test_controls_are_faint_glass_with_hairlines(self):
        p = glass.pal("dark")
        self.assertEqual(p["control"], "rgba(255, 255, 255, 0.05)")
        self.assertEqual(p["control_hover"], "rgba(255, 255, 255, 0.11)")
        self.assertEqual(p["control_border"], "rgba(255, 255, 255, 0.09)")
        self.assertEqual(p["control_rim"], p["control_border"])        # no brighter top highlight
        self.assertEqual((p["text"], p["muted"]), ("#F1F5F9", "#CBD5E1"))
        self.assertEqual(p["glyph"].name(), "#f1f5f9")
        for old in ("glass_top", "glass_bottom", "rim", "rim_top", "outline"):
            self.assertNotIn(old, p)                                   # old dark gradient keys gone
            self.assertIn(old, glass.pal("light"))

    def test_filter_combo_uses_the_dark_glass(self):
        qss = glass.combo_qss("dark")
        self.assertIn("background: rgba(255, 255, 255, 0.05)", qss)
        self.assertIn("rgba(255, 255, 255, 0.11)", qss)
        self.assertIn("1px solid rgba(255, 255, 255, 0.09)", qss)


class TestAcrylicPainting(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_window_layer_is_flat_and_hairline_edged(self):
        image = render(lambda p, r: glass.paint_glass(p, r, 8, "dark", blurred=False))
        top, middle, bottom = px(image, 60, 6), px(image, 60, 40), px(image, 60, 74)
        self.assertEqual(top.name(), middle.name())                    # no gradient / sheen
        self.assertEqual(middle.name(), bottom.name())
        self.assertLess(middle.lightness(), 40)                        # dark even over white
        self.assertLess(middle.blue() - middle.red(), 25)              # cool blue-black, not grey
        self.assertGreater(middle.blue(), middle.red())
        self.assertNotEqual(px(image, 60, 0).name(), middle.name())    # 1px hairline at the edge

    def test_blurred_window_layer_is_see_through(self):
        image = render(lambda p, r: glass.paint_glass(p, r, 8, "dark", blurred=True))
        self.assertGreater(px(image, 60, 40).lightness(), 180)         # mostly the (white) backdrop shows
        self.assertEqual(glass.ACRYLIC_WINDOW_ALPHA, {True: 0.16, False: 0.94})

    def test_card_hover_and_tint(self):
        dark_under = QColor(16, 20, 30)
        card = px(render(lambda p, r: glass.paint_glass(p, r, 12, "dark", surface="card"), under=dark_under), 60, 40)
        hover = px(render(lambda p, r: glass.paint_glass(p, r, 12, "dark", surface="card", hover=True),
                          under=dark_under), 60, 40)
        self.assertGreater(hover.lightness(), card.lightness())        # brightens under the mouse
        self.assertLess(hover.lightness(), 50)                         # but stays restrained
        rose = QColor("#F43F5E")
        tinted = render(lambda p, r: glass.paint_glass(p, r, 12, "dark", tint=rose, tint_strength=1.0,
                                                       surface="card"), under=dark_under)
        fill, edge = px(tinted, 60, 40), px(tinted, 60, 0)
        self.assertGreater(fill.red(), fill.blue())                    # coloured dark glass
        self.assertLess(fill.red(), 80)                                # ~0.14, not a solid fill
        self.assertGreater(edge.red(), fill.red())                     # clear 1px coloured border
        self.assertEqual(glass.ACRYLIC_TINT_FILL, 0.14)

    def test_light_mode_keeps_its_frosted_gradient(self):
        image = render(lambda p, r: glass.paint_glass(p, r, 14, "light"), h=200, under=QColor(40, 40, 40))
        self.assertNotEqual(px(image, 60, 8).name(), px(image, 60, 190).name())   # sheen / gradient kept
        self.assertGreater(px(image, 60, 100).lightness(), 180)

    def test_icon_button_dark_glass(self):
        btn = glass.GlassIconButton("minimize", theme="dark", size=26)
        image = QImage(26, 26, QImage.Format.Format_ARGB32)
        image.fill(QColor(16, 20, 30))
        btn.render(image, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)   # no window fill
        centre_bg = px(image, 13, 7)                                  # inside the circle, off the glyph
        self.assertLess(centre_bg.lightness(), 40)                     # 5% white: barely lifted


class TestCards(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_card_radii_and_hover_state(self):
        card = ui.DiscordMessageCard({"id": "1", "channel_id": "2", "content": "hi",
                                      "timestamp": "2026-12-10T15:00:00+00:00", "author": {"username": "x"}})
        self.addCleanup(card.deleteLater)
        self.assertEqual(card.radius, 12.0)
        self.assertFalse(card.hovered)
        from PyQt6.QtCore import QEvent, QPointF
        from PyQt6.QtGui import QEnterEvent
        QApplication.sendEvent(card, QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(5, 5)))
        self.assertTrue(card.hovered)
        QApplication.sendEvent(card, QEvent(QEvent.Type.Leave))
        self.assertFalse(card.hovered)
        self.assertEqual(ui.GlassFrame().radius, 12.0)

    def test_signal_row_is_tinted_dark_glass(self):
        row = ui.FavoriteMessageRow({"id": "1", "kind": "stop_out", "content": "out",
                                     "timestamp": "2026-12-10T15:00:00+00:00"}, theme="dark")
        self.addCleanup(row.deleteLater)
        row.resize(200, 50)
        image = QImage(200, 50, QImage.Format.Format_ARGB32)
        image.fill(QColor(16, 20, 30))
        row.render(image, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
        fill = px(image, 150, 25)
        self.assertGreater(fill.red(), fill.green())                   # rose tint
        self.assertLess(fill.red(), 80)                                # see-through, not solid


if __name__ == "__main__":
    unittest.main()
