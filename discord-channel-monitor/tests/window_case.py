"""Shared test base: the main window, offline, with its files in a temporary folder."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

import font_scale
import ui_window as ui

FAV = "1100000000000000900"      # the Favorite channel of MessageWindowCase


class WindowCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make_window(self, **cfg):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        config = {"token": "offline-test", "channel_ids": "123", "fixed_expanded": True,
                  "member_watches": [{"guild_id": "777", "members": "junk_man", "channel_id": ""}]}
        config.update(cfg)
        self.saved = []
        patches = [
            patch.object(ui, "HISTORY_DB_PATH", str(Path(tmp.name) / "history.sqlite3")),
            patch.object(ui, "NAMES_PATH", Path(tmp.name) / "names.json"),
            patch.object(ui, "load_config", return_value=config),
            patch.object(ui, "save_config", side_effect=lambda c: self.saved.append(dict(c))),
            patch.object(ui.AvatarDownloader, "get", return_value=None),
            patch.object(ui.DiscordChannelMonitorWindow, "bring_to_front"),
            patch.object(ui, "discord_json_fetcher", return_value=lambda path: None),
            # No real image downloads; image cache in the temp dir.
            patch.object(ui, "IMAGE_CACHE_DIR", Path(tmp.name) / "images"),
            patch.object(ui.ImageCache, "_http_get", staticmethod(lambda url: None)),
            patch.object(ui, "DiscordGatewayClient"),
            patch.object(ui, "update_shortcut_icons_async"),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        window = ui.DiscordChannelMonitorWindow()
        self.addCleanup(window.close)
        window._stop_monitoring()
        window._loading_history = False
        return window


def msg(i, channel="123", content="SPX 7000c @ 2.10", guild="777", **extra):
    return dict({"id": str(i), "channel_id": channel, "guild_id": guild, "content": content,
                 "timestamp": "2026-01-02T15:04:05+00:00",
                 "author": {"id": "42", "username": "someone"}, "embeds": [], "attachments": []}, **extra)


class MessageWindowCase(WindowCase):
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
