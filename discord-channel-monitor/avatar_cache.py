"""Discord avatar URLs plus a background downloader with disk + memory cache."""
import hashlib
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

AVATAR_DIR = Path.home() / '.local/state/dennis-tape-monitor/avatars'


def avatar_url(author: dict, size: int = 64) -> str:
    author = author if isinstance(author, dict) else {}
    user_id = str(author.get("id") or "")
    avatar = author.get("avatar")
    if user_id and avatar:
        return f"https://cdn.discordapp.com/avatars/{user_id}/{avatar}.png?size={size}"
    discriminator = str(author.get("discriminator") or "0")
    if discriminator not in ("", "0", "0000") and discriminator.isdigit():
        index = int(discriminator) % 5
    elif user_id.isdigit():
        index = (int(user_id) >> 22) % 6
    else:
        index = 0
    return f"https://cdn.discordapp.com/embed/avatars/{index}.png"


class AvatarDownloader:
    """get(url) returns cached bytes or None; misses download in the background and call on_ready(url, data)."""

    def __init__(self, on_ready, cache_dir=AVATAR_DIR, fetch=None, workers=2):
        self.on_ready = on_ready
        self.cache_dir = Path(cache_dir)
        self._fetch = fetch or self._http_get
        self._memory = {}
        self._inflight = set()
        self._lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="avatar")

    @staticmethod
    def _http_get(url):
        import requests
        response = requests.get(url, timeout=10)
        return response.content if response.status_code == 200 and response.content else None

    def _path(self, url):
        return self.cache_dir / (hashlib.sha1(url.encode()).hexdigest() + ".png")

    def get(self, url):
        if not url:
            return None
        with self._lock:
            if url in self._memory:
                return self._memory[url]
        path = self._path(url)
        if path.exists():
            data = path.read_bytes()
            with self._lock:
                self._memory[url] = data
            return data
        with self._lock:
            if url in self._inflight:
                return None
            self._inflight.add(url)
        self._executor.submit(self._download, url)
        return None

    def _download(self, url):
        data = None
        try:
            data = self._fetch(url)
            if data:
                self.cache_dir.mkdir(parents=True, exist_ok=True)
                self._path(url).write_bytes(data)
        except Exception:
            data = None
        finally:
            with self._lock:
                self._inflight.discard(url)
                if data:
                    self._memory[url] = data
        if data:
            self.on_ready(url, data)

    def shutdown(self):
        self._executor.shutdown(wait=False, cancel_futures=True)
