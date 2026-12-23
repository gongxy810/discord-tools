"""
Export every message (and attachment) posted in a US-Eastern date range.

Sources: a whole guild (text, announcement and forum channels, plus their
active and public archived threads) and/or specific channel / forum / thread
ids. Each channel is paged newest → oldest starting just after the range end;
paging stops at the first message older than the range start.

    <out>/
      history_manifest.json   params, stats, channels, every matched message
      summary.md              per channel/thread, oldest first
      attachments/<channel_id>/<message_id>_<n>_<filename>

Reruns skip attachments already on disk with the expected size. Discord may
report the size of a WebP rendition while serving the original PNG, so the size
actually saved (`local_size` in the manifest) takes precedence.
"""

from __future__ import annotations

import json
import re
import sys
import time
import urllib.parse
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import discord_api
import forum_export
from discord_api import _RateLimited, _request_json
from forum_export import safe_name, to_et

API = "https://discord.com/api/v9"
TEXT, ANNOUNCEMENT, FORUM, MEDIA = 0, 5, 15, 16
THREAD_TYPES = {10, 11, 12}
MESSAGE_PARENTS = {TEXT, ANNOUNCEMENT}
FORUM_TYPES = {FORUM, MEDIA}
PAGE = 100
PAGE_DELAY = 0.35
CHECKPOINT_SECONDS = 10.0
_URL = re.compile(r"https?://[^\s<>()\[\]{}\"'`|]+")


# ── Time range (US Eastern) ──────────────────────────────────────────────────

def _et_offset_hours(utc_naive: datetime) -> int:
    """−4 during US daylight time, else −5 (used only without tz data)."""
    y = utc_naive.year
    start = forum_export._nth_sunday(y, 3, 2) + timedelta(hours=7)
    end = forum_export._nth_sunday(y, 11, 1) + timedelta(hours=6)
    return -4 if start <= utc_naive < end else -5


def et_day_bounds(day_from: date, day_to: date) -> tuple[datetime, datetime]:
    """[from 00:00:00 ET, to 23:59:59.999999 ET] as aware UTC datetimes."""
    if day_to < day_from:
        raise ValueError("--to-date is before --from-date")
    lo_local = datetime.combine(day_from, datetime.min.time())
    hi_local = datetime.combine(day_to + timedelta(days=1), datetime.min.time())
    if forum_export._ET is not None:
        lo = lo_local.replace(tzinfo=forum_export._ET).astimezone(timezone.utc)
        hi = hi_local.replace(tzinfo=forum_export._ET).astimezone(timezone.utc)
    else:  # midnight is never inside a DST switch, so one guess-and-check is exact
        def conv(local):
            guess = local + timedelta(hours=5)
            return (local - timedelta(hours=_et_offset_hours(guess))).replace(tzinfo=timezone.utc)
        lo, hi = conv(lo_local), conv(hi_local)
    return lo, hi - timedelta(microseconds=1)


def _parse_ts(iso: str) -> datetime:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(timezone.utc)


def _snowflake_time(sid: str | int) -> datetime:
    ms = (int(sid) >> 22) + discord_api.DISCORD_EPOCH_MS
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc)


# ── HTTP with 429 + 5xx backoff ──────────────────────────────────────────────

class NoAccess(Exception):
    pass


def api_get(url: str, token: str, attempts: int = 8):
    delay = 1.0
    for _ in range(attempts):
        try:
            return _request_json(url, token)
        except _RateLimited as e:
            time.sleep(float(e.retry_after) + 0.25)
        except RuntimeError as e:
            msg = str(e)
            if msg.startswith(("HTTP 403", "HTTP 404")) or '"code": 50001' in msg or '"code": 50013' in msg:
                raise NoAccess(msg[:200])
            if msg.startswith("HTTP 401"):
                raise
            if msg.startswith("HTTP 5") or msg.startswith("Request failed"):
                time.sleep(delay)
                delay = min(delay * 2, 30)
                continue
            raise
    raise RuntimeError(f"gave up after {attempts} attempts: {url}")


# ── Discovering channels and threads ────────────────────────────────────────

