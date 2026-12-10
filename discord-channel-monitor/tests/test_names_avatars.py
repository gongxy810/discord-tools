import tempfile
import threading
import unittest
from pathlib import Path

from avatar_cache import AvatarDownloader, avatar_url
from member_watch import SLOT_PALETTES, color_for_message
from name_cache import NameCache, member_display_name

WATCHES = [
    {"guild_id": "1", "members": "a", "channel_id": ""},
    {"guild_id": "1", "members": "b", "channel_id": ""},
    {"guild_id": "1", "members": "c, d, e", "channel_id": ""},
]


class TestNames(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "names.json"

    def test_ready_and_guild_create_populate_and_persist(self):
        cache = NameCache(self.path)
        ready = {"guilds": [{"id": "10", "properties": {"name": "Alpha"},
                             "channels": [{"id": "100", "name": "general"}]}]}
        self.assertTrue(cache.update_from_event("READY", ready))
        self.assertTrue(cache.update_from_event("GUILD_CREATE", {"id": "20", "name": "Beta", "channels": [], "threads": [{"id": "200", "name": "t"}]}))
        reloaded = NameCache(self.path)
        self.assertEqual(reloaded.guild_label("10"), "Alpha")
        self.assertEqual(reloaded.channel_label("100"), "#general")
        self.assertEqual(reloaded.channel_name("200"), "t")
        self.assertEqual(reloaded.guild_label("99"), "服务器 99")
        self.assertEqual(reloaded.channel_label("99"), "#99")

    def test_rest_lookup_once_and_failures_not_repeated(self):
        cache = NameCache(self.path)
        calls = []

        def fetch(path):
            calls.append(path)
            return {"name": "Gamma"} if path == "/guilds/30" else None
        for kind, key in cache.missing(["30", "31"], []):
            cache.resolve(kind, key, fetch)
        self.assertEqual(cache.guild_name("30"), "Gamma")
        self.assertEqual(cache.missing(["30", "31"], []), [])
        self.assertEqual(sorted(calls), ["/guilds/30", "/guilds/31"])

    def test_member_name_priority(self):
        author = {"id": "5", "username": "user5", "global_name": "Global"}
        self.assertEqual(member_display_name({"author": author, "member": {"nick": "Nick"}}), "Nick")
        self.assertEqual(member_display_name({"author": author}), "Global")
        self.assertEqual(member_display_name({"author": {"id": "5", "username": "user5"}}), "user5")
        cache = NameCache(self.path)
        cache.learn_from_message({"author": author, "member": {"nick": "Nick"}})
        self.assertEqual(cache.user_name("5"), "Nick")
        self.assertEqual(cache.user_name("USER5"), "Nick")


class TestColours(unittest.TestCase):
    def msg(self, username):
        return {"guild_id": "1", "channel_id": "9", "author": {"id": "0", "username": username}}

    def test_slots_get_their_family_and_members_in_a_slot_differ(self):
        self.assertEqual(color_for_message(self.msg("a"), WATCHES), SLOT_PALETTES[0][0])
        self.assertEqual(color_for_message(self.msg("b"), WATCHES), SLOT_PALETTES[1][0])
        slot3 = {color_for_message(self.msg(u), WATCHES) for u in "cde"}
        self.assertEqual(slot3, set(SLOT_PALETTES[2]))
        self.assertEqual(color_for_message(self.msg("zz"), WATCHES), "")


class TestAvatars(unittest.TestCase):
    def test_urls(self):
        self.assertEqual(avatar_url({"id": "123", "avatar": "abc"}),
                         "https://cdn.discordapp.com/avatars/123/abc.png?size=64")
        uid = 80351110224678912
        self.assertEqual(avatar_url({"id": str(uid)}), f"https://cdn.discordapp.com/embed/avatars/{(uid >> 22) % 6}.png")
        self.assertEqual(avatar_url({"id": "1", "discriminator": "1337"}), "https://cdn.discordapp.com/embed/avatars/2.png")

    def test_download_once_then_memory_and_disk_cache(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        done = threading.Event()
        calls = []

        def fetch(url):
            calls.append(url)
            return b"PNGDATA"
        loader = AvatarDownloader(lambda url, data: done.set(), cache_dir=tmp.name, fetch=fetch)
        self.assertIsNone(loader.get("u"))
        self.assertTrue(done.wait(5))
        self.assertEqual(loader.get("u"), b"PNGDATA")
        loader.shutdown()
        fresh = AvatarDownloader(lambda *a: None, cache_dir=tmp.name, fetch=fetch)
        self.assertEqual(fresh.get("u"), b"PNGDATA")
        self.assertEqual(calls, ["u"])
        fresh.shutdown()


class TestEasternTime(unittest.TestCase):
    def test_est_and_edt(self):
        from ui_window import format_card_timestamps
        winter = format_card_timestamps("2026-01-15T15:00:00+00:00")
        summer = format_card_timestamps("2026-07-15T15:00:00+00:00")
        self.assertEqual(winter["et_full"], "01-15 10:00:00 ET")
        self.assertEqual(winter["et_zone"], "EST")
        self.assertEqual(summer["et_compact"], "11:00:00 ET")
        self.assertEqual(summer["et_zone"], "EDT")


if __name__ == "__main__":
    unittest.main()
