"""Row tone drop-downs name the global tone they follow; per-section Mute All / Reset.
Offline, no real sound (backend is a Mock in WindowCase)."""
import unittest

import sound_notifier as sn

try:
    from test_sound import WindowCase, WATCH_CFG
except ImportError:
    from tests.test_sound import WindowCase, WATCH_CFG


def follow_text(combo):
    return combo.itemText(combo.findData(sn.FOLLOW_GLOBAL))


class TestFollowLabel(WindowCase):
    def test_follow_item_names_global_tone_and_tracks_changes(self):
        w = self.make_window(**WATCH_CFG)
        dlg = self.dialog(w)
        combos = dlg.watch_sound_combos + dlg.fav_sound_combos
        for combo in combos:
            self.assertEqual(follow_text(combo), "默认 (全局: 微信-优雅)")
        dlg.sound_choice_combo.setCurrentIndex(dlg.sound_choice_combo.findData("wechat_default"))
        for combo in combos:
            self.assertEqual(follow_text(combo), "默认 (全局: 微信-默认)")
        # no separate duplicate entry: the follow item is the only one naming "global"
        self.assertEqual(sum("全局" in combos[0].itemText(i) for i in range(combos[0].count())), 1)

    def test_follow_label_in_three_languages(self):
        w = self.make_window(**dict(WATCH_CFG, sound_choice="wechat_default"))
        dlg = self.dialog(w)
        for code, text in (("en", "Default (global: Chat - Classic)"),
                           ("fr", "Par défaut (global : "),
                           ("zh", "默认 (全局: 微信-默认)")):
            w.set_ui_language(code)
            self.assertTrue(follow_text(dlg.fav_sound_combos[0]).startswith(text), follow_text(dlg.fav_sound_combos[0]))

    def test_row_values_kept_when_global_changes(self):
        w = self.make_window(**WATCH_CFG)
        dlg = self.dialog(w)
        before = [c.currentData() for c in dlg.watch_sound_combos + dlg.fav_sound_combos]
        dlg.sound_choice_combo.setCurrentIndex(dlg.sound_choice_combo.findData("wechat_cute"))
        self.assertEqual([c.currentData() for c in dlg.watch_sound_combos + dlg.fav_sound_combos], before)


class TestSectionButtons(WindowCase):
    def test_watch_mute_all_and_reset(self):
        w = self.make_window(**WATCH_CFG)
        dlg = self.dialog(w)
        dlg.watch_sound_combos[1].setCurrentIndex(dlg.watch_sound_combos[1].findData("wechat_blocks"))
        dlg.watch_mute_all_btn.click()
        self.assertTrue(all(c.currentData() == sn.MUTE for c in dlg.watch_sound_combos))
        self.assertEqual(dlg.fav_sound_combos[0].currentData(), "wechat_crisp")      # other section untouched
        dlg.watch_sound_combos[0].setCurrentIndex(dlg.watch_sound_combos[0].findData("wechat_cute"))
        dlg.watch_reset_btn.click()
        self.assertTrue(all(c.currentData() == sn.MUTE for c in dlg.watch_sound_combos))
        self.backend.play.assert_not_called()

    def test_fav_mute_all_and_reset(self):
        w = self.make_window(**WATCH_CFG)
        dlg = self.dialog(w)
        dlg.fav_mute_all_btn.click()
        self.assertTrue(all(c.currentData() == sn.MUTE for c in dlg.fav_sound_combos))
        self.assertEqual(dlg.watch_sound_combos[0].currentData(), "wechat_cute")     # other section untouched
        dlg.fav_reset_btn.click()
        self.assertTrue(all(c.currentData() == sn.FOLLOW_GLOBAL for c in dlg.fav_sound_combos))

    def test_buttons_only_change_dialog_until_saved(self):
        w = self.make_window(**WATCH_CFG)
        dlg = self.dialog(w)
        saved_before = list(self.saved)
        dlg.fav_mute_all_btn.click()
        dlg.watch_reset_btn.click()
        self.assertEqual(self.saved, saved_before)                 # nothing written yet
        settings = dlg.get_settings()
        self.assertTrue(all(f["sound"] == sn.MUTE for f in settings["favorite_channels"]))
        self.assertTrue(all(m["sound"] == sn.MUTE for m in settings["member_watches"]))

    def test_button_labels_three_languages(self):
        w = self.make_window()
        dlg = self.dialog(w)
        for code, mute, reset in (("en", "Mute All", "Reset"), ("fr", "Tout en muet", "Réinitialiser"),
                                  ("zh", "全部静音", "重置")):
            w.set_ui_language(code)
            for btn in (dlg.watch_mute_all_btn, dlg.fav_mute_all_btn):
                self.assertEqual(btn.text(), mute)
            for btn in (dlg.watch_reset_btn, dlg.fav_reset_btn):
                self.assertEqual(btn.text(), reset)
                self.assertTrue(btn.toolTip())

    def test_buttons_fit_at_minimum_dialog_width(self):
        import ui_window as ui
        w = self.make_window(**WATCH_CFG)
        dlg = self.dialog(w)
        dlg.resize(*ui.SETTINGS_MIN_SIZE)
        dlg.show()
        self.addCleanup(dlg.close)
        for _ in range(3):
            self.app.processEvents()
        viewport = dlg.body_scroll.viewport().width()
        for btn in (dlg.watch_mute_all_btn, dlg.watch_reset_btn, dlg.fav_mute_all_btn, dlg.fav_reset_btn):
            self.assertTrue(btn.isVisible())
            right = btn.mapTo(dlg.body_scroll.widget(), btn.rect().topRight()).x()
            self.assertLessEqual(right, viewport, (btn.text(), right, viewport))
        for combo in dlg.watch_sound_combos + dlg.fav_sound_combos:
            right = combo.mapTo(dlg.body_scroll.widget(), combo.rect().topRight()).x()
            self.assertLessEqual(right, viewport)


if __name__ == "__main__":
    unittest.main()
