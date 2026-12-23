import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtWidgets import QApplication

import ui_window as ui
from alert_parser import classify_message, embed_text, message_text
from discord_listener import with_embed_text
from favorites import FavoritesModel
from history_store import HistoryStore

FAV = "1300000000000000001"


def embed_msg(title, description="", fields=None, i=1, content=""):
    return {"id": str(2000 + i), "channel_id": FAV, "content": content,
            "timestamp": f"2026-12-10T15:{i:02d}:00+00:00", "author": {"username": "RyansTrading Alert Bot"},
            "embeds": [{"title": title, "description": description, "fields": fields or []}]}


class TestSignalClassification(unittest.TestCase):
    def check(self, cases):
        for item, want in cases:
            self.assertEqual(classify_message(item), want, item)

    def test_spoken_and_priced_entries(self):
        self.check([
            ("@everyone I'm taking IWM 266p", "entry"),
            ("$SPX 7430c @ 2.4", "entry"),
            ("calls spx 7430 @ 2.4", "entry"),
            ("Lotto 715P @ 50", "entry"),
            ("BTO $QQQ 720p 10/19 @0.70", "entry"),
            ("long SPY 600c", "entry"),
            ("short QQQ 500p here", "entry"),
            ("puts SPY 590 @ .80", "entry"),
            ("IWM C 266 in", "entry"),
        ])

    def test_updates_and_recaps_are_not_entries(self):
        self.check([
            ("34%", ""), ("84%", ""), ("256% 2 baggs", ""),
            ("Monday = SPY for 100%+", ""),
            ("$QQQ @1.23 from 0.70 | +75%", ""),
            ("looking at 715P maybe", ""), ("gm", ""), ("", ""),
        ])

    def test_trim_and_stop_out(self):
        self.check([
            ("Great start! Let's break these lows for a trim", "trim"),
            ("Trimming half here", "trim"),
            ("trimmed 720p here", "trim"),
            ("scaling out, leaving runners", "trim"),
            ("Stopped out at b/e", "stop_out"),
            ("Stop out here", "stop_out"),
            ("stop hit", "stop_out"),
            ("hit my stop on that one", "stop_out"),
            ("All out", "stop_out"),
            ("STC 715P @ 1.80", "stop_out"),
        ])
        self.assertNotEqual(classify_message("Trimming half here"), "entry")

    def test_comment_embed_is_never_an_entry(self):
        for text in ("Watchujg calls off 5m 9ema", "Watching 10m for entry now", "SPX 7430c looks good"):
            m = embed_msg("COMMENT", text)
            self.assertEqual(classify_message(m), "comment", text)
            self.assertNotEqual(classify_message(m), "entry")

    def test_entry_embed_is_an_entry(self):
        self.assertEqual(classify_message(embed_msg("ENTRY", "$SPX 7430c @ 2.4")), "entry")
        self.assertEqual(classify_message(embed_msg("ENTRY", "Adding here off 15m @ 1.3")), "entry")
        self.assertEqual(classify_message(embed_msg("ENTRY", "", [{"name": "Contract", "value": "SPX 7430C"}])), "entry")
        self.assertEqual(classify_message(embed_msg("ENTRY", "no contract or price yet")), "")

    def test_embed_text_extraction(self):
        m = embed_msg("ENTRY", "$SPX 7430c @ 2.4", [{"name": "Risk", "value": "small size"}], content="@everyone")
        m["embeds"][0]["footer"] = {"text": "RyansTrading"}
        text = embed_text(m)
        for part in ("ENTRY", "$SPX 7430c @ 2.4", "Risk: small size", "RyansTrading"):
            self.assertIn(part, text)
        self.assertTrue(message_text(m).startswith("@everyone"))
        self.assertIn("ENTRY", with_embed_text(dict(m))["embed_text"])
        self.assertNotIn("embed_text", with_embed_text({"content": "plain"}))

    def test_history_keeps_embed_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = HistoryStore(str(Path(tmp) / "h.sqlite3"))
            store.save(FAV, [embed_msg("ENTRY", "$SPX 7430c @ 2.4")])
            row = store.recent(FAV, 5)[0]
            self.assertIn("$SPX 7430c @ 2.4", row["embed_text"])
            self.assertEqual(classify_message(row), "entry")

    def test_favorites_pin_entry_embed_but_not_comment_or_trim(self):
        m = FavoritesModel([{"channel_id": FAV}])
        self.assertFalse(m.add_message(embed_msg("COMMENT", "Watching 10m for entry now", i=1)))
        self.assertIsNone(m.pin(FAV))
        self.assertTrue(m.add_message(embed_msg("ENTRY", "$SPX 7430c @ 2.4", i=2)))
        self.assertIn("$SPX 7430c @ 2.4", m.pin(FAV)["content"])     # embed text is shown
        self.assertFalse(m.add_message(embed_msg("COMMENT", "Watchujg calls off 5m 9ema", i=3)))
        self.assertFalse(m.add_message({"id": "2004", "channel_id": FAV, "content": "Trimming half here"}))
        self.assertIn("$SPX 7430c @ 2.4", m.pin(FAV)["content"])
        self.assertEqual(m.feed(FAV)[0]["kind"], "trim")
        self.assertTrue(m.add_message({"id": "2005", "channel_id": FAV, "content": "Stopped out at b/e"}))
        self.assertEqual(m.pin(FAV)["status"], "stop_out")
        self.assertIn("$SPX 7430c @ 2.4", m.pin(FAV)["content"])     # still the same entry


