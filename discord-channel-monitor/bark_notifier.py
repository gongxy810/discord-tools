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

from message_links import strip_jump_links

DEFAULT_SERVER = "https://api.day.app"
LEVELS = ("timeSensitive", "active", "critical", "passive")
DEFAULT_LEVEL = "timeSensitive"
TIMEOUT = 3.0                      # seconds; a slow push must never pile up
ENV_KEY, ENV_SERVER = "BARK_DEVICE_KEY", "BARK_SERVER"
DEFAULT_GROUP = "discord"
DEFAULT_SOUND = "glass"
# Ringtones bundled with the Bark iOS app (its Sounds folder). "silence" is its silent tone;
# iOS may play the system default sound instead of it, so build_payload() also lowers the level.
RINGTONES = ("alarm", "anticipate", "bell", "birdsong", "bloom", "calypso", "chime", "choo", "descent",
             "electronic", "fanfare", "glass", "gotosleep", "healthnotification", "horn", "ladder",
             "mailsent", "minuet", "multiwayinvitation", "newmail", "newsflash", "noir", "paymentsuccess",
             "shake", "sherwoodforest", "spell", "suspense", "telegraph", "tiptoes", "typewriters", "update")
SILENT_SOUND = "silence"
SILENT_LEVEL = "passive"         # iOS itself plays no sound: only listed in Notification Center
FOLLOW_GLOBAL, MUTE = "default", "mute"      # per-member values next to the ringtone names
# Selectable app icons (glass.ICON_CHOICES) that are published in the public repository, so
# Bark can download them. Icons not listed here only exist on this PC.
ICON_LINK = "https://raw.githubusercontent.com/gongxy810/discord-tools/main/discord-channel-monitor/assets/icons/{}.png"
PUBLIC_ICONS = {key: ICON_LINK.format(key) for key in (
    "01_pulse", "02_radar", "03_hud", "04_telemetry",
    "a_liquid_glass", "b_dark_titanium", "c_sapphire_lens", "d_frosted_ceramic")}
DEFAULT_TTL, MAX_TTL = 600, 7 * 24 * 3600     # seconds; 0 = never expire
TITLE_MAX, BODY_MAX = 80, 240

