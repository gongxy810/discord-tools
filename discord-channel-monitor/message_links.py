"""Discord message links: build them, and strip them from message texts."""
from __future__ import annotations

import re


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