class TestToastDuration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_duration_helper(self):
        self.assertEqual(ui.toast_duration_ms({}), 3 * 60_000)              # default 3 minutes
        self.assertEqual(ui.toast_duration_ms({"toast_duration": 1}), 60_000)
        self.assertEqual(ui.toast_duration_ms({"toast_duration": 0}), 0)    # 一直常驻
        self.assertEqual(ui.toast_duration_ms({"toast_duration": "x"}), 3 * 60_000)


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


class TestToastTimer(WindowCase):
    def test_new_message_restarts_countdown_and_persistent_mode(self):
        w = self.make_window(toast_duration=5, active_hours_enabled=False)
        w.show_toast_popup({"content": "a", "author_name": "x", "channel_name": "c"}, "")
        first = w._active_toast
        self.assertTrue(first.hide_timer.isActive())
        self.assertEqual(first.hide_timer.interval(), 5 * 60_000)
        w.show_toast_popup({"content": "b", "author_name": "x", "channel_name": "c"}, "")
        second = w._active_toast
        self.assertIsNot(first, second)
        self.assertTrue(second.hide_timer.isActive())
        self.assertGreater(second.hide_timer.remainingTime(), 5 * 60_000 - 2000)   # fresh countdown
        second.hide_timer.timeout.emit()
        self.assertFalse(second.isVisible())
        w.config["toast_duration"] = 0
        w.show_toast_popup({"content": "c", "author_name": "x", "channel_name": "c"}, "")
        self.assertFalse(w._active_toast.hide_timer.isActive())
        self.addCleanup(w._active_toast.close)

    def test_settings_duration_choices(self):
        w = self.make_window()
        dlg = ui.SettingsDialog(w, w.config)
        self.addCleanup(dlg.close)
        items = [dlg.toast_duration_combo.itemText(i) for i in range(dlg.toast_duration_combo.count())]
        self.assertEqual(items, ["1 分钟", "3 分钟（默认）", "5 分钟", "15 分钟", "一直常驻", "自定义（分钟）"])
        self.assertEqual(dlg.toast_duration_combo.currentData(), 3)
        self.assertTrue(dlg.toast_custom_spin.isHidden())
        dlg.toast_duration_combo.setCurrentIndex(dlg.toast_duration_combo.findData("custom"))
        self.assertFalse(dlg.toast_custom_spin.isHidden())
        dlg.toast_custom_spin.setValue(30)
        self.assertEqual(dlg.get_settings()["toast_duration"], 30)
        dlg.toast_duration_combo.setCurrentIndex(dlg.toast_duration_combo.findData(0))
        self.assertEqual(dlg.get_settings()["toast_duration"], 0)
        # A saved custom value re-opens as "自定义" with the number filled in.
        dlg2 = ui.SettingsDialog(w, dict(w.config, toast_duration=10))
        self.addCleanup(dlg2.close)
        self.assertEqual(dlg2.toast_duration_combo.currentData(), "custom")
        self.assertEqual(dlg2.toast_custom_spin.value(), 10)


