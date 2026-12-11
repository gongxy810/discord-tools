"""Per-row "Mute" option, default policy (Favorite rings, member watches muted) and the
zh / en / fr labels for Favorite and Mute. No real sound output: backend is a Mock."""
import unittest
from unittest.mock import Mock

import i18n
import sound_notifier as sn

try:
    from test_sound import WindowCase, WATCH_CFG, FAV, message
except ImportError:
    from tests.test_sound import WindowCase, WATCH_CFG, FAV, message

FAV2 = "900000000000000002"


def notifier():
    backend = Mock()
    return sn.SoundNotifier(backend=backend, silent=False, cooldown=0), backend


ON = {"sound_enabled": True, "sound_quiet_mute": False}


class TestMutePolicy(unittest.TestCase):
    def test_default_config_favorite_rings_member_silent(self):
        cfg = dict(ON, favorite_channels=[{"channel_id": FAV}],
                   member_watches=[{"guild_id": "777", "members": "alice", "channel_id": ""}])
        self.assertEqual(sn.message_sound_choice(cfg, message(FAV, "x")), sn.DEFAULT_CHOICE)
        self.assertEqual(sn.message_sound_choice(cfg, message("555", "alice")), sn.MUTE)
        n, backend = notifier()
        self.assertTrue(n.notify(cfg, message=message(FAV, "x")))
        self.assertFalse(n.notify(cfg, message=message("555", "alice")))
        self.assertEqual(backend.play.call_count, 1)

    def test_muted_favorite_plays_nothing_not_even_global(self):
        cfg = dict(ON, favorite_channels=[{"channel_id": FAV, "sound": "mute"}], sound_choice="wechat_cute")
        n, backend = notifier()
        self.assertFalse(n.notify(cfg, message=message(FAV)))
        backend.play.assert_not_called()

    def test_member_watch_on_default_follows_global(self):
        cfg = dict(ON, member_watches=[{"guild_id": "777", "members": "alice", "channel_id": "", "sound": "default"}],
                   sound_choice="wechat_lively")
        self.assertEqual(sn.message_sound_choice(cfg, message("555")), "wechat_lively")

    def test_muted_watch_never_silences_a_favorite_channel(self):
        cfg = dict(ON, favorite_channels=[{"channel_id": FAV}],
                   member_watches=[{"guild_id": "777", "members": "alice", "channel_id": "", "sound": "mute"}])
        self.assertEqual(sn.message_sound_choice(cfg, message(FAV, "alice")), sn.DEFAULT_CHOICE)

    def test_mute_preview_is_silent(self):
        n, backend = notifier()
        self.assertFalse(n.preview({}, sn.MUTE))
        backend.play.assert_not_called()


class TestMuteCombos(WindowCase):
    def test_every_row_combo_has_mute_and_saves_it(self):
        w = self.make_window(**WATCH_CFG)
        dlg = self.dialog(w)
        combos = dlg.watch_sound_combos + dlg.fav_sound_combos
        self.assertTrue(combos)
        for combo in combos:
            self.assertGreaterEqual(combo.findData(sn.MUTE), 0)
            self.assertEqual(combo.itemText(combo.findData(sn.MUTE)), "静音")
        self.assertEqual(dlg.sound_choice_combo.findData(sn.MUTE), -1)
        for combo in combos:
            combo.setCurrentIndex(combo.findData(sn.MUTE))
            combo.activated.emit(combo.currentIndex())          # choosing Mute does not preview a tone
        self.backend.play.assert_not_called()
        s = dlg.get_settings()
        self.assertEqual(s["favorite_channels"][0]["sound"], "mute")
        self.assertEqual(s["member_watches"][0]["sound"], "mute")
        cfg = dict(s, sound_enabled=True, sound_quiet_mute=False)
        self.assertEqual(sn.message_sound_choice(cfg, message(FAV)), sn.MUTE)

    def test_new_rows_default_fav_global_watch_mute(self):
        w = self.make_window()
        dlg = self.dialog(w)
        self.assertTrue(dlg.watch_sound_combos and dlg.fav_sound_combos)
        self.assertTrue(all(c.currentData() == sn.MUTE for c in dlg.watch_sound_combos))
        self.assertTrue(all(c.currentData() == sn.FOLLOW_GLOBAL for c in dlg.fav_sound_combos))


class TestLabels(WindowCase):
    def test_favorite_and_mute_in_three_languages(self):
        for code, fav, mute in (("zh", "收藏", "静音"), ("en", "Favorite", "Mute"), ("fr", "Favoris", "Muet")):
            i18n.set_language(code)
            self.assertEqual(i18n.tr("sound.mute"), mute)
            self.assertEqual(i18n.tr("fav.title"), f"⭐ {fav}")
            self.assertIn(fav, i18n.tr("settings.toast_help"))
        i18n.set_language("zh")

    def test_language_switch_relabels_open_dialog(self):
        w = self.make_window(**WATCH_CFG)
        dlg = self.dialog(w)
        for code, mute in (("en", "Mute"), ("fr", "Muet"), ("zh", "静音")):
            w.set_ui_language(code)
            for combo in dlg.watch_sound_combos + dlg.fav_sound_combos:
                self.assertEqual(combo.itemText(combo.findData(sn.MUTE)), mute)
            self.assertEqual(w.favorites_section.title.text(), "⭐ " + {"en": "Favorite", "fr": "Favoris", "zh": "收藏"}[code])


if __name__ == "__main__":
    unittest.main()
