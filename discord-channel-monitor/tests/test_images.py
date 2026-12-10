import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtWidgets import QApplication

import ui_window as ui
from favorites import compact_message
from image_cache import ImageCache, cache_key, image_items, other_attachments

CDN = "https://cdn.discordapp.com/attachments/1/2/chart.png"


def png_bytes(w=400, h=300, color="#3B82F6"):
    img = QImage(w, h, QImage.Format.Format_ARGB32)
    img.fill(QColor(color))
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(data)


def image_message(i=1, channel="123", **extra):
    return dict({
        "id": str(5000 + i), "channel_id": channel, "guild_id": "777",
        "timestamp": "2026-12-10T15:00:00+00:00", "author": {"id": "5", "username": "junk_man"},
        "content": "chart",
        "attachments": [
            {"url": CDN + "?ex=1&is=2&hm=3", "filename": "chart.png", "content_type": "image/png"},
            {"url": "https://cdn.discordapp.com/attachments/1/2/trades.csv", "filename": "trades.csv"},
        ],
        "embeds": [{"title": "SPX", "image": {"url": "https://media.example.com/a.webp"},
                    "thumbnail": {"url": "https://media.example.com/t.jpg"}}],
    }, **extra)


class TestImageLinks(unittest.TestCase):
    def test_extracts_images_and_keeps_other_files_as_links(self):
        items = image_items(image_message())
        self.assertEqual([u.split("?")[0] for u, _ in items],
                         [CDN, "https://media.example.com/a.webp", "https://media.example.com/t.jpg"])
        self.assertEqual(items[0][1], "chart.png")
        self.assertEqual([f for _, f in other_attachments(image_message())], ["trades.csv"])

    def test_detection_by_extension_or_content_type_and_dedup(self):
        msg = {"attachments": [
            {"url": "https://x/y/photo.JPEG", "filename": "photo.JPEG"},
            {"url": "https://x/y/blob", "filename": "blob", "content_type": "image/gif"},
            {"url": "https://x/y/doc.pdf", "filename": "doc.pdf", "content_type": "application/pdf"},
            {"url": "https://x/y/photo.JPEG?ex=9", "filename": "photo.JPEG"},   # re-signed duplicate
        ]}
        self.assertEqual(len(image_items(msg)), 2)
        self.assertEqual(cache_key(CDN + "?ex=1"), cache_key(CDN + "?ex=999"))

    def test_compact_favourite_copy_keeps_images(self):
        compact = compact_message(image_message())
        self.assertEqual(len(image_items(compact)), 3)


class TestImageCache(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.calls = []
        self.ready = []

    def make(self, fetch=None, **kw):
        cache = ImageCache(on_ready=lambda url, ok: self.ready.append((url, ok)),
                           cache_dir=Path(self.tmp.name), fetch=fetch or self.fetch, **kw)
        self.addCleanup(cache.shutdown)
        return cache

    def fetch(self, url):
        self.calls.append(url)
        return png_bytes()

    @staticmethod
    def drain(cache):
        cache._executor.shutdown(wait=True)

    def test_download_then_cache_hit_even_for_resigned_url(self):
        cache = self.make()
        self.assertIsNone(cache.path(CDN + "?ex=1"))          # miss -> background download
        self.drain(cache)
        self.assertEqual(self.ready, [(CDN + "?ex=1", True)])
        self.assertEqual(cache.state(CDN + "?ex=1"), "ready")
        hit = cache.path(CDN + "?ex=2&hm=other")               # expired/re-signed link, same file
        self.assertTrue(hit and hit.exists())
        self.assertEqual(len(self.calls), 1)

    def test_failure_is_remembered_and_reported(self):
        cache = self.make(fetch=lambda url: None)
        cache.path(CDN)
        self.drain(cache)
        self.assertEqual(self.ready, [(CDN, False)])
        self.assertEqual(cache.state(CDN), "failed")
        self.assertIsNone(cache.path(CDN))                     # not retried right away

    def test_prune_keeps_newest_within_file_and_byte_limits(self):
        cache = self.make(max_files=3)
        for i in range(5):
            p = cache.file_for(f"https://x/img{i}.png")
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"x" * 100)
            os.utime(p, (time.time() - 100 + i, time.time() - 100 + i))
        cache.prune()
        left = sorted(p.name for p in Path(self.tmp.name).iterdir())
        self.assertEqual(len(left), 3)
        self.assertTrue(cache.file_for("https://x/img4.png").exists())
        self.assertFalse(cache.file_for("https://x/img0.png").exists())
        cache.max_bytes = 150
        cache.prune()
        self.assertEqual(len(list(Path(self.tmp.name).iterdir())), 1)


