import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from active_hours import ET, is_active, schedule_text, status_label, toasts_allowed
from member_watch import active_watches, color_for_message
from name_cache import NameCache


def et(h, m=0):
    return datetime(2026, 12, 10, h, m, tzinfo=ET)


class TestActiveHours(unittest.TestCase):
    CFG = {"active_hours_enabled": True, "active_start": "08:00", "active_end": "17:00", "quiet_hide_toast": True}

    def test_window_and_toasts(self):
        self.assertTrue(is_active(self.CFG, et(8)))
        self.assertTrue(is_active(self.CFG, et(16, 59)))
        self.assertFalse(is_active(self.CFG, et(17)))
        self.assertFalse(toasts_allowed(self.CFG, et(22)))
        self.assertTrue(toasts_allowed(dict(self.CFG, quiet_hide_toast=False), et(22)))
        self.assertEqual(status_label(self.CFG, et(9)), "监听中")
        self.assertEqual(status_label(self.CFG, et(23)), "静默监听")
        self.assertIn("休眠时段 08:00–17:00 ET", schedule_text(self.CFG, et(23)))

    def test_disabled_means_always_active_and_overnight_wraps(self):
        self.assertTrue(is_active(dict(self.CFG, active_hours_enabled=False), et(3)))
        night = dict(self.CFG, active_start="20:00", active_end="04:00")
        self.assertTrue(is_active(night, et(23)))
        self.assertTrue(is_active(night, et(2)))
        self.assertFalse(is_active(night, et(12)))


class TestGuildIconsAndPalette(unittest.TestCase):
    def test_ready_properties_icon_and_rest_icon(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cache = NameCache(Path(tmp.name) / "n.json")
        cache.update_from_event("READY", {"guilds": [
            {"id": "1", "properties": {"name": "Alpha夜航社", "icon": "abc"}, "channels": [{"id": "9", "name": "signals"}]},
            {"id": "2", "name": "NoIcon", "icon": None, "channels": []}]})
        self.assertEqual(cache.guild_label("1"), "Alpha夜航社")
        self.assertEqual(cache.channel_label("9"), "#signals")
        self.assertEqual(cache.guild_icon_url("1"), "https://cdn.discordapp.com/icons/1/abc.png?size=64")
        self.assertEqual(cache.guild_icon_url("2"), "")
        self.assertEqual(cache.missing(["1", "2"], ["9"]), [])
        # A guild known by name only (old cache) is looked up once more for its icon.
        cache._data["guilds"]["3"] = "Old"
        todo = cache.missing(["3"], [])
        self.assertEqual(todo, [("guilds", "3")])
        cache.resolve("guilds", "3", lambda path: {"id": "3", "name": "Old", "icon": "zzz"})
        self.assertIn("/icons/3/zzz.png", cache.guild_icon_url("3"))

    def test_ten_slots_have_distinct_colours(self):
        watches = [{"guild_id": "1", "members": f"u{i}", "channel_id": ""} for i in range(10)]
        self.assertEqual(len(active_watches(watches)), 10)
        colours = {color_for_message({"guild_id": "1", "channel_id": "5", "author": {"username": f"u{i}"}}, watches)
                   for i in range(10)}
        self.assertEqual(len(colours), 10)


if __name__ == "__main__":
    unittest.main()
