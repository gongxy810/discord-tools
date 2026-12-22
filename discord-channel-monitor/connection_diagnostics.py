"""Local connection diagnostics; never record payloads, tokens, or exception text."""
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

PATH = Path.home() / '.local/state/dennis-tape-monitor/diagnostics/connection.jsonl'
_lock = threading.Lock()


MAX_BYTES = 2 * 1024 * 1024        # then the file moves to connection.jsonl.1 (one old copy)


def _write(entry):
    try:
        with _lock:
            PATH.parent.mkdir(parents=True, exist_ok=True)
            try:
                if PATH.stat().st_size > MAX_BYTES:
                    os.replace(PATH, PATH.with_name(PATH.name + '.1'))
            except OSError:
                pass
            fd = os.open(PATH, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, 'a', encoding='utf-8') as stream:
                stream.write(json.dumps(dict({'time': datetime.now(timezone.utc).isoformat(), 'pid': os.getpid()},
                                             **entry), ensure_ascii=False) + '\n')
    except OSError:
        pass  # Diagnostics must never stop monitoring.


def record_status(status):
    _write({'status': status})


def record_event(event, **fields):
    """One structured line per disconnect / reconnect: `event` plus plain numbers and short
    labels (opcodes, close codes, seconds). Callers never pass payloads or tokens."""
    _write(dict({'event': event}, **{k: v for k, v in fields.items() if v is not None}))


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
