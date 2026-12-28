"""Theme, accent and icon changes reach every open window."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

import glass
import ui_window as ui


class TestThemeSync(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(glass.set_accent, glass.DEFAULT_ACCENT)
        self.addCleanup(glass.set_icon_choice, glass.DEFAULT_ICON)
        self.shortcuts = patch.object(ui, "update_shortcut_icons_async")
        self.shortcut_mock = self.shortcuts.start()
        self.addCleanup(self.shortcuts.stop)
        patches = [
            patch.object(ui, "HISTORY_DB_PATH", str(Path(self.tmp.name) / "history.sqlite3")),
            patch.object(ui, "NAMES_PATH", Path(self.tmp.name) / "names.json"),
            patch.object(ui, "load_config", return_value={
                "token": "offline-test", "channel_ids": "123", "alert_channel_ids": "555",
                "theme": "dark", "fixed_expanded": True}),
            patch.object(ui, "save_config"),
            patch.object(ui.AvatarDownloader, "get", return_value=None),
            patch.object(ui.DiscordChannelMonitorWindow, "bring_to_front"),
            # Never reach the real Discord API (or the shared request budget) from tests.
            patch.object(ui, "discord_json_fetcher", return_value=lambda path: None),
            # No real image downloads; image cache in the temp dir.
            patch.object(ui, "IMAGE_CACHE_DIR", Path(self.tmp.name) / "images"),
            patch.object(ui.ImageCache, "_http_get", staticmethod(lambda url: None)),
            patch.object(ui, "DiscordGatewayClient"),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.window = ui.DiscordChannelMonitorWindow()
        self.addCleanup(self.window.close)
        self.window._stop_monitoring()

    def test_toast_and_dialog_follow_theme_toggle(self):
        toast = ui.MessageToast(self.window, {"content": "hi", "author_name": "a", "channel_name": "c"})
        self.addCleanup(toast.close)
        dialog = ui.SettingsDialog(self.window, self.window.config)
        self.addCleanup(dialog.close)
        self.assertEqual((toast.theme, dialog.theme), ("dark", "dark"))
        self.window.toggle_theme()
        self.assertEqual(self.window.theme, "light")
        self.assertEqual((toast.theme, toast.card.theme, dialog.theme), ("light", "light", "light"))
        self.assertIn(glass.pal("light")["text"], toast.title_label.styleSheet())
        self.assertFalse(dialog.theme_check.isChecked())
        self.assertEqual(self.window.edge_label.theme, "light")
        self.window.toggle_theme()
        self.assertEqual((toast.theme, dialog.theme), ("dark", "dark"))

    def test_dialog_theme_checkbox_previews_live(self):
        dialog = ui.SettingsDialog(self.window, self.window.config)
        self.addCleanup(dialog.close)
        dialog.theme_check.setChecked(False)
        self.assertEqual(dialog.theme, "light")
        self.assertIn(glass.pal("light")["text"], dialog.styleSheet())

    def test_accent_preview_reverts_on_cancel_and_applies_on_save(self):
        dialog = ui.SettingsDialog(self.window, self.window.config)
        dialog.accent_combo.setCurrentIndex(dialog.accent_combo.findData("rose"))
        self.assertEqual(glass.accent_key(), "rose")
        self.assertIn(glass.ACCENTS["rose"][1], dialog.save_btn.styleSheet())
        dialog.reject()
        self.assertEqual(glass.accent_key(), "discord")
        self.window.config.update(accent="emerald", app_icon="02_radar")
        self.window.apply_appearance(icon_changed=True)
        self.assertEqual((glass.accent_key(), glass.icon_choice()), ("emerald", "02_radar"))
        self.assertTrue(glass.current_icon_ico().endswith("02_radar.ico"))
        self.shortcut_mock.assert_called_once_with(glass.current_icon_ico())

    def test_saved_opacity_applies_at_start_and_after_a_change(self):
        with patch.object(ui.DiscordChannelMonitorWindow, "setWindowOpacity") as opacity:
            self.window.config["opacity"] = 0.6
            self.window.apply_opacity()
            opacity.assert_called_once_with(0.6)
            opacity.reset_mock()
            other = ui.DiscordChannelMonitorWindow()
            self.addCleanup(other.close)
            opacity.assert_called_once_with(other.config.get("opacity", ui.DEFAULT_OPACITY))

    def test_background_image_and_overlay(self):
        from PyQt6.QtGui import QColor, QImage
        path = str(Path(self.tmp.name) / "bg.png")
        img = QImage(64, 32, QImage.Format.Format_RGB32)
        img.fill(QColor("#FF0000"))
        img.save(path)
        self.window.config.update(bg_image=path, bg_overlay=40)
        self.window.apply_appearance()
        self.assertFalse(self.window.card.background.isNull())
        self.assertEqual(self.window.card.overlay, 40)
        self.window.card.grab()   # paints without error
        self.window.config.update(bg_image="")
        self.window.apply_appearance()
        self.assertTrue(self.window.card.background.isNull())


if __name__ == "__main__":
    unittest.main()
