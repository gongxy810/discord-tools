"""Option trade signals (no Qt): contract extraction, entry / trim / close detection."""
from __future__ import annotations

import re

from alert_parser import STOP_OUT_RE, classify_message, message_text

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
