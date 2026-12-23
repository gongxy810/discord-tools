"""Strong / noise keyword rules: the default words, upgrades of saved lists, and matching."""
from __future__ import annotations

import re

from alert_parser import message_text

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
DEFAULT_NOISE_KEYWORDS = "good morning|gm|recap"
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
