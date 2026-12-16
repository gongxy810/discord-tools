"""Opaque themed tool tips everywhere + the header 一键静音 button."""
import os
import re
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, QPoint
from PyQt6.QtGui import QColor, QHelpEvent
from PyQt6.QtWidgets import QApplication, QLabel, QToolTip, QWidget

import glass
import i18n
import ui_window as ui

try:
    from test_sound import WindowCase
except ImportError:                      # run as tests.test_tooltips_mute
    from tests.test_sound import WindowCase


class TestTooltipStyle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def tearDown(self):
        QToolTip.hideText()
        glass.apply_tooltip_theme("dark")

    def test_colours_are_opaque_hex_and_readable(self):
        self.assertEqual(glass.tooltip_colors("light"), {"background": "#FFFFFF", "border": "#CBD5E1", "text": "#0F172A"})
        self.assertEqual(glass.tooltip_colors("dark"), {"background": "#1E293B", "border": "#475569", "text": "#F8FAFC"})
        for theme in ("light", "dark"):
            self.assertTrue(all(v.startswith("#") and len(v) == 7 for v in glass.tooltip_colors(theme).values()))
        self.assertNotIn("rgba", glass.TOOLTIP_QSS)
        self.assertIn("border-radius: 6px; padding: 5px 10px;", glass.TOOLTIP_QSS)
        self.assertGreater(QColor("#F8FAFC").lightness(), 200)       # dark mode: light text

    def test_app_sheet_set_once_palette_follows_the_theme(self):
        glass.apply_tooltip_theme("light")
        self.assertEqual(self.app.styleSheet().count(glass.TOOLTIP_QSS), 1)
        role = QToolTip.palette().ColorRole
        self.assertEqual(QToolTip.palette().color(role.ToolTipBase).name(), "#ffffff")
        self.assertEqual(QToolTip.palette().color(role.Mid).name(), "#cbd5e1")
        with patch.object(self.app, "setStyleSheet") as app_sheet:   # switching never re-polishes the app
            glass.apply_tooltip_theme("dark")
        app_sheet.assert_not_called()
        self.assertEqual(QToolTip.palette().color(role.ToolTipText).name(), "#f8fafc")
        self.assertEqual(QToolTip.palette().color(role.ToolTipBase).name(), "#1e293b")

    def show_tip(self, widget):
        """What Qt sends on hover; returns the rendered tip's (edge, centre) colours."""
        pos = QPoint(2, 2)
        self.app.sendEvent(widget, QHelpEvent(QEvent.Type.ToolTip, pos, widget.mapToGlobal(pos)))
        self.app.processEvents()
        labels = [w for w in QApplication.topLevelWidgets() if w.metaObject().className() == "QTipLabel"]
        self.assertTrue(labels)
        image = labels[0].grab().toImage()
        return (QColor(image.pixel(image.width() // 2, image.height() - 3)).name(),
                QColor(image.pixel(image.width() - 4, image.height() // 2)).name())

    def test_tip_ignores_leaking_parent_styles(self):
        """Widget sheets like `background: rgba(...)` / `transparent` used to turn tips black."""
        host = QWidget()
        host.setStyleSheet("background: rgba(255, 255, 255, 0.06); color: #000000;")
        inner = QLabel("x", host)
        inner.setStyleSheet("background: transparent;")
        inner.setToolTip("hello")
        host.show()
        self.addCleanup(host.close)
        for theme in ("light", "dark", "light"):
            glass.apply_tooltip_theme(theme)
            background = glass.tooltip_colors(theme)["background"].lower()
            self.assertEqual(self.show_tip(inner), (background, background))

    def test_leaving_the_widget_hides_the_tip(self):
        host = QLabel("x")
        host.setToolTip("hello")
        host.show()
        self.addCleanup(host.close)
        glass.apply_tooltip_theme("dark")
        with patch.object(QToolTip, "hideText") as hide:
            self.show_tip(host)
            self.app.sendEvent(host, QEvent(QEvent.Type.Leave))
        hide.assert_called_once()

    def test_widget_without_tip_is_left_to_qt(self):
        plain = QLabel("x")
        with patch.object(QToolTip, "showText") as show:
            self.app.sendEvent(plain, QHelpEvent(QEvent.Type.ToolTip, QPoint(1, 1), QPoint(1, 1)))
        show.assert_not_called()


class TestWindowTooltipsAndMute(WindowCase):
    def test_window_theme_switch_restyles_tooltips(self):
        w = self.make_window(theme="light")
        role = QToolTip.palette().ColorRole
        self.assertEqual(QToolTip.palette().color(role.ToolTipBase).name(), "#ffffff")
        w.toggle_theme()
        self.assertEqual(QToolTip.palette().color(role.ToolTipBase).name(), "#1e293b")

    def test_sound_button_sits_next_to_language_and_shows_state(self):
        w = self.make_window()
        self.assertIs(w.header_buttons[1], w.sound_btn)
        self.assertEqual(w.sound_btn.kind, "sound_on")
        self.assertFalse(w.sound_btn.isChecked())
        self.assertEqual(w.sound_btn.toolTip(), "点击静音")
        self.assertEqual(w.sound_btn.width(), ui.HEADER_BUTTON_SIZE)

    def test_click_mutes_saves_and_unmutes(self):
        w = self.make_window()
        w.sound_btn.click()
        self.assertFalse(w.config["sound_enabled"])
        self.assertFalse(self.saved[-1]["sound_enabled"])
        self.assertEqual(w.sound_btn.kind, "sound_off")
        self.assertTrue(w.sound_btn.isChecked())                   # tinted muted state
        self.assertEqual(w.sound_btn.toolTip(), "点击开启提示音")
        w.handle_incoming_signal(self.msg(1))
        self.backend.play.assert_not_called()                      # really muted
        w.sound_btn.click()
        self.assertTrue(self.saved[-1]["sound_enabled"])
        self.assertEqual(w.sound_btn.kind, "sound_on")
        w.handle_incoming_signal(self.msg(2))
        self.backend.play.assert_called_once()

    def test_starts_muted_from_config(self):
        w = self.make_window(sound_enabled=False)
        self.assertEqual(w.sound_btn.kind, "sound_off")
        self.assertTrue(w.sound_btn.isChecked())

    def test_header_button_updates_open_settings_checkbox(self):
        w = self.make_window()
        seen = []

        def run_dialog(dlg):
            self.assertTrue(dlg.sound_enable_check.isChecked())
            w.sound_btn.click()                                     # mute while the dialog is open
            seen.append(dlg.sound_enable_check.isChecked())
            return 0                                                # Cancel
        with patch.object(ui.SettingsDialog, "exec", run_dialog), \
                patch.object(ui.SettingsDialog, "center_on_screen"):
            w.show_settings()
        self.assertEqual(seen, [False])
        self.assertFalse(w.config["sound_enabled"])

    def test_settings_checkbox_updates_header_button(self):
        w = self.make_window()

        def run_dialog(dlg):
            dlg.sound_enable_check.setChecked(False)
            return 1                                                # Save
        with patch.object(ui.SettingsDialog, "exec", run_dialog), \
                patch.object(ui.SettingsDialog, "center_on_screen"), \
                patch.object(ui.DiscordChannelMonitorWindow, "start_monitoring"):
            w.show_settings()
        self.assertFalse(w.config["sound_enabled"])
        self.assertEqual(w.sound_btn.kind, "sound_off")
        self.assertEqual(w.sound_btn.toolTip(), "点击开启提示音")

    def test_tooltip_text_in_three_languages(self):
        w = self.make_window()
        expected = {"en": ("Click to mute", "Click to turn alert sounds on"),
                    "fr": ("Cliquer pour couper le son", "Cliquer pour activer les sons d’alerte")}
        for code, (mute, unmute) in expected.items():
            w.set_ui_language(code)
            self.assertEqual(w.sound_btn.toolTip(), mute)
            w.set_sound_enabled(False)
            self.assertEqual(w.sound_btn.toolTip(), unmute)
            w.set_sound_enabled(True)

    def test_title_and_name_keep_their_room_with_eleven_buttons(self):
        w = self.make_window()
        w._connected = True
        w._self_user_ready({"id": "1", "username": "trader", "global_name": "Dennis Tape"})
        w.update_header_identity()
        w.resize(ui.MIN_WINDOW_WIDTH, ui.MIN_WINDOW_HEIGHT)
        w.show()
        self.app.processEvents()
        self.assertEqual(len(w.header_buttons), 12)
        self.assertEqual(w.title_lbl.elided_text(), "Dennis Tape")
        self.assertGreaterEqual(w.header_buttons[0].geometry().left(), w.title_lbl.geometry().right())


class TestI18n(unittest.TestCase):
    def test_keys_consistent(self):
        zh = set(i18n.STRINGS["zh"])
        self.assertEqual(set(i18n.STRINGS["en"]), zh)
        self.assertEqual(set(i18n.STRINGS["fr"]), zh)
        for key in ("tip.sound_mute", "tip.sound_unmute"):
            for lang in ("zh", "en", "fr"):
                self.assertTrue(i18n.STRINGS[lang][key].strip())


if __name__ == "__main__":
    unittest.main()
