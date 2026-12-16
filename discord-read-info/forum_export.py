"""
Export every post (thread) of a Discord forum channel (type 15) to a local folder.

    <out>/
      export_manifest.json
      001_<post title>/
        post.md
        attachments/<message_id>_<n>_<filename>

Covers active threads and all public archived threads (paged to the end).
Every message in each thread is fetched oldest-first. HTTP 429 responses are
waited out and retried. Re-running into the same folder skips attachments that
were already downloaded with the right size.
"""

from __future__ import annotations

import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import discord_api
from discord_api import _RateLimited, _request_json

API = "https://discord.com/api/v9"
FORUM_TYPES = {15, 16}  # 15 = GUILD_FORUM, 16 = GUILD_MEDIA (same thread model)
_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko)"


# ── HTTP ─────────────────────────────────────────────────────────────────────

def _get(url: str, token: str, max_waits: int = 20):
    """GET JSON, sleeping through 429s (Retry-After) up to *max_waits* times."""
    for _ in range(max_waits):
        try:
            return _request_json(url, token)
        except _RateLimited as e:
            time.sleep(float(e.retry_after) + 0.25)
    raise RuntimeError(f"still rate-limited after {max_waits} waits: {url}")


def _download(url: str, dest: Path, expected_size: int | None, attempts: int = 5) -> str:
    """Download *url* to *dest*. Returns 'ok', 'skipped' or raises."""
    if dest.exists() and expected_size and dest.stat().st_size == expected_size:
        return "skipped"
    req = urllib.request.Request(url, headers={"User-Agent": _UA})
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = resp.read()
            tmp = dest.with_name(dest.name + ".part")
            tmp.write_bytes(data)
            tmp.replace(dest)
            return "ok"
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 429:
                time.sleep(float(e.headers.get("Retry-After") or 1) + 0.25)
                continue
            if e.code in (403, 404):  # expired / deleted CDN link
                break
        except Exception as e:  # network hiccup
            last = e
        time.sleep(0.75 * (attempt + 1))
    raise RuntimeError(f"download failed: {last}")


# ── Time (US Eastern) ────────────────────────────────────────────────────────

try:
    from zoneinfo import ZoneInfo
    _ET = ZoneInfo("America/New_York")
except Exception:  # Windows without the tzdata package
    _ET = None


