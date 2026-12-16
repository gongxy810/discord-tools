#!/usr/bin/env python3
"""
Build <export_dir>/curated_analysis/ from an `export-history` folder.

Read-only on the raw export: everything is written under curated_analysis/,
which is rebuilt on each run.

    python curate_export.py <export_dir> [--other-exports DIR ...]

The filters are keyword rules (below), plus curate.local.json next to this script:
the real channel, thread and service names, and a by-eye list of which images posted
in the chat channels are charts. That file stays on this PC (git ignores it); without
it those channels are treated like any other. Rerun after editing either.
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
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bundle_export import TOPICS, kind_of  # noqa: E402
from forum_export import safe_name  # noqa: E402

OUT_NAME = "curated_analysis"
MARKER = ".curated"
PART_LIMIT = 80 * 1024
NOV = "2026-11-01"

LOCAL_FILE = Path(__file__).resolve().with_name("curate.local.json")


def local_rules(path: Path | None = None) -> dict:
    path = path or LOCAL_FILE
    own = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    return {
        "export_title": "the export",
        "chatter_channels": [],     # their text is dropped, and their images too except reviewed_charts
        "reviewed_charts": [],      # "<message id>_<image index>"
        "analysis_channel": "",     # copied whole, unfiltered
        "report_threads": [],       # copied whole, unfiltered
        "service_label": "the data service",
        "service_text": "(?!)",     # regexes that name the data service: in messages / in code; (?!) = never
        "service_code": "(?!)",
        "service_slug": "",         # part of the dashboard file name
        "dashboard_note": "",
        **own,
    }


LOCAL = local_rules()
CHATTER_CHANNELS = set(LOCAL["chatter_channels"])
REPORT_THREADS = set(LOCAL["report_threads"])
ANALYSIS_CHANNEL = LOCAL["analysis_channel"]
ANALYSIS_DIR = "03_" + (re.sub(r"\W+", "_", ANALYSIS_CHANNEL) or "analysis_channel")
SERVICE_TEXT, SERVICE_CODE = LOCAL["service_text"], LOCAL["service_code"]
DASH_NAME = "_".join(filter(None, ("dashboard_gemini", LOCAL["service_slug"], "nov_onward")))
DOC_EXT = {".md", ".txt", ".pdf"}
CODE_EXT = {".html", ".py", ".pine", ".js", ".json"}

_CUSTOM = re.compile(r"<a?:\w+:\d+>")
_MENTION = re.compile(r"<(?:@[!&]?|#)\d+>")
_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿️‍⃣←-⇿]")
_PUNCT = re.compile(r"[\s\W_]+")
_REACTION = re.compile(r"^(?:哈+|呵+|嘿+|h+a*|2+3+|6+|啊+|嗯+|哦+|噢+|牛+(?:逼|批|啊)?|笑死(?:我)?(?:了)?|lol|lmao|ok+|okk|好的?|是的?|对(?:的|啊)?|确实|收到|谢谢?|草+|nb|gg|绷(?:不住了?)?)$", re.I)
_OFF_TOPIC = re.compile(
    r"买车|提车|新车|开车去|油车|电车|驾照|车险|房租|租房|房东|房价|装修|物业|"
    r"吃饭|午饭|晚饭|早饭|夜宵|外卖|火锅|烧烤|鸡翅|牛排|猪排|做饭|咖啡|奶茶|喝酒|"
    r"猫咪|狗子|宠物|健身|跑步|骑行|减肥|旅游|机票|酒店|电影|电视剧|打游戏|GTA|"
    r"优惠|折扣|coupon|promo ?code|券(?!商)|续费|会员费|订阅费|返利|红包|抽奖|白嫖会员", re.I)
_TRADING = re.compile(
    "|".join(f"(?:{rx.pattern})" for k, (_, rx) in TOPICS.items() if k != "indicators_code"), re.I)

DASH = {
    "tool_or_ui": re.compile(rf"gemini|{SERVICE_TEXT}|(?<![a-z])(?:stitch|dashboard|html|ui)(?![a-z])|看板|面板|网页|页面|前端|界面", re.I),
    "api_data": re.compile(r"接口|(?<![a-z])(?:api|live|websocket|ws|sse|json)(?![a-z])|数据源|拉取", re.I),
    "build_iteration": re.compile(r"提示词|(?<![a-z])(?:prompt|agent|codex|mcp|antigravity)(?![a-z])|代码|脚本|渲染|布局|配色|可视化", re.I),
}
_SNIPPET = re.compile(SERVICE_CODE + r"|/api/|wss?://|websocket|EventSource|fetch\(|gemini|heatmap|/v\d+/", re.I)
_SECRET = [
    re.compile(r"(?<![\w-])(?:mfa\.[\w-]{60,}|[MNO][\w-]{23,27}\.[\w-]{6}\.[\w-]{27,})"),
    re.compile(r"(?<![\w-])sk-[\w-]{20,}|AIza[\w-]{35}|GOCSPX-[\w-]{20,}|ya29\.[\w-]{20,}|gh[pousr]_[A-Za-z0-9]{36}"),
    re.compile(r"eyJ[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]{10,}"),
    re.compile(r"(?i)(api\.day\.app/)[A-Za-z0-9]{15,}"),
    re.compile(r"(?i)((?:api[_-]?key|secret|access[_-]?token|auth[_-]?token|token|password|authorization|cookie|密钥|秘钥)"
               r"[\"']?\s*[:=：]\s*[\"']?(?:bearer\s+)?)(?![$<{\[*])[A-Za-z0-9_\-.]{16,}"),
]


def redact(text: str, counter: Counter | None = None) -> str:
    for i, rx in enumerate(_SECRET):
        def sub(m):
            if counter is not None:
                counter["redactions"] += 1
            return (m.group(1) if i >= 3 else "") + "[REDACTED]"
        text = rx.sub(sub, text)
    return text


def clean_text(s: str) -> str:
    """Drop custom/unicode emoji and tidy spaces; keeps line breaks."""
    s = _EMOJI.sub("", _CUSTOM.sub("", s or ""))
    s = _MENTION.sub("@…", s)
    return "\n".join(line.rstrip() for line in s.splitlines()).strip()


def noise_reason(r: dict) -> str | None:
    """Why a message's text is noise: no_text | emoji_only | reaction | off_topic | None."""
    raw = _MENTION.sub("", r.get("content") or "")
    embeds = "".join((e.get("title") or "") + (e.get("description") or "") for e in r.get("embeds") or [])
    bare = _PUNCT.sub("", _EMOJI.sub("", _CUSTOM.sub("", raw)))
    if not bare and not embeds and not r.get("forwarded"):
        return "emoji_only" if raw.strip() else "no_text"
    if _REACTION.match(bare):
        return "reaction"
    text = raw + embeds
    plain = re.sub(r"https?://\S+", " ", text)
    # data-API / tool-building talk counts as on topic even when it mentions fees
    if _OFF_TOPIC.search(text) and not (_TRADING.search(plain) or DASH["api_data"].search(plain)):
        return "off_topic"
    return None


