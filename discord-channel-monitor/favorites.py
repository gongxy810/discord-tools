"""⭐ Favourite (signal) channels: config normalisation, per-channel message list and the
pinned "current entry" message (replaced only by the next entry message)."""
from __future__ import annotations

import re

from alert_parser import classify_message, message_text

MAX_MESSAGES = 50          # per favourite channel, newest kept
COLLAPSED_COUNT = 3        # shown in the "3条" view
VIEW_MODES = ("collapsed", "three", "all")   # 折叠 / 3条 / 全部
DEFAULT_VIEW_MODE = "three"
_ID_RE = re.compile(r"^\d{5,25}$")


def valid_channel_id(value) -> bool:
    return bool(_ID_RE.match(str(value or "").strip()))


def normalize_favorites(raw, legacy_ids="") -> list:
    """[{channel_id, label}] without duplicates/invalid ids; falls back to the old
    comma-separated `alert_channel_ids` setting."""
    items = raw if isinstance(raw, list) else []
    if not items and legacy_ids:
        items = [{"channel_id": c} for c in re.split(r"[,;\s]+", str(legacy_ids)) if c]
    result, seen = [], set()
    for item in items:
        if isinstance(item, (str, int)):
            item = {"channel_id": item}
        if not isinstance(item, dict):
            continue
        cid = str(item.get("channel_id") or "").strip()
        if not valid_channel_id(cid) or cid in seen:
            continue
        seen.add(cid)
        fav = {"channel_id": cid, "label": str(item.get("label") or "").strip()[:40]}
        sound = str(item.get("sound") or "").strip()
        if sound and sound != "default":
            fav["sound"] = sound      # tone id or "mute"; missing = follow the global tone
        result.append(fav)
    return result


def _int_id(message) -> int:
    try:
        return int((message or {}).get("id") or 0)
    except (TypeError, ValueError):
        return 0


def compact_message(message: dict) -> dict:
    """The fields a favourite card needs (also what is persisted for the pin)."""
    author = message.get("author") or {}
    member = message.get("member") or {}
    return {
        "id": str(message.get("id") or ""),
        "channel_id": str(message.get("channel_id") or ""),
        "guild_id": str(message.get("guild_id") or ""),
        # content + embed text (alert-bot ENTRY / COMMENT cards carry everything in embeds)
        "content": message_text(message),
        "kind": classify_message(message),
        "timestamp": str(message.get("timestamp") or ""),
        # mentioned users' names (readable <@id> without a name lookup)
        "mentions": [{"id": str(u.get("id") or ""), "username": u.get("username") or "",
                      "global_name": u.get("global_name") or ""}
                     for u in (message.get("mentions") or []) if isinstance(u, dict) and u.get("id")],
        "author_name": str(member.get("nick") or author.get("global_name") or author.get("username")
                           or message.get("author_name") or ""),
        "attachments": [{"url": a.get("url") or "", "filename": a.get("filename") or "",
                         "content_type": a.get("content_type") or ""}
                        for a in (message.get("attachments") or []) if isinstance(a, dict)],
        "embeds": [{"url": e.get("url") or "",
                    "image": (e.get("image") or {}).get("url") or "",
                    "thumbnail": (e.get("thumbnail") or {}).get("url") or "",
                    "title": e.get("title") or ""}
                   for e in (message.get("embeds") or []) if isinstance(e, dict)],
    }


