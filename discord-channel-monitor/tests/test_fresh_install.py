"""A new download starts with the owner's look, and without any token, key or Discord ID."""
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import glass  # noqa: E402
import ui_window as ui  # noqa: E402
from sound_notifier import BUILTIN_SOUNDS  # noqa: E402


class TestFreshInstall(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "config.json"
        p = patch.object(ui, "CONFIG_PATH", str(self.path))
        p.start()
        self.addCleanup(p.stop)

    def test_first_start_uses_the_owners_look_and_keeps_it_after_saving(self):
        first = ui.load_config()
        self.assertEqual({k: first[k] for k in ui.FRESH_INSTALL_SETTINGS}, ui.FRESH_INSTALL_SETTINGS)
        self.assertEqual(len(first["member_watches"]), first["watch_slots"])
        self.assertIn(first["accent"], glass.ACCENTS)
        self.assertIn(first["app_icon"], glass.ICON_CHOICES)
        self.assertIn(first["sound_choice"], BUILTIN_SOUNDS)
        ui.save_config(first)
        self.assertEqual(ui.load_config(), first)

    def test_an_existing_config_is_not_restyled(self):
        self.path.write_text(json.dumps({"token": "", "theme": "dark"}), encoding="utf-8")
        cfg = ui.load_config()
        self.assertEqual((cfg["theme"], cfg["accent"], cfg["auto_hide"]), ("dark", glass.DEFAULT_ACCENT, False))

    def test_a_former_default_opacity_moves_to_the_solid_one_once(self):
        self.assertGreaterEqual(ui.DEFAULT_OPACITY, 0.95)
        for saved, expected in ((0.94, ui.DEFAULT_OPACITY), (0.92, ui.DEFAULT_OPACITY), (0.6, 0.6), (1.0, 1.0)):
            self.path.write_text(json.dumps({"opacity": saved}), encoding="utf-8")
            self.assertEqual(ui.load_config()["opacity"], expected)
        cfg = dict(ui.load_config(), opacity=0.94)          # chosen by hand afterwards: kept
        ui.save_config(cfg)
        self.assertEqual(ui.load_config()["opacity"], 0.94)

    def test_no_credentials_or_ids_ship_with_the_defaults(self):
        cfg = ui.load_config()
        self.assertEqual((cfg["token"], cfg["bark_device_key"], cfg["favorite_channels"], cfg["special_members"]),
                         ("", "", [], []))
        self.assertNotRegex(json.dumps(cfg), re.compile(r"\d{15,}"))

    def test_every_computer_installs_the_same_versions(self):
        lines = (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
        packages = [line for line in lines if line.strip() and not line.startswith("#")]
        self.assertTrue(packages)
        self.assertEqual([p for p in packages if "==" not in p], [])

    def test_the_example_config_shows_the_same_look(self):
        example = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
        self.assertEqual({k: example.get(k) for k in ui.FRESH_INSTALL_SETTINGS}, ui.FRESH_INSTALL_SETTINGS)


if __name__ == "__main__":
    unittest.main()
