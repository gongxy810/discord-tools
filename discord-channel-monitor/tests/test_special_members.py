"""Special members: every post of a chosen watched member goes to Bark, keywords or not."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest

import member_watch
import ui_window as ui

try:
    from test_sound import WindowCase
except ImportError:
    from tests.test_sound import WindowCase

KEY = "FakeKey_not_real_0001"
A, B, C, STRANGER = "3001", "3002", "3003", "9999"
FAV = "1300000000000000001"
WATCHES = [{"guild_id": "777", "members": f"{A}, {B}", "channel_id": ""},
           {"guild_id": "888", "members": C, "channel_id": ""}]


def post(i, author=A, content="nice weather", channel="555", guild="777", **extra):
    return {"id": str(50_000 + i), "channel_id": channel, "guild_id": guild, "content": content,
            "timestamp": "2026-01-02T15:04:05+00:00", "author": {"id": author, "username": f"user{author}"},
            "embeds": [], "attachments": [], **extra}


class TestList(unittest.TestCase):
    def test_cleaning(self):
        clean = member_watch.normalize_special_members
        self.assertEqual(clean([" 3001 ", 3002, "3001", "<@3003>", "", None, True, {"id": 1}]), [A, B, C])
        self.assertEqual(clean("3001 3002，3003;3001\n<@!3004>"), [A, B, C, "3004"])
        self.assertEqual(clean(["Big Al", "big al"]), ["Big Al"])     # a name keeps its space
        self.assertEqual(clean(None), [])
        self.assertEqual(len(clean([str(i) for i in range(500)])), 500)

    def test_match(self):
        self.assertTrue(member_watch.is_special_member(post(1), [B, A]))
        self.assertFalse(member_watch.is_special_member(post(1), [B]))
        self.assertFalse(member_watch.is_special_member(post(1), None))

    def test_config_load_save_and_old_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "c.json"
            with mock.patch.object(ui, "CONFIG_PATH", str(path)):
                path.write_text(json.dumps({"font_scale": 1.3, "bark_group": "g"}), encoding="utf-8")
                cfg = ui.load_config()                      # written before this feature
                self.assertEqual((cfg["special_members"], cfg["font_scale"], cfg["bark_group"]), ([], 1.3, "g"))
                cfg["special_members"] = [A, " 3002", A]
                ui.save_config(cfg)
                self.assertEqual(ui.load_config()["special_members"], [A, B])


class SpecialCase(WindowCase):
    def window(self, special=(A,), **cfg):
        w = self.make_window(**{"member_watches": WATCHES, "special_members": list(special), "bark_enabled": True,
                                "bark_device_key": KEY, "favorite_channels": [{"channel_id": FAV}],
                                "strong_keywords": "urgent", "noise_keywords": "recap", **cfg})
        self.addCleanup(lambda: [t.close() for t in w.toast_stack()])
        w.bark.push = mock.Mock(return_value=None)
        w._loading_history = False
        return w

    @staticmethod
    def pushed(w):
        return [c[0][2].rsplit("/", 1)[1] for c in w.bark.push.call_args_list]


class TestPush(SpecialCase):
    def test_every_post_is_pushed_without_keywords(self):
        w = self.window(special=(A, C))
        w.handle_incoming_signal(post(1))
        w.handle_incoming_signal(post(2, content="recap of the day"))         # noise word
        w.handle_incoming_signal(post(3, author=C, guild="888", content="hi"))
        w.handle_incoming_signal(post(4, author=B))                           # watched, not special
        self.assertEqual(self.pushed(w), ["50001", "50002", "50003"])
        title, body, *_ = w.bark.push.call_args_list[0][0]
        self.assertIn(ui.tr("bark.special"), title)
        self.assertNotIn("http", body)

    def test_others_still_need_a_keyword_or_signal(self):
        w = self.window()
        with self.assertLogs("discord_monitor.bark", "INFO") as logs:
            w.handle_incoming_signal(post(1, author=B))
            w.handle_incoming_signal(post(2, author=B, content="urgent!"))
        self.assertEqual(self.pushed(w), ["50002"])
        self.assertIn("condition not met", logs.output[0])

    def test_signal_and_keyword_labels_win(self):
        w = self.window()
        w.handle_incoming_signal(post(1, content="BTO SPX 7000c @ 2.10"))
        w.handle_incoming_signal(post(2, content="urgent!"))
        titles = [c[0][0] for c in w.bark.push.call_args_list]
        self.assertIn("ENTRY", titles[0])
        self.assertIn("URGENT", titles[1])

    def test_once_per_message_everywhere(self):
        w = self.window()
        with self.assertLogs("discord_monitor.bark", "INFO") as logs:
            w.handle_incoming_signal(post(1, channel=FAV))                    # Favorite + special
            w.handle_incoming_signal(post(1, channel=FAV))
            w.handle_incoming_signal(post(2, channel=FAV, content="recap"))   # noise in a Favorite
        self.assertEqual(self.pushed(w), ["50001", "50002"])
        self.assertEqual(sum("Bark trigger: special member" in line for line in logs.output), 2)

    def test_double_post_is_held_back_but_different_texts_are_not(self):
        w = self.window()
        for i, text in enumerate(("same", "same", "other", "", "")):
            w.handle_incoming_signal(post(i, content=text, attachments=[] if text else [
                {"id": "1", "filename": "a.txt", "url": "https://x/a.txt"}]))
        self.assertEqual(self.pushed(w), ["50000", "50002", "50003", "50004"])
        w.SPECIAL_REPEAT_SECONDS = 0
        w.handle_incoming_signal(post(9, content="same"))
        self.assertEqual(self.pushed(w)[-1], "50009")

    def test_pushed_at_once_during_the_catch_up_and_not_again_after(self):
        w = self.window()
        w._loading_history = True
        w.handle_incoming_signal(post(1))
        self.assertEqual(self.pushed(w), ["50001"])
        w._history_ready(w._generation, w._sync_id, True, "")
        self.assertEqual(self.pushed(w), ["50001"])

    def test_history_unrelated_messages_and_switch_off(self):
        w = self.window(special=(A, STRANGER))
        w.handle_incoming_signal(post(1, _history_load=True))
        w.handle_incoming_signal(post(2, author=STRANGER))                    # nothing monitors this
        w.config["bark_enabled"] = False
        w.handle_incoming_signal(post(3))
        w.bark.push.assert_not_called()


class TestSettings(SpecialCase):
    def dialog(self, w):
        d = ui.SettingsDialog(w, w.config)
        self.addCleanup(d.close)
        return d

    def test_add_several_then_remove_applies_at_once(self):
        w = self.window(special=())
        d = self.dialog(w)
        self.assertEqual([d.special_combo.itemData(i) for i in range(d.special_combo.count())], [A, B, C])
        d.special_pick_btn.click()                                            # picked from the list
        d.special_input.setText(f"{B} <@{C}> {A}")                             # pasted, one repeat
        d.special_add_btn.click()
        self.assertEqual(w.config["special_members"], [A, B, C])
        self.assertEqual(d.special_input.text(), "")
        w.handle_incoming_signal(post(1, author=B))                           # before any Save
        self.assertEqual(self.pushed(w), ["50001"])
        d.special_remove_btns[B].click()
        w.handle_incoming_signal(post(2, author=B))
        self.assertEqual(self.pushed(w), ["50001"])
        w.flush_config()
        self.assertEqual(self.saved[-1]["special_members"], [A, C])
        self.assertEqual(d.get_settings()["special_members"], [A, C])

    def test_unwatched_id_is_refused_with_a_hint(self):
        w = self.window(special=())
        d = self.dialog(w)
        d.special_input.setText(f"{A}, {STRANGER}")
        QTest.keyClick(d.special_input, Qt.Key.Key_Return)                     # Enter adds, never saves
        self.assertEqual(d.result(), 0)
        self.assertEqual(w.config["special_members"], [A])
        self.assertEqual(d.special_input.text(), STRANGER)
        self.assertFalse(d.special_note.isHidden())
        self.assertIn(STRANGER, d.special_note.text())
        d.watch_inputs[0][1].setText(f"{A}, {B}, {STRANGER}")                  # watch them above, then retry
        d.special_add_btn.click()
        self.assertEqual(w.config["special_members"], [A, STRANGER])

    def test_member_no_longer_watched_is_flagged_not_dropped(self):
        w = self.window(special=(A, STRANGER))
        d = self.dialog(w)
        texts = [l.text() for l in d.special_scroll.findChildren(ui.QLabel)]
        self.assertTrue(any("⚠" in t and STRANGER in t for t in texts))
        self.assertEqual(d.get_settings()["special_members"], [A, STRANGER])

    def test_language_and_theme_switch(self):
        d = self.dialog(self.window())
        ui.set_language("en")
        d.retranslate()
        self.assertIn("Special members", d.special_title.text())
        self.assertEqual(d.special_remove_btns[A].text(), "Remove")
        d.restyle("light")
        self.assertEqual(d.special_remove_btns[A].styleSheet(), ui.capsule_button_qss("light"))


if __name__ == "__main__":
    unittest.main()
