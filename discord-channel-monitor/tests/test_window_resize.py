import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPoint, QRect, Qt
from PyQt6.QtWidgets import QApplication

import ui_window as ui


class TestWindowSizeConfig(unittest.TestCase):
    def test_new_keys_win_and_legacy_keys_migrate(self):
        self.assertEqual(ui.window_size_from_config({"window_width": 640, "window_height": 900,
                                                     "width": 380, "height": 620}), (640, 900))
        self.assertEqual(ui.window_size_from_config({"width": 460, "height": 700}), (460, 700))
        self.assertEqual(ui.window_size_from_config({}), ui.DEFAULT_WINDOW_SIZE)
        self.assertTrue(ui.MIN_WINDOW_WIDTH <= ui.DEFAULT_WINDOW_SIZE[0] <= 460)

    def test_clamped_to_minimum_and_no_maximum(self):
        self.assertEqual(ui.window_size_from_config({"window_width": 100, "window_height": 50}),
                         (ui.MIN_WINDOW_WIDTH, ui.MIN_WINDOW_HEIGHT))
        self.assertEqual(ui.window_size_from_config({"window_width": 2400, "window_height": 1500}), (2400, 1500))
        self.assertEqual(ui.window_size_from_config({"window_width": "bad"}), ui.DEFAULT_WINDOW_SIZE)


