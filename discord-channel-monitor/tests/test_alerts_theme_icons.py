import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

import glass
import ui_window as ui
from alert_parser import AlertBook, format_gain, parse_entry, parse_reply_gain, parse_update

ROOT = Path(__file__).resolve().parent.parent


class TestAlertParser(unittest.TestCase):
    def test_bto_entry_with_ticker_and_expiry(self):
        e = parse_entry("BTO $QQQ 720p 10/19 @0.70")
        self.assertEqual((e["ticker"], e["strike"], e["right"], e["expiry"], e["entry"]),
                         ("QQQ", "720", "P", "10/19", 0.70))

    def test_lotto_entry_in_cents_and_plain_strike(self):
        self.assertEqual(parse_entry("Lotto 715P @ 50")["entry"], 0.50)
        e = parse_entry("715C @ 0.50")
        self.assertEqual((e["ticker"], e["strike"], e["right"], e["entry"]), ("", "715", "C", 0.50))

    def test_update_line(self):
        u = parse_update("$QQQ @1.23 from 0.70 | +75%")
        self.assertEqual((u["ticker"], u["price"], u["entry"], u["gain"]), ("QQQ", 1.23, 0.70, 75.0))
        self.assertAlmostEqual(parse_update("$QQQ @1.40 from 0.70")["gain"], 100.0)

    def test_reply_gain_and_noise(self):
        self.assertEqual(parse_reply_gain("256% 2 baggs"), {"gain": 256.0, "note": "2 baggs"})
        self.assertIsNone(parse_entry("good morning everyone"))
        self.assertIsNone(parse_update("QQQ looks weak"))
        self.assertEqual(format_gain(100.0), "+100%")

    def test_updates_edit_in_place_without_duplicates(self):
        book = AlertBook()
        alert, kind = book.ingest({"id": "1", "channel_id": "9", "content": "BTO $QQQ 720p 10/19 @0.70"})
        self.assertEqual((kind, alert.label, alert.entry_text), ("created", "$QQQ 720P", "@0.70"))
        for i, line in enumerate(["$QQQ @0.92 from 0.70 | +31%", "$QQQ @1.23 from 0.70 | +75%",
                                  "$QQQ @1.40 from 0.70 | +100%"], start=2):
            _a, kind = book.ingest({"id": str(i), "channel_id": "9", "content": line})
            self.assertEqual(kind, "updated")
        self.assertEqual(len(book), 1)
        self.assertEqual(book.alerts[0].gain_text, "+100%")
        # Same update replayed (reconnect / history) is ignored; other channels do not match.
        self.assertEqual(book.ingest({"id": "4", "channel_id": "9", "content": "$QQQ @1.40 from 0.70 | +100%"}), (None, ""))
        self.assertEqual(book.ingest({"id": "5", "channel_id": "8", "content": "$QQQ @1.40 from 0.70"}), (None, ""))

    def test_reply_updates_by_referenced_message(self):
        book = AlertBook()
        book.ingest({"id": "10", "channel_id": "9", "content": "Lotto 715P @ 50"})
        for i, text in enumerate(["34%", "84%", "256% 2 baggs"], start=11):
            alert, kind = book.ingest({"id": str(i), "channel_id": "9", "content": text,
                                       "referenced_message": {"id": "10", "content": "Lotto 715P @ 50"}})
            self.assertEqual(kind, "updated")
        self.assertEqual(len(book), 1)
        self.assertEqual((alert.label, alert.entry_text, alert.gain_text, alert.note),
                         ("715P", "@0.50", "+256%", "2 baggs"))

    def test_reply_to_unseen_entry_creates_it(self):
        book = AlertBook()
        alert, kind = book.ingest({"id": "21", "channel_id": "9", "content": "84%",
                                   "referenced_message": {"id": "20", "content": "715C @ 0.50"}})
        self.assertEqual((kind, alert.alert_id, alert.gain_text), ("updated", "20", "+84%"))


class TestIconCropping(unittest.TestCase):
    def setUp(self):
        try:
            import PIL  # noqa: F401
        except ImportError:
            self.skipTest("Pillow not installed")
        if not any((ROOT / "assets" / "raw_icons").glob("sheet1.*")):
            self.skipTest("raw icon sheets missing")

    def test_crops_eight_transparent_rounded_icons(self):
        sys.path.insert(0, str(ROOT / "tools"))
        self.addCleanup(sys.path.remove, str(ROOT / "tools"))
        import crop_icons
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            written = crop_icons.crop_all(Path(tmp))
            self.assertEqual(len(written), 8)
            thumbs = set()
            for png in written:
                with Image.open(png) as im:
                    self.assertEqual((im.size, im.mode), ((256, 256), "RGBA"))
                    self.assertEqual(im.getpixel((0, 0))[3], 0)          # transparent rounded corner
                    self.assertEqual(im.getpixel((128, 128))[3], 255)    # opaque tile
                    self.assertEqual(im.getpixel((128, 4))[3], 255)      # edge reaches the border
                    thumbs.add(im.convert("RGB").resize((8, 8)).tobytes())
                with Image.open(png.with_suffix(".ico")) as ico:
                    self.assertTrue({(16, 16), (32, 32), (48, 48), (256, 256)} <= set(ico.info["sizes"]))
            # Tiles differ from each other (no duplicate / empty crops).
            self.assertEqual(len(thumbs), 8)

    def test_repo_icons_exist_for_every_choice(self):
        for key in glass.ICON_CHOICES:
            png, ico = glass.icon_files(key)
            self.assertTrue(os.path.exists(png) and os.path.exists(ico), key)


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
