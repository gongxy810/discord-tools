"""Server icons and member colours."""
import tempfile
import unittest
from pathlib import Path

from member_watch import active_watches, color_for_message
from name_cache import NameCache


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
