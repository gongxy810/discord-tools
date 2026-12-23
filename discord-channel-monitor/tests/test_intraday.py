"""Intraday features: readable mentions, copy / deep link, keyword routing, close-out
pop-ups, reconnect recovery of missed Favorite signals, ET presets, the quick filter and
the tray menu. Offline: no network, no sound, no external process."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication

import i18n
import keyword_rules
import mentions
import message_links
import signal_tools
from name_cache import NameCache

try:
    from window_case import WindowCase
except ImportError:
    from tests.window_case import WindowCase
import ui_window as ui

FAV = "1200000000000000001"
ROLE = "1461072290484584647"


def fav_msg(i, content, channel=FAV):
    return {"id": str(500 + i), "channel_id": channel, "guild_id": "888", "timestamp": "2026-01-02T15:04:05+00:00",
            "content": content, "author": {"id": "77", "username": "caller"}, "embeds": [], "attachments": []}


def member_msg(i, content):
    return {"id": str(900 + i), "channel_id": "555", "guild_id": "777", "timestamp": "2026-01-02T15:04:05+00:00",
            "content": content, "author": {"id": "42", "username": "junk_man"}, "embeds": [], "attachments": []}


# ------------------------------------------------------------------ pure helpers
class TestSignalTools(unittest.TestCase):
    def names(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return NameCache(Path(tmp.name) / "names.json")

    def test_mentions_resolved_from_cache_and_degrade(self):
        names = self.names()
        text = f"Lotto 712C @ 28 <@&{ROLE}> <@123456> <@!123456> <#555555>"
        self.assertEqual(mentions.resolve_mentions(text), "Lotto 712C @ 28 @role @user @user #channel")
        names.update_from_guild({"id": "888", "name": "G", "roles": [{"id": ROLE, "name": "Alerts"}],
                                 "channels": [{"id": "555555", "name": "trades"}]})
        names.learn_from_message({"author": {"id": "1"}, "mentions": [{"id": "123456", "username": "rowdy"}]})
        self.assertEqual(mentions.resolve_mentions(text, names), "Lotto 712C @ 28 @Alerts @rowdy @rowdy #trades")
        names.update_from_event("GUILD_ROLE_UPDATE", {"guild_id": "888", "role": {"id": ROLE, "name": "Signals"}})
        self.assertIn("@Signals", mentions.resolve_mentions(text, names))

    def test_inline_mentions_win_without_cache(self):
        msg = {"mentions": [{"id": "123456", "global_name": "Rowdy"}]}
        self.assertEqual(mentions.resolve_mentions("hi <@123456>", None, msg), "hi @Rowdy")

    def test_contract_extraction(self):
        cases = {"SPX 7070p": "SPX 7070p", "$QQQ 645C @ 1.20": "QQQ 645c", "IWM C 266": "IWM 266c",
                 "BTO $QQQ 720p 10/19 @0.70": "QQQ 720p", "Lotto size 712C @ 28": "712c",
                 "good morning": "", "SPY 600 calls": ""}
        for text, expected in cases.items():
            self.assertEqual(signal_tools.extract_contract(text), expected, text)

    def test_message_link(self):
        self.assertEqual(message_links.message_link({"id": "3", "channel_id": "2", "guild_id": "1"}),
                         "discord://-/channels/1/2/3")
        self.assertEqual(message_links.message_link({"id": "3", "channel_id": "2"}), "discord://-/channels/@me/2/3")
        self.assertEqual(message_links.message_link({"channel_id": "2"}), "")

    def test_keyword_rules(self):
        rules = keyword_rules.KeywordRules()
        self.assertEqual(rules.classify("BTO QQQ 645c"), "strong")
        self.assertEqual(rules.classify("ALL OUT here"), "strong")
        self.assertEqual(rules.classify("gm traders"), "noise")
        self.assertEqual(rules.classify("recap: ENTRY was great"), "noise")      # noise wins
        self.assertEqual(rules.classify("gmail is down"), "")                     # whole words only
        self.assertEqual(rules.classify("nothing to see"), "")
        broken = keyword_rules.KeywordRules(strong="ENTRY|(oops", noise="")
        self.assertEqual(broken.classify("ENTRY now"), "strong")                  # invalid regex -> literal words
        self.assertFalse(keyword_rules.rule_is_valid("(oops"))
        self.assertEqual(keyword_rules.KeywordRules(strong="", noise="").classify("ENTRY"), "")

    def test_close_and_trade_signals(self):
        self.assertTrue(signal_tools.is_close_signal("Stopped out at b/e"))
        self.assertTrue(signal_tools.is_close_signal("ALL OUT"))
        self.assertFalse(signal_tools.is_close_signal("Current entry SPX 7070p @ 3"))
        self.assertTrue(signal_tools.is_trade_signal("BTO $QQQ 720p 10/19 @0.70"))
        self.assertFalse(signal_tools.is_trade_signal("good morning"))


# ------------------------------------------------------------------ window
class IntradayCase(WindowCase):
    def window(self, **cfg):
        cfg.setdefault("active_hours_enabled", False)
        cfg.setdefault("favorite_channels", [{"channel_id": FAV}])
        w = self.make_window(**cfg)
        self.addCleanup(lambda: [t.close() for t in w.toast_stack()])
        self.addCleanup(i18n.set_language, "zh")
        return w

    def cards(self, w):
        return w.signals_container.findChildren(ui.DiscordMessageCard)


class TestCardActions(IntradayCase):
    def test_card_body_mentions_copy_and_link(self):
        w = self.window()
        w.names.update_from_guild({"id": "777", "name": "G", "roles": [{"id": ROLE, "name": "Alerts"}]})
        w.handle_incoming_signal(member_msg(1, f"SPX 7070p @ 3.2 <@&{ROLE}> <@424242>"))
        card = self.cards(w)[0]
        self.assertEqual(card.body_label.text(), "SPX 7070p @ 3.2 @Alerts @user")
        card.mouseDoubleClickEvent(QMouseEvent(QEvent.Type.MouseButtonDblClick, QPointF(5, 5), QPointF(5, 5),
                                               Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                                               Qt.KeyboardModifier.NoModifier))
        self.assertEqual(QApplication.clipboard().text(), "SPX 7070p")
        menu = ui.message_menu(card, card.message, card.body_text())
        texts = [a.text() for a in menu.actions()]
        self.assertEqual(texts, ["复制正文", "复制合约 SPX 7070p", "在 Discord 中打开"])
        menu.actions()[0].trigger()
        self.assertEqual(QApplication.clipboard().text(), card.body_text())
        with patch.object(ui, "launch_discord", return_value=True) as launch:
            release = QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(2, 2), QPointF(2, 2),
                                  Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
            self.assertTrue(card.eventFilter(card.time_label, release))
        self.assertEqual(launch.call_args[0][0], "discord://-/channels/777/555/901")

    def test_toast_uses_readable_text_and_opens_link(self):
        w = self.window()
        w.handle_incoming_signal(member_msg(2, "QQQ 645c <@424242>"))
        toast = w._active_toast
        self.assertEqual(toast.parsed["content"], "QQQ 645c @user")
        self.assertEqual(message_links.message_link(toast.parsed), "discord://-/channels/777/555/902")
        texts = [a.text() for a in ui.message_menu(toast, toast.parsed, toast.parsed["content"]).actions()]
        self.assertIn("复制合约 QQQ 645c", texts)


class TestKeywordRouting(IntradayCase):
    def test_ordinary_noise_card_only_strong_highlighted(self):
        w = self.window()
        w.handle_incoming_signal(member_msg(3, "gm everyone"))
        self.assertIsNone(w._active_toast)                     # noise: no pop-up
        self.assertEqual(self.cards(w)[0].rule, "noise")
        self.assertFalse(self.cards(w)[0].highlight)
        w.handle_incoming_signal(member_msg(4, "BTO QQQ 645c @ 1.2"))
        self.assertTrue(w._active_toast.card.highlight)       # strong: highlighted pop-up
        strong_card = [c for c in self.cards(w) if c.rule == "strong"][0]
        self.assertTrue(strong_card.highlight)

    def test_favorite_noise_gets_no_pinned_popup(self):
        w = self.window()
        w.handle_incoming_signal(fav_msg(1, "good morning team"))
        self.assertEqual(w.toast_stack(), [])
        w.handle_incoming_signal(fav_msg(2, "Current entry SPX 7070p @ 3"))
        self.assertEqual(len(w._favorite_toasts), 1)

    def test_custom_rules_from_settings(self):
        w = self.window(strong_keywords="ROCKET", noise_keywords="lunch")
        self.assertEqual(w.keyword_rules().classify("ROCKET time"), "strong")
        self.assertEqual(w.keyword_rules().classify("BTO QQQ"), "")
        dlg = ui.SettingsDialog(w, dict(w.config))
        self.addCleanup(dlg.close)
        dlg.noise_input.setText("(bad")
        self.assertTrue(dlg.noise_input.property("invalid"))
        self.assertEqual(dlg.get_settings()["strong_keywords"], "ROCKET")


class TestCloseOut(IntradayCase):
    def test_stop_out_turns_popup_closed_and_hides_after_30s(self):
        w = self.window()
        w.handle_incoming_signal(fav_msg(10, "Current entry SPX 7070p @ 3"))
        entry = w._favorite_toasts[FAV]
        self.assertFalse(entry.closed_out)
        self.assertFalse(entry.hide_timer.isActive())
        w.handle_incoming_signal(fav_msg(11, "STOP OUT SPX 7070p"))
        closed = w._favorite_toasts[FAV]
        self.assertIsNot(closed, entry)
        self.assertTrue(closed.closed_out)
        self.assertTrue(closed.state_label.isVisibleTo(closed))
        self.assertEqual(closed.state_label.text(), "已平仓 · 30 秒后收起")
        self.assertEqual(closed.hide_timer.interval(), 30_000)
        closed._countdown()
        self.assertEqual(closed.state_label.text(), "已平仓 · 29 秒后收起")
        closed.hide_timer.timeout.emit()
        self.app.processEvents()
        self.assertNotIn(FAV, w._favorite_toasts)


class TestReconnectRecovery(IntradayCase):
    def test_disconnect_notice_and_missed_signals_recovered_once(self):
        w = self.window()
        w.history.save(FAV, [fav_msg(100, "old")])
        w._connected = True
        with patch.object(w, "notify_tray") as notify:
            w._connection_status(w._generation, "🟡 断开 (timeout)，10秒后重连 (1/5)")
            notify.assert_not_called()                     # brief drops stay quiet...
            w._tray_drop_timer().timeout.emit()            # ...a lasting one is announced
        notify.assert_called_once()
        self.assertTrue(w.connection_notice.isVisibleTo(w))
        self.assertEqual(w.connection_notice.text(), i18n.tr("status.disconnected_notice"))
        self.assertEqual(w._fav_watermark, {FAV: 600})
        # catch-up stored what was missed (plus the old one again: deduplicated by id)
        w.history.save(FAV, [fav_msg(100, "old"), fav_msg(101, "Current entry SPX 7070p @ 3"),
                             fav_msg(102, "TRIM half"), fav_msg(103, "ALL OUT"), fav_msg(104, "runner gone")])
        recovered = w.recover_missed_favorites()
        self.assertEqual([m["id"] for m in recovered], ["602", "603", "604"])   # newest 3 only
        self.assertEqual(len(w._favorite_toasts), 1)
        self.assertIn("runner", w._favorite_toasts[FAV].parsed["content"])
        self.assertEqual(w.recover_missed_favorites(), [])                      # watermark consumed
        self.assertFalse(w.favorite_popup(fav_msg(104, "runner gone")))         # id already popped

    def test_no_recovery_without_prior_connection(self):
        w = self.window()
        w._connected = False
        w._connection_status(w._generation, "🟡 断开 (x)，10秒后重连 (1/5)")
        self.assertIsNone(w._fav_watermark)


class TestPresets(IntradayCase):
    def test_et_presets_fill_schedule(self):
        w = self.window(active_hours_enabled=True)
        dlg = ui.SettingsDialog(w, dict(w.config))
        self.addCleanup(dlg.close)
        dlg.preset_buttons["regular"].click()
        s = dlg.get_settings()
        self.assertEqual((s["active_hours_enabled"], s["active_start"], s["active_end"]), (True, "09:25", "16:05"))
        dlg.preset_buttons["extended"].click()
        s = dlg.get_settings()
        self.assertEqual((s["active_start"], s["active_end"]), ("08:00", "17:00"))
        dlg.preset_buttons["all_day"].click()
        self.assertFalse(dlg.get_settings()["active_hours_enabled"])
        self.assertEqual(len(dlg.preset_buttons), 3)
        for code, text in (("en", "All day"), ("fr", "Journée"), ("zh", "全天监听")):
            w.set_ui_language(code)
            self.assertEqual(dlg.preset_buttons["all_day"].text(), text)


class TestQuickFilter(IntradayCase):
    def test_search_and_signals_only(self):
        w = self.window()
        for i, text in enumerate(["SPX 7070p @ 3 BTO", "QQQ 645c looking good", "lunch break", "STOP OUT spx"]):
            w.handle_incoming_signal(member_msg(20 + i, text))
        visible = lambda: sorted(c.body_text() for c in self.cards(w) if not c.isHidden())
        w.search_input.setText("spx")
        w._search_timer.timeout.emit()
        w.apply_source_filter()
        self.assertEqual(visible(), ["SPX 7070p @ 3 BTO", "STOP OUT spx"])
        w.search_input.clear()
        w._search_timer.timeout.emit()
        w.apply_source_filter()
        w.signals_only_btn.setChecked(True)
        w.apply_source_filter()          # flush the debounced pass
        self.assertNotIn("lunch break", visible())
        self.assertIn("SPX 7070p @ 3 BTO", visible())
        w.handle_incoming_signal(member_msg(30, "just chatting"))       # new cards obey the filter
        self.assertNotIn("just chatting", visible())
        w.signals_only_btn.setChecked(False)
        w.apply_source_filter()          # flush the debounced pass
        self.assertEqual(len(visible()), 5)


class TestTrayMenu(IntradayCase):
    def test_actions_unique_and_working(self):
        w = self.window()
        texts = [a.text() for a in w.tray_menu.actions() if not a.isSeparator()]
        self.assertEqual(len(texts), len(set(texts)))
        self.assertEqual(len(texts), len(w.TRAY_ACTIONS))
        w.retranslate_tray()
        w.retranslate_tray()
        self.assertEqual(len([a for a in w.tray_menu.actions() if not a.isSeparator()]), len(w.TRAY_ACTIONS))
        # clear pop-ups
        w.handle_incoming_signal(fav_msg(40, "Current entry SPX 7070p @ 3"))
        w.handle_incoming_signal(member_msg(41, "QQQ 645c"))
        w.tray_actions["clear_toasts"].trigger()
        self.app.processEvents()
        self.assertEqual(w.toast_stack(), [])
        # theme
        before = w.theme
        w.tray_actions["toggle_theme"].trigger()
        self.assertNotEqual(w.theme, before)
        # mute (kept in step with the header button)
        w.tray_actions["mute"].trigger()
        self.assertFalse(w.sound_enabled())
        w.toggle_sound()
        self.assertFalse(w.tray_actions["mute"].isChecked())
        # config folder: no real Explorer window
        with patch("subprocess.Popen") as popen, patch.object(ui.QDesktopServices, "openUrl") as open_url:
            w.tray_actions["open_config"].trigger()
        self.assertTrue(popen.called or open_url.called)
        for code, text in (("en", "Clear all pop-ups"), ("fr", "Fermer toutes les fenêtres")):
            w.set_ui_language(code)
            self.assertEqual(w.tray_actions["clear_toasts"].text(), text)


if __name__ == "__main__":
    unittest.main()
