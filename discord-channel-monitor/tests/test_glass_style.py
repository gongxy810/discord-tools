"""One flat see-through glass language for light and dark, and a cheap theme switch."""
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, QPoint, QPointF, QRectF
from PyQt6.QtGui import QColor, QEnterEvent, QImage, QPainter, QRegion
from PyQt6.QtWidgets import QApplication, QWidget

import glass
import wallpaper
import win_glass
import ui_window as ui

try:
    from test_sound import WindowCase
except ImportError:
    from tests.test_sound import WindowCase

THEMES = ("dark", "light")


def render(paint, w=120, h=80, under=QColor(128, 128, 128)):
    image = QImage(w, h, QImage.Format.Format_ARGB32)
    image.fill(under)
    painter = QPainter(image)
    try:
        paint(painter, QRectF(0.5, 0.5, w - 1, h - 1))
    finally:
        painter.end()
    return image


def px(image, x, y):
    return QColor(image.pixel(x, y))


class TestWindowTint(unittest.TestCase):
    def test_tint_over_the_wallpaper(self):
        for theme in THEMES:
            fill = glass.GLASS_LAYERS[theme]["window_fill"]
            self.assertLessEqual(fill[True].alphaF(), 0.10, theme)      # the wallpaper's colours show through
            self.assertGreaterEqual(fill[False].alphaF(), 0.95, theme)  # nothing to show: solid

    def test_text_is_readable_on_any_wallpaper(self):
        def luminance(rgb):
            parts = [v / 255 / 12.92 if v <= 10 else ((v / 255 + 0.055) / 1.055) ** 2.4 for v in rgb]
            return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]

        for theme, worst in (("dark", 255), ("light", 0)):       # white behind white text, black behind black
            image = QImage(12, 12, QImage.Format.Format_RGB32)
            image.fill(QColor(worst, worst, worst))
            behind = px(wallpaper.soften(image, theme), 6, 6).red()
            fill = glass.GLASS_LAYERS[theme]["window_fill"][True]
            alpha = fill.alphaF()
            glass_rgb = [behind * (1 - alpha) + c * alpha for c in fill.getRgb()[:3]]
            text = luminance(QColor(glass.pal(theme)["text"]).getRgb()[:3])
            low, high = sorted((luminance(glass_rgb), text))
            self.assertGreaterEqual((high + 0.05) / (low + 0.05), 4.5, theme)

    def test_no_wallpaper_glass_offscreen(self):
        app = QApplication.instance() or QApplication([])  # noqa: F841 - keep a reference
        widget = QWidget()
        self.assertFalse(win_glass.apply(widget))
        self.assertFalse(win_glass.is_floating(widget))


class TestWallpaperSoftening(unittest.TestCase):
    def test_blur_and_theme_brightness(self):
        image = QImage(40, 20, QImage.Format.Format_RGB32)
        image.fill(QColor(0, 0, 0))
        for x in range(20, 40):
            for y in range(20):
                image.setPixelColor(x, y, QColor(255, 255, 255))
        dark, light = wallpaper.soften(image, "dark"), wallpaper.soften(image, "light")
        self.assertTrue(0 < px(dark, 20, 10).red() < px(dark, 39, 10).red())   # the hard edge is soft
        self.assertLessEqual(px(dark, 39, 10).red(), 190)                        # white text stays readable
        self.assertGreaterEqual(px(light, 0, 10).red(), 90)                     # dark text stays readable

    def test_light_keeps_the_wallpapers_own_brightness(self):
        for value in (150, 180, 210, 240):                      # only darker parts are lifted
            image = QImage(12, 12, QImage.Format.Format_RGB32)
            image.fill(QColor(value, value, value))
            shown = px(wallpaper.soften(image, "light"), 6, 6).red()
            self.assertLessEqual(abs(shown - value), 8, value)

    def test_sharp_layer_keeps_edges_and_stays_opaque(self):
        image = QImage(40, 20, QImage.Format.Format_RGB32)
        image.fill(QColor(20, 20, 20))
        for y in range(20):
            for x in range(20, 40):
                image.setPixelColor(x, y, QColor(255, 255, 255))
        for theme in THEMES:
            sharp = wallpaper.soften(image, theme, blur=False)
            self.assertEqual(px(sharp, 0, 10).name(), px(sharp, 19, 10).name(), theme)     # no blur at the edge
            self.assertEqual(px(sharp, 20, 10).name(), px(sharp, 39, 10).name(), theme)
            bits = sharp.constBits()
            bits.setsize(sharp.sizeInBytes())
            self.assertEqual(bytes(bits)[3::4], b"\xff" * 800, theme)

    def test_placement_fills_the_monitor(self):
        source = QImage(64, 64, QImage.Format.Format_RGB32)
        source.fill(QColor(200, 0, 0))
        monitor = (0, 0, 1920, 1080)
        filled = wallpaper.compose(source, "fill", (0, 0, 255), monitor, monitor)
        fitted = wallpaper.compose(source, "fit", (0, 0, 255), monitor, monitor)
        self.assertEqual(px(filled, 2, 45).red(), 200)
        self.assertEqual(px(fitted, 2, 45).blue(), 255)                          # side bars


