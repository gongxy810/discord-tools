"""Special members: each one has its own Bark (phone) ringtone: global / mute (silence) / a ringtone."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import bark_notifier as bn
import ui_window as ui

try:
    from test_special_members import A, B, KEY, post, SpecialCase
except ImportError:
    from tests.test_special_members import A, B, KEY, post, SpecialCase


class TestPayload(unittest.TestCase):
    CFG = {"bark_device_key": KEY, "bark_sound": "bell", "bark_enabled": True}

    def test_member_sound(self):
        self.assertEqual(bn.member_sound(self.CFG, "mute"), "silence")
        self.assertEqual(bn.member_sound(self.CFG, "glass"), "glass")
        self.assertEqual(bn.member_sound(self.CFG, "default"), "bell")
        self.assertEqual(bn.member_sound(self.CFG, None), "bell")
        self.assertEqual(bn.member_sound({}, None), bn.DEFAULT_SOUND)
        self.assertIn("glass", bn.RINGTONES)

    def test_payload_sound_override(self):
        _url, payload = bn.build_request(self.CFG, "t", "b", "https://x", sound="silence")
        self.assertEqual((payload["sound"], payload["url"], payload["level"]), ("silence", "https://x", "passive"))
        self.assertEqual(bn.build_request(self.CFG, "t", "b")[1]["sound"], "bell")

    def test_silent_tone_is_always_passive(self):
        """The silent ringtone alone let iOS play its default sound; "passive" makes none."""
        for level in bn.LEVELS:
            cfg = dict(self.CFG, bark_level=level)
            self.assertEqual(bn.build_payload(cfg, "t", "b", sound=bn.member_sound(cfg, "mute"))["level"], "passive")
            self.assertEqual(bn.build_payload(cfg, "t", "b", sound="glass")["level"], level)
            self.assertEqual(bn.build_payload(cfg, "t", "b")["level"], level)
        self.assertEqual(bn.build_payload(dict(self.CFG, bark_sound="silence"), "t", "b")["level"], "passive")

    def test_push_sends_and_logs_the_sound(self):
        session = mock.Mock()
        session.post.return_value = mock.Mock(status_code=200, text="ok")
        n = bn.BarkNotifier(lambda: self.CFG, session=session)
        self.addCleanup(n.shutdown)
        with self.assertLogs(bn.log, "INFO") as logs:
            self.assertTrue(n.push("t", "b", sound="silence").result(5))
        self.assertEqual(session.post.call_args[1]["json"]["sound"], "silence")
        self.assertTrue(any("sound=silence" in line for line in logs.output))

    def test_old_config_migrates(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "c.json"
            with mock.patch.object(ui, "CONFIG_PATH", str(path)):
                path.write_text(json.dumps({"special_members": [A, B],
                                            "special_member_sounds": {A: "mute"}}), encoding="utf-8")
                cfg = ui.load_config()
                self.assertEqual(cfg["special_member_bark_sounds"], {A: "default", B: "default"})
                self.assertEqual(cfg["special_member_sounds"], {A: "mute", B: "default"})


class TestWindow(SpecialCase):
    def sounds_sent(self, w):
        return [c[1].get("sound") for c in w.bark.push.call_args_list]

    def test_push_uses_member_ringtone(self):
        w = self.window(special=(A, B), bark_sound="bell", special_member_bark_sounds={A: "mute", B: "glass"})
        w.handle_incoming_signal(post(1, author=A))
        w.handle_incoming_signal(post(2, author=B))
        w.config["special_member_bark_sounds"] = {A: "default", B: "glass"}
        w.handle_incoming_signal(post(3, author=A, content="another post"))
        self.assertEqual(self.sounds_sent(w), ["silence", "glass", "bell"])     # muted one still pushed

    def test_non_special_uses_global(self):
        w = self.window(special=(B,), bark_sound="bell", special_member_bark_sounds={B: "glass"})
        self.assertEqual(w.bark_sound_for(post(1, author=A)), "bell")


class TestSettingsRows(SpecialCase):
    def dialog(self, w):
        d = ui.SettingsDialog(w, w.config)
        self.addCleanup(d.close)
        return d

    def test_row_combo_saved_at_once_and_removed_with_member(self):
        w = self.window(special=(A, B), special_member_sounds={A: "wechat_cute"})
        d = self.dialog(w)
        combo = d.special_bark_combos[A]
        self.assertEqual(combo.currentData(), "default")
        for value in ("default", "mute", *bn.RINGTONES):
            self.assertGreaterEqual(combo.findData(value), 0)
        combo.setCurrentIndex(combo.findData("glass"))
        d.special_bark_combos[B].setCurrentIndex(d.special_bark_combos[B].findData("mute"))
        self.assertEqual(w.config["special_member_bark_sounds"], {A: "glass", B: "mute"})
        self.assertEqual(w.bark_sound_for(post(1, author=B)), "silence")
        w.flush_config()                                                      # no Save clicked
        self.assertEqual(self.saved[-1]["special_member_bark_sounds"], {A: "glass", B: "mute"})
        self.assertEqual(self.saved[-1]["special_member_sounds"][A], "wechat_cute")   # desktop tone kept
        d.special_remove_btns[B].click()
        self.assertEqual(w.config["special_member_bark_sounds"], {A: "glass"})
        self.assertEqual(d.get_settings()["special_member_bark_sounds"], {A: "glass"})


if __name__ == "__main__":
    unittest.main()