def _nth_sunday(year: int, month: int, n: int) -> datetime:
    d = datetime(year, month, 1)
    d += timedelta(days=(6 - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def to_et(iso: str | None) -> str:
    """UTC ISO-8601 → 'YYYY-MM-DD HH:MM:SS EST/EDT'."""
    if not iso:
        return ""
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(timezone.utc)
    if _ET is not None:
        local = dt.astimezone(_ET)
        return local.strftime("%Y-%m-%d %H:%M:%S ") + (local.tzname() or "ET")
    # Fallback: current US rule (2nd Sun Mar 02:00 → 1st Sun Nov 02:00 local).
    naive = dt.replace(tzinfo=None)
    start = _nth_sunday(naive.year, 3, 2) + timedelta(hours=7)   # 02:00 EST = 07:00 UTC
    end = _nth_sunday(naive.year, 11, 1) + timedelta(hours=6)    # 02:00 EDT = 06:00 UTC
    dst = start <= naive < end
    local = naive + timedelta(hours=-4 if dst else -5)
    return local.strftime("%Y-%m-%d %H:%M:%S ") + ("EDT" if dst else "EST")


# ── Listing threads ──────────────────────────────────────────────────────────

def _active_threads(forum: dict, token: str) -> list[dict]:
    """Active (non-archived) threads under the forum."""
    forum_id, guild_id = forum["id"], forum.get("guild_id")
    try:
        data = _get(f"{API}/guilds/{guild_id}/threads/active", token)
        return [t for t in data.get("threads") or [] if t.get("parent_id") == forum_id]
    except RuntimeError:
        pass  # endpoint refused for this account — use the forum search instead
    out: list[dict] = []
    offset = 0
    while True:
        q = urllib.parse.urlencode({
            "archived": "false", "sort_by": "creation_time", "sort_order": "desc",
            "limit": 25, "offset": offset,
        })
        data = _get(f"{API}/channels/{forum_id}/threads/search?{q}", token)
        batch = data.get("threads") or []
        out.extend(batch)
        if not data.get("has_more") or not batch:
            break
        offset += len(batch)
        time.sleep(0.3)
    return out


def _archived_threads(forum_id: str, token: str) -> list[dict]:
    """All public archived threads, paged by archive_timestamp until has_more is false.

    Discord's `before` is strict, so threads sharing the page's last
    archive_timestamp (bulk archives) would be skipped. Each next page therefore
    starts 1 ms after that timestamp and duplicates are dropped; if a page brings
    nothing new (more ties than one page holds), step strictly past it.
    """
    seen: dict[str, dict] = {}
    before: str | None = None
    while True:
        q = {"limit": 100}
        if before:
            q["before"] = before
        data = _get(f"{API}/channels/{forum_id}/threads/archived/public?{urllib.parse.urlencode(q)}", token)
        batch = data.get("threads") or []
        new = 0
        for t in batch:
            if t["id"] not in seen:
                seen[t["id"]] = t
                new += 1
        if not data.get("has_more") or not batch:
            break
        last = (batch[-1].get("thread_metadata") or {}).get("archive_timestamp")
        if not last:
            break
        last_dt = datetime.fromisoformat(last.replace("Z", "+00:00"))
        nxt = (last_dt + timedelta(milliseconds=1)).isoformat() if new else last_dt.isoformat()
        if nxt == before:  # no progress possible
            nxt = last_dt.isoformat()
            if nxt == before:
                break
        before = nxt
        time.sleep(0.3)
    return list(seen.values())


# ── Output helpers ───────────────────────────────────────────────────────────

_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def safe_name(name: str, max_len: int = 60) -> str:
    """Make *name* safe as a Windows/macOS/Linux file or folder name."""
    s = _ILLEGAL.sub("_", name or "").strip()
    s = re.sub(r"\s+", " ", s)[:max_len].rstrip(" .")
    if not s:
        s = "untitled"
    if s.split(".")[0].upper() in _RESERVED:
        s = "_" + s
    return s


def _author(m: dict) -> str:
    a = m.get("author") or {}
    name = a.get("global_name") or a.get("username") or "unknown"
    user = a.get("username")
    return f"{name} (@{user})" if user and user != name else name


def _md_quote(text: str) -> str:
    return "\n".join("> " + line for line in text.splitlines()) if text else ""


def _render_post(thread: dict, forum: dict, tags: list[str], url: str,
                 msgs: list[dict], att_map: dict[str, list[dict]]) -> str:
    title = thread.get("name") or "untitled"
    first = msgs[0] if msgs else {}
    lines = [
        f"# {title}",
        "",
        f"- Forum: #{forum.get('name', '')} (`{forum['id']}`)",
        f"- Post link: {url}",
        f"- Author: {_author(first) if first else 'unknown'}",
        f"- Posted: {to_et(first.get('timestamp') or _thread_created(thread))}",
        f"- Messages: {len(msgs)}",
    ]
    if tags:
        lines.append(f"- Tags: {', '.join(tags)}")
    if (thread.get("thread_metadata") or {}).get("archived"):
        lines.append("- Status: archived")
    lines += ["", "---", ""]

    for i, m in enumerate(msgs):
        heading = "Original post" if i == 0 else f"Reply #{i}"
        lines.append(f"## {heading} — {_author(m)} — {to_et(m.get('timestamp'))}")
        lines.append("")
        ref = m.get("referenced_message")
        if ref:
            lines += [f"> Replying to {ref.get('author')}: {ref.get('content', '')}", ""]
        if m.get("content"):
            lines += [m["content"], ""]
        for e in m.get("embeds") or []:
            body = "\n".join(x for x in (e.get("title"), e.get("description")) if x)
            if body:
                lines += [_md_quote(body), ""]
        atts = att_map.get(m.get("id"), [])
        if atts:
            lines.append("Attachments:")
            for a in atts:
                if a.get("path"):
                    rel = urllib.parse.quote(a["path"])
                    lines.append(f"- [{a['filename']}]({rel})")
                else:
                    lines.append(f"- {a['filename']} (not downloaded: {a.get('error', 'skipped')})")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _thread_created(t: dict) -> str | None:
    meta = t.get("thread_metadata") or {}
    if meta.get("create_timestamp"):
        return meta["create_timestamp"]
    ms = (int(t["id"]) >> 22) + discord_api.DISCORD_EPOCH_MS
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat()


def _log(event: dict) -> None:
    print(json.dumps(event, ensure_ascii=False), file=sys.stderr, flush=True)


# ── Main entry ───────────────────────────────────────────────────────────────

def export_forum(forum_id: str, out_dir: str, token: str, *,
                 download: bool = True, max_threads: int | None = None) -> dict:
    forum = _get(f"{API}/channels/{forum_id}", token)
    if forum.get("type") not in FORUM_TYPES:
        raise RuntimeError(
            f"channel {forum_id} is type {forum.get('type')}, not a forum channel (type 15)"
        )
    guild_id = forum.get("guild_id")
    tag_names = {t["id"]: t.get("name", "") for t in forum.get("available_tags") or []}

    active = _active_threads(forum, token)
    archived = _archived_threads(forum_id, token)
    threads = {t["id"]: t for t in archived}
    threads.update({t["id"]: t for t in active})  # active wins on overlap
    ordered = sorted(threads.values(), key=lambda t: int(t["id"]))  # oldest post first
    if max_threads:
        ordered = ordered[:max_threads]
    _log({"step": "threads_listed", "active": len(active), "archived": len(archived),
          "exporting": len(ordered)})

    root = Path(out_dir)
    root.mkdir(parents=True, exist_ok=True)
    width = max(3, len(str(len(ordered))))
    entries: list[dict] = []

    for n, t in enumerate(ordered, 1):
        tid, title = t["id"], t.get("name") or "untitled"
        url = f"https://discord.com/channels/{guild_id}/{tid}"
        folder_name = f"{n:0{width}d}_{safe_name(title)}"
        folder = root / folder_name
        folder.mkdir(parents=True, exist_ok=True)
        entry = {
            "index": n, "thread_id": tid, "title": title, "url": url,
            "archived": bool((t.get("thread_metadata") or {}).get("archived")),
            "tags": [tag_names.get(x, x) for x in t.get("applied_tags") or []],
            "path": folder_name, "post_file": f"{folder_name}/post.md",
        }
        try:
            msgs = discord_api.fetch_messages(tid, token)  # handles 429, oldest-first
        except Exception as e:
            entry["error"] = str(e)
            _log({"step": "thread_failed", "thread_id": tid, "title": title, "error": str(e)})
            entries.append(entry)
            continue

        first = msgs[0] if msgs else {}
        att_map: dict[str, list[dict]] = {}
        all_atts: list[dict] = []
        for m in msgs:
            for i, a in enumerate(m.get("attachments") or []):
                fname = a.get("filename") or "file"
                rec = {"message_id": m.get("id"), "filename": fname,
                       "content_type": a.get("content_type"), "size": a.get("size")}
                rel = f"attachments/{m.get('id')}_{i}_{safe_name(fname, 120)}"
                if download and a.get("url"):
                    (folder / "attachments").mkdir(exist_ok=True)
                    try:
                        _download(a["url"], folder / rel, a.get("size"))
                        rec["path"] = rel
                    except Exception as e:
                        rec["error"] = str(e)
                        _log({"step": "attachment_failed", "thread_id": tid, "file": fname, "error": str(e)})
                elif not download:
                    rec["error"] = "--no-attachments"
                att_map.setdefault(m.get("id"), []).append(rec)
                all_atts.append(rec)

        (folder / "post.md").write_text(
            _render_post(t, forum, entry["tags"], url, msgs, att_map), encoding="utf-8")

        created = first.get("timestamp") or _thread_created(t)
        entry.update({
            "author": _author(first) if first else None,
            "author_id": (first.get("author") or {}).get("id") if first else t.get("owner_id"),
            "created_at_utc": created,
            "created_at_et": to_et(created),
            "message_count": len(msgs),
            "attachments": [
                {**a, "path": f"{folder_name}/{a['path']}"} if a.get("path") else a for a in all_atts
            ],
        })
        entries.append(entry)
        _log({"step": "thread_done", "n": n, "of": len(ordered), "title": title,
              "messages": len(msgs), "attachments": len(all_atts)})

    manifest = {
        "forum": {"id": forum_id, "name": forum.get("name"), "guild_id": guild_id},
        "exported_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "thread_count": len(entries),
        "active_count": len(active),
        "archived_count": len(archived),
        "failed_threads": sum(1 for e in entries if e.get("error")),
        "failed_attachments": sum(1 for e in entries for a in e.get("attachments") or [] if a.get("error")),
        "threads": entries,
    }
    (root / "export_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest
