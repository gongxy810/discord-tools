"""Discord avatar URLs plus a background downloader with disk + memory cache."""
import hashlib
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import http_pool

AVATAR_DIR = Path.home() / '.local/state/dennis-tape-monitor/avatars'
FAILED_RETRY_SECONDS = 60


def avatar_url(author: dict, size: int = 64) -> str:
    author = author if isinstance(author, dict) else {}
    user_id = str(author.get("id") or "")
    avatar = author.get("avatar")
    if user_id and avatar:
        return f"https://cdn.discordapp.com/avatars/{user_id}/{avatar}.png?size={size}"
    discriminator = str(author.get("discriminator") or "0")
    if discriminator != "0" and discriminator.isdigit():
        index = int(discriminator) % 5
    elif user_id.isdigit():
        index = (int(user_id) >> 22) % 6
    else:
        index = 0
    return f"https://cdn.discordapp.com/embed/avatars/{index}.png"


_HASH_RE = re.compile(r"^\w+$", re.ASCII)


def _embed_icon(message: dict) -> str:
    """author.icon_url (https only) of the first embed that has one."""
    for embed in message.get("embeds") or []:
        author = embed.get("author") if isinstance(embed, dict) else None
        icon = str((author or {}).get("icon_url") or "").strip() if isinstance(author, dict) else ""
        if icon.startswith("https://"):
            return icon
    return ""


def speaker_avatar_url(message: dict, size: int = 256) -> str:
    """Public avatar link of whoever posted `message`, or "" if the message has no avatar data.

    Server avatar, then global avatar, then (webhook / bot / embed-only posts) the embed's author
    icon, then Discord's default avatar. A person's own post never takes the icon of a link
    preview, which belongs to the linked site."""
    message = message if isinstance(message, dict) else {}
    author = message.get("author") if isinstance(message.get("author"), dict) else {}
    member = message.get("member") if isinstance(message.get("member"), dict) else {}
    user_id, guild_id = str(author.get("id") or ""), str(message.get("guild_id") or "")
    if user_id.isdigit():
        server_avatar = str(member.get("avatar") or "")
        if guild_id.isdigit() and _HASH_RE.match(server_avatar):
            return (f"https://cdn.discordapp.com/guilds/{guild_id}/users/{user_id}/avatars/"
                    f"{server_avatar}.png?size={size}")
        if _HASH_RE.match(str(author.get("avatar") or "")):
            return avatar_url(author, size)
    if message.get("webhook_id") or author.get("bot") or not str(message.get("content") or "").strip():
        icon = _embed_icon(message)
        if icon:
            return icon
    if user_id.isdigit() and "avatar" in author:          # known to have none: Discord's default
        return avatar_url(dict(author, avatar=None), size)
    return ""


class AvatarDownloader:
    """get(url) returns cached bytes or None; misses download in the background and call on_ready(url, data)."""

    def __init__(self, on_ready, cache_dir=AVATAR_DIR, fetch=None, workers=2):
        self.on_ready = on_ready
        self.cache_dir = Path(cache_dir)
        self._fetch = fetch or self._http_get
        self._memory = {}
        self._inflight = set()
        self._failed = {}          # url -> time of the last failed download
        self._lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="avatar")

    @staticmethod
    def _http_get(url):
        response = http_pool.session().get(url, timeout=10)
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
            if url in self._inflight or time.time() - self._failed.get(url, 0) < FAILED_RETRY_SECONDS:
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
                target = self._path(url)
                tmp = target.with_suffix(".part")      # never leave half an image in the cache
                tmp.write_bytes(data)
                os.replace(tmp, target)
        except Exception:
            data = None
        finally:
            with self._lock:
                self._inflight.discard(url)
                if data:
                    self._memory[url] = data
                    self._failed.pop(url, None)
                else:
                    self._failed[url] = time.time()
        if data:
            self.on_ready(url, data)

    def shutdown(self):
        self._executor.shutdown(wait=False, cancel_futures=True)
