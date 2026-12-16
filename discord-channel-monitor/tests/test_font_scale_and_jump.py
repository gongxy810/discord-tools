"""Message text scale (A- / A+) and click-to-open in Discord. Offline: nothing is launched."""
import unittest
from unittest import mock

import font_scale
import signal_tools as st

try:
    from test_signals_toast_settings import WindowCase
except ImportError:
    from tests.test_signals_toast_settings import WindowCase
import ui_window as ui
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLabel

LEFT = Qt.MouseButton.LeftButton
FAV = "1100000000000000900"
LINK = "https://discord.com/channels/777/123/5"


def msg(i, channel="123", content="SPX 7000c @ 2.10", guild="777", **extra):
    return dict({"id": str(i), "channel_id": channel, "guild_id": guild, "content": content,
                 "timestamp": "2026-01-02T15:04:05+00:00",
                 "author": {"id": "42", "username": "someone"}, "embeds": [], "attachments": []}, **extra)


class TestScaleValue(unittest.TestCase):
    def tearDown(self):
        font_scale.set_scale(1.0)

    def test_normalize(self):
        for raw, want in ((1, 1.0), ("1.2", 1.2), (1.26, 1.3), (0.1, 0.8), (9, 1.6), (None, 1.0), ("x", 1.0),
                          (float("nan"), 1.0), (float("inf"), 1.6), ([], 1.0)):
            self.assertEqual(font_scale.normalize(raw), want, raw)

    def test_ten_percent_steps_cover_the_range(self):
        value, seen = font_scale.set_scale(0.8), []
        while value not in seen:
            seen.append(value)
            value = font_scale.set_scale(value + font_scale.STEP)
        self.assertEqual(seen, [0.8, 0.9, 1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6])


class Base(WindowCase):
    def setUp(self):
        self.addCleanup(font_scale.set_scale, 1.0)
        patcher = mock.patch.object(ui, "launch_discord", return_value=True)
        self.launch = patcher.start()
        self.addCleanup(patcher.stop)

    def window(self, **cfg):
        w = self.make_window(active_hours_enabled=False, favorite_channels=[{"channel_id": FAV}], **cfg)
        self.addCleanup(lambda: [t.close() for t in w.toast_stack()])
        w._loading_history = False
        return w

    @staticmethod
    def cards(w):
        items = (w.signals_layout.itemAt(i).widget() for i in range(w.signals_layout.count()))
        return [c for c in items if isinstance(c, ui.DiscordMessageCard)]


class TestScaleInWindow(Base):
    def px(self, label):
        label.ensurePolished()
        return label.font().pixelSize()

    def test_buttons_scale_messages_not_toolbar_and_save(self):
        w = self.window()
        w.resize(520, 760)
        w.handle_incoming_signal(msg(1, content="BTO SPX 7000c @ 2.10 " * 8))
        w.handle_incoming_signal(msg(2, channel=FAV))
        w.show()
        card, fav = self.cards(w)[0], w.favorites_section.cards[FAV]
        sizes = [b.size() for b in w.header_buttons]
        title = self.px(w.title_lbl)
        height, margin = card.sizeHint().height(), card.layout().contentsMargins().top()
        for _ in range(6):
            w.font_up_btn.click()
        self.assertEqual(w.config["font_scale"], 1.6)
        w.flush_config()
        self.assertLess(len(self.saved), 6)      # debounced: not one write per click
        self.assertEqual(self.saved[-1]["font_scale"], 1.6)
        self.assertEqual([self.px(x) for x in (card.body_label, card.where_label, card.time_label, card.author_label)],
                         [19, 16, 16, 19])
        self.assertEqual(self.px(fav.pin_bar.body), 21)
        self.assertEqual(w.filter_labels[0].font().pixelSize(), 19)      # 12px × 1.6, as in Settings
        self.assertGreater(card.sizeHint().height(), height)
        self.assertGreater(card.layout().contentsMargins().top(), margin)
        self.assertEqual([b.size() for b in w.header_buttons], sizes)
        self.assertEqual(self.px(w.title_lbl), title)
        self.assertFalse(w.font_up_btn.isEnabled())
        self.assertIn("160", w.font_down_btn.toolTip())
        w.font_down_btn.click()
        self.assertTrue(w.font_up_btn.isEnabled())
        self.assertEqual(w.config["font_scale"], 1.5)

    def test_saved_scale_is_restored_and_bad_values_are_ignored(self):
        w = self.window(font_scale=1.4)
        w.handle_incoming_signal(msg(1))
        self.assertEqual(self.px(self.cards(w)[0].body_label), 17)
        self.window(font_scale="broken")
        self.assertEqual(font_scale.scale(), 1.0)

    def test_nothing_is_cut_off_at_any_scale(self):
        w = self.window()
        w.resize(w.minimumWidth(), 760)
        w.handle_incoming_signal(msg(1, content="BTO SPX 7000c @ 2.10, stop below 1.60, small size " * 4))
        w.handle_incoming_signal(msg(2, channel=FAV, content="BTO SPX 7000c @ 2.10, stop below 1.60 " * 4))
        w.show()
        for value in (0.8, 1.0, 1.3, 1.6):
            font_scale.set_scale(value - 0.1 if value > 0.8 else 0.9)
            w.step_font_scale(1 if value > 0.8 else -1)
            for _ in range(5):
                QApplication.processEvents()
            self.assertLessEqual(self.cards(w)[0].width(), w.scroll.viewport().width())
            for label in w.signals_container.findChildren(QLabel) + w.favorites_section.findChildren(QLabel):
                if label.isVisible() and label.text() and not isinstance(label, ui.ImageThumb):
                    need = label.heightForWidth(label.width()) if label.wordWrap() else label.fontMetrics().height()
                    self.assertGreaterEqual(label.height(), need, (value, label.text()[:30]))


