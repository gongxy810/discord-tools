"""Intraday helpers (no Qt): readable mentions, option-contract extraction, Discord deep
links, keyword highlight / noise rules, close-out detection and ET session presets."""
from __future__ import annotations

import re

from alert_parser import STOP_OUT_RE, classify_message, message_text

# ---------------------------------------------------------------- mentions
USER_MENTION_RE = re.compile(r"<@!?(\d{5,25})>")
ROLE_MENTION_RE = re.compile(r"<@&(\d{5,25})>")
CHANNEL_MENTION_RE = re.compile(r"<#(\d{5,25})>")


def resolve_mentions(text: str, names=None, message: dict | None = None) -> str:
    """`<@&id>` -> `@role name`, `<@id>` / `<@!id>` -> `@user`, `<#id>` -> `#channel`.
    Uses the message's own `mentions` (user objects) first, then the NameCache; unknown
    ids degrade to `@role` / `@user` / `#channel` instead of a wall of digits."""
    if not text or "<" not in text:
        return text or ""
    inline = {}
    for user in (message or {}).get("mentions") or []:
        if isinstance(user, dict) and user.get("id"):
            inline[str(user["id"])] = user.get("global_name") or user.get("username") or ""

    def user(m):
        uid = m.group(1)
        name = inline.get(uid) or (names.user_name(uid) if names is not None else "")
        return f"@{name or 'user'}"

    def role(m):
        name = names.role_name(m.group(1)) if names is not None and hasattr(names, "role_name") else ""
        return f"@{name or 'role'}"

    def channel(m):
        name = names.channel_name(m.group(1)) if names is not None else ""
        return f"#{name or 'channel'}"

    text = ROLE_MENTION_RE.sub(role, text)
    text = USER_MENTION_RE.sub(user, text)
    return CHANNEL_MENTION_RE.sub(channel, text)


# ---------------------------------------------------------------- contracts
_TICKER = r"\$?(?P<t>(?-i:[A-Z]{1,5}))"      # tickers are written in capitals ("size 712C" is not one)
_STRIKE = r"(?P<s>\d{1,5}(?:\.\d+)?)"
CONTRACT_PATTERNS = (
    # SPX 7070p / $QQQ 645C / QQQ 645 c
    re.compile(_TICKER + r"\s+" + _STRIKE + r"\s?(?P<cp>[CP])(?![A-Za-z])", re.IGNORECASE),
    # IWM C 266 / SPY P600
    re.compile(_TICKER + r"\s+(?P<cp>[CP])\s?" + _STRIKE + r"\b", re.IGNORECASE),
    # bare 715P (no ticker)
    re.compile(r"(?<![\w.])" + _STRIKE + r"\s?(?P<cp>[CP])(?![A-Za-z])", re.IGNORECASE),
)
_NOT_TICKERS = {"BTO", "STO", "STC", "BTC", "BUY", "SELL", "LOTTO", "AT", "THE", "AND", "FOR", "IN", "OUT", "ALL"}


def extract_contract(text: str) -> str:
    """First option contract in `text`, normalised: `SPX 7070p`, `QQQ 645c`, `715p`; "" if none."""
    for pattern in CONTRACT_PATTERNS:
        for m in pattern.finditer(text or ""):
            ticker = (m.groupdict().get("t") or "").upper()
            if ticker in _NOT_TICKERS:
                ticker = ""
            contract = f"{m.group('s')}{m.group('cp').lower()}"
            if ticker or pattern is CONTRACT_PATTERNS[-1]:
                return f"{ticker} {contract}" if ticker else contract
    return ""


# ---------------------------------------------------------------- deep links
def _message_path(message: dict) -> str:
    """{guild}/{channel}/{message} ("@me" for DMs); "" when an id is missing."""
    message = message or {}
    channel, message_id = str(message.get("channel_id") or ""), str(message.get("id") or "")
    if not channel.isdigit() or not message_id.isdigit():
        return ""
    guild = str(message.get("guild_id") or "")
    return f"{guild if guild.isdigit() else '@me'}/{channel}/{message_id}"


def message_link(message: dict) -> str:
    """discord://-/channels/... : opens the message in the installed Discord desktop app."""
    path = _message_path(message)
    return f"discord://-/channels/{path}" if path else ""


def web_message_link(message: dict) -> str:
    """https://discord.com/channels/... : browser, or the Discord app on phones."""
    path = _message_path(message)
    return f"https://discord.com/channels/{path}" if path else ""


_JUMP_URL = (r"<?(?:https?://(?:(?:www|ptb|canary)\.)?discord(?:app)?\.com|discord://(?:-|discord\.com))"
             r"/channels/(?:@me|\d+)/\d+(?:/\d+)?/?(?:\?[^\s<>)]*)?>?")
_JUMP_MD_RE = re.compile(r"\[([^\]\n]+)\]\(" + _JUMP_URL + r"\)", re.IGNORECASE)
_JUMP_RE = re.compile(_JUMP_URL, re.IGNORECASE)