class TestWindowResize(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make_window(self, **cfg):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        config = {"token": "offline-test", "channel_ids": "123", "fixed_expanded": True}
        config.update(cfg)
        patches = [
            patch.object(ui, "HISTORY_DB_PATH", str(Path(tmp.name) / "history.sqlite3")),
            patch.object(ui, "NAMES_PATH", Path(tmp.name) / "names.json"),
            patch.object(ui, "load_config", return_value=config),
            patch.object(ui.AvatarDownloader, "get", return_value=None),
            patch.object(ui.DiscordChannelMonitorWindow, "bring_to_front"),
            # Never reach the real Discord API (or the shared request budget) from tests.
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
        self.save = patch.object(ui, "save_config")
        self.save_mock = self.save.start()
        self.addCleanup(self.save.stop)
        window = ui.DiscordChannelMonitorWindow()
        self.addCleanup(window.close)
        window._stop_monitoring()
        return window

    def test_minimum_size_and_unbounded_maximum(self):
        w = self.make_window()
        self.assertEqual((w.minimumWidth(), w.minimumHeight()), (ui.MIN_WINDOW_WIDTH, ui.MIN_WINDOW_HEIGHT))
        self.assertEqual((w.maximumWidth(), w.maximumHeight()), (ui.QWIDGETSIZE_MAX, ui.QWIDGETSIZE_MAX))
        self.assertTrue(w.hasMouseTracking())

    def test_restores_saved_size_on_start(self):
        w = self.make_window(window_width=470, window_height=780)
        self.assertEqual((w.width(), w.height()), (470, 780))

    def test_resized_size_is_saved(self):
        w = self.make_window()
        w.resize(520, 840)
        w.save_window_geometry()
        self.assertEqual((w.config["window_width"], w.config["window_height"]), (520, 840))
        self.save_mock.assert_called()

    def test_minimum_width_keeps_title_and_names_readable(self):
        w = self.make_window(member_watches=[{"guild_id": "777", "members": "junk_man", "channel_id": ""}])
        w._loading_history = False
        w.handle_incoming_signal({"id": "1", "channel_id": "123", "guild_id": "777",
                                  "timestamp": "2026-12-10T15:00:00+00:00",
                                  "author": {"id": "5", "username": "junk_man"},
                                  "content": "https://example.com/" + "x" * 200})
        w.resize(ui.MIN_WINDOW_WIDTH, ui.MIN_WINDOW_HEIGHT)
        w.show()
        self.app.processEvents()
        # Header: title never elided, status dot in its own slot left of the title (no overlap).
        title = w.title_lbl
        self.assertEqual(title.elided_text(), "Discord Monitor")
        self.assertLessEqual(w.status_dot.geometry().right(), title.geometry().left())
        self.assertGreaterEqual(w.header_buttons[0].geometry().left(), title.geometry().right())
        self.assertEqual(w.header_buttons[0].width(), ui.HEADER_BUTTON_SIZE)
        # Message card: author and server/channel keep real width (were squeezed to 1-2px).
        card = w.signals_container.findChildren(ui.DiscordMessageCard)[0]
        for label in (card.author_label, card.where_label):
            self.assertGreaterEqual(label.width(), label.minimumSizeHint().width())
            self.assertGreater(label.width(), 40)
        self.assertEqual(card.author_label.elided_text(), "junk_man")

    def test_elided_label_shows_full_text_when_room_and_elides_when_not(self):
        label = ui.ElidedLabel("a_rather_long_server_name · #qqq-room-alerts", min_chars=6)
        label.resize(label.sizeHint())
        self.assertEqual(label.elided_text(), label.full_text())
        label.resize(label.minimumSizeHint())
        self.assertTrue(label.elided_text().endswith("…"))
        self.assertGreater(label.minimumSizeHint().width(), 10)
        self.assertEqual(label.sizePolicy().horizontalPolicy(), ui.QSizePolicy.Policy.Expanding)

    def test_edge_hit_zones_and_cursors(self):
        w = self.make_window()
        w.resize(500, 600)
        E = Qt.Edge
        cases = {
            (2, 2): E.LeftEdge | E.TopEdge, (497, 2): E.RightEdge | E.TopEdge,
            (2, 597): E.LeftEdge | E.BottomEdge, (497, 597): E.RightEdge | E.BottomEdge,
            (2, 300): E.LeftEdge, (497, 300): E.RightEdge, (250, 2): E.TopEdge, (250, 597): E.BottomEdge,
            (250, 300): E(0),
        }
        for (x, y), edges in cases.items():
            self.assertEqual(w.resize_edges_at(QPoint(x, y)), edges, (x, y))
        C = Qt.CursorShape
        self.assertEqual(w.cursor_for_edges(E.LeftEdge | E.TopEdge), C.SizeFDiagCursor)
        self.assertEqual(w.cursor_for_edges(E.RightEdge | E.TopEdge), C.SizeBDiagCursor)
        self.assertEqual(w.cursor_for_edges(E.RightEdge), C.SizeHorCursor)
        self.assertEqual(w.cursor_for_edges(E.BottomEdge), C.SizeVerCursor)
        self.assertEqual(w.cursor_for_edges(E(0)), C.ArrowCursor)
        w._update_resize_cursor(QPoint(2, 300))
        self.assertEqual(w.cursor().shape(), C.SizeHorCursor)
        w._update_resize_cursor(QPoint(250, 300))
        self.assertEqual(w.cursor().shape(), C.ArrowCursor)

    def test_header_moves_edges_resize_body_neither(self):
        w = self.make_window()
        w.resize(500, 600)
        self.assertTrue(w.in_header(QPoint(250, 20)))
        self.assertFalse(w.in_header(QPoint(250, 300)))
        # Top edge inside the header band still resizes (edges take priority).
        self.assertEqual(w.resize_edges_at(QPoint(250, 3)), Qt.Edge.TopEdge)

    def test_manual_fallback_resize_respects_minimum(self):
        w = self.make_window()
        w.setGeometry(100, 100, 500, 600)
        with patch.object(w, "windowHandle", return_value=None):
            self.assertFalse(w.start_resize(Qt.Edge.LeftEdge | Qt.Edge.BottomEdge, QPoint(100, 700)))
        geo = w.manual_resize_geometry(QPoint(60, 760))      # 40px wider, 60px taller
        self.assertEqual((geo.left(), geo.width(), geo.height()), (60, 540, 660))
        geo = w.manual_resize_geometry(QPoint(900, 0))       # drag far inward: clamp to minimum
        self.assertEqual((geo.width(), geo.height()), (ui.MIN_WINDOW_WIDTH, ui.MIN_WINDOW_HEIGHT))
        self.assertEqual(geo.right(), QRect(100, 100, 500, 600).right())   # right edge stays put
        w._drag_or_resize(QPoint(60, 760))
        self.assertEqual((w.width(), w.height()), (540, 660))
        w._release()
        self.assertEqual((w.config["window_width"], w.config["window_height"]), (540, 660))

    def test_compact_tab_has_no_resize_zone(self):
        w = self.make_window()
        w._compact = True
        self.assertEqual(w.resize_edges_at(QPoint(1, 1)), Qt.Edge(0))
        w._compact = False


if __name__ == "__main__":
    unittest.main()
