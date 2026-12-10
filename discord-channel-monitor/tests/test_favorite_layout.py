import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

import ui_window as ui

FAVS = [f"13000000000000000{i:02d}" for i in range(1, 6)]


def msg(i, channel, content="hello"):
    return {"id": str(9000 + i), "channel_id": channel, "guild_id": "777", "content": content,
            "timestamp": f"2026-12-10T15:{i:02d}:00+00:00", "author": {"username": "other"}}


class FavoriteLayoutCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make_window(self, **cfg):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        config = {"token": "offline-test", "channel_ids": "123", "fixed_expanded": True,
                  "favorite_channels": [{"channel_id": c} for c in FAVS]}
        config.update(cfg)
        self.saved = []
        patches = [
            patch.object(ui, "HISTORY_DB_PATH", str(Path(tmp.name) / "history.sqlite3")),
            patch.object(ui, "NAMES_PATH", Path(tmp.name) / "names.json"),
            patch.object(ui, "IMAGE_CACHE_DIR", Path(tmp.name) / "images"),
            patch.object(ui.ImageCache, "_http_get", staticmethod(lambda url: None)),
            patch.object(ui, "load_config", return_value=config),
            patch.object(ui, "save_config", side_effect=lambda c: self.saved.append(dict(c))),
            patch.object(ui.AvatarDownloader, "get", return_value=None),
            patch.object(ui.DiscordChannelMonitorWindow, "bring_to_front"),
            patch.object(ui, "discord_json_fetcher", return_value=lambda path: None),
            patch.object(ui, "DiscordGatewayClient"),
            patch.object(ui, "update_shortcut_icons_async"),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        w = ui.DiscordChannelMonitorWindow()
        self.addCleanup(w.close)
        w._stop_monitoring()
        w._loading_history = False
        w.show_toast_popup = lambda *a, **k: None
        return w

    def settle(self, w, height):
        w.resize(460, height)
        w.show()
        for _ in range(3):
            self.app.processEvents()

    @staticmethod
    def y_in_card(w, widget):
        return widget.mapTo(w.card, widget.rect().topLeft()).y()


class TestFavoriteHeader(FavoriteLayoutCase):
    def test_title_and_switch_left_of_plus(self):
        w = self.make_window()
        section = w.favorites_section
        self.assertEqual(section.title.text(), "⭐ Favorite")
        self.settle(w, 700)
        switch, plus = section.mode_switch, section.add_button
        self.assertEqual([b.text().split()[0] for b in switch.buttons.values()], ["折叠", "3个", "全部"])
        self.assertLess(switch.geometry().right(), plus.geometry().left())
        self.assertLessEqual(plus.geometry().left() - switch.geometry().right(), 8)     # directly left of +
        self.assertEqual(switch.geometry().center().y() // 4, plus.geometry().center().y() // 4)


class TestGlobalFavoriteModes(FavoriteLayoutCase):
    def test_collapsed_three_all(self):
        w = self.make_window()
        section = w.favorites_section
        self.assertEqual(section.mode, "all")                       # default
        self.assertEqual(len(section.visible_card_ids()), 5)
        section.mode_switch.buttons["three"].click()
        self.assertEqual(section.visible_card_ids(), FAVS[:3])
        self.assertEqual([not section.card(c).isHidden() for c in FAVS], [True, True, True, False, False])
        self.assertEqual(self.saved[-1]["favorite_section_mode"], "three")
        section.mode_switch.buttons["collapsed"].click()
        self.assertTrue(section.scroll.isHidden())
        self.assertTrue(section.empty_hint.isHidden())
        self.assertEqual(self.saved[-1]["favorite_section_mode"], "collapsed")
        section.mode_switch.buttons["all"].click()
        self.assertEqual(len(section.visible_card_ids()), 5)
        self.assertFalse(section.scroll.isHidden())

    def test_mode_is_restored_after_restart(self):
        w = self.make_window(favorite_section_mode="three")
        section = w.favorites_section
        self.assertEqual(section.mode, "three")
        self.assertTrue(section.mode_switch.buttons["three"].isChecked())
        self.assertTrue(section.card(FAVS[4]).isHidden())

    def test_collapsed_gives_space_to_messages(self):
        w = self.make_window()
        self.settle(w, 800)
        scroll_before = w.scroll.height()
        w.favorites_section.set_mode("collapsed")
        for _ in range(3):
            self.app.processEvents()
        self.assertGreater(w.scroll.height(), scroll_before)
        head_h = w.favorites_section.mode_switch.height()
        self.assertLessEqual(w.favorites_section.height(), head_h + 8)    # only the header row remains

    def test_new_favourites_follow_three_mode(self):
        w = self.make_window(favorite_channels=[{"channel_id": FAVS[0]}], favorite_section_mode="three")
        for cid in FAVS[1:]:
            w.add_favorite(cid)
        self.assertEqual(w.favorites_section.visible_card_ids(), FAVS[:3])


class TestTightVerticalLayout(FavoriteLayoutCase):
    def test_only_message_stream_stretches(self):
        w = self.make_window(favorite_channels=[{"channel_id": FAVS[0]}])
        w.handle_incoming_signal(msg(1, FAVS[0], "Lotto 715P @ 50"))
        layout = w.card.layout()
        stretches = {layout.itemAt(i).widget(): layout.stretch(i) for i in range(layout.count())
                     if layout.itemAt(i).widget() is not None}
        self.assertEqual(stretches[w.scroll], 1)
        self.assertEqual(stretches[w.favorites_section], 0)
        self.assertEqual(sum(stretches.values()), 1)
        self.assertEqual(w.scroll.sizePolicy().verticalPolicy(), ui.QSizePolicy.Policy.Expanding)
        self.assertEqual(w.favorites_section.sizePolicy().verticalPolicy(), ui.QSizePolicy.Policy.Maximum)

    def test_gaps_stay_fixed_when_window_grows(self):
        w = self.make_window(favorite_channels=[{"channel_id": FAVS[0]}])
        w.handle_incoming_signal(msg(1, FAVS[0], "Lotto 715P @ 50"))
        w.handle_incoming_signal(msg(2, "123", "group message"))
        measurements = []
        for height in (700, 1150):
            self.settle(w, height)
            section = w.favorites_section
            card = section.card(FAVS[0])
            header_bottom = self.y_in_card(w, section.mode_switch) + section.mode_switch.height()
            card_top = self.y_in_card(w, card)
            section_bottom = self.y_in_card(w, section) + section.height()
            stream_top = self.y_in_card(w, w.scroll)
            measurements.append((section.height(), card_top - header_bottom, stream_top - section_bottom,
                                 w.scroll.height()))
        (sec_a, head_gap_a, stream_gap_a, scroll_a), (sec_b, head_gap_b, stream_gap_b, scroll_b) = measurements
        # The Favorite card sits right under its header, the message stream right under the section.
        self.assertLessEqual(head_gap_a, 10)
        self.assertLessEqual(stream_gap_a, 10)
        # Growing the window changes nothing above the stream; the stream takes all the height.
        self.assertEqual((sec_a, head_gap_a, stream_gap_a), (sec_b, head_gap_b, stream_gap_b))
        self.assertGreaterEqual(scroll_b - scroll_a, 1150 - 700 - 2)

    def test_section_height_matches_its_cards(self):
        w = self.make_window(favorite_channels=[{"channel_id": FAVS[0]}])
        w.handle_incoming_signal(msg(1, FAVS[0], "Lotto 715P @ 50"))
        self.settle(w, 900)
        section = w.favorites_section
        card = section.card(FAVS[0])
        # no empty band inside the favourites scroll box below the card
        self.assertLessEqual(section.scroll.height() - (card.geometry().bottom() + 1), 6)

    def test_message_list_is_top_aligned(self):
        w = self.make_window(favorite_channels=[])
        w.handle_incoming_signal(msg(3, "123", "only one message"))
        self.settle(w, 900)
        cards = w.signals_container.findChildren(ui.DiscordMessageCard)
        self.assertEqual(len(cards), 1)
        self.assertLessEqual(cards[0].geometry().top(), 2)


if __name__ == "__main__":
    unittest.main()
