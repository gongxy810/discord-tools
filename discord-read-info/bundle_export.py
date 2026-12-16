#!/usr/bin/env python3
"""
Turn an `export-history` folder into an analysis-ready bundle (offline, rerunnable).

    python bundle_export.py <export_dir> [--recover <forum_export_dir> FILE ...]

Writes into <export_dir>:
    image_catalog.json / .md     every downloaded image + time, place, text, context, links
    files_and_links.json / .md   every non-image file and every URL
    by_channel.md                messages per channel / thread
    topics/<topic>.md            messages per topic (keyword rules, see TOPICS)
    recovered_deleted/           files copied from an older forum export
    bundle_stats.json            counts

Topics are assigned by keyword rules, not by reading the charts. A message with
no keyword of its own takes the topic of the text it replies to ("reply"), else
that of the same author's nearest keyword-matched message in that channel within
2 minutes, or 10 if it carries an image ("inherited"), else the channel's usual
topic ("channel"), else "other".
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forum_export import to_et  # noqa: E402
from history_export import _snowflake_time, _where  # noqa: E402

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".heic", ".avif"}
VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v"}
NEAR = timedelta(minutes=10)        # context window, and topic inheritance for images
NEAR_TEXT = timedelta(minutes=2)    # topic inheritance for text-only messages
_NOISE = re.compile(r"<a?:\w+:\d+>|<[@#][!&]?\d+>|https?://\S+")


def _rx(words: str, cjk: str) -> re.Pattern:
    return re.compile(rf"(?<![a-z])(?:{words})(?![a-z])|{cjk}", re.I)


# Ordered: ties go to the earlier topic.
TOPICS = {
    "post_trade_review": ("Post-trade reviews / 复盘", _rx(
        r"reviews?|recap|p&l|pnl", r"复盘|回顾|总结|盈亏|赚了|亏了|亏损|战绩|交割单")),
    "gex_market_maker": ("GEX / market-maker heatmaps", _rx(
        r"gex|dex|gamma|vanna|charm|heat ?maps?|dealers?|mm|(?:call|put) ?walls?|0g|zero ?gamma|trinity|king ?node|nodes?",
        r"伽马|做市商|热力图|正伽|负伽|期权墙|翻转点")),
    "indicators_code": ("Indicators / code / AI tools", _rx(
        r"pine|indicators?|scripts?|python|code|codex|prompts?|api|mcp|claude|gpt|gemini|backtests?|tradingview|github",
        r"指标|脚本|代码|回测|提示词|模型|蒸馏")),
    "trade_setups": ("Trade setups / entries & levels", _rx(
        r"entry|setup|long|short|calls?|puts?|stop|tp|sl|ema\d*|vwap|orb|fvg|breakout|[cp]\d{4}|\d{4}[cp]",
        r"入场|进场|开仓|平仓|止损|止盈|做多|做空|支撑|压力|阻力|突破|回踩|背离|看涨|看跌|反弹|点位|上穿|下穿")),
    "market_commentary": ("Market commentary / price view", _rx(
        r"nq|es|ym|rty|spx|spy|qqq|iwm|vix|smt|tsla|nvda|amd|mu|aapl|msft|amzn|meta|googl?|pltr|mstr|coin",
        r"开盘|收盘|尾盘|盘前|盘后|夜盘|大盘|指数|个股|波动|区间|高点|低点|趋势|震荡|流动性|多头|空头|上涨|下跌|暴跌|拉升|目标|新高|新低|期货")),
}
OTHER = "other"
CHANNEL_HINTS = [
    (re.compile(r"复盘"), "post_trade_review"),
    (re.compile(r"heatmap|gex|期权结构|期权深度", re.I), "gex_market_maker"),
    (re.compile(r"api|mcp|prompt|指标|bot", re.I), "indicators_code"),
]


def kind_of(a: dict) -> str:
    ext = Path(a["filename"]).suffix.lower()
    ct = (a.get("content_type") or "").lower()
    if ct.startswith("image/") or ext in IMAGE_EXT:
        return "image"
    if ct.startswith("video/") or ext in VIDEO_EXT:
        return "video"
    return "file"


def full_text(r: dict) -> str:
    parts = [r["content"]] + [f["content"] for f in r.get("forwarded") or []]
    for e in all_embeds(r):
        parts += [e.get("title"), e.get("description")]
        parts += [f"{f['name']} {f['value']}" for f in e.get("fields") or []]
    return "\n".join(p for p in parts if p)


def all_embeds(r: dict) -> list[dict]:
    return r["embeds"] + [e for f in r.get("forwarded") or [] for e in f["embeds"]]


def _best_topics(text: str) -> list[str]:
    text = _NOISE.sub(" ", text)
    score = {k: len({m.lower() for m in rx.findall(text)}) for k, (_, rx) in TOPICS.items()}
    return sorted((k for k in score if score[k]), key=lambda k: -score[k])


def classify(messages: list[dict]) -> dict[str, dict]:
    """{message id: {topic, also, basis}}"""
    out: dict[str, dict] = {}
    by_ch = defaultdict(list)
    for r in messages:
        by_ch[r["channel_id"]].append(r)
        hits = _best_topics(full_text(r) + " " + " ".join(
            a["filename"] for a in r["attachments"] if kind_of(a) != "image"))
        if hits:
            out[r["id"]] = {"topic": hits[0], "also": hits[1:], "basis": "keywords"}
    own = dict(out)
    for rs in by_ch.values():
        times = [datetime.fromisoformat(r["timestamp_utc"].replace("Z", "+00:00")) for r in rs]
        for i, r in enumerate(rs):
            if r["id"] in own:
                continue
            via = _best_topics((r.get("reply_to") or {}).get("content") or "")
            if via:
                out[r["id"]] = {"topic": via[0], "also": via[1:], "basis": "reply"}
                continue
            limit = NEAR if any(kind_of(a) == "image" for a in r["attachments"]) else NEAR_TEXT
            best = None
            for step in (-1, 1):
                j = i + step
                while 0 <= j < len(rs) and abs(times[j] - times[i]) <= limit:
                    if rs[j]["id"] in own:
                        gap = abs(times[j] - times[i])
                        if best is None or gap < best[0]:
                            best = (gap, own[rs[j]["id"]]["topic"])
                        break
                    j += step
            if best:
                out[r["id"]] = {"topic": best[1], "also": [], "basis": "inherited"}
                continue
            hint = next((t for rx, t in CHANNEL_HINTS if rx.search(r["channel_name"] or "")), None)
            out[r["id"]] = {"topic": hint or OTHER, "also": [], "basis": "channel" if hint else "none"}
    return out


def _one(s: str, n: int = 100000) -> str:
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _q(s: str) -> str:
    return "\n".join("> " + x for x in (s or "").splitlines())


def _md_link(path: str, up: str = "") -> str:
    return f"[{path}]({up}{quote(path)})"


def _render_message(r: dict, topic: dict | None, up: str = "") -> list[str]:
    tag = f" · {topic['topic']} ({topic['basis']})" if topic else ""
    L = [f"### {r['timestamp_et']} — [{_where(r)}]({r['url']}){tag}", ""]
    if r.get("reply_to"):
        L += [f"> ↪ {r['reply_to']['author_name']}: {_one(r['reply_to']['content'], 300)}", ""]
    if r["content"]:
        L += [r["content"], ""]
    for f in r.get("forwarded") or []:
        L += ["**Forwarded:**", _q(f["content"]), ""]
    for e in all_embeds(r):
        t = "\n".join(x for x in (e.get("title"), e.get("description"), e.get("url")) if x)
        if t:
            L += [_q(t), ""]
    for a in r["attachments"]:
        L.append(f"- {kind_of(a)}: " + (_md_link(a["path"], up) if a.get("path")
                                          else f"{a['filename']} (not downloaded: {a.get('error')})"))
    if r["attachments"]:
        L.append("")
    return L


def build(out: Path, recover_from: Path | None = None, recover: list[str] | None = None) -> dict:
    m = json.loads((out / "history_manifest.json").read_text(encoding="utf-8"))
    if not m.get("complete"):
        raise SystemExit("export is not complete yet; rerun export-history first")
    msgs = sorted(m["messages"], key=lambda r: (r["timestamp_utc"], int(r["id"])))
    topics = classify(msgs)
    by_ch = defaultdict(list)
    for r in msgs:
        by_ch[r["channel_id"]].append(r)

    def save(name: str, data) -> None:
        p = out / name
        p.parent.mkdir(exist_ok=True)
        p.write_text(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=2),
                     encoding="utf-8")

    # Images and other files
    images, files, failed = [], [], []
    for rs in by_ch.values():
        times = [datetime.fromisoformat(r["timestamp_utc"].replace("Z", "+00:00")) for r in rs]
        for i, r in enumerate(rs):
            near = [{"timestamp_et": rs[j]["timestamp_et"], "text": full_text(rs[j])}
                    for j in range(max(0, i - 3), min(len(rs), i + 4))
                    if j != i and abs(times[j] - times[i]) <= NEAR and full_text(rs[j])]
            for n, a in enumerate(r["attachments"]):
                kind = kind_of(a)
                rec = {"message_id": r["id"], "attachment_index": n, "kind": kind, "filename": a["filename"],
                       "timestamp_et": r["timestamp_et"], "timestamp_utc": r["timestamp_utc"],
                       "where": _where(r), "channel_id": r["channel_id"], "message_url": r["url"],
                       "content_type": a.get("content_type"),
                       "topic": topics[r["id"]]["topic"], "topic_basis": topics[r["id"]]["basis"]}
                if not a.get("path") or not (out / a["path"]).is_file():
                    failed.append({**rec, "error": a.get("error") or "file missing on disk"})
                    continue
                p = out / a["path"]
                rec.update(relative_path=a["path"], local_path=str(p.resolve()), bytes=p.stat().st_size,
                           sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
                           text=r["content"], reply_to=r.get("reply_to"), links=r["links"])
                if kind == "image":
                    rec.update(forwarded=r.get("forwarded") or [], embeds=r["embeds"],
                               nearby_messages_same_author=near)
                    images.append(rec)
                else:
                    files.append(rec)
    images.sort(key=lambda x: (x["timestamp_utc"], int(x["message_id"]), x["attachment_index"]))
    files.sort(key=lambda x: (x["timestamp_utc"], int(x["message_id"]), x["attachment_index"]))

    links: dict[str, dict] = {}
    for r in msgs:
        for u in r["links"]:
            host = (urlparse(u).hostname or "").lower()
            e = links.setdefault(u, {"url": u, "host": host, "discord_internal": bool(
                re.search(r"(^|\.)(discord\.com|discord\.gg|discordapp\.(com|net))$", host)), "mentions": []})
            e["mentions"].append({"timestamp_et": r["timestamp_et"], "where": _where(r), "message_url": r["url"],
                                  "topic": topics[r["id"]]["topic"], "text": _one(r["content"], 300)})

    # Files that were deleted on Discord but survive in an older export
    recovered = []
    if recover_from:
        fm = json.loads((recover_from / "export_manifest.json").read_text(encoding="utf-8"))
        (out / "recovered_deleted").mkdir(exist_ok=True)
        for name in recover or []:
            hits = [(t, a) for t in fm["threads"] for a in t["attachments"] if a["filename"] == name and a.get("path")]
            if not hits:
                raise SystemExit(f"{name} not found in {recover_from}")
            for t, a in hits:
                dest = out / "recovered_deleted" / (name if len(hits) == 1 else f"{a['message_id']}_{name}")
                shutil.copy2(recover_from / a["path"], dest)
                recovered.append({"filename": name, "relative_path": f"recovered_deleted/{dest.name}",
                                  "bytes": dest.stat().st_size, "message_id": a["message_id"],
                                  "timestamp_et": to_et(_snowflake_time(a["message_id"]).isoformat()),
                                  "where": f"#{fm['forum']['name']} › {t['title']}", "thread_url": t["url"]})

    # image_catalog
    save("image_catalog.json", {"params": m["params"], "count": len(images), "images": images})
    L = [f"# Image catalog ({len(images)} images)", "",
         "Nearby text = messages by the same exported author(s) in the same channel within 10 minutes. "
         "Topics come from keyword rules, not from looking at the image.", ""]
    for n, x in enumerate(images, 1):
        L += [f"## {n}. {x['timestamp_et']} — {x['where']}", "",
              f"- File: `{x['local_path']}` ([open]({quote(x['relative_path'])}))",
              f"- Message: {x['message_url']}", f"- Topic: {x['topic']} ({x['topic_basis']})"]
        if x["text"]:
            L.append(f"- Text: {_one(x['text'])}")
        for f in x["forwarded"]:
            L.append(f"- Forwarded: {_one(f['content'])}")
        if x["reply_to"]:
            L.append(f"- Replying to {x['reply_to']['author_name']}: {_one(x['reply_to']['content'], 300)}")
        for c in x["nearby_messages_same_author"]:
            L.append(f"- Nearby {c['timestamp_et'][11:19]}: {_one(c['text'], 300)}")
        for e in x["embeds"]:
            L.append("- Embed: " + _one(" · ".join(str(e[k]) for k in ("title", "description", "url") if e.get(k)), 500))
        L += [f"- Link: {u}" for u in x["links"]] + [""]
    save("image_catalog.md", "\n".join(L))

    # files_and_links
    save("files_and_links.json", {"files": files, "recovered_deleted": recovered, "failed_attachments": failed,
                                  "links": list(links.values())})
    L = ["# Files and links", ""]
    groups = defaultdict(list)
    for f in files:
        groups["video" if f["kind"] == "video" else (Path(f["filename"]).suffix.lower() or "(no extension)")].append(f)
    for g, fs in sorted(groups.items()):
        L += [f"## {g} ({len(fs)})", ""]
        for f in fs:
            L.append(f"- {f['timestamp_et']} · [{f['where']}]({f['message_url']}) · {_md_link(f['relative_path'])}"
                     f" · {f['bytes']:,} B" + (f" — {_one(f['text'], 160)}" if f["text"] else ""))
        L.append("")
    if recovered:
        L += [f"## Recovered files, deleted on Discord ({len(recovered)})", ""]
        L += [f"- {x['timestamp_et']} · {x['where']} · {_md_link(x['relative_path'])} · {x['bytes']:,} B" for x in recovered] + [""]
    if failed:
        L += [f"## Attachments not downloaded ({len(failed)})", ""]
        L += [f"- {x['timestamp_et']} · {x['message_url']} · {x['filename']} — {x['error']}" for x in failed] + [""]
    for title, internal in (("External links", False), ("Discord links", True)):
        sel = sorted((e for e in links.values() if e["discord_internal"] == internal), key=lambda e: e["host"])
        L += [f"## {title} ({len(sel)} unique)", ""]
        for e in sel:
            first = e["mentions"][0]
            L.append(f"- {e['url']} — {first['timestamp_et']}, [{first['where']}]({first['message_url']})"
                     + (f", ×{len(e['mentions'])}" if len(e["mentions"]) > 1 else ""))
        L.append("")
    save("files_and_links.md", "\n".join(L))

    # by_channel and topics
    L = ["# Messages by channel / thread", "", "| Channel | Messages | Images | Other files |", "|---|---|---|---|"]
    chans = sorted(by_ch.values(), key=lambda rs: -len(rs))
    for rs in chans:
        k = Counter(kind_of(a) == "image" for r in rs for a in r["attachments"])
        L.append(f"| {_where(rs[0]).replace('|', '｜')} | {len(rs)} | {k[True]} | {k[False]} |")
    for rs in chans:
        L += ["", f"## {_where(rs[0])} ({len(rs)})", ""]
        for r in rs:
            L += _render_message(r, topics[r["id"]])
    save("by_channel.md", "\n".join(L))

    tcount = Counter(t["topic"] for t in topics.values())
    index = ["# Topics", "", "Assigned by keyword rules; `reply` = from the replied-to text, `inherited` = from a neighbouring message, "
             "`channel` = taken from the channel name. Treat as a first sort, not a verdict.", "",
             "| Topic | Messages | Images | Other files |", "|---|---|---|---|"]
    for slug, title in [(k, v[0]) for k, v in TOPICS.items()] + [(OTHER, "Other / unclassified")]:
        rs = [r for r in msgs if topics[r["id"]]["topic"] == slug]
        k = Counter(kind_of(a) == "image" for r in rs for a in r["attachments"])
        index.append(f"| [{title}]({slug}.md) | {len(rs)} | {k[True]} | {k[False]} |")
        L = [f"# {title} ({len(rs)} messages)", ""]
        per = defaultdict(list)
        for r in rs:
            per[r["channel_id"]].append(r)
        for group in sorted(per.values(), key=lambda g: -len(g)):
            L += [f"## {_where(group[0])} ({len(group)})", ""]
            for r in group:
                L += _render_message(r, topics[r["id"]], up="../")
        save(f"topics/{slug}.md", "\n".join(L))
    save("topics/README.md", "\n".join(index) + "\n")

    s = m["stats"]
    stats = {
        "sources_scanned": s["channels_read"], "channels": s["channels_read"] - s["threads_read"],
        "threads": s["threads_read"], "sources_with_messages": s["channels_with_messages"],
        "sources_no_access": s["channels_no_access"], "sources_failed": s["channels_failed"],
        "messages_scanned": s["messages_scanned"], "messages": len(msgs),
        "attachments": s["attachments"], "images": len(images),
        "unique_images": len({x["sha256"] for x in images}),
        "videos": sum(f["kind"] == "video" for f in files), "other_files": sum(f["kind"] == "file" for f in files),
        "attachments_failed": len(failed), "recovered_deleted": len(recovered),
        "external_links": sum(not e["discord_internal"] for e in links.values()),
        "discord_links": sum(e["discord_internal"] for e in links.values()),
        "bytes": sum(x["bytes"] for x in images + files),
        "topics": dict(tcount), "topic_basis": dict(Counter(t["basis"] for t in topics.values())),
        "first_message_et": msgs[0]["timestamp_et"] if msgs else None,
        "last_message_et": msgs[-1]["timestamp_et"] if msgs else None,
    }
    save("bundle_stats.json", stats)
    return stats


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("export_dir", type=Path)
    p.add_argument("--recover", nargs="+", metavar=("FORUM_EXPORT", "FILE"),
                   help="copy these filenames out of an older export-forum folder")
    a = p.parse_args()
    rec = a.recover or []
    print(json.dumps(build(a.export_dir, Path(rec[0]) if rec else None, rec[1:]), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