class TestSameStructure(unittest.TestCase):
    def test_layers_have_identical_structure(self):
        self.assertEqual(set(glass.GLASS_LAYERS["dark"]), set(glass.GLASS_LAYERS["light"]))
        self.assertEqual(set(glass.PALETTE["dark"]), set(glass.PALETTE["light"]))
        self.assertEqual((glass.RADIUS, glass.INNER_RADIUS), (20.0, 14.0))
        for key in ("glass_top", "glass_bottom", "rim", "rim_top", "outline", "control_rim"):
            for theme in THEMES:
                self.assertNotIn(key, glass.pal(theme))                # no 3D gradient / top-highlight leftovers
        for name in ("BLURRED_FILL_SCALE", "LIGHT_BLURRED_FILL_SCALE", "paint_acrylic", "tooltip_qss"):
            self.assertFalse(hasattr(glass, name), name)

    def test_qss_is_flat_and_12px_in_both_themes(self):
        for theme in THEMES:
            for qss in (glass.combo_qss(theme), glass.capsule_button_qss(theme),
                        glass.capsule_button_qss(theme, primary=True), glass.dialog_qss(theme)):
                self.assertNotIn("qlineargradient", qss)
                self.assertNotIn("border-top:", qss)                     # no brighter top edge
                self.assertIn("border-radius: 12px", qss)
                self.assertNotIn("border: 2px", qss)

    def test_dark_values(self):
        p = glass.pal("dark")
        self.assertEqual((p["control"], p["control_hover"], p["control_border"]),
                         ("rgba(255, 255, 255, 0.05)", "rgba(255, 255, 255, 0.11)", "rgba(255, 255, 255, 0.09)"))
        self.assertEqual((p["text"], p["muted"]), ("#F1F5F9", "#CBD5E1"))


