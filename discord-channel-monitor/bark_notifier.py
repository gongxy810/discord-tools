"""Bark (iOS) push for Favorite channels, trade signals and strong-keyword hits.

Sent from a small background pool so the UI thread and pop-up rendering never wait on the
network. Failures are logged (with the device key masked) and otherwise ignored.

The device key is private: it lives only in the local config file or in the environment
variables BARK_DEVICE_KEY / BARK_SERVER, never in the repository.
"""
import logging
import logging.handlers
import os
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

import requests

DEFAULT_SERVER = "https://api.day.app"
LEVELS = ("timeSensitive", "active", "critical", "passive")
DEFAULT_LEVEL = "timeSensitive"
TIMEOUT = 3.0                      # seconds; a slow push must never pile up
ENV_KEY, ENV_SERVER = "BARK_DEVICE_KEY", "BARK_SERVER"
DEFAULT_GROUP = "discord"
DEFAULT_TTL, MAX_TTL = 600, 7 * 24 * 3600     # seconds; 0 = never expire
TITLE_MAX, BODY_MAX = 80, 240

DEFAULTS = {
    "bark_enabled": False,
    "bark_server_url": DEFAULT_SERVER,
    "bark_device_key": "",        # device key or full push URL; never committed
    "bark_group": DEFAULT_GROUP,
    "bark_level": DEFAULT_LEVEL,
    "bark_ttl": DEFAULT_TTL,      # archived message lifetime in the Bark app
    "bark_sound": "",             # "" -> the Bark app's default tone
    "bark_icon": "",              # https:// image link; "" -> Bark's own icon
    "bark_title": "",             # title template, see format_title(); "" -> server · channel · author
}
RENAMED = {"bark_key": "bark_device_key", "bark_server": "bark_server_url"}

log = logging.getLogger("discord_monitor.bark")
_FIELD_RE = re.compile(r"\{(\w+)\}")
_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{6,128}$")


def migrate(cfg: dict) -> dict:
    """Move the first release's key names to the current ones, in place."""
    for old, new in RENAMED.items():
        value = cfg.pop(old, "")
        if value and cfg.get(new, "") in ("", DEFAULTS[new]):
            cfg[new] = value
    return cfg


def setup_file_log(path):
    """Write push failures to a small rotating file (the app runs without a console)."""
    if log.handlers:
        return
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(path, maxBytes=200_000, backupCount=1,
                                                       encoding="utf-8", delay=True)
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        log.addHandler(handler)
        log.propagate = False
    except OSError:
        pass


def mask(key: str) -> str:
    """`abcd…wxyz`-style form for logs and the settings hint; short keys are fully hidden."""
    key = str(key or "")
    return f"{key[:3]}…{key[-2:]}" if len(key) >= 10 else ("…" if key else "")


def resolve_target(cfg: dict) -> tuple:
    """(server, device_key) from the config, falling back to the environment. A full push URL
    such as `https://bark.example.com/KEY/...` in the key field also works. ("", "") if unusable."""
    raw_key = str(cfg.get("bark_device_key") or os.environ.get(ENV_KEY) or "").strip()
    server = str(cfg.get("bark_server_url") or "").strip().rstrip("/")
    if server in ("", DEFAULT_SERVER):             # not customised: the environment may set it
        server = str(os.environ.get(ENV_SERVER) or "").strip()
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


def ttl_of(cfg: dict) -> int:
    try:
        return max(0, min(MAX_TTL, int(cfg.get("bark_ttl", DEFAULT_TTL))))
    except (TypeError, ValueError):
        return DEFAULT_TTL


def _clip(text: str, limit: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def icon_of(cfg: dict) -> str:
    """The custom icon link, or "" unless it is an https:// URL with a host."""
    icon = str(cfg.get("bark_icon") or "").strip()
    try:
        parts = urlsplit(icon)
    except ValueError:
        return ""
    return icon if parts.scheme == "https" and parts.netloc else ""


def format_title(template: str, values: dict) -> str:
    """Fill {server} {channel} {author} {status} {contract} {time}; unknown names stay as typed.
    A " · " part left empty (e.g. no contract in the message) is dropped."""
    parts = [_FIELD_RE.sub(lambda m: str(values.get(m.group(1), m.group(0)) or ""), part).strip()
             for part in str(template or "").split("·")]
    return " · ".join(p for p in parts if p)


def compose(where: str, author: str, content: str, contract: str = "", status: str = "",
            time_str: str = "", template: str = "") -> tuple:
    """(title, body): channel/member up top; status · contract · ET time, then the text.
    `where` is "server · #channel" (or just the channel); `template` customises the title."""
    server, _sep, channel = str(where or "").rpartition(" · ")
    title = format_title(template, {"server": server, "channel": channel, "author": author, "status": status,
                                    "contract": contract, "time": time_str})
    title = _clip(title or " · ".join(p for p in (where, author) if p) or "Favorite", TITLE_MAX)
    head = " · ".join(p for p in (status, contract, f"{time_str} ET" if time_str else "") if p)
    room = max(1, BODY_MAX - len(head) - 1) if head else BODY_MAX
    body = "\n".join(p for p in (head[:BODY_MAX], _clip(content, room)) if p)[:BODY_MAX] or "-"
    return title, body


def build_request(cfg: dict, title: str, body: str, link: str = "") -> tuple:
    """(url, json_payload) for Bark's POST /push, or (None, None) without a usable key.
    The device key travels in the JSON body, so it never shows up in a URL."""
    server, key = resolve_target(cfg)
    if not key:
        return None, None
    payload = {"device_key": key, "title": title, "body": body, "level": level_of(cfg),
               "group": str(cfg.get("bark_group") or "").strip() or DEFAULT_GROUP}
    ttl, sound = ttl_of(cfg), str(cfg.get("bark_sound") or "").strip()
    if ttl:
        payload["ttl"] = ttl
    if sound:
        payload["sound"] = sound
    icon = icon_of(cfg)
    if icon:
        payload["icon"] = icon
    if link:
        payload["url"] = link
    return f"{server}/push", payload


class BarkNotifier:
    """Fire-and-forget pushes; `push()` returns at once (a Future, or None if disabled)."""

    def __init__(self, get_config, session=None, max_workers=2):
        self._get_config = get_config
        self._session = session or requests.Session()     # keep-alive: no new TLS handshake per push
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="bark")

    def push(self, title: str, body: str, link: str = ""):
        cfg = self._get_config() or {}
        if not cfg.get("bark_enabled"):
            return None
        url, payload = build_request(cfg, title, body, link)
        if url is None:
            log.warning("Bark enabled but no valid device key; push skipped")
            return None
        return self._pool.submit(self._send, url, payload, mask(payload["device_key"]))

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
