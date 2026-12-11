"""Pop-up stack: Favorite (signal) pop-ups always above ordinary ones, never overlapping,
re-stacked after replace / × / timeout; both kinds are see-through glass windows."""
import unittest
from unittest.mock import patch

from PyQt6.QtCore import QRect

try:
    from test_signals_toast_settings import WindowCase
except ImportError:
    from tests.test_signals_toast_settings import WindowCase
import ui_window as ui
import win_glass

FAV1, FAV2 = "1100000000000000900", "1100000000000000901"


def msg(i, channel, content=None):
    return {"id": str(20_000 + i), "channel_id": channel, "guild_id": "777",
            "timestamp": "2026-01-02T15:04:05+00:00", "content": content or f"msg {i}",
            "author": {"id": str(2000 + i), "username": "junk_man"}, "embeds": [], "attachments": []}


def rect(toast):
    return QRect(toast.target_pos, toast.size())


class StackCase(WindowCase):
    def setUp(self):
        self.w = self.make_window(active_hours_enabled=False,
                                  favorite_channels=[{"channel_id": FAV1}, {"channel_id": FAV2}])
        self.addCleanup(lambda: [t.close() for t in self.w.toast_stack()])

    def settle(self):
        for _ in range(3):
            self.app.processEvents()

    def assert_stack_ok(self):
        stack = self.w.toast_stack()
        favs = [t for t in stack if t.persistent]
        ordinary = [t for t in stack if not t.persistent]
        self.assertEqual(stack, favs + ordinary)                # Favorite group first
        rects = [rect(t) for t in stack]
        for i, a in enumerate(rects):
            for b in rects[i + 1:]:
                self.assertFalse(a.intersects(b), (a, b))       # no overlap at all
        for upper, lower in zip(rects, rects[1:]):
            self.assertGreaterEqual(lower.top(), upper.bottom() + 1)
        if favs and ordinary:
            lowest_fav = max(rect(t).bottom() for t in favs)
            self.assertGreater(min(rect(t).top() for t in ordinary), lowest_fav)
        xs = {r.left() for r in rects}
        self.assertLessEqual(len(xs), 1)                        # one column
        return stack


class TestToastStack(StackCase):
    def test_ordinary_first_then_favorite_still_goes_on_top(self):
        self.w.handle_incoming_signal(msg(1, "555"))            # ordinary arrives first
        self.w.handle_incoming_signal(msg(2, FAV1, "Current entry"))
        stack = self.assert_stack_ok()
        self.assertTrue(stack[0].persistent)
        # the ordinary one does not cover the Favorite one's × button
        close = stack[0].close_button
        close_rect = QRect(stack[0].target_pos + close.mapTo(stack[0], close.rect().topLeft()), close.size())
        self.assertFalse(close_rect.intersects(rect(stack[1])))

    def test_mixed_stack_never_overlaps(self):
        for i, ch in enumerate(["555", FAV1, "555", FAV2, "555"]):
            self.w.handle_incoming_signal(msg(10 + i, ch, "TRIM" if ch != "555" else None))
        stack = self.assert_stack_ok()
        self.assertEqual(len(stack), 5)

    def test_replace_keeps_place_and_layout(self):
        self.w.handle_incoming_signal(msg(20, FAV1, "Current entry"))
        self.w.handle_incoming_signal(msg(21, FAV2, "Current entry"))
        self.w.handle_incoming_signal(msg(22, "555"))
        top_y = self.w._favorite_toasts[FAV1].target_pos.y()
        self.w.handle_incoming_signal(msg(23, FAV1, "STOP OUT"))
        self.settle()
        stack = self.assert_stack_ok()
        self.assertEqual(len(stack), 3)
        self.assertIs(stack[0], self.w._favorite_toasts[FAV1])
        self.assertEqual(stack[0].target_pos.y(), top_y)

    def test_close_and_timeout_restack(self):
        self.w.handle_incoming_signal(msg(30, FAV1))
        self.w.handle_incoming_signal(msg(31, FAV2))
        self.w.handle_incoming_signal(msg(32, "555"))
        top_y = self.w.toast_stack()[0].target_pos.y()
        self.w._favorite_toasts[FAV1].close_button.click()     # ×
        self.settle()
        stack = self.assert_stack_ok()
        self.assertEqual(len(stack), 2)
        self.assertEqual(stack[0].target_pos.y(), top_y)         # moved up, no gap left behind
        self.w._active_toast.hide_timer.timeout.emit()           # ordinary times out
        self.settle()
        self.assertEqual(len(self.assert_stack_ok()), 1)

    def test_ordinary_toasts_are_capped(self):
        for i in range(ui.DiscordChannelMonitorWindow.MAX_ORDINARY_TOASTS + 2):
            self.w.handle_incoming_signal(msg(40 + i, "555"))
        self.settle()
        stack = self.assert_stack_ok()
        self.assertEqual(len(stack), ui.DiscordChannelMonitorWindow.MAX_ORDINARY_TOASTS)
        self.assertIn("msg 44", stack[0].preview_label.text())  # newest on top of its group


class TestToastGlass(StackCase):
    def test_both_kinds_are_blurred_glass_windows(self):
        with patch.object(win_glass, "apply") as apply:
            self.w.handle_incoming_signal(msg(50, FAV1))
            self.w.handle_incoming_signal(msg(51, "555"))
        fav, ordinary = self.w.toast_stack()
        self.assertEqual({id(c.args[0]) for c in apply.call_args_list}, {id(fav), id(ordinary)})
        for toast in (fav, ordinary):
            self.assertTrue(toast.testAttribute(ui.Qt.WidgetAttribute.WA_TranslucentBackground))
            self.assertTrue(toast.card.fills_window)            # the card is the window surface
            self.assertIsNone(toast.card.graphicsEffect())       # nothing opaque outside the blur
            self.assertEqual(toast.layout().contentsMargins().left(), 0)
            self.assertEqual(toast.size().toTuple() if hasattr(toast.size(), "toTuple") else
                             (toast.width(), toast.height()), ui.MessageToast.SIZE)
        self.assertTrue(fav.card.highlight)
        self.assertFalse(ordinary.card.highlight)

    def test_follows_theme(self):
        self.w.handle_incoming_signal(msg(60, FAV1))
        toast = self.w.toast_stack()[0]
        for theme in ("light", "dark"):
            toast.apply_theme(theme)
            self.assertEqual(toast.card.theme, theme)
            self.assertIn(ui.pal(theme)["text"], toast.title_label.styleSheet())

    def test_close_button_inside_and_clear_of_text(self):
        self.w.handle_incoming_signal(msg(70, FAV1, "x" * 200))
        toast = self.w.toast_stack()[0]
        toast.show()
        self.settle()
        close = toast.close_button.geometry()
        card = toast.card.rect()
        self.assertTrue(card.contains(close))
        self.assertFalse(close.intersects(toast.title_label.geometry()))
        self.assertFalse(close.intersects(toast.preview_label.geometry()))


if __name__ == "__main__":
    unittest.main()