def strip_jump_links(text: str) -> str:
    """Text without raw Discord message links (a Markdown link keeps its label). Other URLs stay."""
    text = str(text or "")
    cleaned = _JUMP_RE.sub("", _JUMP_MD_RE.sub(r"\1", text))
    if cleaned == text:
        return text
    lines = (re.sub(r"[ \t]{2,}", " ", line).strip() for line in cleaned.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


# ---------------------------------------------------------------- keyword rules
# Words added in keyword set 2 (with the common misspellings). Matching is whole-word and
# case-insensitive, so "out" never fires inside "about" / "outlook" / "without".
KEYWORDS_V2 = ["ema", "support", "suport", "flip", "resistance", "resistence", "reject", "out"]
# Keyword set 3: direction words (plural allowed) and tickers. A leading "$" is fine ($SPY) since
# only letters/digits/underscore count as word characters, but "must", "recall", "output",
# "along", "shortly" never match.
KEYWORDS_V3 = ["calls?", "puts?", "longs?", "shorts?", "iwm", "spy", "qqq", "tsla", "nvda", "amzn", "aapl", "mu"]
# Keyword set 4: actions and intraday extremes. ENTRY is already a v1 default, so it is not
# re-added (a user who removed it keeps it removed). Strict whole words: "entered", "address",
# "added", "holding", "threshold" never match; only "candle" takes a plural.
KEYWORDS_V4 = ["enter", "add", "hold", "candles?", "lod", "hod"]
DEFAULT_STRONG_KEYWORDS = "ENTRY|TRIM|STOP|SL|TP|ALL OUT|BTO|STC|" + "|".join(KEYWORDS_V2 + KEYWORDS_V3 + KEYWORDS_V4)
KEYWORDS_VERSION = 4
KEYWORD_SETS = {2: KEYWORDS_V2, 3: KEYWORDS_V3, 4: KEYWORDS_V4}


def migrate_keywords(current: str, from_version: int) -> str:
    """Add every keyword set newer than the config's `keywords_version`."""
    for version in sorted(KEYWORD_SETS):
        if version > from_version:
            current = merge_new_keywords(current, KEYWORD_SETS[version])
    return current


def merge_new_keywords(current: str, additions=KEYWORDS_V2) -> str:
    """Append the added defaults the user's list lacks, keeping every custom word and its order.
    An empty list (the user turned strong keywords off) stays empty."""
    current = str(current or "").strip().strip("|")
    if not current:
        return ""
    have = {w.strip().lower() for w in current.split("|")}
    extra = [w for w in additions if w.lower() not in have and w.lower().rstrip("?") not in have]
    return current + ("|" + "|".join(extra) if extra else "")
DEFAULT_NOISE_KEYWORDS = "good morning|gm|recap"


def compile_rule(pattern: str):
    """Case-insensitive whole-word regex from a `|`-separated rule. Invalid regex syntax
    falls back to the literal words, so a typo never breaks the monitor. None if empty."""
    pattern = str(pattern or "").strip().strip("|")
    if not pattern:
        return None
    try:
        return re.compile(rf"(?<!\w)(?:{pattern})(?!\w)", re.IGNORECASE)
    except re.error:
        words = [re.escape(w.strip()) for w in pattern.split("|") if w.strip()]
        return re.compile(rf"(?<!\w)(?:{'|'.join(words)})(?!\w)", re.IGNORECASE) if words else None


def rule_is_valid(pattern: str) -> bool:
    try:
        re.compile(str(pattern or ""))
        return True
    except re.error:
        return False


class KeywordRules:
    """strong: highlighted alert; noise: shown as a plain card, never a pinned pop-up.
    Noise wins when both match ("gm, recap of today's ENTRY" is chatter)."""

    def __init__(self, strong=DEFAULT_STRONG_KEYWORDS, noise=DEFAULT_NOISE_KEYWORDS):
        self.strong = compile_rule(strong)
        self.noise = compile_rule(noise)

    @classmethod
    def from_config(cls, cfg: dict):
        cfg = cfg or {}
        return cls(cfg.get("strong_keywords", DEFAULT_STRONG_KEYWORDS), cfg.get("noise_keywords", DEFAULT_NOISE_KEYWORDS))

    def classify(self, message) -> str:
        """"noise" | "strong" | "" for a message dict or plain text."""
        text = message_text(message)
        if self.noise is not None and self.noise.search(text):
            return "noise"
        if self.strong is not None and self.strong.search(text):
            return "strong"
        return ""


def strong_hits(rules: KeywordRules, message, limit=3) -> list:
    """The distinct strong keywords found in a message, upper-cased, in order."""
    hits = []
    for m in (rules.strong.finditer(message_text(message)) if rules.strong is not None else ()):
        word = " ".join(m.group(0).split()).upper()[:24]
        if word and word not in hits:
            hits.append(word)
            if len(hits) >= limit:
                break
    return hits


def close_label(message) -> str:
    """"STOP OUT" for a stop-out, "CLOSED" for ALL OUT / STC, "" if the position is not over."""
    m = STOP_OUT_RE.search(message_text(message))
    return "" if not m else "STOP OUT" if "stop" in m.group(0).lower() else "CLOSED"


def is_trade_signal(message) -> bool:
    """Entry / trim / stop-out by the alert parser (used by the "signals only" filter)."""
    return classify_message(message) in ("entry", "trim", "stop_out")


def is_close_signal(message) -> bool:
    """STOP OUT / ALL OUT / STC: the position is over."""
    return bool(STOP_OUT_RE.search(message_text(message)))


# ---------------------------------------------------------------- ET session presets
# (key, start, end); "all_day" switches the active-hours schedule off (= listen all day).
ET_PRESETS = (
    ("all_day", None, None),
    ("regular", "09:25", "16:05"),
    ("extended", "08:00", "17:00"),
)
