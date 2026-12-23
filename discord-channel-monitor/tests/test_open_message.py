"""Message links, and click-to-open in Discord. Offline: nothing is launched."""
import unittest
from unittest import mock

import message_links

try:
    from window_case import FAV, MessageWindowCase, msg
except ImportError:
    from tests.window_case import FAV, MessageWindowCase, msg
import ui_window as ui
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

LEFT = Qt.MouseButton.LeftButton
LINK = "https://discord.com/channels/777/123/5"


class TestLinks(unittest.TestCase):
    def test_both_link_forms(self):
        self.assertEqual(message_links.message_link(msg(5)), "discord://-/channels/777/123/5")
        self.assertEqual(message_links.web_message_link(msg(5)), LINK)
        for bad in (None, {}, {"id": "5"}, {"id": "x", "channel_id": "1"}):
            self.assertEqual((message_links.message_link(bad), message_links.web_message_link(bad)), ("", ""))

    def test_strip_jump_links(self):
        for text, want in ((f"TRIM {LINK}", "TRIM"), (f"a <{LINK}> b", "a b"), (f"see [this entry]({LINK}) now", "see this entry now"),
                           (f"line 1\n{LINK}\nline 3", "line 1\n\nline 3"), (LINK, ""), ("https://discord.com/channels/@me/1/2", ""),
                           ("https://example.com/a  b", "https://example.com/a  b"), ("https://discord.com/invite/x", "https://discord.com/invite/x")):
            self.assertEqual(message_links.strip_jump_links(text), want)


class TestJump(MessageWindowCase):
    def wait(self):
        QTest.qWait(QApplication.doubleClickInterval() + 80)

    def test_click_anywhere_opens_the_message_once(self):
        w = self.window()
        w.resize(520, 760)
        w.handle_incoming_signal(msg(5))
        w.handle_incoming_signal(msg(6, channel=FAV))
        w.handle_incoming_signal(msg(7, channel=FAV, content="TRIM half here"))
        w.show()
        card = self.cards(w)[0]
        fav = w.favorites_section.cards[FAV]
        row = fav.recent_layout.itemAt(0).widget()
        targets = [(card.body_label, "123/5"), (card.author_label, "123/5"), (card, "123/5"),
                   (fav.pin_bar.body, f"{FAV}/6"), (row.body, f"{FAV}/7")]
        for widget, path in targets:
            self.launch.reset_mock()
            self.assertEqual(widget.cursor().shape(), Qt.CursorShape.PointingHandCursor)
            QTest.mouseClick(widget, LEFT, pos=QPoint(3, 3))
            self.wait()
            self.assertEqual(self.launch.call_args_list, [mock.call(f"discord://-/channels/777/{path}")], widget)
        self.assertIn("Discord", card.toolTip())

    def test_double_click_copies_without_jumping(self):
        w = self.window()
        w.handle_incoming_signal(msg(5))
        w.show()
        body = self.cards(w)[0].body_label
        with mock.patch.object(ui.CopiedBadge, "flash"):
            QTest.mouseClick(body, LEFT)
            QTest.mouseDClick(body, LEFT)
            QTest.mouseRelease(body, LEFT)
        self.assertEqual(QApplication.clipboard().text(), "SPX 7000c")
        self.wait()
        self.launch.assert_not_called()

    def test_drag_right_click_and_buttons_do_not_jump(self):
        w = self.window()
        w.resize(520, 760)
        w.handle_incoming_signal(msg(5, content="BTO SPX 7000c @ 2.10 small size", attachments=[
            {"url": "https://example.com/plan.pdf", "filename": "plan.pdf", "content_type": "application/pdf"}]))
        w.handle_incoming_signal(msg(6, channel=FAV))
        w.show()
        card = self.cards(w)[0]
        QTest.mousePress(card.body_label, LEFT, pos=QPoint(3, 5))
        QTest.mouseRelease(card.body_label, LEFT, pos=QPoint(90, 5))
        with mock.patch.object(ui.QDesktopServices, "openUrl", return_value=True) as open_url:
            QTest.mouseClick(card.link_buttons[0], LEFT)
        open_url.assert_called_once()
        QTest.mousePress(card.body_label, Qt.MouseButton.RightButton)
        QTest.mouseRelease(card.body_label, Qt.MouseButton.RightButton)
        QTest.mouseClick(w.favorites_section.cards[FAV].pin_bar.close_button, LEFT)
        self.wait()
        self.launch.assert_not_called()

    def test_missing_ids_degrade_quietly(self):
        card = ui.DiscordMessageCard({"content": "old note", "channel_id": "", "author": {}})
        self.addCleanup(card.deleteLater)
        self.assertEqual((card.toolTip(), card.cursor().shape()), ("", Qt.CursorShape.ArrowCursor))
        QTest.mouseClick(card.body_label, LEFT)
        self.assertFalse(ui.open_message_link(card.message))
        self.wait()
        self.launch.assert_not_called()

    def test_old_history_without_server_id_uses_the_name_cache(self):
        w = self.window()
        w.names.learn_from_message(msg(1))
        self.assertTrue(ui.open_message_link(msg(5, guild=None)))
        self.launch.assert_called_once_with("discord://-/channels/777/123/5")

    def test_browser_fallback_without_discord_app(self):
        self.launch.return_value = False
        with mock.patch("discord_jump.webbrowser.open", return_value=True) as browser:
            self.assertTrue(ui.open_message_link(msg(5)))
        browser.assert_called_once_with(LINK)

    def test_raw_links_are_hidden_in_the_list(self):
        w = self.window()
        w.handle_incoming_signal(msg(5, content=f"TRIM SPX 7000c {LINK}"))
        w.handle_incoming_signal(msg(6, content=LINK))
        newest, older = self.cards(w)
        self.assertEqual(older.body_label.text(), "TRIM SPX 7000c")
        self.assertEqual(newest.body_label.text(), ui.tr("card.jump_link"))
        self.assertIn(LINK, older.message["content"])          # the stored message is untouched


if __name__ == "__main__":
    unittest.main()
