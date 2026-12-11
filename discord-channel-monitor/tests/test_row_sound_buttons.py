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


class TestCountRowLayout(WindowCase):
    """Mute All / Reset share the "Number of …" line, and both sections line up exactly."""

    def geometry(self, widget, body):
        top_left = widget.mapTo(body, widget.rect().topLeft())
        return top_left.x(), top_left.y(), widget.width(), widget.height()

    def test_same_line_and_identical_in_both_sections(self):
        import i18n
        import ui_window as ui
        w = self.make_window(**WATCH_CFG)
        dlg = self.dialog(w)
        dlg.resize(*ui.SETTINGS_MIN_SIZE)
        dlg.show()
        self.addCleanup(dlg.close)
        self.addCleanup(i18n.set_language, "zh")
        body = dlg.body_scroll.widget()
        sections = ((dlg.watch_count_row, dlg.watch_count_label, dlg.watch_count_spin, dlg.watch_mute_all_btn, dlg.watch_reset_btn),
                    (dlg.fav_count_row, dlg.fav_count_label, dlg.fav_count_spin, dlg.fav_mute_all_btn, dlg.fav_reset_btn))
        for code in ("zh", "en", "fr"):
            w.set_ui_language(code)
            for _ in range(3):
                self.app.processEvents()
            viewport = dlg.body_scroll.viewport().width()
            lines = []
            for row, label, spin, mute, reset in sections:
                for widget in (label, spin, mute, reset):                    # one line, one container
                    self.assertGreaterEqual(row.indexOf(widget), 0, (code, widget))
                for widget in (label, mute, reset):                          # not squeezed (spin: fixed 72 px)
                    self.assertLessEqual(widget.sizeHint().width(), widget.width() + 1, (code, widget))
                centres = {round(self.geometry(x, body)[1] + x.height() / 2) for x in (label, spin, mute, reset)}
                self.assertLessEqual(max(centres) - min(centres), 1, (code, centres))   # vertically centred
                gx, _, gw, _ = self.geometry(reset, body)
                if code == "zh":
                    # The test platform draws every glyph as a 12 px box: realistic for CJK, about
                    # twice the real Segoe UI width for Latin text, so "fits in 600 px" is only
                    # meaningful in zh here (en / fr fit with real fonts: ~375 / ~435 px lines).
                    self.assertLessEqual(gx + gw, viewport, code)                    # never clipped
                mx, _, mw, _ = self.geometry(mute, body)
                self.assertLess(mx + mw, gx)                                          # Mute All left of Reset
                self.assertLess(self.geometry(spin, body)[0] + spin.width(), mx)     # buttons after the spin box
                lines.append({"label_x": self.geometry(label, body)[0], "mute": self.geometry(mute, body)[::2],
                              "reset": self.geometry(reset, body)[::2], "sizes": (mute.size(), reset.size()),
                              "height": row.geometry().height()})
            watch, fav = lines
            self.assertEqual(watch["label_x"], fav["label_x"], code)
            self.assertEqual(watch["reset"], fav["reset"], code)                      # same right edge
            self.assertEqual(watch["sizes"], fav["sizes"], code)
            self.assertEqual(watch["height"], fav["height"], code)
            self.assertEqual(watch["mute"], fav["mute"], code)
            # the buttons end where the tone drop-downs do (rows share the same right margin)
            combo = dlg.watch_sound_combos[0]
            combo_right = self.geometry(combo, body)[0] + combo.width()
            self.assertLessEqual(abs((watch["reset"][0] + watch["reset"][1]) - combo_right),
                                 dlg.watch_scroll.verticalScrollBar().width() if dlg.watch_scroll.verticalScrollBar().isVisible() else 1)


class TestWrapCheckBox(WindowCase):
    def test_long_text_wraps_instead_of_widening_the_dialog(self):
        import ui_window as ui
        w = self.make_window(**WATCH_CFG)
        dlg = self.dialog(w)
        body = dlg.body_scroll.widget()
        before = body.minimumSizeHint().width()
        dlg.quiet_hide_toast_check.setText("very long label " * 40)
        self.app.processEvents()
        self.assertEqual(body.minimumSizeHint().width(), before)
        box = dlg.quiet_hide_toast_check
        self.assertIsInstance(box, ui.WrapCheckBox)
        self.assertGreater(box.heightForWidth(300), box.heightForWidth(3000))     # wraps onto more lines
        self.assertTrue(box.text().startswith("very long label"))
        enabled_box = dlg.sound_quiet_check                                        # (quiet: disabled here)
        checked = enabled_box.isChecked()
        enabled_box.click()                                                        # still a real checkbox
        self.assertNotEqual(enabled_box.isChecked(), checked)

    def test_all_settings_checkboxes_wrap(self):
        import ui_window as ui
        w = self.make_window(**WATCH_CFG)
        dlg = self.dialog(w)
        boxes = dlg.findChildren(ui.QCheckBox)
        self.assertTrue(boxes)
        self.assertTrue(all(isinstance(b, ui.WrapCheckBox) for b in boxes))


if __name__ == "__main__":
    unittest.main()
