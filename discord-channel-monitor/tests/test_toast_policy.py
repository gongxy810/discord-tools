"""Pop-up policy: Favorite / Current entry pop-ups stay (× or same-channel replace),
ordinary member pop-ups hide after 180 s by default. Offline: no network, no sound."""
import unittest

try:
    from test_signals_toast_settings import WindowCase
except ImportError:
    from tests.test_signals_toast_settings import WindowCase
import ui_window as ui

FAV = "1100000000000000900"
FAV2 = "1100000000000000901"


def msg(i, channel, author="junk_man", guild="777", content=None):
    return {"id": str(10_000 + i), "channel_id": channel, "guild_id": guild,
            "timestamp": "2026-01-02T15:04:05+00:00",
            "content": content or f"Current entry {i}",
            "author": {"id": str(1000 + i), "username": author}, "embeds": [], "attachments": []}


class TestToastPolicy(WindowCase):
    def window(self, **cfg):
        cfg.setdefault("active_hours_enabled", False)
        cfg.setdefault("favorite_channels", [{"channel_id": FAV}])
        w = self.make_window(**cfg)
        self.addCleanup(lambda: [t.close() for t in w.toast_stack()])
        return w

    def test_default_ordinary_stay_is_180_seconds(self):
        self.assertEqual(ui.toast_duration_ms({}), 180_000)

    def test_favorite_toast_persists_past_180s_and_is_highlighted(self):
        w = self.window()
        w.handle_incoming_signal(msg(1, FAV, author="someone"))
        toast = w._favorite_toasts[FAV]
        self.assertTrue(toast.persistent)
        self.assertTrue(toast.card.highlight)
        self.assertFalse(toast.hide_timer.isActive())          # no auto-timeout at all
        # Even an elapsed ordinary stay time leaves it on screen.
        if w._active_toast is not None:
            w._active_toast.hide_timer.timeout.emit()
        self.assertTrue(toast.isVisible())

    def test_x_closes_favorite_toast(self):
        w = self.window()
        w.handle_incoming_signal(msg(2, FAV, content="TRIM 50%"))
        toast = w._favorite_toasts[FAV]
        toast.close_button.click()
        self.app.processEvents()
        self.assertNotIn(FAV, w._favorite_toasts)

    def test_same_channel_signal_replaces_not_stacks(self):
        w = self.window()
        w.handle_incoming_signal(msg(3, FAV, content="Current entry"))
        first = w._favorite_toasts[FAV]
        w.handle_incoming_signal(msg(4, FAV, content="STOP OUT"))
        self.app.processEvents()
        second = w._favorite_toasts[FAV]
        self.assertIsNot(first, second)
        self.assertEqual(len(w._favorite_toasts), 1)
        self.assertEqual(w.toast_stack(), [second])          # took the old one's place
        self.assertIn("STOP OUT", second.preview_label.text())

    def test_other_favorite_channel_gets_its_own_slot(self):
        w = self.window(favorite_channels=[{"channel_id": FAV}, {"channel_id": FAV2}])
        w.handle_incoming_signal(msg(5, FAV))
        w.handle_incoming_signal(msg(6, FAV2))
        a, b = w._favorite_toasts[FAV], w._favorite_toasts[FAV2]
        self.assertEqual(w.toast_stack(), [a, b])
        self.assertGreaterEqual(b.target_pos.y(), a.target_pos.y() + a.height())

    def test_ordinary_member_toast_auto_hides_after_default(self):
        w = self.window()
        w.config.pop("toast_duration", None)
        w.handle_incoming_signal(msg(7, "555"))
        toast = w._active_toast
        self.addCleanup(toast.close)
        self.assertFalse(toast.persistent)
        self.assertTrue(toast.hide_timer.isActive())
        self.assertEqual(toast.hide_timer.interval(), 180_000)
        toast.hide_timer.timeout.emit()
        self.assertFalse(toast.isVisible())
        self.assertEqual(w._favorite_toasts, {})

    def test_settings_help_mentions_ordinary_only(self):
        w = self.window()
        dlg = ui.SettingsDialog(w, dict(w.config))
        self.addCleanup(dlg.close)
        self.assertIn("收藏", dlg.toast_help.text())


if __name__ == "__main__":
    unittest.main()
