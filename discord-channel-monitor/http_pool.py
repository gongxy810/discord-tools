"""One keep-alive HTTP session for public image / avatar downloads.

A plain requests.get() builds a new TLS context and parses the whole CA bundle for every file,
which kept three worker threads (and the GIL) busy for most of the start-up.
Never used for calls that carry the Discord token.
"""
import threading

_lock = threading.Lock()
_session = None


def session():
    global _session
    with _lock:
        if _session is None:
            import requests
            _session = requests.Session()
            adapter = requests.adapters.HTTPAdapter(pool_connections=16, pool_maxsize=8)
            _session.mount("https://", adapter)
            _session.mount("http://", adapter)
        return _session


def keep_alive(response, limit=64 * 1024):
    """Read a small error body, so its connection goes back to the pool instead of closing."""
    try:
        if 0 <= int(response.headers.get("Content-Length", -1)) <= limit:
            response.content
    except Exception:
        pass
