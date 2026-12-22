"""Special members: each one has its own alert tone (default / mute / a tone), saved at once."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import member_watch
import sound_notifier as sn
import ui_window as ui

try:
    from test_special_members import A, B, C, FAV, post, SpecialCase
except ImportError:
    from tests.test_special_members import A, B, C, FAV, post, SpecialCase


class FakeBackend:
    def __init__(self):
        self.played = []

    def play(self, path, volume):
        self.played.append(os.path.basename(path))


class TestMapping(unittest.TestCase):
    def test_old_members_default_and_extras_dropped(self):
        clean = member_watch.normalize_special_member_sounds
        self.assertEqual(clean(None, [A, B]), {A: "default", B: "default"})
        self.assertEqual(clean({A: "mute", "gone": "wechat_cute", B: " "}, [A, B]), {A: "mute", B: "default"})
        self.assertEqual(clean({"BIG AL": "wechat_crisp"}, ["Big Al"]), {"Big Al": "wechat_crisp"})
        self.assertEqual(clean([1, 2], [A]), {A: "default"})

    def test_lookup(self):
        look = member_watch.special_member_sound
        self.assertEqual(look(post(1), [A], {A: "mute"}), "mute")
        self.assertEqual(look(post(1), [A], {}), "default")
        self.assertIsNone(look(post(1), [B], {B: "mute"}))
        self.assertIsNone(look(post(1), [], {}))

    def test_old_config_file_migrates(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "c.json"
            with mock.patch.object(ui, "CONFIG_PATH", str(path)):
                path.write_text(json.dumps({"special_members": [A, B]}), encoding="utf-8")
                cfg = ui.load_config()
                self.assertEqual(cfg["special_members"], [A, B])
                self.assertEqual(cfg["special_member_sounds"], {A: "default", B: "default"})


class TestChoice(unittest.TestCase):
    CFG = {"sound_choice": "wechat_elegant", "special_members": [A, B, C],
           "special_member_sounds": {A: "mute", B: "wechat_cute", C: "default"},
           "favorite_channels": [{"channel_id": FAV, "sound": "wechat_blocks"}],
           "member_watches": [{"guild_id": "777", "members": A, "channel_id": "", "sound": "wechat_lively"}]}

    def test_special_member_tone_wins(self):
        self.assertEqual(sn.message_sound_choice(self.CFG, post(1, author=A)), sn.MUTE)
        self.assertEqual(sn.message_sound_choice(self.CFG, post(1, author=A, channel=FAV)), sn.MUTE)
        self.assertEqual(sn.message_sound_choice(self.CFG, post(1, author=B, channel=FAV)), "wechat_cute")
        self.assertEqual(sn.message_sound_choice(self.CFG, post(1, author=C)), "wechat_elegant")
        self.assertEqual(sn.message_sound_choice(self.CFG, post(1, author="1", channel=FAV)), "wechat_blocks")

    def test_global_mute_wins(self):
        for cfg in (dict(self.CFG, sound_enabled=False), dict(self.CFG, sound_volume=0)):
            backend = FakeBackend()
            n = sn.SoundNotifier(backend=backend, silent=False)
            with mock.patch.object(sn, "is_active", return_value=True):
                self.assertFalse(n.notify(cfg, message=post(1, author=B)))
            self.assertEqual(backend.played, [])

    def test_plays_member_tone(self):
        backend = FakeBackend()
        n = sn.SoundNotifier(backend=backend, silent=False, cooldown=0)
        with mock.patch.object(sn, "is_active", return_value=True):
            self.assertTrue(n.notify(self.CFG, message=post(1, author=B)))
            self.assertFalse(n.notify(self.CFG, message=post(2, author=A)))
        self.assertEqual(backend.played, ["wechat_cute.wav"])


class TestSettingsRows(SpecialCase):
    def dialog(self, w):
        d = ui.SettingsDialog(w, w.config)
        self.addCleanup(d.close)
        return d

    def test_each_row_has_a_tone_and_preview_saved_at_once(self):
        w = self.window(special=(A, B))
        d = self.dialog(w)
        self.assertEqual(set(d.special_sound_combos), {A, B})
        combo = d.special_sound_combos[A]
        self.assertEqual(combo.currentData(), sn.FOLLOW_GLOBAL)
        for value in (sn.MUTE, sn.FOLLOW_GLOBAL, *sn.BUILTIN_SOUNDS):
            self.assertGreaterEqual(combo.findData(value), 0)
        combo.setCurrentIndex(combo.findData(sn.MUTE))
        self.assertEqual(w.config["special_member_sounds"][A], sn.MUTE)
        self.assertFalse(d.special_preview_btns[A].isEnabled())
        d.special_sound_combos[B].setCurrentIndex(d.special_sound_combos[B].findData("wechat_crisp"))
        self.assertTrue(d.special_preview_btns[B].isEnabled())
        with mock.patch.object(d, "preview_sound") as prev:
            d.special_preview_btns[B].click()
        prev.assert_called_once_with("wechat_crisp")
        w.flush_config()                                                      # no Save clicked
        self.assertEqual(self.saved[-1]["special_member_sounds"], {A: sn.MUTE, B: "wechat_crisp"})
        self.assertEqual(sn.message_sound_choice(w.config, post(1, author=B)), "wechat_crisp")

    def test_remove_drops_the_tone(self):
        w = self.window(special=(A, B), special_member_sounds={A: "mute", B: "wechat_cute"})
        d = self.dialog(w)
        self.assertEqual(d.special_sound_combos[B].currentData(), "wechat_cute")
        d.special_remove_btns[B].click()
        self.assertEqual(w.config["special_member_sounds"], {A: "mute"})
        d.add_special_member(B)                                               # re-added: back to default
        self.assertEqual(w.config["special_member_sounds"], {A: "mute", B: "default"})
        w.flush_config()
        self.assertEqual(self.saved[-1]["special_member_sounds"], {A: "mute", B: "default"})
        self.assertEqual(d.get_settings()["special_member_sounds"], {A: "mute", B: "default"})


if __name__ == "__main__":
    unittest.main()
