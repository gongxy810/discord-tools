"""Bark (iOS) push for Favorite channel alerts.

Sent from a small background pool so the UI thread and pop-up rendering never wait on the
network. Failures are logged (with the device key masked) and otherwise ignored.

The device key is private: it lives only in the local config file or in the environment
variables BARK_DEVICE_KEY / BARK_SERVER, never in the repository.
"""
import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, urlsplit

import requests

DEFAULT_SERVER = "https://api.day.app"
LEVELS = ("timeSensitive", "active", "critical", "passive")
DEFAULT_LEVEL = "timeSensitive"
TIMEOUT = 3.0                      # seconds; a slow push must never pile up
ENV_KEY, ENV_SERVER = "BARK_DEVICE_KEY", "BARK_SERVER"
GROUP = "Discord Monitor"
TITLE_MAX, BODY_MAX = 80, 240

DEFAULTS = {
    "bark_enabled": False,
    "bark_server": "",            # "" -> DEFAULT_SERVER
    "bark_key": "",               # device key or full push URL; never committed
    "bark_level": DEFAULT_LEVEL,
}

log = logging.getLogger("discord_monitor.bark")
_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{6,128}$")


def mask(key: str) -> str:
    """`abcd…wxyz`-style form for logs and the settings hint; short keys are fully hidden."""
    key = str(key or "")
    return f"{key[:3]}…{key[-2:]}" if len(key) >= 10 else ("…" if key else "")


def resolve_target(cfg: dict) -> tuple:
    """(server, device_key) from the config, falling back to the environment. A full push URL
    such as `https://bark.example.com/KEY/...` in the key field also works. ("", "") if unusable."""
    raw_key = str(cfg.get("bark_key") or os.environ.get(ENV_KEY) or "").strip()
    server = str(cfg.get("bark_server") or os.environ.get(ENV_SERVER) or "").strip()
    if raw_key.lower().startswith(("http://", "https://")):
        parts = urlsplit(raw_key)
        segments = [s for s in parts.path.split("/") if s]
        if not segments:
            return "", ""
        server, raw_key = f"{parts.scheme}://{parts.netloc}", segments[0]
    server = (server or DEFAULT_SERVER).rstrip("/")
    if not server.lower().startswith(("http://", "https://")):
        server = "https://" + server
    if not _KEY_RE.match(raw_key):
        return "", ""
    return server, raw_key


def level_of(cfg: dict) -> str:
    level = str(cfg.get("bark_level") or DEFAULT_LEVEL)
    return level if level in LEVELS else DEFAULT_LEVEL


def is_enabled(cfg: dict) -> bool:
    return bool(cfg.get("bark_enabled")) and bool(resolve_target(cfg)[1])


def _clip(text: str, limit: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def compose(where: str, author: str, content: str, contract: str = "", status: str = "",
            time_str: str = "") -> tuple:
    """(title, body): channel/member up top; status · contract · ET time, then the text."""
    title = _clip(" · ".join(p for p in (where, author) if p) or "Favorite", TITLE_MAX)
    head = " · ".join(p for p in (status, contract, f"{time_str} ET" if time_str else "") if p)
    room = max(1, BODY_MAX - len(head) - 1) if head else BODY_MAX
    body = "\n".join(p for p in (head[:BODY_MAX], _clip(content, room)) if p)[:BODY_MAX] or "-"
    return title, body


def build_request(cfg: dict, title: str, body: str) -> tuple:
    """(url, json_payload) for Bark's POST /{key} endpoint, or (None, None) if not configured.
    The key is percent-encoded in the path; title/body travel in the JSON body."""
    server, key = resolve_target(cfg)
    if not key:
        return None, None
    payload = {"title": title, "body": body, "level": level_of(cfg), "group": GROUP}
    return f"{server}/{quote(key, safe='')}", payload


class BarkNotifier:
    """Fire-and-forget pushes; `push()` returns at once (a Future, or None if disabled)."""

    def __init__(self, get_config, session=None, max_workers=2):
        self._get_config = get_config
        self._session = session or requests
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="bark")

    def push(self, title: str, body: str):
        cfg = self._get_config() or {}
        if not cfg.get("bark_enabled"):
            return None
        url, payload = build_request(cfg, title, body)
        if url is None:
            log.info("Bark enabled but no valid device key; push skipped")
            return None
        return self._pool.submit(self._send, url, payload, mask(resolve_target(cfg)[1]))

    def _send(self, url, payload, masked) -> bool:
        try:
            response = self._session.post(url, json=payload, timeout=TIMEOUT)
            if response.status_code != 200:
                log.warning("Bark push failed (HTTP %s, key %s)", response.status_code, masked)
                return False
            return True
        except Exception as e:                       # network down, timeout, DNS...
            log.warning("Bark push error (key %s): %s", masked, type(e).__name__)
            return False

    def shutdown(self):
        self._pool.shutdown(wait=False, cancel_futures=True)
