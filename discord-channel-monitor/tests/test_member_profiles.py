import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtWidgets import QApplication

import ui_window as ui
from name_cache import NameCache, discord_json_fetcher

UID = "500000000000000001"
UID2 = "500000000000000002"
GUILD = "777"


def png_bytes(color):
    img = QImage(64, 64, QImage.Format.Format_ARGB32)
    img.fill(QColor(color))
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(data)


class FakeDiscord:
    """Stands in for discord_json_fetcher: records paths, never touches the network."""

    def __init__(self, members=None, users=None):
        self.members = members or {}
        self.users = users or {}
        self.paths = []

    def __call__(self, path):
        self.paths.append(path)
        parts = path.strip("/").split("/")
        if parts[0] == "guilds" and len(parts) == 4 and parts[2] == "members":
            return self.members.get((parts[1], parts[3]))   # None = 403 / not a member
        if parts[0] == "users":
            return self.users.get(parts[1])
        return None


class TestResolveUser(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "names.json"
        self.names = NameCache(self.path)

    def test_member_endpoint_first_nick_wins_and_is_saved(self):
        api = FakeDiscord(members={(GUILD, UID): {"nick": "Desk Nick", "user": {
            "id": UID, "username": "trader_joe", "global_name": "Trader Joe", "avatar": "abc"}}})
        self.assertTrue(self.names.resolve_user(GUILD, UID, api))
        self.assertEqual(api.paths, [f"/guilds/{GUILD}/members/{UID}"])
        self.assertEqual(self.names.user_name(UID), "Desk Nick")
        self.assertEqual(self.names.user_name("trader_joe"), "Desk Nick")
        self.assertEqual(self.names.user_avatar_url(UID), f"https://cdn.discordapp.com/avatars/{UID}/abc.png?size=64")
        reloaded = NameCache(self.path)                       # survives a restart: no new request
        self.assertEqual(reloaded.user_name(UID), "Desk Nick")
        self.assertEqual(reloaded.missing_users([(GUILD, UID)]), [])

    def test_falls_back_to_users_endpoint(self):
        api = FakeDiscord(users={UID: {"id": UID, "username": "trader_joe", "global_name": "Trader Joe", "avatar": None}})
        self.assertTrue(self.names.resolve_user(GUILD, UID, api))
        self.assertEqual(api.paths, [f"/guilds/{GUILD}/members/{UID}", f"/users/{UID}"])
        self.assertEqual(self.names.user_name(UID), "Trader Joe")              # global_name > username
        self.assertTrue(self.names.user_avatar_url(UID).startswith("https://cdn.discordapp.com/embed/avatars/"))

    def test_without_guild_only_users_endpoint_username_last(self):
        api = FakeDiscord(users={UID: {"id": UID, "username": "trader_joe", "avatar": "h"}})
        self.names.resolve_user("", UID, api)
        self.assertEqual(api.paths, [f"/users/{UID}"])
        self.assertEqual(self.names.user_name(UID), "trader_joe")

    def test_failure_is_not_retried_immediately(self):
        api = FakeDiscord()
        self.assertEqual(self.names.missing_users([(GUILD, UID)]), [(GUILD, UID)])
        self.assertFalse(self.names.resolve_user(GUILD, UID, api))
        self.assertEqual(self.names.user_name(UID), "")
        self.assertEqual(self.names.missing_users([(GUILD, UID)]), [])

    def test_cancelled_names_never_send_or_block_the_next_session(self):
        fetch = discord_json_fetcher("offline", cancelled=lambda: True)
        users = self.names.missing_users([(GUILD, UID)])
        guilds = self.names.missing([GUILD])
        with patch("requests.Session.request") as get:
            self.assertFalse(self.names.resolve_user(GUILD, UID, fetch))
            self.assertFalse(self.names.resolve("guilds", GUILD, fetch))
            get.assert_not_called()
        self.assertEqual(self.names.missing_users([(GUILD, UID)]), users)
        self.assertEqual(self.names.missing([GUILD]), guilds)

    def test_exception_counts_as_failure(self):
        def boom(path):
            raise OSError("offline")
        self.assertFalse(self.names.resolve_user(GUILD, UID, boom))
        self.assertEqual(self.names.missing_users([(GUILD, UID)]), [])

    def test_missing_users_skips_names_known_and_in_flight(self):
        pairs = [(GUILD, UID), (GUILD, "alice"), (GUILD, UID), ("888", UID2)]
        self.assertEqual(self.names.missing_users(pairs), [(GUILD, UID), ("888", UID2)])
        self.assertEqual(self.names.missing_users(pairs), [])           # both still in flight
        self.names.learn_from_message({"author": {"id": "42", "username": "bob", "avatar": "x"}})
        self.assertEqual(self.names.missing_users([(GUILD, "42")]), [])  # learned from a message

    def test_name_without_avatar_is_still_missing(self):
        self.names._set("users", UID, "Known Name")
        self.assertEqual(self.names.missing_users([(GUILD, UID)]), [(GUILD, UID)])


class WindowCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make_window(self, api, members=UID):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = {"token": "offline-test", "channel_ids": "", "fixed_expanded": True,
                       "member_watches": [{"guild_id": GUILD, "members": members, "channel_id": ""}]}
        self.avatar_requests = []
        self.avatar_data = {}
        patches = [
            patch.object(ui, "HISTORY_DB_PATH", str(Path(tmp.name) / "history.sqlite3")),
            patch.object(ui, "NAMES_PATH", Path(tmp.name) / "names.json"),
            patch.object(ui, "IMAGE_CACHE_DIR", Path(tmp.name) / "images"),
            patch.object(ui.ImageCache, "_http_get", staticmethod(lambda url: None)),
            patch.object(ui, "load_config", return_value=self.config),
            patch.object(ui, "save_config"),
            patch.object(ui.AvatarDownloader, "get",
                         side_effect=lambda url: self.avatar_requests.append(url) or self.avatar_data.get(url)),
            patch.object(ui.DiscordChannelMonitorWindow, "bring_to_front"),
            patch.object(ui, "discord_json_fetcher", return_value=api),
            patch.object(ui, "DiscordGatewayClient"),
            patch.object(ui, "update_shortcut_icons_async"),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        # no startup lookup on a background thread while the window is built (the test drives it)
        with patch.object(ui.DiscordChannelMonitorWindow, "_request_names"):
            w = ui.DiscordChannelMonitorWindow()
        self.addCleanup(w.close)
        w._stop_monitoring()
        w._loading_history = False
        w.show_toast_popup = lambda *a, **k: None
        # run the name worker inline so the test sees the result immediately
        w._names_executor = Mock(submit=lambda fn: fn())
        w.dc_client = Mock()
        return w

    @staticmethod
    def combo_items(combo):
        return [(combo.itemText(i), combo.itemData(i)) for i in range(combo.count())]

    @staticmethod
    def icon_center(combo, index):
        img = combo.itemIcon(index).pixmap(36, 36).toImage()
        return img.pixelColor(img.width() // 2, img.height() // 2)


class TestAutoResolveMembers(WindowCase):
    def test_connect_resolves_unknown_member_ids_and_relabels_dropdown(self):
        api = FakeDiscord(members={(GUILD, UID): {"nick": "Desk Nick", "user": {
            "id": UID, "username": "trader_joe", "global_name": "Trader Joe", "avatar": "abc"}}})
        w = self.make_window(api)
        combo = w.member_filter_combo
        self.assertEqual(self.combo_items(combo)[1], (UID, UID))          # bare ID before the lookup
        w._connection_status(w._generation, "🟢 已连接，Discord 频道实时监控中")
        self.assertIn(f"/guilds/{GUILD}/members/{UID}", api.paths)
        self.assertEqual(self.combo_items(combo)[1], ("Desk Nick", UID))  # name shown, ID still filters
        self.assertEqual(combo.itemData(1, ui.Qt.ItemDataRole.ToolTipRole), UID)
        self.assertEqual(combo.iconSize().width(), 18)
        self.assertFalse(combo.itemIcon(1).isNull())                      # initial placeholder meanwhile
        url = f"https://cdn.discordapp.com/avatars/{UID}/abc.png?size=64"
        self.assertIn(url, self.avatar_requests)                          # avatar download started
        self.avatar_data[url] = png_bytes("#22AA55")
        w._avatar_ready(url, self.avatar_data[url])
        c = self.icon_center(combo, 1)
        self.assertEqual((c.red(), c.green(), c.blue()), (0x22, 0xAA, 0x55))

    def test_filtering_still_uses_the_user_id(self):
        api = FakeDiscord(members={(GUILD, UID): {"nick": "Desk Nick", "user": {"id": UID, "username": "u"}}})
        w = self.make_window(api)
        w._connection_status(w._generation, "🟢 已连接")
        w.member_filter_combo.setCurrentIndex(1)
        self.assertEqual(w.member_filter, UID)
        self.assertEqual(w.config["member_filter"], UID)

    def test_rest_fallback_when_member_lookup_is_forbidden(self):
        api = FakeDiscord(users={UID: {"id": UID, "username": "trader_joe", "global_name": "Trader Joe"}})
        w = self.make_window(api)
        w._connection_status(w._generation, "🟢 已连接")
        self.assertEqual(api.paths[:2], [f"/guilds/{GUILD}/members/{UID}", f"/users/{UID}"])
        self.assertEqual(w.member_filter_combo.itemText(1), "Trader Joe")

    def test_no_repeat_requests_once_cached(self):
        api = FakeDiscord(members={(GUILD, UID): {"user": {"id": UID, "username": "u", "avatar": "a"}}})
        w = self.make_window(api)
        w._connection_status(w._generation, "🟢 已连接")
        count = sum(1 for p in api.paths if UID in p)
        w._connection_status(w._generation, "🟢 会话已恢复")
        self.assertEqual(sum(1 for p in api.paths if UID in p), count)

    def test_usernames_are_not_looked_up(self):
        api = FakeDiscord()
        w = self.make_window(api, members="alice, bob")
        w._connection_status(w._generation, "🟢 已连接")
        self.assertFalse([p for p in api.paths if "/members/" in p or p.startswith("/users/")])
        self.assertEqual([t for t, _ in self.combo_items(w.member_filter_combo)][1:], ["alice", "bob"])

    def test_saved_members_are_resolved_only_after_connection(self):
        api = FakeDiscord(members={(GUILD, UID2): {"user": {"id": UID2, "username": "new_guy",
                                                               "global_name": "New Guy", "avatar": "n"}}})
        w = self.make_window(api)
        new_cfg = dict(w.config, member_watches=[{"guild_id": GUILD, "members": f"{UID}, {UID2}", "channel_id": ""}])
        with patch.object(ui.SettingsDialog, "exec", return_value=1), \
                patch.object(ui.SettingsDialog, "get_settings", return_value=new_cfg), \
                patch.object(ui.DiscordGatewayClient, "return_value", Mock()):
            w._names_executor = Mock(submit=lambda fn: fn())
            w.show_settings()
            self.assertEqual(api.paths, [])
            with patch.object(w._history_executor, "submit"):
                w._connection_status(w._generation, "🟢 已连接")
        self.assertIn(f"/guilds/{GUILD}/members/{UID2}", api.paths)
        self.assertIn(("New Guy", UID2), self.combo_items(w.member_filter_combo))

    def test_offline_does_not_request(self):
        api = FakeDiscord()
        w = self.make_window(api)
        w.dc_client = None
        w._request_visible_names()
        self.assertEqual(api.paths, [])


if __name__ == "__main__":
    unittest.main()
