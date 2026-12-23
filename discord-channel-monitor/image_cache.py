"""Image links of Discord messages + a background downloader with a bounded disk cache.

Images are fetched as soon as a message arrives (Discord CDN links are signed and expire),
on worker threads only. Cache files are keyed by the URL *without* its query string, so a
re-signed link to the same attachment hits the same file.
"""
from __future__ import annotations

import hashlib
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

import http_pool
from i18n import tr

IMAGE_DIR = Path.home() / ".local/state/dennis-tape-monitor/images"
MAX_FILES = 300
MAX_BYTES = 200 * 1024 * 1024
MAX_IMAGE_BYTES = 25 * 1024 * 1024
IMAGE_EXT_RE = re.compile(r"\.(png|jpe?g|webp|gif)$", re.IGNORECASE)
FAILED_RETRY_SECONDS = 600


def _is_image_name(name: str) -> bool:
    path = urlsplit(name or "").path or (name or "")
    return bool(IMAGE_EXT_RE.search(path))


def is_image_attachment(att: dict) -> bool:
    if not isinstance(att, dict) or not (att.get("url") or att.get("proxy_url")):
        return False
    if str(att.get("content_type") or "").lower().startswith("image/"):
        return True
    return _is_image_name(att.get("filename") or "") or _is_image_name(att.get("url") or "")


def image_items(message: dict) -> list:
    """[(url, label)] of every image in a message: image attachments, then embed image /
    thumbnail URLs. Works on raw Discord messages and on the compact favourite copies."""
    items, seen = [], set()

    def add(url, label):
        key = cache_key(url)
        if url and key not in seen:
            seen.add(key)
            items.append((url, label or ""))   # "" = unnamed; shown as tr("img.default")

    for att in (message or {}).get("attachments") or []:
        if is_image_attachment(att):
            add(att.get("url") or att.get("proxy_url"), att.get("filename"))
    for emb in (message or {}).get("embeds") or []:
        if not isinstance(emb, dict):
            continue
        for key in ("image", "thumbnail"):
            media = emb.get(key)
            url = media.get("url") if isinstance(media, dict) else media if isinstance(media, str) else ""
            if url:
                add(url, emb.get("title") or key)
    return items


def other_attachments(message: dict) -> list:
    """[(url, filename)] of attachments that are not images (shown as file links)."""
    return [(a.get("url") or a.get("proxy_url"), a.get("filename") or tr("card.file"))
            for a in (message or {}).get("attachments") or []
            if isinstance(a, dict) and (a.get("url") or a.get("proxy_url")) and not is_image_attachment(a)]


def cache_key(url: str) -> str:
    parts = urlsplit(url or "")
    return f"{parts.netloc}{parts.path}" if parts.netloc else (url or "")


class ImageCache:
    """path(url) -> cached file Path or None (then a download is scheduled once).
    on_ready(url, ok) is called from a worker thread when a download finishes."""

    def __init__(self, on_ready=None, cache_dir=IMAGE_DIR, fetch=None, workers=3,
                 max_files=MAX_FILES, max_bytes=MAX_BYTES):
        self.on_ready = on_ready
        self.cache_dir = Path(cache_dir)
        self._fetch = fetch or self._http_get
        self.max_files, self.max_bytes = max_files, max_bytes
        self._inflight = set()
        self._failed = {}
        self._lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="images")

    @staticmethod
    def _http_get(url):
        with http_pool.session().get(url, timeout=20, stream=True) as response:
            if response.status_code != 200:
                http_pool.keep_alive(response)         # expired links are common
                return None
            chunks, size = [], 0
            for chunk in response.iter_content(64 * 1024):
                size += len(chunk)
                if size > MAX_IMAGE_BYTES:
                    return None
                chunks.append(chunk)
            return b"".join(chunks) or None

    def file_for(self, url) -> Path:
        key = cache_key(url)
        ext = (IMAGE_EXT_RE.search(urlsplit(url).path or "") or [None, "img"])[1] if url else "img"
        return self.cache_dir / f"{hashlib.sha1(key.encode()).hexdigest()}.{str(ext).lower()}"

    def state(self, url) -> str:
        if not url:
            return "failed"
        if self.file_for(url).exists():
            return "ready"
        with self._lock:
            if url in self._inflight:
                return "loading"
            failed_at = self._failed.get(cache_key(url))
        if failed_at and time.time() - failed_at < FAILED_RETRY_SECONDS:
            return "failed"
        return "missing"

    def path(self, url, download=True):
        """Cached file (touching it for LRU) or None; schedules a download on a miss."""
        if not url:
            return None
        target = self.file_for(url)
        if target.exists():
            try:
                os.utime(target, None)
            except OSError:
                pass
            return target
        if download and self.state(url) == "missing":
            with self._lock:
                if url in self._inflight:
                    return None
                self._inflight.add(url)
            self._executor.submit(self._download, url)
        return None

    def prefetch(self, urls):
        for url in urls:
            self.path(url)

    def _download(self, url):
        ok = False
        try:
            data = self._fetch(url)
            if data and len(data) <= MAX_IMAGE_BYTES:
                self.cache_dir.mkdir(parents=True, exist_ok=True)
                target = self.file_for(url)
                tmp = target.with_suffix(target.suffix + ".part")
                tmp.write_bytes(data)
                os.replace(tmp, target)
                ok = True
                self.prune()
        except Exception:
            ok = False
        finally:
            with self._lock:
                self._inflight.discard(url)
                if not ok:
                    self._failed[cache_key(url)] = time.time()
        if self.on_ready:
            self.on_ready(url, ok)

    def prune(self):
        """Keep at most max_files / max_bytes; the least recently used files go first."""
        try:
            with os.scandir(self.cache_dir) as entries:      # one directory read, no stat per file
                files = [(e.stat().st_mtime, e.stat().st_size, Path(e.path)) for e in entries
                         if e.is_file() and not e.name.endswith(".part")]
        except OSError:
            return
        files.sort(reverse=True)   # newest first
        total = 0
        for index, (_mtime, size, p) in enumerate(files):
            total += size
            if index >= self.max_files or total > self.max_bytes:
                try:
                    p.unlink()
                except OSError:
                    pass
        # Thumbnails (thumbs/<source stem>_<w>x<h>.png) go with their source image.
        thumbs = self.cache_dir / "thumbs"
        if thumbs.is_dir():
            alive = {p.stem for p in self.cache_dir.iterdir() if p.is_file()}
            for t in thumbs.iterdir():
                if t.name.rsplit("_", 1)[0] not in alive:
                    try:
                        t.unlink()
                    except OSError:
                        pass

    def shutdown(self):
        self._executor.shutdown(wait=False, cancel_futures=True)
