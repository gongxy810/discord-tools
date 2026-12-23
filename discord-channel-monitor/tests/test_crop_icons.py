"""tools/crop_icons.py and the icons it made."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

import glass

ROOT = Path(__file__).resolve().parent.parent


class TestIconCropping(unittest.TestCase):
    def setUp(self):
        try:
            import PIL  # noqa: F401
        except ImportError:
            self.skipTest("Pillow not installed")
        if not any((ROOT / "assets" / "raw_icons").glob("sheet1.*")):
            self.skipTest("raw icon sheets missing")

    def test_crops_eight_transparent_rounded_icons(self):
        sys.path.insert(0, str(ROOT / "tools"))
        self.addCleanup(sys.path.remove, str(ROOT / "tools"))
        import crop_icons
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            written = crop_icons.crop_all(Path(tmp))
            self.assertEqual(len(written), 8)
            thumbs = set()
            for png in written:
                with Image.open(png) as im:
                    self.assertEqual((im.size, im.mode), ((256, 256), "RGBA"))
                    self.assertEqual(im.getpixel((0, 0))[3], 0)          # transparent rounded corner
                    self.assertEqual(im.getpixel((128, 128))[3], 255)    # opaque tile
                    self.assertEqual(im.getpixel((128, 4))[3], 255)      # edge reaches the border
                    thumbs.add(im.convert("RGB").resize((8, 8)).tobytes())
                with Image.open(png.with_suffix(".ico")) as ico:
                    self.assertTrue({(16, 16), (32, 32), (48, 48), (256, 256)} <= set(ico.info["sizes"]))
            # Tiles differ from each other (no duplicate / empty crops).
            self.assertEqual(len(thumbs), 8)

    def test_repo_icons_exist_for_every_choice(self):
        for key in glass.ICON_CHOICES:
            png, ico = glass.icon_files(key)
            self.assertTrue(os.path.exists(png) and os.path.exists(ico), key)


if __name__ == "__main__":
    unittest.main()
