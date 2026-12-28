"""Sorted first on purpose: `unittest discover` does not read conftest.py, so importing it here
moves the home folder before any app module is loaded. Otherwise the tests would write accounts
and logs into the real user profile."""
import unittest

import conftest  # noqa: F401  (sets USERPROFILE / HOME)
import app_paths


class TestIsolatedHome(unittest.TestCase):
    def test_app_files_live_in_the_temporary_home(self):
        self.assertIn("monitor-tests-", str(app_paths.DATA_DIR))
        self.assertIn("monitor-tests-", app_paths.CONFIG_PATH)
