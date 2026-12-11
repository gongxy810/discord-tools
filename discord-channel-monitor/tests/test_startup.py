"""Startup speed: lazy audio engine, first screen before history/Gateway, thumbnail cache."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtWidgets import QApplication

import ui_window as ui

ROOT = Path(__file__).resolve().parent.parent


class TestLazyAudio(unittest.TestCase):
    def test_importing_the_app_does_not_load_qtmultimedia(self):
        code = ("import sys; sys.path.insert(0, r'%s'); import ui_window, sound_notifier; "
                "n = sound_notifier.SoundNotifier(silent=False); "
                "print('PyQt6.QtMultimedia' in sys.modules, n._backend_ready)") % ROOT
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120,
                             env=dict(os.environ, QT_QPA_PLATFORM="offscreen"), cwd=str(ROOT))
        self.assertEqual(out.stdout.strip().splitlines()[-1], "False False", out.stderr)

    def test_backend_created_on_first_play_only(self):
        import sound_notifier as sn
        n = sn.SoundNotifier(silent=False)
        with patch.object(sn, "default_backend") as factory:
            self.assertFalse(n.notify({"sound_enabled": False}))
            factory.assert_not_called()
            n.preview({})
            factory.assert_called_once()
            n.preview({})
            factory.assert_called_once()


class WindowCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make_window(self, defer_start):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        config = {"token": "offline-test", "channel_ids": "123", "fixed_expanded": True}
        patches = [
            patch.object(ui, "HISTORY_DB_PATH", str(Path(tmp.name) / "history.sqlite3")),
            patch.object(ui, "NAMES_PATH", Path(tmp.name) / "names.json"),
            patch.object(ui, "IMAGE_CACHE_DIR", Path(tmp.name) / "images"),
            patch.object(ui.ImageCache, "_http_get", staticmethod(lambda url: None)),
            patch.object(ui, "load_config", return_value=config),
            patch.object(ui, "save_config"),
            patch.object(ui.AvatarDownloader, "get", return_value=None),
            patch.object(ui.DiscordChannelMonitorWindow, "bring_to_front"),
            patch.object(ui, "discord_json_fetcher", return_value=lambda path: None),
            patch.object(ui, "DiscordGatewayClient"),
            patch.object(ui, "update_shortcut_icons_async"),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.starts = []
        original = ui.DiscordChannelMonitorWindow.start_monitoring
        patcher = patch.object(ui.DiscordChannelMonitorWindow, "start_monitoring",
                               lambda w, *a, **k: (self.starts.append(1), original(w, *a, **k)))
        patcher.start()
        self.addCleanup(patcher.stop)
        w = ui.DiscordChannelMonitorWindow(defer_start=defer_start)
        self.addCleanup(w.close)
        return w


class TestFirstScreenFirst(WindowCase):
    def test_deferred_start_runs_after_the_window_is_shown(self):
        w = self.make_window(defer_start=True)
        self.assertEqual(self.starts, [])           # nothing heavy inside the constructor
        w.show()
        self.assertEqual(self.starts, [])
        QTimer.singleShot(0, self.app.quit)
        self.app.exec()
        self.assertEqual(self.starts, [1])          # exactly once, right after show
        w._stop_monitoring()

    def test_closed_before_start_never_starts(self):
        w = self.make_window(defer_start=True)
        w._closing = True
        QTimer.singleShot(0, self.app.quit)
        self.app.exec()
        self.assertEqual(self.starts, [])

    def test_default_constructor_starts_immediately(self):
        w = self.make_window(defer_start=False)
        self.assertEqual(self.starts, [1])
        w._stop_monitoring()

    def test_history_rebuild_filters_once(self):
        w = self.make_window(defer_start=False)
        w._stop_monitoring()
        w._loading_history = False
        for i in range(12):
            w.history.save("123", [{"id": str(9000 + i), "channel_id": "123", "content": f"m{i}",
                                     "timestamp": "2026-12-10T15:00:00+00:00", "author": {"username": "x"}}])
        with patch.object(ui.DiscordChannelMonitorWindow, "apply_source_filter") as apply_filter:
            w._rebuild_history()
        self.assertEqual(apply_filter.call_count, 1)
        self.assertGreaterEqual(w.signals_layout.count(), 12)

    def test_main_defers_start(self):
        import inspect
        self.assertIn("DiscordChannelMonitorWindow(defer_start=True)", inspect.getsource(ui.main))


class TestThumbnailCache(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_thumbnail_decoded_once_then_read_from_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "abc.png"
            image = QImage(2000, 1000, QImage.Format.Format_RGB32)
            image.fill(QColor("#336699"))
            image.save(str(src))

            class Cache:
                def path(self, url):
                    return src

                def state(self, url):
                    return "ready"

            with patch.object(ui.ImageThumb, "cache", Cache()):
                thumb = ui.ImageThumb("https://x/abc.png", max_width=260)
                self.assertEqual(thumb.state, "ready")
                self.assertLessEqual(thumb.width(), 260)
                self.assertLessEqual(thumb.height(), ui.ImageThumb.MAX_H)
                cached = Path(tmp) / "thumbs" / "abc_260x170.png"
                self.assertTrue(cached.is_file())
                self.assertEqual(thumb.pixmap_full.width(), 2000)        # preview still full size
                with patch.object(ui.ImageThumb, "_decode_scaled") as decode:
                    again = ui.ImageThumb("https://x/abc.png", max_width=260)
                    decode.assert_not_called()
                self.assertEqual(again.state, "ready")

    def test_prune_drops_orphan_thumbnails(self):
        from image_cache import ImageCache
        with tempfile.TemporaryDirectory() as tmp:
            cache = ImageCache(cache_dir=Path(tmp), fetch=lambda url: None)
            self.addCleanup(cache.shutdown)
            (Path(tmp) / "keep.png").write_bytes(b"x")
            (Path(tmp) / "thumbs").mkdir()
            (Path(tmp) / "thumbs" / "keep_260x170.png").write_bytes(b"t")
            (Path(tmp) / "thumbs" / "gone_260x170.png").write_bytes(b"t")
            cache.prune()
            self.assertEqual(sorted(p.name for p in (Path(tmp) / "thumbs").iterdir()), ["keep_260x170.png"])


if __name__ == "__main__":
    unittest.main()