class TestFlatPainting(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_window_layer_flat_with_1px_hairline_in_both_themes(self):
        for theme in THEMES:
            image = render(lambda p, r: glass.paint_glass(p, r, 12, theme))
            top, middle, bottom = px(image, 60, 6), px(image, 60, 40), px(image, 60, 74)
            self.assertEqual(top.name(), middle.name(), theme)          # no sheen / gradient
            self.assertEqual(middle.name(), bottom.name(), theme)
            self.assertNotEqual(px(image, 60, 0).name(), middle.name())  # 1px edge
            self.assertEqual(px(image, 60, 1).name(), middle.name())     # ... and only 1px
        dark = px(render(lambda p, r: glass.paint_glass(p, r, 12, "dark")), 60, 40)
        light = px(render(lambda p, r: glass.paint_glass(p, r, 12, "light")), 60, 40)
        self.assertLess(dark.lightness(), 40)                            # same glass, night ...
        self.assertGreater(light.lightness(), 220)                       # ... and day

    def test_blurred_window_layer_is_see_through(self):
        for theme in THEMES:
            image = render(lambda p, r: glass.paint_glass(p, r, 12, theme, blurred=True))
            self.assertLess(abs(px(image, 60, 40).lightness() - 128), 75, theme)

    def test_cards_hover_and_tint_in_both_themes(self):
        rose = QColor("#F43F5E")
        for theme in THEMES:
            under = QColor(16, 20, 30) if theme == "dark" else QColor(240, 243, 248)
            card = px(render(lambda p, r: glass.paint_glass(p, r, 12, theme, surface="card"), under=under), 60, 40)
            hover = px(render(lambda p, r: glass.paint_glass(p, r, 12, theme, surface="card", hover=True),
                              under=under), 60, 40)
            self.assertGreater(hover.lightness(), card.lightness(), theme)
            tinted = render(lambda p, r: glass.paint_glass(p, r, 12, theme, tint=rose, surface="card"), under=under)
            fill, edge = px(tinted, 60, 40), px(tinted, 60, 0)
            self.assertGreater(fill.red(), fill.blue(), theme)          # coloured glass
            self.assertGreater(abs(edge.green() - fill.green()), 10, theme)   # clear 1px coloured border

    def test_icon_button_same_structure(self):
        for theme, under in (("dark", QColor(16, 20, 30)), ("light", QColor(240, 243, 248))):
            btn = glass.GlassIconButton("minimize", theme=theme, size=26)
            image = QImage(26, 26, QImage.Format.Format_ARGB32)
            image.fill(under)
            btn.render(image, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
            bg = px(image, 13, 7)
            self.assertLess(abs(bg.lightness() - under.lightness()), 30, theme)   # faint glass, not a 3D bead


class TestCards(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_card_radius_and_hover(self):
        card = ui.DiscordMessageCard({"id": "1", "channel_id": "2", "content": "hi",
                                      "timestamp": "2026-12-10T15:00:00+00:00", "author": {"username": "x"}})
        self.addCleanup(card.deleteLater)
        self.assertEqual(card.radius, 20.0)
        QApplication.sendEvent(card, QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(5, 5)))
        self.assertTrue(card.hovered)
        QApplication.sendEvent(card, QEvent(QEvent.Type.Leave))
        self.assertFalse(card.hovered)
        for cls in (ui.SettingsDialog, ui.MessageToast):
            self.assertEqual(cls.RADIUS, 20.0)

    def test_signal_row_is_tinted_glass_in_both_themes(self):
        for theme, under in (("dark", QColor(16, 20, 30)), ("light", QColor(248, 250, 252))):
            row = ui.FavoriteMessageRow({"id": "1", "kind": "stop_out", "content": "out",
                                         "timestamp": "2026-12-10T15:00:00+00:00"}, theme=theme)
            self.addCleanup(row.deleteLater)
            row.resize(200, 50)
            image = QImage(200, 50, QImage.Format.Format_ARGB32)
            image.fill(under)
            row.render(image, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
            fill = px(image, 150, 25)
            self.assertGreater(fill.red(), fill.green(), theme)


class TestThemeSwitch(WindowCase):
    def fill(self, w, n=12):
        for i in range(n):
            w.handle_incoming_signal(self.msg(i))
        return w.signals_container.findChildren(ui.DiscordMessageCard)

    def test_switch_recolours_cards_without_rebuilding_them(self):
        w = self.make_window()
        cards = self.fill(w)
        self.assertEqual(len(cards), 12)
        inner = {id(c): (c.body_label, c.author_label, c.time_label) for c in cards}
        with patch.object(ui.DiscordMessageCard, "refresh_ui") as rebuild, \
                patch.object(ui.ThumbStrip, "__init__") as new_thumbs:
            w.toggle_theme()
        rebuild.assert_not_called()
        new_thumbs.assert_not_called()
        after = w.signals_container.findChildren(ui.DiscordMessageCard)
        self.assertEqual([id(c) for c in after], [id(c) for c in cards])      # same card objects
        for c in after:
            self.assertEqual((c.body_label, c.author_label, c.time_label), inner[id(c)])   # same labels
            self.assertEqual(c.theme, "light")
            self.assertIn(glass.pal("light")["text"], c.body_label.styleSheet())

    def test_switch_does_not_touch_the_application_style_sheet(self):
        w = self.make_window()
        app = QApplication.instance()
        with patch.object(app, "setStyleSheet") as app_sheet, \
                patch.object(ui.DiscordChannelMonitorWindow, "apply_theme_styles",
                             wraps=w.apply_theme_styles) as styles:
            w.toggle_theme()
            w.toggle_theme()
        app_sheet.assert_not_called()                                  # no app-wide re-polish
        self.assertEqual(styles.call_count, 2)                         # once per switch

    def test_scroll_area_sheet_is_theme_independent(self):
        w = self.make_window()
        self.fill(w, 3)
        before = w.scroll.styleSheet()
        with patch.object(w.scroll, "setStyleSheet") as area_sheet:
            w.toggle_theme()
        area_sheet.assert_not_called()                                 # would re-polish every card
        self.assertEqual(before, glass.SCROLL_AREA_QSS)
        self.assertIn("15, 23, 42", w.scroll.verticalScrollBar().styleSheet())   # light handle

    def test_updates_suspended_once_during_switch(self):
        w = self.make_window()
        calls = []
        original = w.setUpdatesEnabled
        with patch.object(w, "setUpdatesEnabled", side_effect=lambda v: (calls.append(v), original(v))):
            w.toggle_theme()
        self.assertEqual(calls, [False, True])
        self.assertTrue(w.updatesEnabled())

    def test_background_image_not_reloaded_on_switch(self):
        w = self.make_window()
        with patch.object(ui, "QPixmap", wraps=ui.QPixmap) as pixmap:
            w.card.set_background("", 55)
            w.toggle_theme()
        loaded = [c for c in pixmap.call_args_list if c.args and isinstance(c.args[0], str) and c.args[0]]
        self.assertEqual(loaded, [])      # blank placeholder pixmaps (width, height) are fine


if __name__ == "__main__":
    unittest.main()
