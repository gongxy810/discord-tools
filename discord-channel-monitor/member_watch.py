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
        if sound:
            watch["sound"] = sound       # tone id, "default" (global) or "mute"; missing = muted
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


_compiled = ("", ())        # (repr of the config value, parsed form); replaced as one tuple


def compiled_watches(watches) -> tuple:
    """((guild_id, channel ids, members), ...) of the active watches, parsed once per config."""
    global _compiled
    key, parsed = _compiled
    current = repr(watches)
    if key != current:
        parsed = tuple((w["guild_id"], frozenset(_split(w["channel_id"])), tuple(_split(w["members"])))
                       for w in active_watches(watches))
        _compiled = (current, parsed)
    return parsed


def normalize_special_members(raw) -> list:
    """Special members (every post goes to Bark) as a clean list of tokens, any length: user IDs,
    or names written as in a watch row. Accepts a list or pasted text, unwraps <@id> mentions,
    splits IDs separated by spaces and drops repeats (case-insensitive), keeping the order."""
    out, seen = [], set()
    items = raw if isinstance(raw, (list, tuple, set)) else [raw]
    for item in items:
        if isinstance(item, bool) or not isinstance(item, (str, int)):
            continue
        for part in _split(str(item)):
            words = [re.sub(r"^<@!?(\d+)>$", r"\1", w) for w in part.split()]
            for token in (words if all(w.isdigit() for w in words) else [part]):
                if token.lower() not in seen:
                    seen.add(token.lower())
                    out.append(token)
    return out


def is_special_member(message: dict, specials) -> bool:
    """Whether the author is on the list; IDs and names match exactly like in a watch row."""
    return bool(specials) and not _author_keys(message).isdisjoint(str(s).lower() for s in specials)


def normalize_special_member_sounds(raw, members) -> dict:
    """{member token: tone} for exactly the special members: a tone id, "default" (follow the
    global tone) or "mute". Members without an entry (old configs) get "default"; entries for
    members no longer on the list are dropped. Keys match tokens case-insensitively."""
    raw = raw if isinstance(raw, dict) else {}
    by_lower = {str(k).lower(): v for k, v in raw.items()}
    out = {}
    for token in members or ():
        value = by_lower.get(str(token).lower())
        out[token] = value.strip() if isinstance(value, str) and value.strip() else "default"
    return out


def special_member_sound(message: dict, specials, sounds):
    """The special member's own tone for this message's author, or None if not special."""
    if not specials:
        return None
    keys = _author_keys(message or {})
    sounds = sounds if isinstance(sounds, dict) else {}
    lowered = {str(k).lower(): v for k, v in sounds.items()}
    for token in specials:
        if str(token).lower() in keys:
            return lowered.get(str(token).lower()) or "default"
    return None


def watched_members(watches) -> list:
    """Every member token of the active watches, once each, in slot order."""
    return list(dict.fromkeys(m for _guild, _channels, members in compiled_watches(watches) for m in members))


def match_watch(message: dict, watches) -> int:
    """Index (in active_watches order) of the first watch the message matches, else -1."""
    return match_details(message, watches)[0]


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
    for index, (guild, channels, members) in enumerate(compiled_watches(watches)):
        if guild_id != guild or (channels and channel_id not in channels):
            continue
        for token in members:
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
    members = [m.lower() for m in compiled_watches(watches)[slot][2]]
    return member_color(slot, members.index(token.lower()))