class TestLinks(unittest.TestCase):
    def test_both_link_forms(self):
        self.assertEqual(st.message_link(msg(5)), "discord://-/channels/777/123/5")
        self.assertEqual(st.web_message_link(msg(5)), LINK)
        for bad in (None, {}, {"id": "5"}, {"id": "x", "channel_id": "1"}):
            self.assertEqual((st.message_link(bad), st.web_message_link(bad)), ("", ""))

    def test_strip_jump_links(self):
        for text, want in ((f"TRIM {LINK}", "TRIM"), (f"a <{LINK}> b", "a b"), (f"see [this entry]({LINK}) now", "see this entry now"),
                           (f"line 1\n{LINK}\nline 3", "line 1\n\nline 3"), (LINK, ""), ("https://discord.com/channels/@me/1/2", ""),
                           ("https://example.com/a  b", "https://example.com/a  b"), ("https://discord.com/invite/x", "https://discord.com/invite/x")):
            self.assertEqual(st.strip_jump_links(text), want)


class TestJump(Base):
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


class TestToastsStayOnTop(Base):
    def test_toast_flags_and_reraise_on_activation(self):
        from PyQt6.QtCore import Qt
        w = self.window()
        toast = ui.MessageToast(w, {"author": "A", "content": "hi", "channel_id": "1"}, "10:00", persistent=True)
        flags = toast.windowFlags()
        for f in (Qt.WindowType.WindowStaysOnTopHint, Qt.WindowType.Tool, Qt.WindowType.WindowDoesNotAcceptFocus):
            self.assertTrue(flags & f)
        w._favorite_toasts["1"] = toast
        toast.show()
        self.addCleanup(toast.close)
        with mock.patch.object(toast, "raise_") as raised:
            w.raise_toasts()
        raised.assert_called_once()


class TestToastColumn(unittest.TestCase):
    A = ui.QRect(0, 0, 1920, 1040)

    def test_left_first_with_gap(self):
        x, w = ui.toast_column(ui.QRect(1000, 50, 470, 800), self.A, 372)
        self.assertEqual((x, w), (1000 - 10 - 372, 372))

    def test_right_when_left_has_no_room(self):
        x, w = ui.toast_column(ui.QRect(100, 50, 470, 800), self.A, 372)
        self.assertEqual((x, w), (100 + 470 + 10, 372))

    def test_squeezed_inside_screen(self):
        small = ui.QRect(0, 0, 700, 800)
        x, w = ui.toast_column(ui.QRect(150, 0, 400, 800), small, 372)
        self.assertGreaterEqual(x, 0)
        self.assertLessEqual(x + w, 700)
        self.assertGreaterEqual(w, ui.TOAST_MIN_WIDTH)
        self.assertLess(w, 372)


class TestNewKeywords(unittest.TestCase):
    def rules(self):
        from signal_tools import KeywordRules
        return KeywordRules()

    def test_new_words_match_case_insensitive_with_typos(self):
        r = self.rules()
        for text in ("EMA 21 holding", "Support at 6000", "suport 5990", "FLIP to long", "Resistance 6100",
                     "resistence 6100", "rejected? no, REJECT at highs", "I'm out", "sizing out", "scaled out"):
            self.assertEqual(r.classify(text), "strong", text)

    def test_out_needs_a_whole_word(self):
        r = self.rules()
        for text in ("about the outlook", "without a doubt", "checkout later", "bout of volatility"):
            self.assertEqual(r.classify(text), "", text)

    def test_hits_reported_for_popup_and_bark(self):
        from signal_tools import strong_hits
        self.assertEqual(strong_hits(self.rules(), "Resistence broke, flip here, ema ok"), ["RESISTENCE", "FLIP", "EMA"])

    def test_merge_keeps_custom_words(self):
        from signal_tools import merge_new_keywords
        merged = merge_new_keywords("ENTRY|MYWORD|support")
        self.assertTrue(merged.startswith("ENTRY|MYWORD|support|"))
        self.assertEqual(merged.lower().split("|").count("support"), 1)
        for w in ("ema", "suport", "flip", "resistance", "resistence", "reject", "out"):
            self.assertIn(w, merged.split("|"))
        self.assertEqual(merge_new_keywords(""), "")
        self.assertEqual(merge_new_keywords(merged), merged)

    def test_saved_config_migrated_once_and_rest_preserved(self):
        import json, tempfile, os
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "c.json")
            with open(path, "w") as f:
                json.dump({"strong_keywords": "ENTRY|MYWORD", "font_scale": 1.3, "bark_group": "g", "window_width": 500}, f)
            with mock.patch.object(ui, "CONFIG_PATH", path), mock.patch.object(ui, "get_default_discord_token", return_value=""):
                cfg = ui.load_config()
                self.assertTrue(cfg["strong_keywords"].startswith("ENTRY|MYWORD|"))
                self.assertIn("resistence", cfg["strong_keywords"])
                self.assertEqual((cfg["font_scale"], cfg["bark_group"]), (1.3, "g"))
                cfg["strong_keywords"] = "ENTRY|MYWORD"           # user removes the new words later
                with open(path, "w") as f:
                    json.dump(cfg, f)
                self.assertEqual(ui.load_config()["strong_keywords"], "ENTRY|MYWORD")