DEFAULTS = {
    "bark_enabled": False,
    "bark_server_url": DEFAULT_SERVER,
    "bark_device_key": "",        # device key or full push URL; never committed
    "bark_group": DEFAULT_GROUP,
    "bark_level": DEFAULT_LEVEL,
    "bark_ttl": DEFAULT_TTL,      # archived message lifetime in the Bark app
    "bark_sound": DEFAULT_SOUND,  # a Bark ringtone name; "" means the default too
    "bark_icon": "",              # https:// image link, replaces the speaker's avatar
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
        log.setLevel(logging.INFO)          # one line per push: sent / failed / skipped (and why)
        log.propagate = False
    except OSError:
        pass


def log_skip(reason: str, message_id="", detail=""):
    """One log line saying why an alert did not go to Bark (cooldown/dedup/condition/disabled)."""
    log.info("Bark skipped (%s) msg=%s %s", reason, message_id or "-", detail)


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


def sound_of(cfg: dict) -> str:
    return str(cfg.get("bark_sound") or "").strip() or DEFAULT_SOUND


def member_sound(cfg: dict, choice=None) -> str:
    """Bark `sound` for a per-member choice: "mute" -> the silent tone, a ringtone name as is,
    "default" / empty / None -> the global bark_sound."""
    choice = str(choice or "").strip()
    if choice == MUTE:
        return SILENT_SOUND
    if choice and choice != FOLLOW_GLOBAL:
        return choice
    return sound_of(cfg)


def icon_of(cfg: dict, avatar: str = "") -> str:
    """The custom `bark_icon`, else the speaker's `avatar`, else the public link of the app icon
    chosen in Settings. Only https:// URLs with a host count (local paths are never sent)."""
    for icon in (cfg.get("bark_icon"), avatar, PUBLIC_ICONS.get(str(cfg.get("app_icon") or ""))):
        icon = str(icon or "").strip()
        try:
            parts = urlsplit(icon)
        except ValueError:
            continue
        if parts.scheme == "https" and parts.netloc:
            return icon
    return ""


def format_title(template: str, values: dict) -> str:
    """Fill {server} {channel} {author} {trigger} {status} {contract} {time}; unknown names stay as typed.
    A " · " part left empty (e.g. no contract in the message) is dropped."""
    parts = [_FIELD_RE.sub(lambda m: str(values.get(m.group(1), m.group(0)) or ""), part).strip()
             for part in str(template or "").split("·")]
    return " · ".join(p for p in parts if p)


def _excerpt(text: str, limit: int, focus: str = "") -> str:
    """`text` cut to `limit`; starts near `focus` when that word would otherwise be cut off."""
    text = " ".join(str(text or "").split())
    at = text.lower().find(focus.lower()) if focus else -1
    if at + len(focus) >= limit:
        text = "…" + text[max(0, at - 40):]
    return _clip(text, limit)


def compose(where: str, author: str, content: str, contract: str = "", status: str = "",
            time_str: str = "", template: str = "", *, trigger: str = "", favorite: bool = True,
            focus: str = "") -> tuple:
    """(title, body) of a push. `where` is "server · #channel" (or just the channel).

    Favorite channel:   ⭐ #channel · trigger            body: author · contract · ET time
    Member / keyword:   👤 author · trigger · #channel   body: server · contract · ET time
    followed by the message text. Discord message links never appear in it: the tap target goes
    in the payload's `url`. `template` replaces the title."""
    server, sep, channel = str(where or "").partition(" · #")
    server, channel = (server, f"#{channel}") if sep else ("", server)
    author = " ".join(str(author or "").split())
    title = format_title(template, {"server": server, "channel": channel, "author": author, "status": status,
                                    "trigger": trigger, "contract": contract, "time": time_str})
    if not title:
        parts = (_clip(channel, 40), trigger) if favorite else (_clip(author, 30), trigger, _clip(channel, 30))
        title = ("⭐ " if favorite else "👤 ") + " · ".join(p for p in parts if p)
    first = author if favorite else server
    head = " · ".join(p for p in (_clip(first, 40), contract, f"{time_str} ET" if time_str else "") if p)
    text = _excerpt(strip_jump_links(content), max(1, BODY_MAX - len(head) - 1), focus)
    return _clip(title, TITLE_MAX), "\n".join(p for p in (head, text) if p) or "-"


def build_payload(cfg: dict, title: str, body: str, link: str = "", avatar: str = "", sound=None) -> dict:
    """The push content without the device key (also what the Settings preview shows).
    `sound` overrides the global ringtone (a special member's own one). The silent tone always
    goes out as "passive", whatever `bark_level` says: the tone alone does not keep iOS quiet."""
    sound = sound or sound_of(cfg)
    level = SILENT_LEVEL if sound == SILENT_SOUND else level_of(cfg)
    payload = {"title": title, "body": body, "level": level, "sound": sound,
               "group": str(cfg.get("bark_group") or "").strip() or DEFAULT_GROUP}
    for key, value in (("ttl", ttl_of(cfg)), ("icon", icon_of(cfg, avatar)), ("url", link)):
        if value:
            payload[key] = value
    return payload


def build_request(cfg: dict, title: str, body: str, link: str = "", avatar: str = "", sound=None) -> tuple:
    """(url, json_payload) for Bark's POST /push, or (None, None) without a usable key.
    The device key travels in the JSON body, so it never shows up in a URL."""
    server, key = resolve_target(cfg)
    if not key:
        return None, None
    return f"{server}/push", dict(build_payload(cfg, title, body, link, avatar, sound), device_key=key)


class BarkNotifier:
    """Fire-and-forget pushes; `push()` returns at once (a Future, or None if disabled)."""

    def __init__(self, get_config, session=None, max_workers=2):
        self._get_config = get_config
        self._session = session or requests.Session()     # keep-alive: no new TLS handshake per push
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="bark")

    def push(self, title: str, body: str, link: str = "", avatar: str = "", sound=None):
        cfg = self._get_config() or {}
        if not cfg.get("bark_enabled"):
            log_skip("bark disabled", detail=title)
            return None
        url, payload = build_request(cfg, title, body, link, avatar, sound)
        if url is None:
            log.warning("Bark enabled but no valid device key; push skipped: %s", title)
            return None
        log.info("Bark queued: title=%r body_len=%d icon=%s sound=%s", title, len(body), bool(payload.get("icon")),
                 payload.get("sound"))
        return self._pool.submit(self._send, url, payload, mask(payload["device_key"]))

    def _send(self, url, payload, masked) -> bool:
        try:
            response = self._session.post(url, json=payload, timeout=TIMEOUT)
            snippet = " ".join(str(getattr(response, "text", "") or "")[:200].split())
            if response.status_code != 200:
                log.warning("Bark push failed (HTTP %s, key %s): %s | title=%r", response.status_code, masked,
                            snippet, payload.get("title"))
                return False
            log.info("Bark push sent (HTTP 200, key %s): %s | title=%r sound=%s", masked, snippet,
                     payload.get("title"), payload.get("sound"))
            return True
        except Exception as e:                       # network down, timeout, DNS...
            log.warning("Bark push error (key %s): %s: %s | title=%r", masked, type(e).__name__, e,
                        payload.get("title"))
            return False

    def shutdown(self):
        self._pool.shutdown(wait=False, cancel_futures=True)
