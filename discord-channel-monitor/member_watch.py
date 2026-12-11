"""Server + member watch slots: pick out messages from chosen members in chosen servers."""
import re

DEFAULT_SLOT_COUNT = 8
MAX_SLOT_COUNT = 20



def _split(value) -> list:
    if isinstance(value, (list, tuple, set)):
        parts = value
    else:
        parts = re.split(r'[,，;；\n]+', str(value or ''))
    return [str(p).strip() for p in parts if str(p).strip()]


def normalize_watches(raw, min_slots: int = DEFAULT_SLOT_COUNT) -> list:
    """Return a list of {guild_id, members, channel_id} dicts, padded to min_slots."""
    watches = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        watch = {
            "guild_id": str(item.get("guild_id") or "").strip(),
            "members": ", ".join(_split(item.get("members"))),
            "channel_id": ", ".join(_split(item.get("channel_id"))),
        }
        sound = str(item.get("sound") or "").strip()
        if sound and sound != "default":
            watch["sound"] = sound       # own alert tone; missing = follow the global tone
        watches.append(watch)
    while len(watches) < min_slots:
        watches.append({"guild_id": "", "members": "", "channel_id": ""})
    return watches


def active_watches(raw) -> list:
    """Watches that have both a server ID and at least one member."""
    return [w for w in normalize_watches(raw, 0) if w["guild_id"] and _split(w["members"])]


def _author_keys(message: dict) -> set:
    author = message.get("author") or {}
    if not isinstance(author, dict):
        return {str(author).strip().lower()}
    keys = set()
    for field in ("id", "username", "global_name"):
        value = str(author.get(field) or "").strip().lower()
        if value:
            keys.add(value)
    member = message.get("member") or {}
    if isinstance(member, dict) and member.get("nick"):
        keys.add(str(member["nick"]).strip().lower())
    return keys


def match_watch(message: dict, watches) -> int:
    """Index (in active_watches order) of the first watch the message matches, else -1."""
    guild_id = str(message.get("guild_id") or "").strip()
    channel_id = str(message.get("channel_id") or "").strip()
    authors = _author_keys(message)
    for index, watch in enumerate(active_watches(watches)):
        if guild_id != watch["guild_id"]:
            continue
        channels = _split(watch["channel_id"])
        if channels and channel_id not in channels:
            continue
        members = {m.lower() for m in _split(watch["members"])}
        if authors & members:
            return index
    return -1


def author_display(message: dict) -> str:
    from name_cache import member_display_name
    return member_display_name(message)


# Slot colour families (12, then repeat): slot 1 blue, 2 green, 3 purple, 4 amber, 5 rose, ...
# Each family has distinct shades for several members configured in one slot.
SLOT_PALETTES = [
    ["#3B82F6", "#06B6D4", "#6366F1"],   # 1 blue
    ["#10B981", "#84CC16", "#14B8A6"],   # 2 green
    ["#A855F7", "#D946EF", "#8B5CF6"],   # 3 purple
    ["#F59E0B", "#EAB308", "#F97316"],   # 4 amber
    ["#F43F5E", "#FB7185", "#E11D48"],   # 5 rose
    ["#0EA5E9", "#38BDF8", "#0284C7"],   # 6 sky
    ["#EC4899", "#F472B6", "#DB2777"],   # 7 pink
    ["#22C55E", "#4ADE80", "#16A34A"],   # 8 lime-green
    ["#F97316", "#FB923C", "#EA580C"],   # 9 orange
    ["#14B8A6", "#2DD4BF", "#0D9488"],   # 10 teal
    ["#8B5CF6", "#A78BFA", "#7C3AED"],   # 11 violet
    ["#EAB308", "#FACC15", "#CA8A04"],   # 12 yellow
]


def match_details(message: dict, watches):
    """(slot_index, matched_member_token) for the first matching watch, else (-1, '')."""
    guild_id = str(message.get("guild_id") or "").strip()
    channel_id = str(message.get("channel_id") or "").strip()
    authors = _author_keys(message)
    for index, watch in enumerate(active_watches(watches)):
        if guild_id != watch["guild_id"]:
            continue
        channels = _split(watch["channel_id"])
        if channels and channel_id not in channels:
            continue
        for token in _split(watch["members"]):
            if token.lower() in authors:
                return index, token
    return -1, ""


def member_color(slot_index: int, member_index: int = 0) -> str:
    """Stable colour: slot picks the family, the member's position in the slot picks the shade
    (positions never collide within a family of 3 shades)."""
    family = SLOT_PALETTES[slot_index % len(SLOT_PALETTES)]
    return family[member_index % len(family)]


def color_for_message(message: dict, watches) -> str:
    slot, token = match_details(message, watches)
    if slot < 0:
        return ""
    members = [m.lower() for m in _split(active_watches(watches)[slot]["members"])]
    return member_color(slot, members.index(token.lower()))