class FavoritesModel:
    """State of all favourite channels. Pins / unpins are what gets persisted."""

    def __init__(self, favorites=None, pins=None, unpinned=None, modes=None):
        self.favorites = normalize_favorites(favorites)
        self.messages = {f["channel_id"]: [] for f in self.favorites}
        self.guilds = {}
        self.pins = {k: v for k, v in (pins or {}).items() if k in self.messages and isinstance(v, dict)}
        self.unpinned = {k: int(v) for k, v in (unpinned or {}).items()
                         if k in self.messages and str(v).isdigit()}
        self.modes = {k: v for k, v in (modes or {}).items() if k in self.messages and v in VIEW_MODES}
        for cid, pin in self.pins.items():
            if pin.get("guild_id"):
                self.guilds[cid] = pin["guild_id"]

    # ---- membership
    def ids(self) -> list:
        return [f["channel_id"] for f in self.favorites]

    def label(self, channel_id) -> str:
        return next((f["label"] for f in self.favorites if f["channel_id"] == channel_id), "")

    def add(self, channel_id, label="") -> bool:
        cid = str(channel_id or "").strip()
        if not valid_channel_id(cid) or cid in self.messages:
            return False
        self.favorites.append({"channel_id": cid, "label": str(label or "").strip()[:40]})
        self.messages[cid] = []
        return True

    def remove(self, channel_id) -> bool:
        cid = str(channel_id)
        if cid not in self.messages:
            return False
        self.favorites = [f for f in self.favorites if f["channel_id"] != cid]
        for store in (self.messages, self.pins, self.unpinned, self.guilds, self.modes):
            store.pop(cid, None)
        return True

    def reset_messages(self):
        for cid in self.messages:
            self.messages[cid] = []

    # ---- messages and pin
    def mode(self, channel_id) -> str:
        return self.modes.get(str(channel_id), DEFAULT_VIEW_MODE)

    def set_mode(self, channel_id, mode) -> bool:
        cid = str(channel_id)
        if cid not in self.messages or mode not in VIEW_MODES or self.mode(cid) == mode:
            return False
        self.modes[cid] = mode
        return True

    def add_message(self, message: dict) -> bool:
        """Store a message of a favourite channel; pins it if it is a newer entry, and marks
        the current pin `stop_out` when a later stop-out arrives. Returns True when the pin
        (or its status) changed. Trims / gain updates / chatter never touch the pin."""
        cid = str(message.get("channel_id") or "")
        if cid not in self.messages:
            return False
        if message.get("guild_id"):
            self.guilds[cid] = str(message["guild_id"])
        msg_id = _int_id(message)
        bucket = self.messages[cid]                # newest first
        newest = not bucket or msg_id > _int_id(bucket[0])
        if not newest and any(_int_id(m) == msg_id for m in bucket):
            return False
        compact = compact_message(message)
        bucket.insert(0, compact)
        if not newest:                             # late arrival: put it in its place
            bucket.sort(key=_int_id, reverse=True)
        del bucket[MAX_MESSAGES:]
        pin = self.pins.get(cid)
        if compact["kind"] == "stop_out":
            if pin is not None and msg_id > _int_id(pin) and pin.get("status") != "stop_out":
                pin["status"] = "stop_out"
                pin["status_id"] = compact["id"]
                return True
            return False
        if compact["kind"] != "entry":
            return False   # trims / gain updates / comments / chatter / images keep the pin
        if msg_id <= _int_id(self.pins.get(cid)) or msg_id <= self.unpinned.get(cid, 0):
            return False
        self.pins[cid] = compact
        return True

    def pin(self, channel_id):
        return self.pins.get(str(channel_id))

    def unpin(self, channel_id) -> bool:
        pin = self.pins.pop(str(channel_id), None)
        if pin is None:
            return False
        self.unpinned[str(channel_id)] = max(self.unpinned.get(str(channel_id), 0), _int_id(pin))
        return True

    def feed(self, channel_id) -> list:
        """Messages newest first, without the pinned one (shown above them)."""
        pin_id = (self.pins.get(str(channel_id)) or {}).get("id")
        return [m for m in self.messages.get(str(channel_id), []) if m["id"] != pin_id]

    def to_config(self) -> dict:
        return {"favorite_channels": [dict(f) for f in self.favorites],
                "favorite_pins": {k: dict(v) for k, v in self.pins.items()},
                "favorite_unpinned": {k: str(v) for k, v in self.unpinned.items()},
                "favorite_modes": dict(self.modes)}
