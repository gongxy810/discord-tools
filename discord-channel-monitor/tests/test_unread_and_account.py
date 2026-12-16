import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtWidgets import QApplication

import glass
import ui_window as ui
from avatar_cache import avatar_url
from discord_listener import extract_self_user

FAV = "1300000000000000001"
READY = {"session_id": "s", "user": {"id": "4242", "avatar": "abc123", "username": "junk_man",
                                       "global_name": "Junk Man", "discriminator": "0"}}


def png_bytes(color="#22C55E"):
    img = QImage(64, 64, QImage.Format.Format_ARGB32)
    img.fill(QColor(color))
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(data)


def message(i, channel="123", **extra):
    return dict({"id": str(7000 + i), "channel_id": channel, "guild_id": "777", "content": f"m{i}",
                 "timestamp": f"2026-12-10T15:{i:02d}:00+00:00",
                 "author": {"id": "5", "username": "junk_man"}}, **extra)


class TestReadyUser(unittest.TestCase):
    def test_extracts_logged_in_account(self):
        self.assertEqual(extract_self_user(READY), {"id": "4242", "avatar": "abc123", "username": "junk_man",
                                                    "global_name": "Junk Man", "discriminator": "0"})
        self.assertEqual(extract_self_user({}), {})
        self.assertEqual(extract_self_user({"user": {"username": "no id"}}), {})
        self.assertEqual(avatar_url(extract_self_user(READY), 64),
                         "https://cdn.discordapp.com/avatars/4242/abc123.png?size=64")


