"""Highlight border / glow / tint follow the current theme accent; closed pop-ups go grey."""
import os
import re
import unittest
import unittest.mock
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QApplication

import glass
import ui_window as ui

APP = QApplication.instance() or QApplication([])
ROOT = Path(__file__).resolve().parent.parent


class TestAccentHighlight(unittest.TestCase):
    def setUp(self):
        self.addCleanup(glass.set_accent, glass.accent_key())

    def edge_hue(self, frame):
        frame.resize(160, 60)
        return frame.grab().toImage().pixelColor(80, 1).hue()

    def test_highlight_follows_accent_live(self):
        frame = ui.GlassFrame(theme="dark", accent="#38BDF8")
        frame.highlight = True
        self.addCleanup(frame.deleteLater)
        for key in ("emerald", "twilight", "amber"):
            glass.set_accent(key)
            self.assertEqual(frame.paint_accent().name().upper(), glass.accent_colors(key)[0].upper())
            self.assertLess(abs(self.edge_hue(frame) - QColor(glass.accent_colors(key)[0]).hue()), 14)

    def test_plain_frame_keeps_own_tint(self):
        frame = ui.GlassFrame(theme="light", accent="#38BDF8")
        self.addCleanup(frame.deleteLater)
        glass.set_accent("rose")
        self.assertEqual(frame.paint_accent().name().upper(), "#38BDF8")

    def test_no_hardcoded_red_highlight(self):
        self.assertFalse(hasattr(ui, "FAVORITE_TOAST_ACCENT"))
        source = (ROOT / "ui_window.py").read_text(encoding="utf-8")
        self.assertNotIn("#EF4444", source)

    def test_persistent_toast_uses_accent_then_grey_when_closed(self):
        glass.set_accent("aurora")
        parsed = {"content": "ENTRY SPX 6050p", "author_name": "Alex", "channel_name": "#alpha-options",
                  "accent": "", "channel_id": "1"}
        with unittest.mock.patch.object(ui.win_glass, "apply", return_value=False):
            toast = ui.MessageToast(None, parsed, "09:35", persistent=True)
        self.addCleanup(toast.deleteLater)
        self.assertTrue(toast.card.highlight)
        self.assertEqual(toast.card.paint_accent().name().upper(), glass.accent_colors("aurora")[0].upper())
        toast.mark_closed(30)
        toast._tick.stop()
        toast.hide_timer.stop()
        self.assertFalse(toast.card.highlight)
        self.assertEqual(toast.card.paint_accent().name().upper(), ui.CLOSED_GREY)


class TestReadmeAssets(unittest.TestCase):
    def test_readme_images_exist(self):
        for name in ("README.md", "README.zh-CN.md"):
            refs = re.findall(r'src="(assets/[\w/.-]+)"', (ROOT / name).read_text(encoding="utf-8"))
            self.assertTrue(refs, name)
            for ref in refs:
                self.assertTrue((ROOT / ref).is_file(), ref)


if __name__ == "__main__":
    unittest.main()
