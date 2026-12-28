"""Local connection diagnostics; never record payloads, tokens, or exception text."""
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

from account_profile import active_profile
from app_paths import harden_file_permissions

PATH = None  # optional override for tests
_lock = threading.Lock()


MAX_BYTES = 2 * 1024 * 1024        # then the file moves to connection.jsonl.1 (one old copy)


def _target_path(path=None) -> Path:
    if path is not None:
        return Path(path)
    if PATH is not None:
        return Path(PATH)
    return active_profile().diagnostics_path


def _write(entry, *, path=None):
    try:
        target = _target_path(path)
        with _lock:
            target.parent.mkdir(parents=True, exist_ok=True)
            existed = target.exists()
            try:
                if target.stat().st_size > MAX_BYTES:
                    os.replace(target, target.with_name(target.name + '.1'))
                    existed = False
            except OSError:
                pass
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, 'a', encoding='utf-8') as stream:
                stream.write(json.dumps(dict({'time': datetime.now(timezone.utc).isoformat(), 'pid': os.getpid()},
                                             **entry), ensure_ascii=False) + '\n')
            if not existed:
                harden_file_permissions(target)
    except OSError:
        pass  # Diagnostics must never stop monitoring.


def record_status(status, *, path=None):
    _write({'status': status}, path=path)


def record_event(event, *, path=None, **fields):
    """One structured line per disconnect / reconnect: `event` plus plain numbers and short
    labels (opcodes, close codes, seconds). Callers never pass payloads or tokens."""
    _write(dict({'event': event}, **{k: v for k, v in fields.items() if v is not None}), path=path)


def exception_reason(exc):
    parts = [type(exc).__name__]
    for label, value in (
        ('errno', getattr(exc, 'errno', None)),
        ('server', getattr(getattr(exc, 'rcvd', None), 'code', None)),
        ('client', getattr(getattr(exc, 'sent', None), 'code', None)),
    ):
        if isinstance(value, int):
            parts.append(f'{label}={value}')
    return ' '.join(parts)
