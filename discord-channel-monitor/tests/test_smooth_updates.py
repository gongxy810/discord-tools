"""Live messages save without waiting for the disk, never open stray windows and do not move the
text being read; the mouse wheel glides."""
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PyQt6.QtCore import QEvent, QObject, QPoint, QPointF, Qt  # noqa: E402
from PyQt6.QtGui import QWheelEvent  # noqa: E402
from PyQt6.QtWidgets import QApplication, QLabel  # noqa: E402

import ui_window as ui  # noqa: E402
from history_store import HistoryStore  # noqa: E402
from smooth_scroll import SmoothScrollArea  # noqa: E402

CH, FAV = "111111111111111111", "222222222222222222"


def wheel(area, delta):
    event = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(), QPoint(0, delta), Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    event.setAccepted(False)
    area.wheelEvent(event)
    return event.isAccepted()


class TestHistoryHeldOpen(unittest.TestCase):
    def test_messages_survive_and_the_file_is_whole_after_close(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "history.sqlite3"
            store = HistoryStore(path)
            store.save(CH, [{"id": "1", "channel_id": CH}])
            store.hold_open()
            store.hold_open()
            store.save(CH, [{"id": "2", "channel_id": CH}], advance=True)
            self.assertEqual([m["id"] for m in HistoryStore(path).recent(CH)], ["1", "2"])
            store.close()
            store.close()
            self.assertEqual([p.name for p in Path(tmp).iterdir()], ["history.sqlite3"])
            store.save(CH, [{"id": "3", "channel_id": CH}])          # still usable
            db = sqlite3.connect(path)
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            db.close()
            self.assertEqual(len(store.recent(CH)), 3)


class QtCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def spin(self, seconds=0.0):
        end = time.monotonic() + seconds
        self.app.processEvents()
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.002)


class TestWheel(QtCase):
    def setUp(self):
        self.area = SmoothScrollArea()
        self.area.setWidgetResizable(True)
        label = QLabel()
        label.setMinimumHeight(5000)
        self.area.setWidget(label)
        self.area.resize(200, 200)
        self.area.show()
        self.addCleanup(self.area.close)
        self.spin()
        self.bar = self.area.verticalScrollBar()
        self.notch = QApplication.wheelScrollLines() * self.bar.singleStep()

    def test_notches_glide_and_add_up(self):
        self.assertTrue(wheel(self.area, -120))
        self.assertLess(self.bar.value(), self.notch)
        wheel(self.area, -120)
        self.spin(0.4)
        self.assertEqual(self.bar.value(), 2 * self.notch)

    def test_the_other_way_turns_at_once(self):
        self.bar.setValue(1000)
        wheel(self.area, -120)
        wheel(self.area, 120)
        self.spin(0.4)
        self.assertAlmostEqual(self.bar.value(), 1000 - self.notch, delta=2)

    def test_ends_touchpad_and_other_moves(self):
        self.assertFalse(wheel(self.area, 120))              # at the top: left to the parent
        wheel(self.area, -40)
        self.assertGreater(self.bar.value(), 0)              # fine steps: immediately
        wheel(self.area, -120)
        self.bar.setValue(3000)                              # dragged meanwhile: stays there
        self.spin(0.3)
        self.assertEqual(self.bar.value(), 3000)

    def test_content_added_above_during_a_glide(self):
        self.bar.setValue(1000)
        wheel(self.area, -120)
        self.area.shift(300)
        self.spin(0.4)
        self.assertEqual(self.bar.value(), 1300 + self.notch)


class TestLiveMessages(QtCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        config = {"token": "offline-test", "channel_ids": CH, "fixed_expanded": True, "member_watches": [],
                  "favorite_channels": [{"channel_id": FAV, "label": ""}]}
        for p in (patch.object(ui, "HISTORY_DB_PATH", str(Path(tmp.name) / "history.sqlite3")),
                  patch.object(ui, "NAMES_PATH", Path(tmp.name) / "names.json"),
                  patch.object(ui, "IMAGE_CACHE_DIR", Path(tmp.name) / "images"),
                  patch.object(ui, "load_config", return_value=config), patch.object(ui, "save_config"),
                  patch.object(ui.AvatarDownloader, "get", return_value=None),
                  patch.object(ui.DiscordChannelMonitorWindow, "bring_to_front"),
                  patch.object(ui.DiscordChannelMonitorWindow, "_request_names"),
                  patch.object(ui, "DiscordGatewayClient"), patch.object(ui, "update_shortcut_icons_async")):
            p.start()
            self.addCleanup(p.stop)
        self.w = ui.DiscordChannelMonitorWindow()
        self.addCleanup(self.w.close)
        self.w._stop_monitoring()
        self.w._loading_history = False
        self.w.show_toast_popup = self.w.favorite_popup = lambda *a, **k: None
        self.w.resize(460, 800)
        self.w.show()

    def send(self, n, channel=CH, text="line one\nline two"):
        self.w.handle_incoming_signal({"id": str(n), "channel_id": channel, "content": text,
                                       "author": {"id": "5", "username": "a"}})

    def test_reading_position_stays_and_the_top_follows(self):
        for n in range(1, 41):
            self.send(n)
        self.spin(0.05)
        bar = self.w.scroll.verticalScrollBar()
        self.assertEqual(bar.value(), 0)
        card = self.w.signals_layout.itemAt(12).widget()
        bar.setValue(card.y() + 7)
        self.spin()
        self.send(41)
        self.send(42)                        # a burst: two cards before the next layout
        self.spin(0.05)
        self.assertEqual(bar.value() - card.y(), 7)
        self.send(43)
        self.spin(0.05)
        self.assertEqual(bar.value() - card.y(), 7)
        bar.setValue(0)
        self.send(44)
        self.spin(0.05)
        self.assertEqual(bar.value(), 0)

    def test_favorite_messages_open_no_stray_window(self):
        opened = []

        class Spy(QObject):
            def eventFilter(self, obj, event):
                if event.type() == QEvent.Type.Show and isinstance(obj, QLabel) and obj.isWindow():
                    opened.append(obj)
                return False
        spy = Spy()
        self.app.installEventFilter(spy)
        self.addCleanup(self.app.removeEventFilter, spy)
        self.send(1, FAV, "BTO $QQQ 720p 10/19 @0.70")
        self.send(2, FAV, "BTO $QQQ 721p 10/19 @0.80")
        self.send(3, FAV, "Stopped out")
        self.spin()
        self.assertEqual(opened, [])


if __name__ == "__main__":
    unittest.main()
