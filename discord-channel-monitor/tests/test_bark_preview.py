"""Bark virtual preview: follows the unsaved form, matches a real push, sends nothing."""
import unittest
from unittest import mock

import requests

import bark_notifier as bark
import bark_preview
from glass import ICON_CHOICES

try:
    from test_signals_toast_settings import WindowCase
except ImportError:
    from tests.test_signals_toast_settings import WindowCase
import ui_window as ui


class TestBarkPreview(WindowCase):
    def setUp(self):
        for target in ("get", "post", "request"):
            patcher = mock.patch.object(requests, target, side_effect=AssertionError("network"))
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(requests.Session, "request", side_effect=AssertionError("network"))
        self.session_request = patcher.start()
        self.addCleanup(patcher.stop)
        ui.set_language("en")
        self.addCleanup(ui.set_language, "zh")

    def dialog(self, **cfg):
        cfg.setdefault("language", "en")
        self.window = self.make_window(**cfg)
        self.window.bark.push = mock.Mock()
        dialog = ui.SettingsDialog(self.window, self.window.config)
        self.addCleanup(dialog.close)
        return dialog

    def pick(self, dialog, key):
        combo = dialog.bark_preview.scenario_combo
        combo.setCurrentIndex(combo.findData(key))
        return dialog.bark_preview

    def test_every_scenario_renders_without_key_or_network(self):
        dialog = self.dialog()                                   # Bark off, no device key
        expected = {
            "fav_message": ("⭐ #alpha-options · New message", "global"),
            "fav_entry": ("⭐ #alpha-options · ENTRY", "global"),
            "member_entry": ("👤 Maya · ENTRY · #general-chat", "server"),
            "member_trim": ("👤 Sam · TRIM · #swing-ideas", "global"),
            "member_stop": ("👤 Sam · STOP OUT · #swing-ideas", "global"),
            "member_keyword": ("👤 Maya · Keyword TP · #general-chat", "default"),
            "bot_embed": ("⭐ #alpha-options · ENTRY", "embed"),
            "no_avatar": ("⭐ #alpha-options · ENTRY", "app"),
        }
        self.assertEqual(set(expected), set(bark_preview.SCENARIOS))
        for key, (title, source) in expected.items():
            preview = self.pick(dialog, key)
            self.assertEqual((preview.title_label.text(), preview.source), (title, source), key)
            self.assertTrue(preview.payload["url"].startswith("https://discord.com/channels/"))
            self.assertNotIn("discord.com", preview.body_label.text())
            self.assertFalse(preview.icon_label.pixmap().isNull())
            self.assertNotIn("device_key", preview.payload)
        self.assertIn("off", preview.note_label.text())
        self.window.bark.push.assert_not_called()
        self.session_request.assert_not_called()

    def test_defaults_and_live_form_changes(self):
        dialog = self.dialog()
        preview = self.pick(dialog, "fav_entry")
        self.assertEqual([preview.payload[k] for k in ("sound", "group", "level", "ttl")],
                         ["glass", "discord", "timeSensitive", 600])
        self.assertEqual(preview.level_label.text(), "TIME SENSITIVE")
        dialog.bark_sound_input.setText("minuet")
        dialog.bark_group_input.setText("spx")
        dialog.bark_level_combo.setCurrentIndex(dialog.bark_level_combo.findData("passive"))
        dialog.bark_ttl_spin.setValue(0)
        dialog.bark_title_input.setText("{status} / {author}")
        dialog.bark_enable_check.setChecked(True)
        self.assertEqual(preview.title_label.text(), "ENTRY / Alex")
        self.assertEqual([preview.values[k].text() for k in ("sound", "group", "level", "ttl")],
                         ["minuet", "spx", "Passive", "Never"])
        self.assertNotIn("ttl", preview.payload)
        self.assertEqual(preview.level_label.text(), "")
        self.assertNotIn("off", preview.note_label.text())

    def test_icon_priority_follows_the_form(self):
        dialog = self.dialog()
        preview = self.pick(dialog, "no_avatar")
        key = list(ICON_CHOICES)[3]
        dialog.icon_combo.setCurrentIndex(dialog.icon_combo.findData(key))
        self.assertEqual((preview.source, preview.payload["icon"]), ("app", bark.PUBLIC_ICONS[key]))
        dialog.bark_icon_input.setText("http://example.com/a.png")      # not https: ignored
        self.assertEqual(preview.source, "app")
        dialog.bark_icon_input.setText("https://example.com/a.png")
        self.assertEqual(preview.source, "custom")
        self.assertEqual(self.pick(dialog, "member_entry").source, "custom")
        dialog.bark_icon_input.clear()
        self.assertEqual(preview.source, "server")

    def test_keyword_rules_decide_whether_it_is_pushed(self):
        dialog = self.dialog()
        preview = self.pick(dialog, "member_keyword")
        self.assertFalse(preview.card.isHidden())
        dialog.strong_input.setText("urgent")
        self.assertTrue(preview.card.isHidden())
        self.assertIn("would not be pushed", preview.note_label.text())
        dialog.strong_input.setText("level")
        self.assertIn("Keyword LEVEL", preview.title_label.text())
        self.assertFalse(preview.card.isHidden())

    def test_preview_matches_a_real_push(self):
        dialog = self.dialog(bark_enabled=True, bark_device_key="FakeKeyForTests01", bark_title="{author} · {trigger}",
                             app_icon="b_dark_titanium")
        w = self.window
        w.names = bark_preview.DemoNames()
        for key, (favorite, message) in bark_preview.SCENARIOS.items():
            preview = self.pick(dialog, key)
            self.assertTrue(preview.payload, key)
            w.bark_push(message, favorite=favorite)
            _url, sent = bark.build_request(w.config, *w.bark.push.call_args[0])
            self.assertEqual({k: v for k, v in sent.items() if k != "device_key"}, preview.payload, key)

    def test_user_text_is_not_html_and_theme_language_switch(self):
        dialog = self.dialog()
        preview = self.pick(dialog, "fav_entry")
        dialog.bark_title_input.setText("<b>x</b>")
        self.assertEqual(preview.title_label.textFormat(), ui.Qt.TextFormat.PlainText)
        dialog.restyle("light")
        self.assertEqual(preview.theme, "light")
        ui.set_language("zh")
        self.assertEqual(preview.names["sound"].text(), "铃声")


if __name__ == "__main__":
    unittest.main()