class Sources:
    """Collects (channel, parent) pairs to read, without duplicates."""

    def __init__(self, token: str, lo: datetime, hi: datetime, log):
        self.token, self.lo, self.hi, self.log = token, lo, hi, log
        self.items: dict[str, dict] = {}          # id → {channel, parent}
        self.skipped: list[dict] = []             # no-access / unsupported
        self._guild_active: dict[str, list] = {}  # guild_id → active threads (or None if refused)

    def add_message_channel(self, ch: dict, parent: dict | None = None) -> None:
        if ch["id"] not in self.items:
            self.items[ch["id"]] = {"channel": ch, "parent": parent}

    def _thread_in_range(self, t: dict) -> bool:
        if _snowflake_time(t["id"]) > self.hi:           # created after the range
            return False
        last = t.get("last_message_id")
        if last and _snowflake_time(last) < self.lo:     # nothing posted since range start
            return False
        meta = t.get("thread_metadata") or {}
        arch = meta.get("archive_timestamp")
        if meta.get("archived") and arch and _parse_ts(arch) < self.lo:
            return False
        return True

    def _active_threads(self, parent: dict) -> list[dict]:
        gid = parent.get("guild_id")
        if gid not in self._guild_active:
            try:
                self._guild_active[gid] = api_get(f"{API}/guilds/{gid}/threads/active", self.token).get("threads") or []
            except Exception:
                self._guild_active[gid] = None
        cached = self._guild_active[gid]
        if cached is not None:
            return [t for t in cached if t.get("parent_id") == parent["id"]]
        out, offset = [], 0
        while True:  # client endpoint used by personal accounts
            q = urllib.parse.urlencode({"archived": "false", "sort_by": "last_message_time",
                                        "sort_order": "desc", "limit": 25, "offset": offset})
            data = api_get(f"{API}/channels/{parent['id']}/threads/search?{q}", self.token)
            batch = data.get("threads") or []
            out.extend(batch)
            if not data.get("has_more") or not batch:
                return out
            offset += len(batch)
            time.sleep(PAGE_DELAY)

    def _archived_threads(self, parent_id: str) -> list[dict]:
        """Public archived threads, newest archive first; stop once archived before range."""
        out, before = {}, None
        while True:
            q = {"limit": 100, **({"before": before} if before else {})}
            data = api_get(f"{API}/channels/{parent_id}/threads/archived/public?{urllib.parse.urlencode(q)}", self.token)
            batch = data.get("threads") or []
            new = 0
            for t in batch:
                if t["id"] not in out:
                    out[t["id"]] = t
                    new += 1
            if not data.get("has_more") or not batch:
                break
            last = (batch[-1].get("thread_metadata") or {}).get("archive_timestamp")
            if not last or _parse_ts(last) < self.lo:
                break  # everything further back was archived before the range began
            last_dt = _parse_ts(last)
            nxt = (last_dt + timedelta(milliseconds=1)).isoformat() if new else last_dt.isoformat()
            if nxt == before:
                nxt = last_dt.isoformat()
                if nxt == before:
                    break
            before = nxt
            time.sleep(PAGE_DELAY)
        return list(out.values())

    def add_threads_of(self, parent: dict) -> None:
        try:
            threads = {t["id"]: t for t in self._archived_threads(parent["id"])}
        except NoAccess as e:
            threads = {}
            self.log(step="threads_no_access", channel=parent.get("name"), error=str(e))
        try:
            threads.update({t["id"]: t for t in self._active_threads(parent)})
        except NoAccess as e:
            self.log(step="threads_no_access", channel=parent.get("name"), error=str(e))
        kept = [t for t in threads.values() if self._thread_in_range(t)]
        for t in sorted(kept, key=lambda t: int(t["id"])):
            self.add_message_channel(t, parent)
        self.log(step="threads_listed", channel=parent.get("name"), found=len(threads), in_range=len(kept))

    def add_channel(self, ch: dict, with_threads: bool = True) -> None:
        typ = ch.get("type")
        if typ in MESSAGE_PARENTS:
            self.add_message_channel(ch)
            if with_threads:
                self.add_threads_of(ch)
        elif typ in FORUM_TYPES:
            self.add_threads_of(ch)
        elif typ in THREAD_TYPES:
            parent = None
            if ch.get("parent_id"):
                try:
                    parent = api_get(f"{API}/channels/{ch['parent_id']}", self.token)
                except Exception:
                    parent = {"id": ch["parent_id"], "name": None}
            self.add_message_channel(ch, parent)
        else:
            self.skipped.append({"id": ch["id"], "name": ch.get("name"), "type": typ,
                                 "reason": "unsupported channel type"})

    def add_guild(self, guild_id: str) -> None:
        chans = api_get(f"{API}/guilds/{guild_id}/channels", self.token)
        wanted = [c for c in chans if c.get("type") in MESSAGE_PARENTS | FORUM_TYPES]
        wanted.sort(key=lambda c: (c.get("position") or 0, int(c["id"])))
        self.log(step="guild_channels", guild=guild_id, readable_types=len(wanted), total=len(chans))
        for c in wanted:
            c.setdefault("guild_id", guild_id)
            self.add_channel(c)

    def add_channel_id(self, cid: str) -> None:
        try:
            ch = api_get(f"{API}/channels/{cid}", self.token)
        except NoAccess as e:
            self.skipped.append({"id": cid, "name": None, "type": None, "reason": f"no access: {e}"})
            return
        self.add_channel(ch)