class TestThumbnailsAndPreview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = {}
        import threading
        self.gate = threading.Event()   # downloads wait here until the test calls finish()
        self.cache = ImageCache(cache_dir=Path(self.tmp.name),
                                fetch=lambda url: (self.gate.wait(5), self.data.get(url))[1])
        self.addCleanup(self.gate.set)
        self.addCleanup(self.cache.shutdown)
        # Never open a real browser from tests.
        for patcher in (patch.object(ui.ImageThumb, "cache", self.cache),
                        patch.object(ui.QDesktopServices, "openUrl")):
            self.open_url = patcher.start()
            self.addCleanup(patcher.stop)

    def finish(self, url, data):
        self.data[url] = data
        self.gate.set()
        self.cache._executor.shutdown(wait=True)
        ok = self.cache.state(url) == "ready"
        ui.ImageThumb.notify(url, ok)

    def test_placeholder_then_rounded_scaled_thumbnail(self):
        url = "https://x/long_chart.png"
        thumb = ui.ImageThumb(url, "long_chart.png", max_width=260)
        self.assertEqual(thumb.state, "loading")
        self.assertIn("加载中", thumb.text())
        self.assertEqual(thumb.cursor().shape(), Qt.CursorShape.PointingHandCursor)
        self.finish(url, png_bytes(300, 1200))                 # very tall chart
        self.assertEqual(thumb.state, "ready")
        self.assertLessEqual(thumb.height(), ui.ImageThumb.MAX_H)
        self.assertLessEqual(thumb.width(), 260)
        self.assertAlmostEqual(thumb.width() / thumb.height(), 300 / 1200, delta=0.02)
        self.assertEqual(thumb.pixmap().toImage().pixelColor(0, 0).alpha(), 0)   # rounded corner

    def test_failed_download_falls_back_to_link(self):
        url = "https://x/missing.png"
        thumb = ui.ImageThumb(url, "missing.png")
        self.finish(url, None)
        self.assertEqual(thumb.state, "failed")
        self.assertIn("missing.png", thumb.text())
        from PyQt6.QtTest import QTest
        QTest.mouseClick(thumb, Qt.MouseButton.LeftButton)
        self.open_url.assert_called_once()

    def test_click_opens_preview_with_zoom_copy_and_esc(self):
        url = "https://x/c.png"
        thumb = ui.ImageThumb(url, "c.png")
        self.finish(url, png_bytes(800, 600))
        from PyQt6.QtTest import QTest
        QTest.mouseClick(thumb, Qt.MouseButton.LeftButton)
        preview = thumb._preview
        self.assertIsInstance(preview, ui.ImagePreviewDialog)
        self.assertEqual(preview.pixmap.width(), 800)
        preview.view.fit()
        before = preview.view.zoom
        preview.view.zoom_by(1.2)
        self.assertGreater(preview.view.zoom, before)
        preview.copy_image()
        self.assertEqual(QApplication.clipboard().pixmap().width(), 800)
        ui.theme_bus().changed.emit("light")
        self.assertEqual(preview.theme, "light")
        ui.theme_bus().changed.emit("dark")
        QTest.keyClick(preview, Qt.Key.Key_Escape)
        self.assertFalse(preview.isVisible())

    def test_strip_layout_single_vs_grid(self):
        one = ui.ThumbStrip([("https://x/1.png", "1")], max_width=260)
        self.assertEqual(one.thumbs[0].max_width, 260)
        grid = ui.ThumbStrip([(f"https://x/{i}.png", str(i)) for i in range(3)], max_width=260)
        self.assertEqual(len(grid.thumbs), 3)
        self.assertLess(grid.thumbs[0].max_width, 140)


class TestWindowImages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fetched = []
        patches = [
            patch.object(ui, "HISTORY_DB_PATH", str(Path(self.tmp.name) / "history.sqlite3")),
            patch.object(ui, "NAMES_PATH", Path(self.tmp.name) / "names.json"),
            patch.object(ui, "IMAGE_CACHE_DIR", Path(self.tmp.name) / "images"),
            patch.object(ui.ImageCache, "_http_get", staticmethod(lambda url: self.fetched.append(url) or png_bytes())),
            patch.object(ui, "load_config", return_value={
                "token": "offline-test", "channel_ids": "123", "fixed_expanded": True,
                "favorite_channels": [{"channel_id": "1300000000000000001"}]}),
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
        self.window = ui.DiscordChannelMonitorWindow()
        self.addCleanup(self.window.close)
        self.window._stop_monitoring()
        self.window._loading_history = False
        self.window.show_toast_popup = lambda *a, **k: None

    def test_incoming_message_prefetches_and_cards_show_thumbnails(self):
        w = self.window
        w.handle_incoming_signal(image_message(1))
        w.images._executor.shutdown(wait=True)
        self.assertEqual(len(self.fetched), 3)                   # prefetched on arrival
        self.app.processEvents()                                 # deliver image_ready signals
        card = w.signals_container.findChildren(ui.DiscordMessageCard)[0]
        self.assertEqual([t.state for t in card.thumbs.thumbs], ["ready"] * 3)
        # the CSV stays a file-name link, the PNG is not a link any more
        link_texts = [b.text() for b in card.findChildren(ui.QPushButton)]
        self.assertIn("📎 trades.csv", link_texts)
        self.assertNotIn("📎 chart.png", link_texts)
        self.assertTrue((Path(self.tmp.name) / "images").exists())

    def test_favourite_rows_show_thumbnails(self):
        w = self.window
        w.handle_incoming_signal(image_message(2, channel="1300000000000000001", content="Lotto 715P @ 50"))
        w.handle_incoming_signal(image_message(3, channel="1300000000000000001", content="+40%"))
        w.images._executor.shutdown(wait=True)
        self.app.processEvents()
        card = w.favorites_section.card("1300000000000000001")
        self.assertIsNotNone(card.pin_bar.thumbs)
        self.assertEqual(len(card.pin_bar.thumbs.thumbs), 3)
        row = card.recent_layout.itemAt(0).widget()
        self.assertEqual(len(row.thumbs.thumbs), 3)
        self.assertIn("trades.csv", row.links.text())


if __name__ == "__main__":
    unittest.main()
