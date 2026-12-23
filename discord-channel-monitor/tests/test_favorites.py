import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

import glass
import ui_window as ui
from alert_parser import classify_message
from favorites import COLLAPSED_COUNT, FavoritesModel, normalize_favorites

FAV = "1300000000000000001"
FAV2 = "1300000000000000002"


def msg(i, content, channel=FAV, **extra):
    return dict({"id": str(1000 + i), "channel_id": channel, "guild_id": "777", "content": content,
                 "timestamp": f"2026-12-10T15:{i:02d}:00+00:00", "author": {"username": "junk_man"}}, **extra)


class TestEntryDetection(unittest.TestCase):
    ENTRIES = ["Lotto 715P @ 50", "BTO $QQQ 720p 10/19 @0.70", "$NVDA 140C @ 1.25", "SPX 6000c @ 3.20",
               "lotto 685C @ .45", "SPY 600C entry 1.10", "BTO SPY 685C", "in QQQ 720p at .55"]
    NOT_ENTRIES = ["34%", "84%", "256% 2 baggs", "+31%", "+75%", "$QQQ @0.92 from 0.70 | +31%",
                   "$QQQ @1.23 from 0.70 | +75%", "$QQQ 720P +100% from entry", "STC 715P @ 1.80",
                   "trimmed 720p here", "gm, choppy open today", "looking at 715P maybe", "", None]

    def test_entries(self):
        for text in self.ENTRIES:
            self.assertEqual(classify_message(text), "entry", text)

    def test_updates_chatter_and_closes_are_not_entries(self):
        for text in self.NOT_ENTRIES:
            self.assertNotEqual(classify_message(text), "entry", text)


class TestFavoritesModel(unittest.TestCase):
    def test_lotto_pin_survives_gain_updates(self):
        m = FavoritesModel([{"channel_id": FAV}])
        self.assertTrue(m.add_message(msg(1, "Lotto 715P @ 50")))
        for i, text in enumerate(["34%", "84%", "256% 2 baggs"], start=2):
            self.assertFalse(m.add_message(msg(i, text, referenced_message={"id": "1001"})))
        self.assertEqual(m.pin(FAV)["content"], "Lotto 715P @ 50")
        self.assertEqual([x["content"] for x in m.feed(FAV)], ["256% 2 baggs", "84%", "34%"])

    def test_bto_pin_survives_updates_and_next_entry_replaces(self):
        m = FavoritesModel([{"channel_id": FAV}])
        m.add_message(msg(1, "BTO $QQQ 720p 10/19 @0.70"))
        for i, text in enumerate(["$QQQ @0.92 from 0.70 | +31%", "+75%", "nice one guys"], start=2):
            self.assertFalse(m.add_message(msg(i, text)))
        self.assertEqual(m.pin(FAV)["id"], "1001")
        self.assertTrue(m.add_message(msg(9, "$NVDA 140C @ 1.25")))
        self.assertEqual(m.pin(FAV)["content"], "$NVDA 140C @ 1.25")
        # The older entry is now an ordinary message in the feed.
        self.assertIn("BTO $QQQ 720p 10/19 @0.70", [x["content"] for x in m.feed(FAV)])

    def test_older_entry_replay_does_not_replace_newer_pin(self):
        m = FavoritesModel([{"channel_id": FAV}])
        m.add_message(msg(5, "Lotto 715P @ 50"))
        self.assertFalse(m.add_message(msg(1, "BTO $QQQ 720p 10/19 @0.70")))
        self.assertEqual(m.pin(FAV)["id"], "1005")

    def test_unpin_persists_and_only_newer_entry_pins_again(self):
        m = FavoritesModel([{"channel_id": FAV}])
        m.add_message(msg(1, "Lotto 715P @ 50"))
        self.assertTrue(m.unpin(FAV))
        cfg = m.to_config()
        restored = FavoritesModel(cfg["favorite_channels"], cfg["favorite_pins"], cfg["favorite_unpinned"])
        self.assertFalse(restored.add_message(msg(1, "Lotto 715P @ 50")))   # history replay
        self.assertIsNone(restored.pin(FAV))
        self.assertTrue(restored.add_message(msg(2, "715C @ 0.50")))

    def test_pin_round_trips_through_config(self):
        m = FavoritesModel([{"channel_id": FAV, "label": "rowdy"}])
        m.add_message(msg(1, "BTO $QQQ 720p 10/19 @0.70"))
        cfg = m.to_config()
        restored = FavoritesModel(cfg["favorite_channels"], cfg["favorite_pins"], cfg["favorite_unpinned"])
        self.assertEqual(restored.pin(FAV)["content"], "BTO $QQQ 720p 10/19 @0.70")
        self.assertEqual(restored.label(FAV), "rowdy")

    def test_normalize_and_legacy_migration(self):
        self.assertEqual(normalize_favorites([], f"{FAV}, {FAV2}, bad"),
                         [{"channel_id": FAV, "label": ""}, {"channel_id": FAV2, "label": ""}])
        self.assertEqual(normalize_favorites([{"channel_id": FAV}, {"channel_id": FAV}, {"channel_id": "x"}]),
                         [{"channel_id": FAV, "label": ""}])


class TestFavoritesUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(glass.set_accent, glass.DEFAULT_ACCENT)
        self.saved = []
        patches = [
            patch.object(ui, "HISTORY_DB_PATH", str(Path(self.tmp.name) / "history.sqlite3")),
            patch.object(ui, "NAMES_PATH", Path(self.tmp.name) / "names.json"),
            patch.object(ui, "load_config", return_value={
                "token": "offline-test", "channel_ids": "123", "theme": "dark", "fixed_expanded": True,
                "alert_channel_ids": FAV}),   # legacy setting -> migrated to a favourite
            patch.object(ui, "save_config", side_effect=lambda cfg: self.saved.append(dict(cfg))),
            patch.object(ui.AvatarDownloader, "get", return_value=None),
            patch.object(ui.DiscordChannelMonitorWindow, "bring_to_front"),
            # Never reach the real Discord API (or the shared request budget) from tests.
            patch.object(ui, "discord_json_fetcher", return_value=lambda path: None),
            # No real image downloads; image cache in the temp dir.
            patch.object(ui, "IMAGE_CACHE_DIR", Path(self.tmp.name) / "images"),
            patch.object(ui.ImageCache, "_http_get", staticmethod(lambda url: None)),
            patch.object(ui, "DiscordGatewayClient"),
            patch.object(ui, "update_shortcut_icons_async"),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.window = ui.DiscordChannelMonitorWindow()
        self.addCleanup(self.window.close)
        self.window._stop_monitoring()
        self.window._loading_history = False
        self.window.show_toast_popup = lambda *a, **k: None

    def card(self, cid=FAV):
        return self.window.favorites_section.card(cid)

    def test_legacy_alert_channel_becomes_favourite_and_is_monitored(self):
        w = self.window
        self.assertEqual(w.favorites.ids(), [FAV])
        self.assertIn(FAV, w.get_monitored_channel_ids())
        self.assertIsNotNone(self.card())
        self.assertTrue(w.favorites_section.empty_hint.isHidden())

    def test_three_state_view_switch_is_remembered(self):
        w = self.window
        w.handle_incoming_signal(msg(1, "Lotto 715P @ 50"))
        for i, text in enumerate(["34%", "84%", "256% 2 baggs", "lol", "gg"], start=2):
            w.handle_incoming_signal(msg(i, text))
        card = self.card()
        # default "3条": pinned entry + latest 3
        self.assertEqual(card.mode, "three")
        self.assertFalse(card.pin_bar.isHidden())
        self.assertEqual(card.pin_bar.body.text(), "Lotto 715P @ 50")
        self.assertEqual(card.recent_layout.count(), COLLAPSED_COUNT)
        self.assertEqual(card.recent_layout.itemAt(0).widget().message["content"], "gg")
        self.assertEqual(card.mode_switch.buttons["all"].text(), "全部 5")
        # 折叠: title + pinned entry only
        card.mode_switch.buttons["collapsed"].click()
        self.assertEqual(card.mode, "collapsed")
        self.assertTrue(card.recent_box.isHidden() and card.all_scroll.isHidden())
        self.assertFalse(card.pin_bar.isHidden())
        self.assertEqual(self.saved[-1]["favorite_modes"][FAV], "collapsed")
        # 全部: every message inside a height-capped scroll box
        card.mode_switch.buttons["all"].click()
        self.assertFalse(card.all_scroll.isHidden())
        self.assertLessEqual(card.all_scroll.height(), card.EXPANDED_MAX_HEIGHT)
        rows = [card.all_layout.itemAt(i).widget() for i in range(card.all_layout.count())]
        self.assertEqual(sum(isinstance(r, ui.FavoriteMessageRow) for r in rows), 5)
        self.assertEqual(self.saved[-1]["favorite_modes"][FAV], "all")
        # Remembered across a restart (rebuild from config).
        restored = FavoritesModel(**{k: self.saved[-1][f"favorite_{k}"] for k in ("pins", "unpinned", "modes")},
                                  favorites=self.saved[-1]["favorite_channels"])
        self.assertEqual(restored.mode(FAV), "all")
        # Favourite-channel messages stay out of the normal member stream.
        self.assertEqual(w.message_count(), 0)

    def test_trim_and_stop_out_rows_highlight_without_replacing_pin(self):
        w = self.window
        w.handle_incoming_signal(msg(1, "BTO $QQQ 720p 10/19 @0.70"))
        w.handle_incoming_signal(msg(2, "Great start! Let's break these lows for a trim"))
        w.handle_incoming_signal(msg(3, "Stopped out at b/e"))
        card = self.card()
        self.assertEqual(card.pin_bar.body.text(), "BTO $QQQ 720p 10/19 @0.70")
        rows = {card.recent_layout.itemAt(i).widget().kind: card.recent_layout.itemAt(i).widget()
                for i in range(card.recent_layout.count())}
        self.assertEqual(rows["trim"].badge.text(), "TRIM")
        self.assertEqual(rows["stop_out"].badge.text(), "STOP OUT")
        self.assertFalse(rows["trim"].badge.isHidden())
        self.assertIn("#F59E0B", rows["trim"].badge.styleSheet())
        self.assertIn("#F43F5E", rows["stop_out"].badge.styleSheet())
        # The pinned entry gets the "已触发 Stop Out" corner tag (persisted).
        self.assertTrue(card.pin_bar.stopped_out)
        self.assertFalse(card.pin_bar.status_tag.isHidden())
        self.assertEqual(self.saved[-1]["favorite_pins"][FAV]["status"], "stop_out")
        # Readable in both themes: dark uses light text, light uses dark text.
        self.assertIn("#FDA4AF", rows["stop_out"].body.styleSheet())
        rows["stop_out"].set_theme("light")
        self.assertIn("#9F1239", rows["stop_out"].body.styleSheet())
        # A new entry replaces the pin and clears the stop-out tag.
        w.handle_incoming_signal(msg(4, "$SPX 7430c @ 2.4"))
        self.assertEqual(card.pin_bar.body.text(), "$SPX 7430c @ 2.4")
        self.assertFalse(card.pin_bar.stopped_out)

    def test_next_entry_replaces_pin_and_pin_is_persisted(self):
        w = self.window
        w.handle_incoming_signal(msg(1, "BTO $QQQ 720p 10/19 @0.70"))
        w.handle_incoming_signal(msg(2, "+31%"))
        w.handle_incoming_signal(msg(3, "+75%"))
        self.assertEqual(self.card().pin_bar.body.text(), "BTO $QQQ 720p 10/19 @0.70")
        w.handle_incoming_signal(msg(4, "$NVDA 140C @ 1.25"))
        self.assertEqual(self.card().pin_bar.body.text(), "$NVDA 140C @ 1.25")
        self.assertEqual(self.saved[-1]["favorite_pins"][FAV]["content"], "$NVDA 140C @ 1.25")
        # Rebuild from history (restart path) keeps the newest entry pinned.
        w._rebuild_history()
        self.assertEqual(self.card().pin_bar.body.text(), "$NVDA 140C @ 1.25")

    def test_unpin_button_and_remove_favourite(self):
        w = self.window
        w.handle_incoming_signal(msg(1, "Lotto 715P @ 50"))
        self.card().pin_bar.close_button.click()
        self.assertTrue(self.card().pin_bar.isHidden())
        self.assertEqual(self.saved[-1]["favorite_unpinned"][FAV], "1001")
        self.card().remove_button.click()
        self.assertEqual(w.favorites.ids(), [])
        self.assertFalse(w.favorites_section.empty_hint.isHidden())
        self.assertNotIn(FAV, w.get_monitored_channel_ids())

    def test_plus_dialog_adds_and_settings_rows_are_in_sync(self):
        w = self.window
        dlg = ui.AddFavoriteDialog(w, w.theme)
        dlg.channel_input.setText("abc")
        dlg.try_accept()
        self.assertIn("有效", dlg.error.text())
        with patch.object(ui.AddFavoriteDialog, "exec", return_value=True), \
             patch.object(ui.AddFavoriteDialog, "values", return_value=(FAV2, "qqq-room")):
            w.prompt_add_favorite()
        self.assertEqual(w.favorites.ids(), [FAV, FAV2])
        self.assertEqual(self.saved[-1]["favorite_channels"][1], {"channel_id": FAV2, "label": "qqq-room"})
        self.assertIn("qqq-room", self.card(FAV2).title.full_text())
        # Settings shows 5 rows by default, pre-filled from the same config.
        settings = ui.SettingsDialog(w, w.config)
        self.addCleanup(settings.close)
        self.assertEqual(settings.fav_count_spin.value(), 5)
        self.assertEqual((settings.fav_count_spin.minimum(), settings.fav_count_spin.maximum()), (1, 15))
        rows = settings.fav_inputs
        self.assertEqual(len(rows), 5)
        self.assertEqual((rows[1][0].text(), rows[1][1].text()), (FAV2, "qqq-room"))
        # Edit in settings -> main panel follows.
        rows[0][0].clear()
        rows[2][0].setText("1300000000000000003")
        with patch.object(ui.SettingsDialog, "exec", return_value=True), \
             patch.object(ui, "SettingsDialog", wraps=lambda *a, **k: settings):
            w.show_settings()
        self.assertEqual(w.favorites.ids(), [FAV2, "1300000000000000003"])
        self.assertIsNone(self.card(FAV))
        self.assertIsNotNone(self.card("1300000000000000003"))

    def test_settings_row_count_keeps_typed_values(self):
        settings = ui.SettingsDialog(self.window, self.window.config)
        self.addCleanup(settings.close)
        settings.fav_count_spin.setValue(15)
        self.assertEqual(len(settings.fav_inputs), 15)
        settings.fav_inputs[14][0].setText(FAV2)
        settings.fav_count_spin.setValue(2)
        settings.fav_count_spin.setValue(15)
        self.assertEqual(settings.fav_inputs[14][0].text(), FAV2)
        self.assertTrue(settings.body_scroll.widgetResizable())

    def test_theme_and_accent_sync(self):
        w = self.window
        w.handle_incoming_signal(msg(1, "Lotto 715P @ 50"))
        w.config.update(theme="light", accent="rose")
        w.apply_appearance()
        section = w.favorites_section
        self.assertEqual((section.theme, self.card().theme, self.card().pin_bar.theme), ("light", "light", "light"))
        self.assertEqual(self.card().accent, glass.ACCENTS["rose"][1])
        self.assertIn(glass.ACCENTS["rose"][1], self.card().pin_bar.tag.styleSheet())
        dlg = ui.AddFavoriteDialog(w, "light")
        w.toggle_theme()
        self.assertEqual(dlg.theme, "dark")


if __name__ == "__main__":
    unittest.main()
