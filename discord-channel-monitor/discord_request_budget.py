"""Shared discord CLI budget protocol; cancellable desktop adaptation.

Source: ~/.claude/skills/discord/request_budget.py. Shares its lock/state paths.
No credentials are stored in these files.
"""
import contextlib
import json
import os
import time
from pathlib import Path

try:
    import fcntl

    def _try_lock(f):
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(f):
        fcntl.flock(f, fcntl.LOCK_UN)
except ImportError:  # Windows
    import msvcrt

    def _try_lock(f):
        os.lseek(f.fileno(), 0, os.SEEK_SET)
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise BlockingIOError

    def _unlock(f):
        os.lseek(f.fileno(), 0, os.SEEK_SET)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)

STATE = Path.home() / '.local/state/discord-cli/request-budget.json'
INTERVAL = 3.0


class RequestCancelled(RuntimeError):
    """The caller stopped waiting before a Discord request could be sent."""


@contextlib.contextmanager
def request_slot(cancelled=lambda: False):
    if cancelled():
        raise RequestCancelled('Discord request cancelled')
    STATE.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(STATE) + '.lock', os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, 'a') as lock:
        while True:
            if cancelled():
                raise RequestCancelled('Discord request cancelled')
            try:
                _try_lock(lock)
                break
            except BlockingIOError:
                time.sleep(0.2)
        try:
            state = json.loads(STATE.read_text()) if STATE.exists() else {}
            deadline = float(state.get('next_request_at', 0))
        except (ValueError, TypeError):
            # Fail closed rather than ignoring damaged shared state.
            raise RuntimeError('Discord request budget is invalid; stop and inspect locally')
        while time.time() < deadline:
            if cancelled():
                raise RequestCancelled('Discord request cancelled')
            time.sleep(min(0.2, max(0, deadline - time.time())))
        next_request = time.time() + INTERVAL
        def cooldown(seconds):
            nonlocal next_request
            next_request = max(next_request, time.time() + max(0, float(seconds)))
        try:
            yield cooldown
        finally:
            # Lock stays held across the request, including response parsing.
            # Written aside, then swapped in: a truncated file would block every later request.
            tmp = f'{STATE}.tmp'
            out = os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
            with os.fdopen(out, 'w') as f:
                json.dump({'next_request_at': next_request}, f)
            os.replace(tmp, STATE)
            _unlock(lock)
