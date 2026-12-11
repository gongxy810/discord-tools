"""Role/user/channel mentions resolve everywhere; double-click copies contract or text."""
import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

import ui_window as ui
from name_cache import NameCache
from signal_tools import resolve_mentions

APP = QApplication.instance() or QApplication([])


def msg(content, **extra):
    m = {"id": "900000000000000001", "channel_id": "111111111111111111", "guild_id": "222222222222222222",
         "content": content, "timestamp": "2026-12-11T14:30:00+00:00",
         "author": {"id": "333333333333333333", "username": "dennis"}}
    m.update(extra)
    return m


class TestNameCacheRoles(unittest.TestCase):
    def setUp(self):
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = NameCache(os.path.join(tmp.name, "names.json"))

    def test_guild_create_maps_roles_and_channels(self):
        self.cache.update_from_guild({"id": "222222222222222222", "name": "G",
                                      "roles": [{"id": "444444444444444444", "name": "Alerts"}],
                                      "channels": [{"id": "111111111111111111", "name": "spx"}]})
        self.assertEqual(self.cache.role_name("444444444444444444"), "Alerts")
        self.assertEqual(self.cache.guild_of("111111111111111111"), "222222222222222222")
        self.assertTrue(self.cache.roles_known("222222222222222222"))

    def test_missing_roles_reported_then_resolved_via_rest(self):
        self.assertIn(("roles", "555555555555555555"),
                      set(self.cache.missing((), (), ("555555555555555555",))))
        self.cache.set_roles("555555555555555555", [{"id": "666666666666666666", "name": "VIP"}])
        self.assertEqual(self.cache.missing((), (), ("555555555555555555",)), [])
        self.assertEqual(self.cache.role_name("666666666666666666"), "VIP")

    def test_resolve_hit_and_miss(self):
        self.cache.set_roles("222222222222222222", [{"id": "444444444444444444", "name": "Alerts"}])
        text = "<@&444444444444444444> <@&777777777777777777> <@333333333333333333> <#111111111111111111>"
        out = resolve_mentions(text, self.cache, {"mentions": [{"id": "333333333333333333", "username": "dennis"}]})
        self.assertIn("@Alerts", out)
        self.assertNotIn("<@&444444444444444444>", out)
        self.assertIn("@dennis", out)
        self.assertNotIn("<@333333333333333333>", out)


class TestDoubleClickCopy(unittest.TestCase):
    def setUp(self):
        QApplication.clipboard().clear()

    def card(self, content):
        c = ui.DiscordMessageCard(msg(content), theme="dark")
        self.addCleanup(c.deleteLater)
        return c

    def dclick(self, widget):
        with mock.patch.object(ui.CopiedBadge, "flash"):
            QTest.mouseDClick(widget, Qt.MouseButton.LeftButton)
        return QApplication.clipboard().text()

    def test_card_contracts(self):
        for content, want in (("BTO 712C @ 1.20", "712C"), ("SPX 7070p 0dte", "SPX 7070p"),
                              ("QQQ 645c here", "QQQ 645c")):
            c = self.card(content)
            got = self.dclick(c.body_label)
            self.assertTrue(got)
            self.assertIn(want.lower(), got.lower())

    def test_card_no_contract_copies_whole_text(self):
        c = self.card("market looks choppy today")
        self.assertEqual(self.dclick(c), "market looks choppy today")

    def test_favorite_row_and_pinned_bar(self):
        m = msg("SPX 7070p now")
        row = ui.FavoriteMessageRow(m, theme="dark")
        self.addCleanup(row.deleteLater)
        self.assertIn("7070p", self.dclick(row.body))
        bar = ui.PinnedEntryBar(theme="dark")
        self.addCleanup(bar.deleteLater)
        bar.set_message(msg("plain words"))
        self.assertEqual(self.dclick(bar.body), "plain words")

    def test_favorite_and_pinned_show_readable_mentions(self):
        cache = mock.Mock()
        cache.role_name.side_effect = lambda rid: "Alerts" if rid == "444444444444444444" else ""
        cache.user_name.return_value = ""
        cache.channel_name.return_value = ""
        with mock.patch.object(ui.DiscordMessageCard, "name_cache", cache, create=True):
            row = ui.FavoriteMessageRow(msg("<@&444444444444444444> SPX"), theme="dark")
            self.addCleanup(row.deleteLater)
            bar = ui.PinnedEntryBar(theme="dark")
            self.addCleanup(bar.deleteLater)
            bar.set_message(msg("<@&999999999999999999> go"))
        self.assertNotIn("444444444444444444", row.body.text())
        self.assertNotIn("999999999999999999", bar.body.text())

    def test_link_click_still_opens(self):
        c = self.card("x")
        with mock.patch.object(ui, "open_message_link") as op:
            QTest.mouseClick(c.time_label, Qt.MouseButton.LeftButton)
        op.assert_called_once()


class TestCopiedBadge(unittest.TestCase):
    def test_badge_is_passive_rounded_and_fades(self):
        for theme in ("dark", "light"):
            b = ui.CopiedBadge.flash("Copied", theme)
            self.addCleanup(lambda b=b: None if ui.sip.isdeleted(b) else b.deleteLater())
            flags = b.windowFlags()
            self.assertTrue(flags & Qt.WindowType.FramelessWindowHint)
            self.assertTrue(flags & Qt.WindowType.WindowDoesNotAcceptFocus)
            self.assertTrue(b.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
            self.assertTrue(b.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
            self.assertTrue(b.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
            fill, _border, _ink = b.colors()
            self.assertLess(fill.alpha(), 255)
            self.assertEqual(b.fade.endValue(), 0.0)
            self.assertLess(b.height(), 40)
            b.grab()   # paints without error

    def test_only_one_badge_at_a_time(self):
        a = ui.CopiedBadge.flash("Copied")
        b = ui.CopiedBadge.flash("Copied")
        self.addCleanup(b.deleteLater)
        self.assertFalse(a.isVisible())
        self.assertIs(ui.CopiedBadge._current, b)

    def test_copy_uses_badge_with_anchor_theme(self):
        anchor = ui.QWidget()
        anchor.theme = "light"
        self.addCleanup(anchor.deleteLater)
        with mock.patch.object(ui.CopiedBadge, "flash") as flash:
            ui.copy_to_clipboard("712C", anchor)
        self.assertEqual(flash.call_args[0][1], "light")
        self.assertEqual(QApplication.clipboard().text(), "712C")


if __name__ == "__main__":
    unittest.main()
