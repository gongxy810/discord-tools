"""Settings survive a failed write, unread counting, name learning and Favorite row reuse."""
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PyQt6.QtWidgets import QApplication  # noqa: E402

import discord_request_budget as budget  # noqa: E402
import ui_window as ui  # noqa: E402
from avatar_cache import AvatarDownloader  # noqa: E402
from favorites import MAX_MESSAGES, FavoritesModel  # noqa: E402
from name_cache import NameCache  # noqa: E402


class TempCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)


class TestConfigFile(TempCase):
    def setUp(self):
        super().setUp()
        self.path = self.dir / "config.json"
        p = patch.object(ui, "CONFIG_PATH", str(self.path))
        p.start()
        self.addCleanup(p.stop)

    def test_a_failed_write_keeps_the_old_settings(self):
        ui.save_config({"token": "offline-test"})
        with self.assertRaises(TypeError):
            ui.save_config({"token": "offline-test", "bad": object()})
        with patch.object(ui.os, "replace", side_effect=OSError("disk full")), self.assertRaises(OSError):
            ui.save_config({"token": "other"})
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), {"token": "offline-test"})

    def test_a_locked_file_is_still_saved(self):
        ui.save_config({"a": 1})
        with patch.object(ui.os, "replace", side_effect=PermissionError):
            ui.save_config({"a": 2})
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), {"a": 2})
        self.assertEqual([p.name for p in self.dir.iterdir()], ["config.json"])

    def test_explicitly_cleared_token_does_not_reappear_from_the_cli(self):
        ui.save_config({"token": ""})
        with patch.object(ui, "get_default_discord_token", return_value="other") as cached:
            self.assertEqual(ui.load_config()["token"], "")
        cached.assert_not_called()

    def test_an_unreadable_file_is_kept_aside(self):
        self.path.write_text('{"token": "offline-test", ', encoding="utf-8")
        with patch.object(ui, "get_default_discord_token", return_value=""):
            ui.load_config()
        self.assertIn("offline-test", (self.dir / "config.json.broken").read_text(encoding="utf-8"))


class TestUnread(unittest.TestCase):
    def test_recent_messages_are_never_counted_twice(self):
        class Window:
            _counted_ids, unread_count, config = {}, 0, {}
            sound = type("S", (), {"notify": staticmethod(lambda *a, **k: None)})
            update_edge_label = staticmethod(lambda: None)
        w = Window()
        for i in range(5001):
            ui.DiscordChannelMonitorWindow.mark_unread(w, {"id": str(i)})
        self.assertEqual(len(w._counted_ids), 2000)
        for i in range(3001, 5001):
            ui.DiscordChannelMonitorWindow.mark_unread(w, {"id": str(i)})
        self.assertEqual(w.unread_count, 5001)


class TestNames(TempCase):
    AUTHOR = {"id": "5", "username": "user5", "global_name": "Global"}

    def test_a_mention_or_rest_message_does_not_replace_the_server_nickname(self):
        names = NameCache(self.dir / "names.json")
        names.learn_from_message({"author": self.AUTHOR, "member": {"nick": "Nick"}})
        self.assertFalse(names.learn_from_message({"author": {"id": "6", "username": "6"}, "mentions": [self.AUTHOR]})
                         and names.user_name("5") != "Nick")
        self.assertFalse(names.learn_from_message({"author": self.AUTHOR}))
        self.assertEqual(names.user_name("5"), "Nick")
        names.learn_from_message({"author": self.AUTHOR, "member": {"nick": None}})     # nickname removed
        self.assertEqual(names.user_name("5"), "Global")

    def test_a_mention_brings_its_nickname(self):
        names = NameCache(self.dir / "names.json")
        names.learn_from_message({"author": {"id": "6"}, "mentions": [dict(self.AUTHOR, member={"nick": "Nick"})]})
        self.assertEqual(names.user_name("5"), "Nick")


class TestAvatars(TempCase):
    def test_a_failed_download_is_not_repeated_at_once(self):
        calls, tried = [], threading.Event()
        loader = AvatarDownloader(lambda *a: None, cache_dir=self.dir, fetch=lambda url: calls.append(url))
        self.addCleanup(loader.shutdown)
        loader.get("https://x/a.png")
        loader._executor.submit(tried.set)
        loader._executor.shutdown(wait=True)
        self.assertIsNone(loader.get("https://x/a.png"))       # would raise if it were submitted again
        self.assertEqual(calls, ["https://x/a.png"])
        self.assertEqual(list(self.dir.iterdir()), [])


class TestRequestBudget(TempCase):
    def test_a_failed_write_leaves_the_shared_state_valid(self):
        state = self.dir / "request-budget.json"
        state.write_text('{"next_request_at": 1}')
        with patch.object(budget, "STATE", state):
            with patch.object(budget.json, "dump", side_effect=OSError("disk full")), \
                    self.assertRaises(OSError), budget.request_slot():
                pass
            self.assertEqual(json.loads(state.read_text()), {"next_request_at": 1})
            with budget.request_slot():
                pass
        self.assertGreater(json.loads(state.read_text())["next_request_at"], 1)


class TestFavorites(unittest.TestCase):
    CH = "111111111111111111"

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def msg(self, n, text="hi"):
        return {"id": str(n), "channel_id": self.CH, "content": text, "author": {"username": "a"}}

    def test_order_dedupe_and_limit_do_not_depend_on_arrival(self):
        model = FavoritesModel([{"channel_id": self.CH}])
        for n in [5, 3, 9, 4, 9, 3, *range(10, 10 + MAX_MESSAGES)]:
            model.add_message(self.msg(n))
        got = [int(m["id"]) for m in model.messages[self.CH]]
        self.assertEqual(got, sorted(set(got), reverse=True))
        self.assertEqual((len(got), got[0]), (MAX_MESSAGES, 9 + MAX_MESSAGES))

    def rows(self, card):
        items = [card.all_layout.itemAt(i).widget() for i in range(card.all_layout.count())]
        return [w for w in items if w is not None]

    def test_unchanged_rows_stay_and_changed_ones_are_rebuilt(self):
        card = ui.FavoriteChannelCard(self.CH, mode="all")
        feed = [self.msg(n) for n in (3, 2, 1)]
        card.set_data("t", None, None, feed)
        before = self.rows(card)
        card.set_data("t", None, None, [self.msg(4), self.msg(3), self.msg(2, "edited")])
        after = self.rows(card)
        self.assertEqual([r.message["id"] for r in after], ["4", "3", "2"])
        self.assertIs(after[1], before[0])
        self.assertEqual(after[2].body.text(), "edited")
        card.set_data("t", None, None, [self.msg(2, "edited"), self.msg(4)])       # reordered
        self.assertEqual([r.message["id"] for r in self.rows(card)], ["2", "4"])
        self.assertEqual(card.all_layout.count(), 3)            # rows + one stretch

    def test_the_full_list_keeps_its_height_when_a_message_arrives(self):
        card = ui.FavoriteChannelCard(self.CH, mode="three")
        card.resize(400, 400)
        card.show()
        self.addCleanup(card.close)
        feed = [self.msg(n) for n in range(20, 0, -1)]
        card.set_data("t", None, None, feed[1:])
        card.set_mode("all")
        self.assertEqual(card.all_scroll.height(), card.EXPANDED_MAX_HEIGHT)
        card.set_data("t", None, None, feed)
        self.app.processEvents()
        self.assertEqual(card.all_scroll.height(), card.EXPANDED_MAX_HEIGHT)

    def test_a_kept_row_shows_names_that_arrived_later(self):
        class Names:
            known = ""
            def user_name(self, _id): return self.known
            def role_name(self, _id): return ""
            def channel_name(self, _id): return ""
            def message_guild(self, _m): return ""
        names = Names()
        with patch.object(ui.DiscordMessageCard, "name_cache", names):
            card = ui.FavoriteChannelCard(self.CH, mode="all")
            feed = [self.msg(1, "hi <@123456789012345678>")]
            card.set_data("t", None, None, feed)
            row = self.rows(card)[0]
            names.known = "Scout"
            card.set_data("t", None, None, feed)
            self.assertIs(self.rows(card)[0], row)
            self.assertEqual(row.body.text(), "hi @Scout")


if __name__ == "__main__":
    unittest.main()