# ── Reading messages ─────────────────────────────────────────────────────────

def iter_range(channel_id: str, token: str, lo: datetime, hi: datetime, stats: dict):
    """Yield raw messages with lo <= timestamp <= hi, newest first.

    Starts at `before = snowflake(hi + 1ms)` so newer messages are never paged;
    any that slip through are still skipped. Stops at the first older message.
    """
    before = str(discord_api.snowflake_from_datetime(hi + timedelta(milliseconds=1)))
    while True:
        url = f"{API}/channels/{channel_id}/messages?limit={PAGE}&before={before}"
        page = api_get(url, token)
        stats["pages"] += 1
        if not page:
            return
        for m in page:
            ts = _parse_ts(m["timestamp"])
            if ts > hi:
                continue
            if ts < lo:
                return
            yield m
        if len(page) < PAGE:
            return
        before = page[-1]["id"]
        time.sleep(PAGE_DELAY)


def _links(text: str) -> list[str]:
    return [u.rstrip(".,;:!?。，；：！？") for u in _URL.findall(text or "")]


def _uniq(seq):
    seen, out = set(), []
    for x in seq:
        if x and x not in seen:
            seen.add(x)
            out.append(x)
    return out


def _embeds(raw: list) -> list[dict]:
    out = []
    for e in raw or []:
        if not isinstance(e, dict):
            continue
        item = {k: e.get(k) for k in ("type", "title", "description", "url") if e.get(k)}
        if (e.get("author") or {}).get("name"):
            item["author"] = e["author"]["name"]
        fields = [{"name": f.get("name"), "value": f.get("value")} for f in e.get("fields") or []]
        if fields:
            item["fields"] = fields
        for k in ("image", "thumbnail", "video"):
            if (e.get(k) or {}).get("url"):
                item[f"{k}_url"] = e[k]["url"]
        if (e.get("footer") or {}).get("text"):
            item["footer"] = e["footer"]["text"]
        if item:
            out.append(item)
    return out


def build_record(m: dict, ch: dict, parent: dict | None, guild_id: str | None) -> dict:
    a = m.get("author") or {}
    content = m.get("content") or ""
    embeds = _embeds(m.get("embeds"))
    raw_atts = list(m.get("attachments") or [])
    forwarded = []
    for snap in m.get("message_snapshots") or []:  # forwarded ("shared") messages
        sm = (snap or {}).get("message") or {}
        forwarded.append({"content": sm.get("content") or "", "embeds": _embeds(sm.get("embeds")),
                          "timestamp_utc": sm.get("timestamp")})
        raw_atts += [dict(x, forwarded=True) for x in sm.get("attachments") or []]
    links = _links(content)
    for e in embeds + [x for f in forwarded for x in f["embeds"]]:
        links += [e.get("url")] + _links(e.get("description") or "")
        links += [x for f in e.get("fields") or [] for x in _links(f.get("value") or "")]
    for f in forwarded:
        links += _links(f["content"])
    gid = guild_id or ch.get("guild_id") or "@me"
    ref = m.get("referenced_message") or {}
    rec = {
        "id": m["id"],
        "channel_id": ch["id"],
        "channel_name": ch.get("name"),
        "thread": ch.get("type") in THREAD_TYPES,
        "parent_channel_id": (parent or {}).get("id"),
        "parent_channel_name": (parent or {}).get("name"),
        "url": f"https://discord.com/channels/{gid}/{ch['id']}/{m['id']}",
        "author_id": a.get("id"),
        "author_name": a.get("global_name") or a.get("username"),
        "author_username": a.get("username"),
        "author_bot": bool(a.get("bot")),
        "timestamp_utc": m["timestamp"],
        "timestamp_et": to_et(m["timestamp"]),
        "edited_timestamp_utc": m.get("edited_timestamp"),
        "content": content,
        "embeds": embeds,
        "links": _uniq(links),
        "attachments": [
            {"filename": x.get("filename") or "file", "content_type": x.get("content_type"),
             "size": x.get("size"), "url": x.get("url"), **({"forwarded": True} if x.get("forwarded") else {})}
            for x in raw_atts if isinstance(x, dict)
        ],
    }
    if forwarded:
        rec["forwarded"] = forwarded
    if ref:
        rec["reply_to"] = {"id": ref.get("id"), "author_name": (ref.get("author") or {}).get("global_name")
                           or (ref.get("author") or {}).get("username"),
                           "content": (ref.get("content") or "")[:300]}
    if m.get("sticker_items"):
        rec["stickers"] = [s.get("name") for s in m["sticker_items"]]
    return rec