class TestTickerAndDirectionKeywords(unittest.TestCase):
    def rules(self):
        from signal_tools import KeywordRules
        return KeywordRules()

    def test_hits(self):
        r = self.rules()
        for text in ("$MU breakout", "MU", "mu 100c", "Call", "CALLS", "puts", "going LONG", "short here", "$TSLA", "NVDA",
                     "amzn", "AAPL 230c", "$SPY 600C", "iwm", "QQQ", "spy 691P"):
            self.assertEqual(r.classify(text), "strong", text)

    def test_no_false_positives_inside_words(self):
        r = self.rules()
        for text in ("must", "much", "recall", "called", "output", "input", "along", "belong", "shortly", "shortage",
                     "calling", "muted", "spyware", "iwmx"):
            self.assertEqual(r.classify(text), "", text)

    def test_contracts_still_recognised(self):
        from signal_tools import extract_contract
        self.assertEqual(extract_contract("SPY 600C"), "SPY 600c")
        self.assertEqual(extract_contract("258p"), "258p")

    def test_hit_labels(self):
        from signal_tools import strong_hits
        self.assertEqual(strong_hits(self.rules(), "$NVDA calls, going long"), ["NVDA", "CALLS", "LONG"])

    def test_migration_from_each_version(self):
        from signal_tools import migrate_keywords
        v1 = migrate_keywords("ENTRY|MYWORD", 1)
        self.assertTrue(v1.startswith("ENTRY|MYWORD|"))
        for w in ("resistence", "out", "calls?", "mu", "aapl"):
            self.assertIn(w, v1.split("|"))
        v2 = migrate_keywords("ENTRY|ema|MYWORD", 2)           # set 2 not re-added
        self.assertNotIn("support", v2.split("|"))
        self.assertIn("nvda", v2.split("|"))
        self.assertEqual(migrate_keywords("ENTRY|call|SPY", 2).lower().split("|").count("spy"), 1)
        self.assertEqual(migrate_keywords("ENTRY|calls?|mu", 2).split("|").count("calls?"), 1)
        self.assertEqual(migrate_keywords("", 1), "")
        self.assertEqual(migrate_keywords(v1, 3), v1)


class TestActionAndExtremeKeywords(unittest.TestCase):
    def rules(self):
        from signal_tools import KeywordRules
        return KeywordRules()

    def test_hits(self):
        r = self.rules()
        for text in ("Enter here", "ENTER", "add on dip", "Add", "HOLD", "hold 600", "Candle close", "candles", "LOD", "lod held",
                     "HOD break", "new hod!", "Entry 600c"):
            self.assertEqual(r.classify(text), "strong", text)

    def test_no_false_positives_inside_words(self):
        r = self.rules()
        for text in ("entered", "enterprise", "center", "address", "added", "adding", "holding", "threshold", "withhold",
                     "candlestick", "plod", "shod", "method", "holds", "holder"):
            self.assertEqual(r.classify(text), "", text)

    def test_v4_migration_keeps_choices(self):
        from signal_tools import migrate_keywords, KEYWORDS_VERSION
        self.assertEqual(KEYWORDS_VERSION, 4)
        v3 = migrate_keywords("TRIM|MYWORD|mu", 3)                  # user dropped ENTRY earlier
        self.assertTrue(v3.startswith("TRIM|MYWORD|mu|"))
        self.assertNotIn("ENTRY", v3.upper().split("|"))
        for w in ("enter", "add", "hold", "candles?", "lod", "hod"):
            self.assertIn(w, v3.split("|"))
        self.assertNotIn("support", v3.split("|"))                 # older sets are not re-added
        self.assertEqual(migrate_keywords("ADD|hod", 3).lower().split("|").count("add"), 1)
        self.assertEqual(migrate_keywords(v3, 4), v3)
