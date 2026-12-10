"""Local, regex-only parser for options "strike alert" messages (no AI / network).

Recognised entries
    BTO $QQQ 720p 10/19 @0.70        ticker + strike + right (+ expiry) + entry
    Lotto 715P @ 50                  strike + right + entry ("50" = 50 cents -> 0.50)
    715C @ 0.50
Recognised updates
    $QQQ @0.92 from 0.70 | +31%      matched by channel + ticker + entry
    34%   /   256% 2 baggs           reply (referenced_message) to an entry message

`is_entry_message` tells an opening/entry alert apart from gain updates, chatter and
closing messages; favourite channels pin the latest entry until the next one arrives.
`AlertBook` keeps parsed alerts and applies updates in place.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_NUM = r"(\d+(?:\.\d+)?|\.\d+)"

ENTRY_TICKER_RE = re.compile(
    r"(?:\b(?P<action>BTO|STO|BUY|SELL|LOTTO)\b[\s:]*)?"
    r"\$?(?P<ticker>[A-Z]{1,6})\s+"
    r"(?P<strike>\d+(?:\.\d+)?)\s*(?P<right>[CP])\b"
    r"(?:\s+(?P<expiry>\d{1,2}/\d{1,2}(?:/\d{2,4})?))?"
    r"\s*@\s*\$?" + _NUM.replace("(", "(?P<entry>", 1),
    re.IGNORECASE,
)
ENTRY_STRIKE_RE = re.compile(
    r"(?:\b(?P<action>BTO|STO|BUY|LOTTO)\b[\s:]*)?"
    r"(?<![\w.$])(?P<strike>\d+(?:\.\d+)?)\s*(?P<right>[CP])\b"
    r"(?:\s+(?P<expiry>\d{1,2}/\d{1,2}(?:/\d{2,4})?))?"
    r"\s*@\s*\$?" + _NUM.replace("(", "(?P<entry>", 1),
    re.IGNORECASE,
)
UPDATE_RE = re.compile(
    r"\$(?P<ticker>[A-Z]{1,6})\s*@\s*\$?" + _NUM.replace("(", "(?P<price>", 1)
    + r"\s*from\s*\$?" + _NUM.replace("(", "(?P<entry>", 1)
    + r"(?:\s*\|?\s*(?P<gain>[+-]?\d+(?:\.\d+)?)\s*%)?",
    re.IGNORECASE,
)
# A contract: strike + call/put letter, e.g. 715P, 720p, 685C, 6000c, 140.5C.
CONTRACT_RE = re.compile(r"(?<![\w.])\d{1,5}(?:\.\d+)?\s?[CP](?![A-Za-z])", re.IGNORECASE)
# Entry wording that marks an opening alert even without an "@ price".
ENTRY_WORD_RE = re.compile(r"\b(?:BTO|LOTTO|ENTRY|ENTER(?:ED|ING)?|IN\s+(?:AT|@)|IN|BUY(?:ING)?|BOUGHT|"
                           r"OPEN(?:ING)?|TAK(?:E|ING)|TOOK|LONG|SHORT|CALLS?|PUTS?|ADD(?:ING|ED)?)\b", re.IGNORECASE)
# "calls spx 7430 @ 2.4" / "spx 7430 calls": direction as a word next to a strike.
CALLPUT_WORD_STRIKE_RE = re.compile(
    r"\b(?:calls?|puts?)\b[^\n]{0,20}?(?<![\w.])\d{2,5}(?:\.\d+)?\b|(?<![\w.])\d{2,5}(?:\.\d+)?\s*(?:calls?|puts?)\b",
    re.IGNORECASE)
# "IWM C 266" / "SPY P600": ticker + direction letter + strike.
TICKER_CP_STRIKE_RE = re.compile(r"\$?\b[A-Z]{1,5}\s+[CP]\s?\d{2,5}(?:\.\d+)?\b", re.IGNORECASE)
AT_PRICE_RE = re.compile(r"@\s*\$?(?:\d+(?:\.\d+)?|\.\d+)")
# Signal classes besides entries. Checked on content + embed text, case-insensitive.
STOP_OUT_RE = re.compile(r"\b(?:stop(?:ped)?[\s-]*out|stop\s+hit|hit\s+(?:my\s+|the\s+|our\s+)?stop|"
                         r"all\s+out|STC)\b", re.IGNORECASE)
TRIM_RE = re.compile(r"\b(?:trim(?:s|med|ming)?|scal(?:e|ed|ing)\s+out|runners?)\b", re.IGNORECASE)
PRICE_AFTER_CONTRACT_RE = re.compile(
    r"\d{1,5}(?:\.\d+)?\s?[CP](?![A-Za-z]).{0,24}?(?:@|\b(?:entry|in|at)\b)\s*\$?\d*\.?\d+", re.IGNORECASE)
# Closing / trimming / stop-out wording: never an entry.
EXIT_WORD_RE = re.compile(r"\b(?:STC|BTC|SOLD|SELL(?:ING)?|CLOSE[DS]?|CLOSING|TRIM(?:MED|MING)?|"
                          r"TAKE\s+PROFITS?|STOPPED(?:\s+OUT)?|EXIT(?:ED)?|OUT\s+(?:OF|AT))\b", re.IGNORECASE)
GAIN_RE = re.compile(r"(?<![\w.])(?P<gain>[+-]?\d+(?:\.\d+)?)\s*%")
# Words that look like tickers in front of a strike but are not.
_NOT_TICKERS = {"BTO", "STO", "BUY", "SELL", "LOTTO", "AT", "THE", "AND", "FOR"}


def _price(text: str, lotto_cents: bool) -> float:
    value = float(text)
    # "Lotto 715P @ 50" quotes cents; a bare integer >= 5 is never a lotto premium in dollars.
    if lotto_cents and "." not in text and value >= 5:
        value /= 100.0
    return round(value, 4)


def format_price(value: float) -> str:
    return f"{value:.2f}"


def format_gain(value: float | None) -> str:
    if value is None:
        return ""
    sign = "+" if value > 0 else ""
    return f"{sign}{value:.0f}%" if abs(value - round(value)) < 1e-9 else f"{sign}{value:.1f}%"


@dataclass
class OptionAlert:
    alert_id: str                 # Discord message id of the entry message
    channel_id: str
    strike: str
    right: str                    # "C" / "P"
    entry: float
    ticker: str = ""
    expiry: str = ""
    action: str = ""
    gain: float | None = None
    last_price: float | None = None
    note: str = ""
    author: str = ""
    guild_id: str = ""
    timestamp: str = ""
    updated_at: str = ""
    update_ids: list = field(default_factory=list)

    @property
    def label(self) -> str:
        contract = f"{self.strike}{self.right}"
        return f"${self.ticker} {contract}" if self.ticker else contract

    @property
    def entry_text(self) -> str:
        return f"@{format_price(self.entry)}"

    @property
    def gain_text(self) -> str:
        return format_gain(self.gain)


def parse_entry(content: str) -> dict | None:
    """Entry fields of an alert message, or None."""
    text = (content or "").strip()
    if not text:
        return None
    m = ENTRY_TICKER_RE.search(text)
    if m and m.group("ticker").upper() not in _NOT_TICKERS:
        ticker = m.group("ticker").upper()
    else:
        m = ENTRY_STRIKE_RE.search(text)
        ticker = ""
        if not m:
            return None
    action = (m.group("action") or "").upper()
    lotto = action == "LOTTO" or bool(re.search(r"\blotto\b", text, re.IGNORECASE))
    strike = m.group("strike")
    if strike.endswith(".0"):
        strike = strike[:-2]
    return {
        "ticker": ticker,
        "strike": strike,
        "right": m.group("right").upper(),
        "expiry": m.group("expiry") or "",
        "entry": _price(m.group("entry"), lotto),
        "action": "LOTTO" if lotto and not action else action,
    }


def embed_text(message: dict) -> str:
    """Readable text of a message's embeds: title, description, fields (name: value),
    author and footer — e.g. alert-bot `ENTRY` / `COMMENT` cards."""
    parts = []
    for embed in (message or {}).get("embeds") or []:
        if not isinstance(embed, dict):
            continue
        author = (embed.get("author") or {}).get("name") if isinstance(embed.get("author"), dict) else ""
        lines = [str(embed.get("title") or "").strip(), str(embed.get("description") or "").strip()]
        for field in embed.get("fields") or []:
            if isinstance(field, dict):
                name, value = str(field.get("name") or "").strip(), str(field.get("value") or "").strip()
                if name or value:
                    lines.append(f"{name}: {value}" if name and value else name or value)
        footer = (embed.get("footer") or {}).get("text") if isinstance(embed.get("footer"), dict) else ""
        lines += [str(author or "").strip(), str(footer or "").strip()]
        text = "\n".join(x for x in lines if x)
        if text:
            parts.append(text)
    return "\n\n".join(parts)


def message_text(message) -> str:
    """content + embed text (a plain string is returned as-is)."""
    if isinstance(message, str) or message is None:
        return message or ""
    extra = message.get("embed_text") or embed_text(message)
    return "\n".join(x for x in (str(message.get("content") or "").strip(), extra) if x)


def embed_titles(message) -> list:
    if not isinstance(message, dict):
        return []
    return [str(e.get("title") or "").strip().upper() for e in message.get("embeds") or [] if isinstance(e, dict)]


def has_contract(text: str) -> bool:
    return bool(CONTRACT_RE.search(text) or CALLPUT_WORD_STRIKE_RE.search(text) or TICKER_CP_STRIKE_RE.search(text))


def classify_message(message) -> str:
    """"entry" | "trim" | "stop_out" | "comment" | "" for a message dict (or plain text).

    stop_out / trim win over everything (they never pin); a `COMMENT` embed is never an
    entry; an `ENTRY` embed with a contract or `@ price` is; otherwise the text rules apply."""
    text = message_text(message).strip()
    if not text:
        return ""
    if STOP_OUT_RE.search(text):
        return "stop_out"
    if TRIM_RE.search(text):
        return "trim"
    titles = embed_titles(message)
    if any(t.startswith("COMMENT") for t in titles):
        return "comment"
    if any(t.startswith("ENTRY") for t in titles) and (has_contract(text) or AT_PRICE_RE.search(text)):
        return "entry"
    return "entry" if _text_is_entry(text) else ""


def is_entry_message(message) -> bool:
    """True for an opening / entry alert (`Lotto 715P @ 50`, `BTO $QQQ 720p 10/19 @0.70`,
    `$NVDA 140C @ 1.25`, `I'm taking IWM 266p`, `calls spx 7430 @ 2.4`, an `ENTRY` embed);
    False for gain updates, trims, stop-outs, `COMMENT` embeds, chatter and bare images."""
    return classify_message(message) == "entry"


def _text_is_entry(text: str) -> bool:
    if not has_contract(text):
        return False
    if parse_update(text) or re.search(r"\bfrom\s+\$?\d*\.?\d+", text, re.IGNORECASE):
        return False
    if EXIT_WORD_RE.search(text):
        return False
    entry = parse_entry(text)
    if GAIN_RE.search(text) and not entry:
        return False   # "720P +100%" style progress note
    if entry or PRICE_AFTER_CONTRACT_RE.search(text):
        return True
    if not CONTRACT_RE.search(text) and AT_PRICE_RE.search(text):
        return True   # "calls spx 7430 @ 2.4"
    return bool(ENTRY_WORD_RE.search(text))


def parse_update(content: str) -> dict | None:
    """`$QQQ @0.92 from 0.70 | +31%` -> {ticker, price, entry, gain}."""
    m = UPDATE_RE.search(content or "")
    if not m:
        return None
    price, entry = float(m.group("price")), float(m.group("entry"))
    gain = float(m.group("gain")) if m.group("gain") else (
        round((price - entry) / entry * 100.0, 1) if entry else None)
    return {"ticker": m.group("ticker").upper(), "price": price, "entry": entry, "gain": gain}


def parse_reply_gain(content: str) -> dict | None:
    """`34%` / `256% 2 baggs` -> {gain, note}."""
    text = (content or "").strip()
    m = GAIN_RE.search(text)
    if not m:
        return None
    note = (text[:m.start()] + " " + text[m.end():]).strip(" |-:,")
    return {"gain": float(m.group("gain")), "note": note[:40]}


def _author(message: dict) -> str:
    author = message.get("author") or {}
    member = message.get("member") or {}
    return str(member.get("nick") or author.get("global_name") or author.get("username") or "")


class AlertBook:
    """Pinned alerts, newest first; updates edit the matching alert in place."""

    def __init__(self, max_alerts: int = 30):
        self.max_alerts = max_alerts
        self.alerts: list[OptionAlert] = []

    def __len__(self):
        return len(self.alerts)

    def get(self, alert_id: str) -> OptionAlert | None:
        return next((a for a in self.alerts if a.alert_id == str(alert_id)), None)

    def remove(self, alert_id: str) -> bool:
        before = len(self.alerts)
        self.alerts = [a for a in self.alerts if a.alert_id != str(alert_id)]
        return len(self.alerts) != before

    def clear(self):
        self.alerts.clear()

    def _find(self, channel_id: str, ticker: str, entry: float) -> OptionAlert | None:
        for alert in self.alerts:
            if (alert.channel_id == channel_id and alert.ticker == ticker
                    and abs(alert.entry - entry) < 0.005):
                return alert
        return None

    def _add(self, message: dict, entry: dict) -> OptionAlert:
        alert = OptionAlert(
            alert_id=str(message.get("id") or ""), channel_id=str(message.get("channel_id") or ""),
            guild_id=str(message.get("guild_id") or ""), author=_author(message),
            timestamp=str(message.get("timestamp") or ""), **entry)
        self.alerts.insert(0, alert)
        del self.alerts[self.max_alerts:]
        return alert

    def ingest(self, message: dict) -> tuple[OptionAlert | None, str]:
        """Apply one message. Returns (alert, "created" | "updated" | "")."""
        msg_id = str(message.get("id") or "")
        if msg_id and (self.get(msg_id) or any(msg_id in a.update_ids for a in self.alerts)):
            return None, ""   # already applied (history replay / reconnect)
        content = message.get("content") or ""
        channel_id = str(message.get("channel_id") or "")
        stamp = str(message.get("timestamp") or "")

        ref = message.get("referenced_message") or {}
        ref_id = str(ref.get("id") or (message.get("message_reference") or {}).get("message_id") or "")
        if ref_id:
            target = self.get(ref_id)
            if target is None and ref.get("content"):
                ref_entry = parse_entry(ref["content"])
                if ref_entry:
                    target = self._add(dict(ref, channel_id=ref.get("channel_id") or channel_id,
                                            guild_id=message.get("guild_id")), ref_entry)
            reply = parse_reply_gain(content)
            if target is not None and reply:
                target.gain = reply["gain"]
                target.note = reply["note"]
                target.updated_at = stamp
                target.update_ids.append(msg_id)
                return target, "updated"

        update = parse_update(content)
        if update:
            target = self._find(channel_id, update["ticker"], update["entry"])
            if target is not None:
                target.gain = update["gain"]
                target.last_price = update["price"]
                target.updated_at = stamp
                target.update_ids.append(msg_id)
                return target, "updated"
            return None, ""

        entry = parse_entry(content)
        if entry:
            return self._add(message, entry), "created"
        return None, ""