# ── Summary ──────────────────────────────────────────────────────────────────

def _quote(text: str) -> str:
    return "\n".join("> " + x if x else ">" for x in text.splitlines())


def _where(rec: dict) -> str:
    if rec["thread"]:
        return f"#{rec.get('parent_channel_name') or rec.get('parent_channel_id')} › {rec['channel_name']}"
    return f"#{rec['channel_name']}"


def render_summary(manifest: dict) -> str:
    p, s = manifest["params"], manifest["stats"]
    lines = [
        f"# Discord history {p['from_date']} → {p['to_date']} (US Eastern)",
        "",
        f"- Window (UTC): {p['window_utc'][0]} → {p['window_utc'][1]}",
        f"- Guild: {p.get('guild_id') or '—'} · Channels requested: {', '.join(p.get('channel_ids') or []) or '—'}",
        f"- Author filter: {p.get('author_id') or 'everyone'}",
        f"- Channels/threads read: {s['channels_read']} · with messages: {s['channels_with_messages']}"
        f" · no access: {s['channels_no_access']} · failed: {s['channels_failed']}",
        f"- Messages: {s['messages']} · Attachments: {s['attachments']} (failed {s['attachments_failed']})",
        f"- Exported: {manifest['exported_at_et']}",
        "",
    ]
    by_ch: dict[str, list] = {}
    for r in manifest["messages"]:
        by_ch.setdefault(r["channel_id"], []).append(r)
    order = sorted(by_ch.values(), key=lambda rs: (rs[0].get("parent_channel_name") or rs[0]["channel_name"] or "",
                                                     rs[0]["thread"], rs[0]["timestamp_utc"]))
    for rs in order:
        rs.sort(key=lambda r: r["timestamp_utc"])
        lines += ["---", "", f"## {_where(rs[0])}  ({len(rs)} messages)", "",
                  f"`{rs[0]['channel_id']}`", ""]
        for r in rs:
            lines.append(f"### {r['timestamp_et']} — {r['author_name']} (`{r['author_id']}`)")
            lines.append(f"[{_where(r)}]({r['url']})")
            lines.append("")
            if r.get("reply_to"):
                lines += [f"> ↪ replying to {r['reply_to']['author_name']}: {r['reply_to']['content'][:120]}", ""]
            if r["content"]:
                lines += [r["content"], ""]
            for f in r.get("forwarded") or []:
                lines += ["**Forwarded:**", "", _quote(f["content"]) if f["content"] else "> (no text)", ""]
            for e in r["embeds"] + [x for f in r.get("forwarded") or [] for x in f["embeds"]]:
                head = " · ".join(x for x in (e.get("title"), e.get("url")) if x)
                body = "\n".join(x for x in (head and f"**{head}**", e.get("description"),
                                             *[f"{f['name']}: {f['value']}" for f in e.get("fields") or []]) if x)
                if body:
                    lines += [_quote(body), ""]
            if r["links"]:
                lines += ["Links:"] + [f"- {u}" for u in r["links"]] + [""]
            if r["attachments"]:
                lines.append("Attachments:")
                for x in r["attachments"]:
                    where = f"[{x['path']}]({urllib.parse.quote(x['path'])})" if x.get("path") else \
                        f"not downloaded ({x.get('error', 'unknown')})"
                    lines.append(f"- {x['filename']} — {x.get('content_type') or '?'}, {x.get('size') or '?'} B — {where}")
                lines.append("")
    if not manifest["messages"]:
        lines += ["_No messages matched._", ""]
    return "\n".join(lines).rstrip() + "\n"


def _saved_sizes(manifest_path: Path) -> dict[str, int]:
    """{relative path: size on disk} recorded by a previous run in this folder."""
    try:
        prev = json.loads(manifest_path.read_text(encoding="utf-8"))
        return {a["path"]: a["local_size"] for r in prev["messages"] for a in r["attachments"]
                if a.get("path") and a.get("local_size")}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


# ── Main ─────────────────────────────────────────────────────────────────────

def _log(**kw) -> None:
    print(json.dumps(kw, ensure_ascii=False), file=sys.stderr, flush=True)


