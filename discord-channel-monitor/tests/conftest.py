"""Tests never touch the user's real settings, history or caches: the home folder is a temporary one."""
import atexit
import os
import shutil
import tempfile

_home = tempfile.mkdtemp(prefix="monitor-tests-")
os.environ["USERPROFILE"] = os.environ["HOME"] = _home       # before any app module is imported
atexit.register(shutil.rmtree, _home, ignore_errors=True)