class TestEdgeTab(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_avatar_when_connected_red_dot_otherwise(self):
        tab = glass.EdgeTab()
        tab.configure("dark", True, unread=0, connected=False)
        self.assertFalse(tab.shows_avatar)
        img = tab.grab().toImage()
        c = img.pixelColor(tab.width() // 2, tab.height() // 2 + 2)
        self.assertEqual((c.red(), c.green(), c.blue()), (0xFA, 0x51, 0x51))   # red dot
        tab.configure("dark", True, connected=True, initial="j")
        self.assertTrue(tab.shows_avatar)
        self.assertEqual(tab.initial, "J")                                     # placeholder letter
        pixmap = ui.round_avatar_pixmap(png_bytes("#22C55E"), 48)
        tab.configure("dark", True, connected=True, avatar=pixmap)
        c = tab.grab().toImage().pixelColor(tab.width() // 2, tab.height() // 2 + 2)
        self.assertGreater(c.green(), 150)
        self.assertLess(c.red(), 120)                                           # avatar, not the red dot
        tab.configure("dark", True, connected=True, paused=True, avatar=pixmap)
        self.assertFalse(tab.shows_avatar)                                      # paused -> red dot

    def test_wechat_style_badge(self):
        tab = glass.EdgeTab()
        tab.configure("light", True, unread=0, connected=True)
        self.assertEqual(tab.badge_text(), "")
        tab.configure("light", True, unread=7, connected=True)
        self.assertEqual(tab.badge_text(), "7")
        img = tab.grab().toImage()
        badge = img.pixelColor(tab.width() // 2 - 6, tab.height() - 12 - 9)
        self.assertGreater(badge.red(), 200)
        self.assertLess(badge.green(), 120)
        tab.configure("light", True, unread=100, connected=True)
        self.assertEqual(tab.badge_text(), "99+")


class TestUnreadCount(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.avatar_calls = []
        patches = [
            patch.object(ui, "HISTORY_DB_PATH", str(Path(self.tmp.name) / "history.sqlite3")),
            patch.object(ui, "NAMES_PATH", Path(self.tmp.name) / "names.json"),
            patch.object(ui, "IMAGE_CACHE_DIR", Path(self.tmp.name) / "images"),
            patch.object(ui.ImageCache, "_http_get", staticmethod(lambda url: None)),
            patch.object(ui, "load_config", return_value={
                "token": "offline-test", "channel_ids": "123", "fixed_expanded": True,
                "member_watches": [{"guild_id": "777", "members": "junk_man", "channel_id": ""}],
                "favorite_channels": [{"channel_id": FAV}]}),
            patch.object(ui, "save_config"),
            patch.object(ui.AvatarDownloader, "get", side_effect=lambda url: self.avatar_calls.append(url)),
            patch.object(ui.DiscordChannelMonitorWindow, "bring_to_front"),
            patch.object(ui, "discord_json_fetcher", return_value=lambda path: None),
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

    def test_history_does_not_count_live_messages_do(self):
        w = self.window
        w.handle_incoming_signal(dict(message(1), _history_load=True))
        self.assertEqual(w.unread_count, 0)
        self.assertEqual(w.edge_label.badge_text(), "")
        w.handle_incoming_signal(message(2))                       # member message
        w.handle_incoming_signal(message(3, channel=FAV, author={"id": "9", "username": "other"}))   # favourite
        self.assertEqual(w.unread_count, 2)
        self.assertEqual(w.edge_label.badge_text(), "2")
        # a message that is both a member message and in a favourite channel counts once
        w.handle_incoming_signal(message(4, channel=FAV))
        self.assertEqual(w.unread_count, 3)
        # duplicates (reconnect replay) do not count again
        w.handle_incoming_signal(message(2))
        self.assertEqual(w.unread_count, 3)

    def test_counts_while_expanded_and_expanding_keeps_badge(self):
        w = self.window
        w.handle_incoming_signal(message(5))
        w.collapse_panel()
        w.handle_incoming_signal(message(6))
        w.expand_panel()
        self.assertEqual(w.unread_count, 2)

    def test_mark_all_read_keeps_every_message(self):
        w = self.window
        for i in range(1, 4):
            w.handle_incoming_signal(message(i))
        w.handle_incoming_signal(message(9, channel=FAV, author={"id": "9", "username": "other"}))
        cards_before = w.message_count()
        stored_before = len(w.history.recent("123", 50))
        fav_before = len(w.favorites.feed(FAV))
        self.assertEqual(w.unread_count, 4)
        self.assertIn(w.read_btn, w.header_buttons)
        self.assertEqual(w.header_buttons.index(w.read_btn), w.header_buttons.index(w.clear_btn) + 1)
        self.assertEqual(w.read_btn.toolTip(), "一键已读所有消息（不清除消息记录）")
        w.read_btn.click()
        self.assertEqual(w.unread_count, 0)
        self.assertEqual(w.edge_label.badge_text(), "")
        self.assertEqual(w.message_count(), cards_before)
        self.assertEqual(len(w.history.recent("123", 50)), stored_before)
        self.assertEqual(len(w.favorites.feed(FAV)), fav_before)
        self.assertFalse(w.config.get("cleared_before_id"))
        w.handle_incoming_signal(message(10))
        self.assertEqual(w.unread_count, 1)

    def test_ready_event_sets_account_avatar_and_connection_state(self):
        w = self.window
        w.update_status("🔴 连接失败")
        self.assertFalse(w.edge_label.shows_avatar)
        w._gateway_event("READY", READY)            # gateway thread -> queued signal
        self.app.processEvents()
        self.assertEqual(w.self_user["username"], "junk_man")
        self.assertIn("https://cdn.discordapp.com/avatars/4242/abc123.png?size=64", self.avatar_calls)
        w.update_status("🟢 已连接，实时监控中")
        self.assertTrue(w.edge_label.shows_avatar)
        self.assertIsNone(w.edge_label.avatar)
        self.assertEqual(w.edge_label.initial, "J")
        w._avatar_ready(w._self_avatar_url, png_bytes())     # download finished
        self.assertIsNotNone(w.edge_label.avatar)
        w.update_status("🔴 连接已断开")
        self.assertFalse(w.edge_label.shows_avatar)

    def test_header_shows_logged_in_account_and_falls_back(self):
        w = self.window
        w.resize(500, 600)
        w.show()
        w.update_status("🔴 连接失败")                    # no account yet -> app identity
        self.assertFalse(w.header_icon.shows_account)
        self.assertEqual(w.title_lbl.full_text(), "Discord Monitor")
        self.assertFalse(w.status_dot.isHidden())
        w._gateway_event("READY", READY)
        self.app.processEvents()
        self.assertEqual(w.title_lbl.full_text(), "Discord Monitor")   # READY but not marked connected yet
        w.update_status("🟢 已连接，实时监控中")
        self.assertTrue(w.header_icon.shows_account)
        self.assertEqual(w.title_lbl.full_text(), "Junk Man")          # global_name preferred
        self.assertTrue(w.status_dot.isHidden())                        # badge drawn on the avatar
        self.assertIsNone(w.header_icon.avatar)
        self.assertEqual(w.header_icon.initial, "J")                    # placeholder before download
        self.assertEqual(w.header_icon.width(), 30)
        w._avatar_ready(w._self_avatar_url, png_bytes("#2266DD"))
        self.assertIsNotNone(w.header_icon.avatar)
        img = w.header_icon.grab().toImage()
        centre = img.pixelColor(15, 15)
        self.assertEqual((centre.red(), centre.green(), centre.blue()), (0x22, 0x66, 0xDD))
        badge = img.pixelColor(25, 25)                                  # bottom-right presence badge
        self.assertGreater(badge.green(), badge.red())
        self.assertGreater(badge.green(), badge.blue())
        self.app.processEvents()
        self.assertGreaterEqual(w.title_lbl.geometry().left(), w.header_icon.geometry().right())
        w.update_status("鉴权失败：Token 无效")                         # invalid token -> fallback
        self.assertFalse(w.header_icon.shows_account)
        self.assertEqual(w.title_lbl.full_text(), "Discord Monitor")
        self.assertFalse(w.status_dot.isHidden())
        self.assertEqual(w.status_text.text(), "Token无效")
        w.update_status("🟢 已连接，实时监控中")
        w.update_status("🔴 连接已断开")                               # disconnected -> fallback
        self.assertEqual(w.title_lbl.full_text(), "Discord Monitor")

    def test_header_name_falls_back_to_username(self):
        w = self.window
        ready = {"user": dict(READY["user"], global_name=None)}
        w._gateway_event("READY", ready)
        self.app.processEvents()
        w.update_status("🟢 已连接，实时监控中")
        self.assertEqual(w.title_lbl.full_text(), "junk_man")

    def test_app_icon_setting_still_drives_window_icon(self):
        w = self.window
        before = w.windowIcon().cacheKey()
        other = next(k for k in glass.ICON_CHOICES if k != w.config.get("app_icon", glass.DEFAULT_ICON))
        w.config["app_icon"] = other
        w.update_status("🟢 已连接，实时监控中")             # account shown in the header ...
        w.apply_appearance(icon_changed=True)
        self.assertEqual(glass.icon_choice(), other)          # ... the setting still drives the app icon
        self.assertNotEqual(w.windowIcon().cacheKey(), before)
        glass.set_icon_choice(glass.DEFAULT_ICON)

    def test_header_title_still_fits_with_eleven_buttons(self):
        w = self.window
        w.resize(ui.MIN_WINDOW_WIDTH, ui.MIN_WINDOW_HEIGHT)
        w.show()
        self.app.processEvents()
        self.assertEqual(len(w.header_buttons), 11)
        self.assertEqual(w.title_lbl.elided_text(), "Discord Monitor")
        self.assertGreaterEqual(w.header_buttons[0].geometry().left(), w.title_lbl.geometry().right())


if __name__ == "__main__":
    unittest.main()
