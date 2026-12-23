"""Discord mentions (<@id>, <@&id>, <#id>) as readable names."""
from __future__ import annotations

import re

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
