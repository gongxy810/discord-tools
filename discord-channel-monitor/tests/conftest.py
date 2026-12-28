"""Tests never touch the user's real settings, history or caches: the home folder is a temporary one."""
import atexit
import gc
import os
import shutil
import tempfile

import pytest

_home = tempfile.mkdtemp(prefix="monitor-tests-")
os.environ["USERPROFILE"] = os.environ["HOME"] = _home       # before any app module is imported
atexit.register(shutil.rmtree, _home, ignore_errors=True)


@pytest.fixture(autouse=True)
def _free_closed_windows():
    """A window a test closed is freed here, not by a garbage collection at a random later moment:
    in the middle of a callback of its own dialogs that aborts the whole test process."""
    yield
    gc.collect()