def export_history(token: str, out_dir: str, day_from: date, day_to: date, *,
                   guild_id: str | None = None, channel_ids: list[str] | None = None,
                   author_id: str | None = None, download: bool = True, log=_log) -> dict:
    if not guild_id and not channel_ids:
        raise ValueError("pass --guild-id and/or --channel-id")
    lo, hi = et_day_bounds(day_from, day_to)
    out = Path(out_dir)
    (out / "attachments").mkdir(parents=True, exist_ok=True)
    saved = _saved_sizes(out / "history_manifest.json")
    src = Sources(token, lo, hi, log)
    if guild_id:
        src.add_guild(guild_id)
    for cid in channel_ids or []:
        src.add_channel_id(cid)

    stats = {"channels_read": 0, "channels_with_messages": 0, "channels_no_access": len(src.skipped),
             "channels_failed": 0, "threads_read": 0, "messages": 0, "messages_scanned": 0,
             "attachments": 0, "attachments_downloaded": 0, "attachments_skipped_existing": 0,
             "attachments_failed": 0, "pages": 0}
    channels: list[dict] = [dict(s, status="skipped") for s in src.skipped]
    records: list[dict] = []
    params = {
        "guild_id": guild_id, "channel_ids": channel_ids or [], "author_id": author_id,
        "from_date": day_from.isoformat(), "to_date": day_to.isoformat(), "timezone": "America/New_York",
        "window_utc": [lo.isoformat(), hi.isoformat()], "download_attachments": download,
    }

    saved_at = None

    def checkpoint() -> None:
        """The manifest holds every message so far; rewriting it after every channel gets slower
        and slower, so at most every CHECKPOINT_SECONDS."""
        nonlocal saved_at
        if saved_at is None or time.monotonic() - saved_at >= CHECKPOINT_SECONDS:
            write_manifest(False)
            saved_at = time.monotonic()

    def write_manifest(final: bool) -> dict:
        m = {"params": params, "complete": final, "stats": stats,
             "exported_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "exported_at_et": to_et(datetime.now(timezone.utc).isoformat()),
             "channels": channels, "messages": sorted(records, key=lambda r: r["timestamp_utc"])}
        tmp = out / "history_manifest.json.tmp"
        tmp.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(out / "history_manifest.json")
        return m

    for n, item in enumerate(src.items.values(), 1):
        ch, parent = item["channel"], item["parent"]
        is_thread = ch.get("type") in THREAD_TYPES
        info = {"id": ch["id"], "name": ch.get("name"), "type": ch.get("type"),
                "parent_id": (parent or {}).get("id"), "parent_name": (parent or {}).get("name")}
        found = 0
        try:
            for m in iter_range(ch["id"], token, lo, hi, stats):
                stats["messages_scanned"] += 1
                if author_id and (m.get("author") or {}).get("id") != str(author_id):
                    continue
                rec = build_record(m, ch, parent, guild_id)
                for i, att in enumerate(rec["attachments"]):
                    stats["attachments"] += 1
                    rel = f"attachments/{ch['id']}/{rec['id']}_{i}_{safe_name(att['filename'], 120)}"
                    if not download:
                        att["error"] = "download disabled"
                        continue
                    if not att.get("url"):
                        att["error"] = "no url"
                        stats["attachments_failed"] += 1
                        continue
                    (out / rel).parent.mkdir(parents=True, exist_ok=True)
                    try:
                        res = forum_export._download(att["url"], out / rel, saved.get(rel) or att.get("size"))
                        att["path"] = rel
                        att["local_size"] = (out / rel).stat().st_size
                        stats["attachments_skipped_existing" if res == "skipped" else "attachments_downloaded"] += 1
                    except Exception as e:
                        att["error"] = str(e)[:200]
                        stats["attachments_failed"] += 1
                records.append(rec)
                found += 1
            info["status"] = "ok"
        except NoAccess as e:
            info.update(status="no_access", error=str(e))
            stats["channels_no_access"] += 1
        except Exception as e:
            info.update(status="failed", error=str(e)[:300])
            stats["channels_failed"] += 1
        info["messages"] = found
        stats["channels_read"] += 1
        stats["threads_read"] += int(is_thread)
        stats["channels_with_messages"] += int(found > 0)
        stats["messages"] += found
        channels.append(info)
        log(step="channel_done", n=n, of=len(src.items), channel=_where({
            "thread": is_thread, "channel_name": ch.get("name"),
            "parent_channel_name": info["parent_name"], "parent_channel_id": info["parent_id"]}),
            messages=found, status=info["status"])
        checkpoint()

    manifest = write_manifest(True)
    (out / "summary.md").write_text(render_summary(manifest), encoding="utf-8")
    return manifest
