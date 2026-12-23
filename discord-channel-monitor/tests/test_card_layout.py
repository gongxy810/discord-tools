"""Message cards keep avatar + header + body visible: narrow widths, zoom, bursts,
name / language refreshes (which used to rebuild every card and leave lone avatars)."""
import unittest

from PyQt6.QtGui import QFont

try:
    from window_case import WindowCase
except ImportError:
    from tests.window_case import WindowCase
import ui_window as ui
import i18n


def member(i):
    return {"id": str(50_000 + i), "channel_id": "555", "guild_id": "777",
            "timestamp": "2026-01-02T15:04:05+00:00", "content": f"message number {i} " * 3,
            "author": {"id": "42", "username": "junk_man"}, "embeds": [], "attachments": []}


class TestCardLayout(WindowCase):
    def setUp(self):
        self.w = self.make_window(active_hours_enabled=False, quiet_hide_toast=True)
        self.w.show_toast_popup = lambda *a, **k: None
        self.w.set_pinned(True)
        self.w.show()
        self.addCleanup(i18n.set_language, "zh")

    def cards(self):
        L = self.w.signals_layout
        return [L.itemAt(i).widget() for i in range(L.count())
                if isinstance(L.itemAt(i).widget(), ui.DiscordMessageCard)]

    def settle(self):
        for _ in range(4):
            self.app.processEvents()

    def assert_cards_complete(self, cards):
        self.assertTrue(cards)
        for card in cards:
            for label in (card.avatar_label, card.author_label, card.time_label, card.body_label):
                self.assertTrue(label.isVisible(), label)
                self.assertGreater(label.width(), 0)
            self.assertGreater(card.body_label.width(), 40)
            self.assertTrue(card.body_label.text())
            self.assertLess(card.avatar_label.x(), 30)          # left, never centred alone

    def test_narrow_widths_keep_text(self):
        for i in range(5):
            self.w.handle_incoming_signal(member(i))
        for width in (ui.MIN_WINDOW_WIDTH, 360, 300):
            self.w.resize(width, 700)
            self.settle()
            self.assert_cards_complete(self.cards())

    def test_zoomed_font_keeps_text(self):
        font = self.app.font()
        self.addCleanup(self.app.setFont, QFont(font))
        big = QFont(font)
        big.setPointSizeF(font.pointSizeF() * 1.5 if font.pointSizeF() > 0 else 14)
        self.app.setFont(big)
        for i in range(3):
            self.w.handle_incoming_signal(member(i))
        self.w.resize(ui.MIN_WINDOW_WIDTH, 700)
        self.settle()
        self.assert_cards_complete(self.cards())

    def test_burst_of_messages_is_capped_and_complete(self):
        for i in range(ui.DiscordChannelMonitorWindow.MAX_CARDS + 40):
            self.w.handle_incoming_signal(member(i))
        self.settle()
        cards = self.cards()
        self.assertEqual(len(cards), ui.DiscordChannelMonitorWindow.MAX_CARDS)
        self.assertIn(f"message number {ui.DiscordChannelMonitorWindow.MAX_CARDS + 39}", cards[0].body_label.text())
        self.assert_cards_complete(cards[:5])

    def test_name_and_language_refresh_never_recreate_widgets(self):
        for i in range(3):
            self.w.handle_incoming_signal(member(i))
        self.settle()
        before = [(c.author_label, c.body_label, c.time_label) for c in self.cards()]
        self.w.names.update_from_event("GUILD_CREATE", {"id": "777", "name": "Alpha",
                                                        "channels": [{"id": "555", "name": "trades"}]})
        self.w._names_updated()
        self.w.set_ui_language("en")
        # No event processing in between: the cards must be complete immediately.
        after = [(c.author_label, c.body_label, c.time_label) for c in self.cards()]
        self.assertEqual(before, after)
        self.assertEqual(self.cards()[0].where_label.full_text(), "Alpha · #trades")
        self.settle()
        self.assert_cards_complete(self.cards())


class TestSingleLineCardHeader(WindowCase):
    def test_name_server_channel_and_time_on_one_line(self):
        w = self.make_window()
        w.handle_incoming_signal({"id": "1", "channel_id": "555", "guild_id": "777",
                                  "timestamp": "2026-12-10T15:00:00+00:00",
                                  "author": {"id": "5", "username": "junk_man"}, "content": "hello"})
        w.resize(420, 640)
        w.show()
        self.app.processEvents()
        card = w.signals_container.findChildren(ui.DiscordMessageCard)[0]
        a, where = card.author_label, card.where_label
        time_label = [l for l in card.findChildren(ui.QLabel) if l.text().endswith(" ET")][0]
        # same row, left-to-right: name | server · #channel | time
        self.assertEqual(a.geometry().center().y() // 4, where.geometry().center().y() // 4)
        self.assertLess(a.geometry().right(), where.geometry().left())
        self.assertLessEqual(where.geometry().right(), time_label.geometry().left())
        self.assertEqual(a.elided_text(), "junk_man")
        self.assertIn("#555", where.full_text())
        self.assertEqual(time_label.text(), "10:00:00 ET")
        self.assertIn("12-10 10:00:00", time_label.toolTip())


if __name__ == "__main__":
    unittest.main()