def body(r: dict) -> str:
    """Full readable text of a message (content, forwarded, embeds), emoji removed."""
    parts = [r.get("content") or ""]
    parts += ["[forwarded] " + f["content"] for f in r.get("forwarded") or [] if f.get("content")]
    for e in r.get("embeds") or []:
        t = "\n".join(x for x in (e.get("title"), e.get("description"), e.get("url")) if x)
        if t:
            parts.append("[embed] " + t)
    return clean_text("\n".join(p for p in parts if p))


@lru_cache(maxsize=None)
def _parse_ts(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def ts(r: dict) -> datetime:
    return _parse_ts(r["timestamp_utc"])         # the same messages are compared many times


def day(r: dict) -> str:
    return r["timestamp_et"][:10]


def where(r: dict) -> str:
    p = r.get("parent_channel_name")
    return f"#{p} › {r['channel_name']}" if r.get("thread") and p else f"#{r['channel_name']}"


def indent(text: str) -> str:
    return text.replace("\n", "\n    ")


def pack(blocks: list[str], limit: int = PART_LIMIT) -> list[list[str]]:
    """Group blocks into parts under *limit* bytes; a block is never cut."""
    parts, cur, size = [], [], 0
    for b in blocks:
        n = len(b.encode("utf-8")) + 1
        if cur and size + n > limit:
            parts.append(cur)
            cur, size = [], 0
        cur.append(b)
        size += n
    if cur:
        parts.append(cur)
    return parts


class Writer:
    def __init__(self, root: Path):
        self.root, self.stats = root, Counter()

    def text(self, rel: str, s: str) -> None:
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(redact(s, self.stats), encoding="utf-8", newline="\n")

    def json(self, rel: str, data) -> None:
        self.text(rel, json.dumps(data, ensure_ascii=False, indent=2))

    def parts(self, rel_pattern: str, title: str, blocks: list[str], intro: str = "") -> list[str]:
        names = []
        chunks = pack(blocks) or [[]]
        for i, c in enumerate(chunks, 1):
            name = rel_pattern.format(i)
            self.text(name, f"# {title} (part {i} of {len(chunks)})\n\n{intro}" + "\n".join(c) + "\n")
            names.append(name)
        return names


def link(from_dir: Path, target: Path, label: str) -> str:
    import os
    return f"[{label}]({quote(Path(os.path.relpath(target, from_dir)).as_posix())})"


def copy_attachment(src: Path, dest_dir: Path, r: dict, i: int, filename: str) -> Path:
    stem, ext = Path(filename).stem, Path(filename).suffix
    dest = dest_dir / f"{day(r)}_{r['id']}_{i}_{safe_name(stem, 50)}{ext}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
    return dest


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def message_block(r: dict, extra: list[str] | None = None) -> str:
    L = [f"### {r['timestamp_et']} — {where(r)}", f"<{r['url']}>", ""]
    if r.get("reply_to"):
        L += [f"> ↪ {r['reply_to']['author_name']}: {clean_text(r['reply_to']['content'])}", ""]
    if body(r):
        L += [body(r), ""]
    L += extra or []
    return "\n".join(L)


# ── image context "scenes" ───────────────────────────────────────────────────

def scenes(images: list[dict], channel_msgs: list[dict], window=timedelta(minutes=10),
           max_span=timedelta(minutes=45), max_images=20) -> list[tuple[list[dict], list[dict]]]:
    """[(image messages, every channel message within ±window of them)] for one channel."""
    groups: list[list[dict]] = []
    for r in images:
        g = groups[-1] if groups else None
        if g and ts(r) - ts(g[-1]) <= window and ts(r) - ts(g[0]) <= max_span and len(g) < max_images:
            g.append(r)
        else:
            groups.append([r])
    out, start = [], 0
    for g in groups:
        ctx = []
        lo, hi = ts(g[0]) - window, ts(g[-1]) + window
        while start < len(channel_msgs) and ts(channel_msgs[start]) < lo - max_span:
            start += 1
        for m in channel_msgs[start:]:
            t = ts(m)
            if t > hi:
                break
            if any(abs(t - ts(x)) <= window for x in g):
                ctx.append(m)
        out.append((g, ctx))
    return out


def scene_block(group, ctx, chart_files: dict, export: Path, md_dir: Path) -> str:
    ids = {r["id"] for r in group}
    first = group[0]
    L = [f"## {first['timestamp_et']} — {where(first)} ({sum(len(chart_files[r['id']]) for r in group)} image(s))", ""]
    for m in ctx:
        is_img = m["id"] in ids
        text = body(m)
        if not is_img and (not text or noise_reason(m)):
            continue
        L.append(f"- `{m['timestamp_et'][5:19]}`" + (f" {indent(text)}" if text else ""))
        if m.get("reply_to"):
            L.append(f"    ↪ replying to {m['reply_to']['author_name']}: {indent(clean_text(m['reply_to']['content']))}")
        if is_img:
            for _, a in chart_files[m["id"]]:
                p = export / a["path"]
                L.append(f"    📷 `{p.resolve()}` {link(md_dir, p, 'open')}")
            L.append(f"    message: <{m['url']}>")
    L.append("")
    return "\n".join(L)


# ── build ────────────────────────────────────────────────────────────────────

def build(export: Path, other_exports: list[Path] = ()) -> dict:
    export = export.resolve()
    m = json.loads((export / "history_manifest.json").read_text(encoding="utf-8"))
    msgs = sorted(m["messages"], key=lambda r: (r["timestamp_utc"], int(r["id"])))
    out = export / OUT_NAME
    if out.exists():
        if not (out / MARKER).exists():
            raise SystemExit(f"{out} exists and was not made by this script; move it away first")
        linked = out / "01_prompts_and_research_reports" / "linked_docs"
        saved = export / ".linked_docs_keep"
        if linked.is_dir():  # downloads made by fetch_linked_docs.py survive a rebuild
            linked.rename(saved)
        shutil.rmtree(out)
    out.mkdir()
    saved = export / ".linked_docs_keep"
    if saved.is_dir():
        (out / "01_prompts_and_research_reports").mkdir()
        saved.rename(out / "01_prompts_and_research_reports" / "linked_docs")
    (out / MARKER).write_text("generated by curate_export.py\n", encoding="utf-8")
    w = Writer(out)
    stats: dict = {"messages_in_export": len(msgs)}
    by_ch = defaultdict(list)
    for r in msgs:
        by_ch[r["channel_id"]].append(r)

    atts = [(r, i, a) for r in msgs for i, a in enumerate(r["attachments"]) if a.get("path")]

    # ── 01 prompts and research reports ──────────────────────────────────────
    d1 = out / "01_prompts_and_research_reports"
    docs, seen = [], {}
    for r, i, a in atts:
        ext = Path(a["filename"]).suffix.lower()
        if ext not in DOC_EXT | CODE_EXT and r["channel_name"] not in REPORT_THREADS:
            continue
        src = export / a["path"]
        dest = copy_attachment(src, d1 / ("files" if ext not in CODE_EXT else "related_code"), r, i, a["filename"])
        h = sha(dest)
        docs.append({"timestamp_et": r["timestamp_et"], "channel": where(r), "filename": a["filename"],
                     "kind": "code" if ext in CODE_EXT else "document", "copied_to": dest.relative_to(out).as_posix(),
                     "original_path": a["path"], "bytes": dest.stat().st_size, "sha256": h,
                     "same_content_as": seen.get(h), "message_url": r["url"], "note": clean_text(r["content"])})
        seen.setdefault(h, dest.relative_to(out).as_posix())
    rec_dir = export / "recovered_deleted"
    recovered = sorted(rec_dir.glob("*")) if rec_dir.is_dir() else []
    for p in recovered:
        dest = d1 / "files" / f"recovered_{p.name}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, dest)
        docs.append({"timestamp_et": "deleted on Discord", "channel": "recovered_deleted", "filename": p.name,
                     "kind": "document", "copied_to": dest.relative_to(out).as_posix(),
                     "original_path": f"recovered_deleted/{p.name}", "bytes": p.stat().st_size, "sha256": sha(p),
                     "same_content_as": None, "message_url": None, "note": ""})

    thread_msgs = [r for r in msgs if r["channel_name"] in REPORT_THREADS]
    share = re.compile(r"docs\.google\.com|gemini\.google\.com/share|share\.gemini\.google|g\.co/gemini")
    long_msgs = [r for r in msgs if r["channel_name"] not in REPORT_THREADS | CHATTER_CHANNELS | {ANALYSIS_CHANNEL}
                 and (len(r["content"]) >= 300 or share.search(r["content"]))]
    ext_links = sorted({u.split("](")[0] for r in msgs for u in r["links"] if share.search(u)})

    idx = ["# Prompts and research reports", "",
           f"- Files copied: {len(docs)} (all .md / .txt / .pdf, related code, recovered files)",
           f"- Messages in the two prompt/report threads (all kept, unfiltered): {len(thread_msgs)}",
           f"- Long posts and report-link posts from other channels: {len(long_msgs)}",
           f"- `#{ANALYSIS_CHANNEL}` posts are in [{ANALYSIS_DIR}](../{ANALYSIS_DIR}/index.md); "
           "its daily `gex-*.md` reports are also copied here.", "",
           "## Google Docs / Gemini share links (links only, contents NOT downloaded)", ""]
    idx += [f"- {u}" for u in ext_links] or ["- none"]
    if (d1 / "linked_docs" / "index.md").is_file():
        idx[idx.index("## Google Docs / Gemini share links (links only, contents NOT downloaded)")] = (
            "## Google Docs / Gemini share links (downloads: [linked_docs/index.md](linked_docs/index.md))")
    idx += ["", "## Files", "", "| Time (ET) | Channel | File | Bytes | Same content as |", "|---|---|---|---|---|"]
    for x in docs:
        idx.append(f"| {x['timestamp_et'][:16]} | {x['channel'].replace('|', '｜')} | "
                   f"[{x['filename'].replace('|', '｜')}]({quote(x['copied_to'].split('/', 1)[1])}) | {x['bytes']:,} | "
                   f"{x['same_content_as'].split('/')[-1] if x['same_content_as'] else ''} |")
    w.text("01_prompts_and_research_reports/index.md", "\n".join(idx) + "\n")
    w.json("01_prompts_and_research_reports/index.json",
           {"files": docs, "external_report_links": ext_links})

    blocks = []
    for r in thread_msgs:
        blocks.append(message_block(r, [f"- attachment: {a['filename']}" for a in r["attachments"]] + [""]))
    blocks += [message_block(r) for r in long_msgs]
    done = set()
    for x in docs:
        name = x["filename"]
        if x["kind"] != "document" or not name.lower().endswith((".md", ".txt")) or x["sha256"] in done:
            continue
        done.add(x["sha256"])
        text = (out / x["copied_to"]).read_text(encoding="utf-8", errors="replace")
        if re.match(r"gex-\d{4}-\d\d-\d\d\.md$", name) or text.lstrip().startswith(("//", "@version")):
            continue  # daily GEX dumps and Pine sources stay as files only
        blocks.append(f"## FILE: {name} ({x['timestamp_et'][:16]}, {x['channel']})\n\n{text}\n")
    bundles = w.parts("01_prompts_and_research_reports/bundle_part{:02d}.md", "Prompts and reports bundle", blocks,
                      "Daily gex-*.md reports, Pine sources and PDFs are not inlined; see index.md.\n\n")
    stats["01"] = {"files": len(docs), "thread_messages": len(thread_msgs), "long_messages": len(long_msgs),
                   "external_report_links": len(ext_links), "bundle_parts": len(bundles)}

    # ── 02 message.txt ───────────────────────────────────────────────────────
    d2 = out / "02_message_txt_files"
    is_msg = re.compile(r"message.*\.txt$", re.I)
    rows, seen = [], {}
    for r, i, a in atts:
        if is_msg.search(a["filename"]):
            dest = copy_attachment(export / a["path"], d2, r, i, a["filename"])
            h = sha(dest)
            rows.append({"copied_to": dest.name, "original_path": a["path"], "channel": where(r),
                         "timestamp_et": r["timestamp_et"], "message_url": r["url"], "bytes": dest.stat().st_size,
                         "sha256": h, "same_content_as": seen.get(h),
                         "first_line": clean_text(dest.read_text(encoding="utf-8", errors="replace").lstrip()[:120]).split("\n")[0]})
            seen.setdefault(h, dest.name)
    for p in recovered:
        if is_msg.search(p.name):
            shutil.copy2(p, d2 / f"recovered_{p.name}")
    for base in other_exports:  # copies posted elsewhere that this export does not contain
        for p in sorted(Path(base).rglob("*")):
            if p.is_file() and is_msg.search(p.name) and OUT_NAME not in p.parts:
                digest = sha(p)
                if digest in seen:
                    continue
                dest = d2 / "from_other_exports" / f"{Path(base).name}_{safe_name(p.name, 60)}"
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, dest)
                seen[digest] = dest.name
                rows.append({"copied_to": f"from_other_exports/{dest.name}",
                             "original_path": str(p.resolve()), "channel": p.parent.parent.name + " (not in this export)",
                             "timestamp_et": "", "message_url": None, "bytes": p.stat().st_size,
                             "sha256": digest, "same_content_as": None, "first_line": ""})
    w.json("02_message_txt_files/manifest.json", rows)
    L = ["# All message.txt files", "", "| File | Channel | Time (ET) | Bytes | Same content as | First line |", "|---|---|---|---|---|---|"]
    L += [f"| [{x['copied_to']}]({quote(x['copied_to'])}) | {x['channel'].replace('|', '｜')} | {x['timestamp_et'][:16]} | "
          f"{x['bytes']:,} | {x['same_content_as'] or ''} | {x['first_line'][:70].replace('|', '｜')} |" for x in rows]
    w.text("02_message_txt_files/manifest.md", "\n".join(L) + "\n")
    stats["02"] = {"files": len(rows), "unique": len({x["sha256"] for x in rows}),
                   "from_other_exports": sum(x["copied_to"].startswith("from_other") for x in rows)}

    # ── 03 the analysis channel (unfiltered) ─────────────────────────────────
    d3 = out / ANALYSIS_DIR
    jm = [r for r in msgs if r["channel_name"] == ANALYSIS_CHANNEL]
    blocks, nfiles = [], 0
    for r in jm:
        extra = []
        for i, a in enumerate(r["attachments"]):
            if a.get("path"):
                dest = copy_attachment(export / a["path"], d3 / "files", r, i, a["filename"])
                nfiles += 1
                extra.append(f"- attachment: {link(d3, dest, a['filename'])}")
            else:
                extra.append(f"- attachment not downloaded: {a['filename']}")
        L = [f"### {r['timestamp_et']}", f"<{r['url']}>", ""]
        if r.get("reply_to"):
            L += [f"> ↪ {r['reply_to']['author_name']}: {r['reply_to']['content']}", ""]
        raw = "\n".join([r["content"]] + [f["content"] for f in r.get("forwarded") or []] +
                        [f"{e.get('title') or ''}\n{e.get('description') or ''}" for e in r["embeds"]]).strip()
        blocks.append("\n".join(L + ([raw, ""] if raw else []) + extra + [""]))
    parts = w.parts(ANALYSIS_DIR + "/messages_part{:02d}.md", f"#{ANALYSIS_CHANNEL}, oldest first", blocks)
    w.text(f"{ANALYSIS_DIR}/index.md", "\n".join(
        [f"# #{ANALYSIS_CHANNEL}", "", f"{len(jm)} messages, {nfiles} attached files, oldest first, nothing filtered.", ""]
        + [f"- [{Path(n).name}]({Path(n).name})" for n in parts]) + "\n")
    stats["03"] = {"messages": len(jm), "files": nfiles, "parts": len(parts)}

    # ── 04 charts with context ───────────────────────────────────────────────
    d4 = out / "04_charts_with_context"
    chart_files: dict[str, list] = defaultdict(list)
    dropped_images = 0
    reviewed = set(LOCAL["reviewed_charts"])
    for r, i, a in atts:
        if kind_of(a) != "image":
            continue
        if r["channel_name"] in CHATTER_CHANNELS and f"{r['id']}_{i}" not in reviewed:
            dropped_images += 1
            continue
        chart_files[r["id"]].append((i, a))
    all_scenes = []
    for chan in by_ch.values():
        imgs = [r for r in chan if r["id"] in chart_files]
        all_scenes += scenes(imgs, chan)
    all_scenes.sort(key=lambda s: s[0][0]["timestamp_utc"])
    intro = ("Each section lists the images posted close together, with every non-noise message of his in the same "
             "channel within ±10 minutes. 📷 marks where each image was posted.\n\n")
    stats["04"] = {"images": sum(map(len, chart_files.values())), "chatter_images_dropped": dropped_images}
    for key, sel, title in (
            ("oct07_to_oct31", lambda d: d < NOV, "Charts with context, Oct 7–31"),
            ("nov01_to_dec11", lambda d: d >= NOV, "Charts with context, Nov 1 – Dec 11")):
        chosen = [(g, c) for g, c in all_scenes if sel(day(g[0]))]
        names = w.parts(f"04_charts_with_context/charts_{key}_part{{:02d}}.md", title,
                        [scene_block(g, c, chart_files, export, d4) for g, c in chosen], intro)
        stats["04"][key] = {"images": sum(len(chart_files[r["id"]]) for g, _ in chosen for r in g),
                            "sections": len(chosen), "parts": len(names)}

    # ── 04 dashboard focus (Nov 1 onward) ────────────────────────────────────
    def tags(text: str) -> list[str]:
        return [k for k, rx in DASH.items() if rx.search(text)]

    pool = [r for r in msgs if day(r) >= NOV and r["channel_name"] not in CHATTER_CHANNELS | {ANALYSIS_CHANNEL}]
    hits = {}
    for r in pool:
        names = " ".join(a["filename"] for a in r["attachments"] if kind_of(a) != "image")
        t = tags(re.sub(rf"https?://(?!\S*(?:{SERVICE_CODE}|stitch|gemini))\S+", " ", r["content"]) + " " + names)
        if t and not noise_reason(r) or (t and names):
            hits[r["id"]] = t
    core_times = defaultdict(list)
    for r in pool:
        if "tool_or_ui" in hits.get(r["id"], []):
            core_times[r["channel_id"]].append(ts(r))
    near = timedelta(minutes=3)
    dash_imgs = {r["id"] for r in msgs if r["id"] in chart_files and day(r) >= NOV and
                 (r["id"] in hits or any(abs(ts(r) - t) <= near for t in core_times[r["channel_id"]]))}

    code_blocks, n_files, seen_h = [], 0, set()
    for r, i, a in atts:
        ext = Path(a["filename"]).suffix.lower()
        if ext not in DOC_EXT | CODE_EXT or ext == ".pdf" or re.match(r"gex-\d", a["filename"]):
            continue
        p = export / a["path"]
        text = p.read_text(encoding="utf-8", errors="replace")
        lines = [f"L{n}: {ln.strip()[:220]}" for n, ln in enumerate(text.splitlines(), 1) if _SNIPPET.search(ln)]
        relevant = any(re.search(rf"{SERVICE_CODE}|{SERVICE_TEXT}|dashboard|看板|面板", x, re.I) for x in (text,))
        if not relevant or (digest := sha(p)) in seen_h:
            continue
        seen_h.add(digest)
        early = day(r) < NOV
        n_files += not early
        head = (f"### {a['filename']} — {r['timestamp_et'][:16]} — {where(r)}"
                + (" (pre-November background, not counted)" if early else ""))
        block = [head, f"{link(d4, p, 'full file')} · {len(text):,} chars · <{r['url']}>", ""]
        if lines:
            block += [f"API / data / rendering lines ({min(len(lines), 25)} of {len(lines)} matching):", "```text"]
            block += lines[:25] + ["```", ""]
        code_blocks.append("\n".join(block))

    msg_blocks = []
    for r in pool:
        if r["id"] not in hits and r["id"] not in dash_imgs:
            continue
        L = [f"### {r['timestamp_et']} — {where(r)}" + (f" `{', '.join(hits[r['id']])}`" if r["id"] in hits else " `image near tool/UI talk`")]
        if r.get("reply_to"):
            L.append(f"> ↪ {r['reply_to']['author_name']}: {clean_text(r['reply_to']['content'])}")
        if body(r):
            L.append(body(r))
        for a in r["attachments"]:
            if not a.get("path") or (kind_of(a) == "image" and r["id"] not in dash_imgs):
                continue
            p = export / a["path"]
            L.append(f"- {'📷' if kind_of(a) == 'image' else '📄'} `{p.resolve()}` {link(d4, p, 'open')}")
        if r["id"] in dash_imgs:
            around = [x for x in by_ch[r["channel_id"]] if x["id"] != r["id"] and abs(ts(x) - ts(r)) <= timedelta(minutes=10)
                      and body(x) and not noise_reason(x)]
            if around:
                L.append("- context ±10 min:")
                L += [f"    - `{x['timestamp_et'][11:19]}` {indent(body(x))}" for x in around]
        L += [f"<{r['url']}>", ""]
        msg_blocks.append("\n".join(L))

    tag_count = Counter(t for v in hits.values() for t in v)
    n_imgs = sum(len(chart_files[i]) for i in dash_imgs)
    direct = sum(1 for r in pool if re.search(rf"gemini|{SERVICE_TEXT}", r["content"], re.I))
    header = [
        f"Selected by keyword from 2026-11-01 on (all channels except #{ANALYSIS_CHANNEL} bot reports and chatter). "
        "It is a first sort: expect some unrelated model or tool talk.", "",
        *([LOCAL["dashboard_note"], ""] if LOCAL["dashboard_note"] else []),
        f"- Matching messages: {len(hits)} (tool/UI {tag_count['tool_or_ui']}, API/data {tag_count['api_data']}, "
        f"build/iteration {tag_count['build_iteration']}; a message can have several)",
        f"- Of those, naming Gemini or {LOCAL['service_label']} directly: {direct}",
        f"- Related screenshots: {n_imgs}", f"- Related code / prompt / report files: {n_files}", "",
        "Read order: the files section (specs and code), then the timeline.", "",
    ]
    names = w.parts("04_charts_with_context/dashboard_files_{:02d}.tmp", "x",
                    ["## Files: specs, prompts, code\n"] + code_blocks + ["## Timeline\n"] + msg_blocks)
    chunks = []
    for n in names:  # rename to the requested file names
        p = out / n
        chunks.append(p.read_text(encoding="utf-8").split("\n", 2)[2])
        p.unlink()
    base = "04_charts_with_context/" + DASH_NAME
    dash_names = [base + (".md" if i == 0 else f"_part{i + 1}.md") for i in range(len(chunks))]
    for i, (name, chunk) in enumerate(zip(dash_names, chunks)):
        nav = " · ".join(f"[part {j + 1}]({Path(n).name})" for j, n in enumerate(dash_names))
        w.text(name, f"# Dashboard building with Gemini and the {LOCAL['service_label']} API, Nov 1 – Dec 11 (part {i + 1} of {len(chunks)})\n\n"
               + nav + "\n\n" + ("\n".join(header) if i == 0 else "") + "\n" + chunk)
    stats["04"]["dashboard"] = {"messages": len(hits), "direct_gemini_or_service": direct, "images": n_imgs,
                                "files": n_files, "parts": len(chunks), "tags": dict(tag_count)}

    # ── 05 the rest of the cleaned trading text ──────────────────────────────
    dropped = Counter()
    kept = []
    for r in msgs:
        if r["channel_name"] in CHATTER_CHANNELS:
            dropped["chatter_channel"] += 1
            continue
        if r["channel_name"] == ANALYSIS_CHANNEL or r["channel_name"] in REPORT_THREADS:
            continue
        reason = noise_reason(r)
        if reason:
            dropped[reason] += 1
        elif body(r):
            kept.append(r)
    nparts = 0
    for month in sorted({day(r)[:7] for r in kept}):
        blocks, last = [], None
        for r in (x for x in kept if day(x)[:7] == month):
            head = (day(r), where(r))
            line = f"- `{r['timestamp_et'][11:19]}` {indent(body(r))}"
            if r.get("reply_to"):
                line += f"\n    ↪ {r['reply_to']['author_name']}: {indent(clean_text(r['reply_to']['content']))}"
            if head != last:
                line = f"\n## {head[0]} — {head[1]}\n\n" + line
                last = head
            blocks.append(line)
        nparts += len(w.parts(f"05_clean_trading_messages/{month}_part{{:02d}}.md", f"Cleaned messages {month}", blocks,
                              "Emoji-only, reactions, off-topic (keyword list) and chatter channels removed.\n\n"))
    stats["05"] = {"messages": len(kept), "parts": nparts}
    stats["dropped_messages"] = dict(dropped)
    stats["redactions"] = w.stats["redactions"]

    w.json("stats.json", stats)
    w.text("README.md", "\n".join([
        f"# Curated analysis of {LOCAL['export_title']}", "",
        "Built by `curate_export.py`; the raw export next to this folder is untouched.", "",
        "- `01_prompts_and_research_reports/` — start at index.md",
        "- `02_message_txt_files/` — every message.txt, with manifest.md",
        f"- `{ANALYSIS_DIR}/` — the whole channel, unfiltered",
        f"- `04_charts_with_context/` — charts with ±10 min context; {DASH_NAME}*.md",
        "- `05_clean_trading_messages/` — the remaining trading text after filtering", "",
        "Filtering is rule-based: some casual talk remains and a few relevant short lines may be gone. "
        "Check the raw export when something seems missing.", "",
        "```json", json.dumps(stats, ensure_ascii=False, indent=2), "```"]) + "\n")
    return stats


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("export_dir", type=Path)
    p.add_argument("--other-exports", nargs="*", type=Path, default=[],
                   help="older export folders to search for message.txt files missing from this one")
    a = p.parse_args()
    print(json.dumps(build(a.export_dir, a.other_exports), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