class TestSettingsResize(WindowCase):
    def test_resizable_with_minimum_and_remembered_size(self):
        w = self.make_window(settings_width=700, settings_height=820)
        dlg = ui.SettingsDialog(w, w.config)
        self.addCleanup(dlg.close)
        self.assertEqual((dlg.width(), dlg.height()), (700, 820))
        self.assertEqual((dlg.minimumWidth(), dlg.minimumHeight()), ui.SETTINGS_MIN_SIZE)
        self.assertGreater(dlg.maximumWidth(), 2000)
        self.assertTrue(dlg.hasMouseTracking())
        # 8-direction hit zones + cursors, same logic as the main window
        dlg.resize(600, 700)
        self.assertEqual(dlg.resize_edges_at(QPoint(2, 2)), Qt.Edge.LeftEdge | Qt.Edge.TopEdge)
        self.assertEqual(dlg.resize_edges_at(QPoint(597, 350)), Qt.Edge.RightEdge)
        self.assertEqual(dlg.resize_edges_at(QPoint(300, 697)), Qt.Edge.BottomEdge)
        self.assertEqual(dlg.resize_edges_at(QPoint(300, 350)), Qt.Edge(0))
        dlg._update_resize_cursor(QPoint(597, 697))
        self.assertEqual(dlg.cursor().shape(), Qt.CursorShape.SizeFDiagCursor)
        # Manual fallback clamps to the minimum
        dlg.setGeometry(100, 100, 600, 700)
        with patch.object(dlg, "windowHandle", return_value=None):
            self.assertFalse(dlg.start_resize(Qt.Edge.RightEdge | Qt.Edge.BottomEdge, QPoint(700, 800)))
        geo = dlg.manual_resize_geometry(QPoint(0, 0))
        self.assertEqual((geo.width(), geo.height()), ui.SETTINGS_MIN_SIZE)
        # Size is saved by the main window whether the dialog was saved or cancelled.
        dlg.resize(640, 720)
        with patch.object(ui, "SettingsDialog", return_value=dlg), patch.object(dlg, "exec", return_value=False):
            w.show_settings()
        self.assertEqual((w.config["settings_width"], w.config["settings_height"]), (640, 720))
        self.assertEqual(self.saved[-1]["settings_width"], 640)

    def test_settings_size_helper(self):
        self.assertEqual(ui.settings_size_from_config({}), ui.SETTINGS_DEFAULT_SIZE)
        self.assertEqual(ui.settings_size_from_config({"settings_width": 10, "settings_height": 10}),
                         ui.SETTINGS_MIN_SIZE)


class TestSingleLineCardHeader(WindowCase):
    def test_name_server_channel_and_time_on_one_line(self):
        w = self.make_window()
        w.handle_incoming_signal({"id": "1", "channel_id": "555", "guild_id": "777",
                                  "timestamp": "2026-12-10T15:00:00+00:00",
                                  "author": {"id": "5", "username": "junk_man"}, "content": "hello"})
        w.resize(420, 640)
        w.show()
        self.app.processEvents()
        card = w.signals_container.findChildren(ui.DiscordMessageCard)[0]
        a, where = card.author_label, card.where_label
        time_label = [l for l in card.findChildren(ui.QLabel) if l.text().endswith(" ET")][0]
        # same row, left-to-right: name | server · #channel | time
        self.assertEqual(a.geometry().center().y() // 4, where.geometry().center().y() // 4)
        self.assertLess(a.geometry().right(), where.geometry().left())
        self.assertLessEqual(where.geometry().right(), time_label.geometry().left())
        self.assertEqual(a.elided_text(), "junk_man")
        self.assertIn("#555", where.full_text())
        self.assertEqual(time_label.text(), "10:00:00 ET")
        self.assertIn("12-10 10:00:00", time_label.toolTip())


if __name__ == "__main__":
    unittest.main()
