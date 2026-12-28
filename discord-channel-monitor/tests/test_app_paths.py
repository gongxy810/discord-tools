"""Data and settings move from the old names to the new ones, losing nothing."""
import tempfile
import unittest
from pathlib import Path

import app_paths


class TestAdoptOldFiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.old, self.new = self.root / "old", self.root / "new"

    def fill(self, folder, *names, text="old"):
        (folder / "images").mkdir(parents=True)
        for name in names:
            (folder / name).write_text(text)

    def adopt(self):
        app_paths.adopt_old_files(self.old, self.new, self.root / "old.json", self.root / "new.json")

    def names(self, folder):
        return sorted(p.name for p in folder.iterdir()) if folder.exists() else []

    def test_everything_moves_once(self):
        self.adopt()                                       # a new user: nothing to do
        self.assertEqual(self.names(self.root), [])
        self.fill(self.old, "history.sqlite3", "history.sqlite3-wal", "names.json")
        (self.root / "old.json").write_text("settings")
        self.adopt()
        self.adopt()
        self.assertEqual(self.names(self.root), ["new", "new.json"])
        self.assertEqual(self.names(self.new), ["history.sqlite3", "history.sqlite3-wal", "images", "names.json"])
        self.assertEqual((self.root / "new.json").read_text(), "settings")

    def test_finds_an_install_under_any_former_name(self):
        self.assertEqual(app_paths.find_old_install(self.root), (None, None))
        app_paths.adopt_old_files(None, self.new, None, self.root / "new.json")      # nothing to move
        self.assertEqual(self.names(self.root), [])
        (self.root / ".local/state/other-tape-monitor").mkdir(parents=True)          # not this app's data
        old = self.root / ".local/state/some-tape-monitor"
        self.fill(old, "history.sqlite3")
        config = self.root / ".some_tape_monitor_config.json"
        config.write_text("settings")
        self.assertEqual(app_paths.find_old_install(self.root), (old, config))

    def test_joins_a_folder_that_only_has_a_log(self):
        self.fill(self.old, "history.sqlite3", "history.sqlite3-wal")
        self.new.mkdir()
        (self.new / "bark.log").write_text("new")
        self.adopt()
        self.assertEqual(self.names(self.new), ["bark.log", "history.sqlite3", "history.sqlite3-wal", "images"])
        self.assertFalse(self.old.exists())

    def test_never_overwrites_or_mixes_databases(self):
        self.fill(self.old, "history.sqlite3", "history.sqlite3-wal", "names.json")
        self.fill(self.new, "history.sqlite3", text="new")
        for name in ("old.json", "new.json"):
            (self.root / name).write_text(name)
        self.adopt()
        self.assertEqual((self.new / "history.sqlite3").read_text(), "new")
        self.assertEqual(self.names(self.new), ["history.sqlite3", "images", "names.json"])
        self.assertEqual(self.names(self.old), ["history.sqlite3", "history.sqlite3-wal", "images"])
        self.assertEqual((self.root / "new.json").read_text(), "new.json")
        self.assertTrue((self.root / "old.json").exists())

    @unittest.skipUnless(app_paths.os.name == "nt", "Windows locks open files")
    def test_a_file_in_use_moves_nothing(self):
        self.fill(self.old, "history.sqlite3")
        (self.root / "old.json").write_text("settings")
        with open(self.old / "history.sqlite3"):
            with self.assertRaises(OSError):
                self.adopt()
        self.assertEqual(self.names(self.root), ["old", "old.json"])
        self.adopt()
        self.assertEqual(self.names(self.root), ["new", "new.json"])


class TestHardenFilePermissions(unittest.TestCase):
    @unittest.skipUnless(app_paths.os.name == "nt", "Windows icacls check")
    def test_windows_acl_removes_inheritance_and_limits_to_current_user(self):
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "secret.json"
            path.write_text("{}", encoding="utf-8")
            self.assertTrue(app_paths.harden_file_permissions(path))
            out = subprocess.run(
                ["icacls", str(path)],
                capture_output=True,
                check=True,
            ).stdout.decode("mbcs", errors="replace")
            user = app_paths.os.environ["USERNAME"].lower()
            acl_lines = [
                line.strip() for line in out.splitlines()
                if str(path).lower() in line.lower() or f"{user}:" in line.lower()
            ]
            self.assertEqual(len(acl_lines), 1)
            self.assertIn(f"{user}:(r,w)", acl_lines[0].lower())
            self.assertNotIn("(i)", acl_lines[0].lower())


if __name__ == "__main__":
    unittest.main()
