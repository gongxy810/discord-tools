#!/usr/bin/env python3
"""
Upload a forum export (from `cli.py export-forum`) to Google Drive.

  <parent or My Drive>/
    <forum> 归档 (<forum_id>)/
      00_<forum>总目录                 (Google Doc: summary + table of every post)
      Posts/
        001_<title>/
          001_<title>                  (Google Doc: metadata + every message)
          <attachment files…>

Re-runnable: every Drive id is saved to <export>/.drive_import_state.json after
each step. A rerun skips uploaded files, and only rewrites a Doc when its
content changed. If the state file is lost, items are found again by name.

Auth (pick one):
  OAuth desktop  --credentials client.json   [--token token.json]
                 env GOOGLE_OAUTH_CLIENT_SECRETS / GOOGLE_OAUTH_TOKEN
  Service acct   --service-account key.json  (env GOOGLE_APPLICATION_CREDENTIALS)
                 Service accounts have no My Drive quota: give --parent-id of a
                 folder inside a Shared Drive the account is a member of.

Defaults keep secrets outside the repo:
  %USERPROFILE%/.config/discord-cli/google/credentials.json
  %USERPROFILE%/.local/state/discord-cli/google_token.json

  pip install --user google-api-python-client google-auth-oauthlib
  python drive_import.py exported_forum --dry-run     # preview HTML, no Google login
  python drive_import.py exported_forum               # upload
"""

from __future__ import annotations

import argparse
import hashlib
import html
import io
import json
import mimetypes
import os
import re
import sys
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
from forum_export import to_et, safe_name  # noqa: E402

FOLDER = "application/vnd.google-apps.folder"
GDOC = "application/vnd.google-apps.document"
STATE_NAME = ".drive_import_state.json"
DEFAULT_CLIENT = Path.home() / ".config" / "discord-cli" / "google" / "credentials.json"
DEFAULT_TOKEN = Path.home() / ".local" / "state" / "discord-cli" / "google_token.json"
RESUMABLE_OVER = 5 * 1024 * 1024
TEXT_EXTS = {".md", ".txt", ".pine", ".py", ".js", ".ts", ".json", ".csv", ".log", ".yaml", ".yml", ".ini"}


# ── post.md parsing ──────────────────────────────────────────────────────────

_HEAD = re.compile(r"^## (Original post|Reply #(\d+)) — (.+) — (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d E[SD]T)$")
_ATT_LINK = re.compile(r"^- \[(.*)\]\((attachments/[^)]+)\)$")
_ATT_MISSING = re.compile(r"^- (.+) \(not downloaded: (.*)\)$")


def parse_post(md: str) -> list[dict]:
    """Split post.md into messages: {kind, author, time_et, body_lines, attachments}."""
    msgs: list[dict] = []
    cur: dict | None = None
    for line in md.splitlines():
        m = _HEAD.match(line)
        if m:
            cur = {"kind": "原帖" if m.group(1) == "Original post" else f"回复 #{m.group(2)}",
                   "author": m.group(3), "time_et": m.group(4), "lines": []}
            msgs.append(cur)
        elif cur is not None:
            cur["lines"].append(line)
    for msg in msgs:
        lines = msg.pop("lines")
        while lines and not lines[-1].strip():
            lines.pop()
        atts: list[dict] = []
        # The exporter writes "Attachments:" + list as the last block of a message.
        for i in range(len(lines) - 1, -1, -1):
            if lines[i] == "Attachments:":
                tail = lines[i + 1:]
                parsed = []
                for t in tail:
                    a = _ATT_LINK.match(t)
                    b = _ATT_MISSING.match(t)
                    if a:
                        parsed.append({"filename": a.group(1), "rel": urllib.parse.unquote(a.group(2))})
                    elif b:
                        parsed.append({"filename": b.group(1), "rel": None, "note": b.group(2)})
                    else:
                        parsed = None
                        break
                if parsed:
                    atts, lines = parsed, lines[:i]
                break
        while lines and not lines[0].strip():
            lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()
        msg["body"] = lines
        msg["attachments"] = atts
    return msgs


# ── HTML rendering (Drive converts it to a Google Doc) ───────────────────────

_URL = re.compile(r"(https?://[^\s<>\"'）)\]]+)")
_STYLE = ("<style>body{font-family:Arial,'Microsoft YaHei',sans-serif;font-size:11pt}"
          "td,th{border:1px solid #bbb;padding:4px;vertical-align:top}table{border-collapse:collapse}"
          "blockquote{color:#555;border-left:3px solid #ccc;margin-left:0;padding-left:8px}</style>")


def _linkify(text: str) -> str:
    out, pos = [], 0
    for m in _URL.finditer(text):
        out.append(html.escape(text[pos:m.start()]))
        u = m.group(1)
        out.append(f'<a href="{html.escape(u, quote=True)}">{html.escape(u)}</a>')
        pos = m.end()
    out.append(html.escape(text[pos:]))
    return "".join(out)


def _a(href: str | None, text: str) -> str:
    return f'<a href="{html.escape(href, quote=True)}">{html.escape(text)}</a>' if href else html.escape(text)


def _body_html(lines: list[str]) -> str:
    """Paragraphs separated by blank lines; '> ' runs become blockquotes."""
    blocks: list[tuple[str, list[str]]] = []
    for line in lines:
        kind = "q" if line.startswith(">") else "p"
        text = line[2:] if line.startswith("> ") else (line[1:] if kind == "q" else line)
        if not line.strip():
            blocks.append(("gap", []))
        elif blocks and blocks[-1][0] == kind:
            blocks[-1][1].append(text)
        else:
            blocks.append((kind, [text]))
    parts = []
    for kind, ls in blocks:
        if kind == "gap":
            continue
        inner = "<br>".join(_linkify(x) for x in ls)
        parts.append(f"<blockquote>{inner}</blockquote>" if kind == "q" else f"<p>{inner}</p>")
    return "\n".join(parts)


def render_post_html(entry: dict, forum_name: str, msgs: list[dict], files: dict) -> str:
    n = entry["index"]
    status = "已归档" if entry.get("archived") else "活跃"
    atts = entry.get("attachments") or []
    meta = [
        ("编号", f"{n:03d}"),
        ("标题", html.escape(entry["title"])),
        ("所属论坛", html.escape(forum_name)),
        ("Discord 原帖", _a(entry["url"], entry["url"])),
        ("发帖作者", html.escape(entry.get("author") or "未知")),
        ("发布时间", f"{html.escape(entry.get('created_at_et') or '')}"
                    f"（UTC {html.escape(entry.get('created_at_utc') or '')}）"),
        ("状态", status),
        ("消息总数", str(entry.get("message_count", len(msgs)))),
        ("附件总数", str(len(atts))),
    ]
    rows = "".join(f"<tr><th align='left'>{k}</th><td>{v}</td></tr>" for k, v in meta)
    out = [f"<html><head><meta charset='utf-8'>{_STYLE}</head><body>",
           f"<h1>{n:03d} {html.escape(entry['title'])}</h1>", f"<table>{rows}</table>"]
    if entry.get("error"):
        out.append(f"<p><b>导出失败：</b>{html.escape(entry['error'])}</p>")
    out.append("<hr>")
    for msg in msgs:
        out.append(f"<h2>{html.escape(msg['kind'])} — {html.escape(msg['author'])} — "
                   f"{html.escape(msg['time_et'])}</h2>")
        body = _body_html(msg["body"])
        if body:
            out.append(body)
        if msg["attachments"]:
            items = []
            for a in msg["attachments"]:
                f = files.get(a["rel"]) if a.get("rel") else None
                if f and f.get("link"):
                    items.append(f"<li>{_a(f['link'], a['filename'])}（Google Drive）</li>")
                elif a.get("rel"):
                    items.append(f"<li>{html.escape(a['filename'])} — 未上传，本地路径："
                                 f"<code>{html.escape(entry['path'] + '/' + a['rel'])}</code></li>")
                else:
                    items.append(f"<li>{html.escape(a['filename'])} — 未下载（{html.escape(a.get('note', ''))}）</li>")
            out.append("<p><b>附件：</b></p><ul>" + "".join(items) + "</ul>")
    out.append("</body></html>")
    return "\n".join(out)


def render_index_html(manifest: dict, title: str, state: dict) -> str:
    threads = sorted(manifest["threads"], key=lambda t: t["index"])
    exported = manifest.get("exported_at_utc", "")
    active = sum(1 for t in threads if not t.get("archived"))
    summary = [
        ("论坛", f"{html.escape(manifest['forum'].get('name') or '')}（{manifest['forum']['id']}）"),
        ("帖子总计", f"{len(threads)} 篇"),
        ("活跃", f"{active} 篇"),
        ("已归档", f"{len(threads) - active} 篇"),
        ("附件总计", f"{sum(len(t.get('attachments') or []) for t in threads)} 个"),
        ("导出时间", f"{html.escape(to_et(exported))}（UTC {html.escape(exported)}）"),
        ("上传时间", html.escape(to_et(datetime.now(timezone.utc).isoformat()))),
    ]
    if manifest.get("failed_threads") or manifest.get("failed_attachments"):
        summary.append(("导出失败", f"帖子 {manifest.get('failed_threads', 0)}，附件 {manifest.get('failed_attachments', 0)}"))
    rows = []
    for t in threads:
        st = state["posts"].get(t["thread_id"], {})
        names = [a["filename"] for a in t.get("attachments") or []]
        brief = "、".join(names[:5]) + (f" 等 {len(names)} 个" if len(names) > 5 else "")
        doc_link = st.get("doc_link")
        rows.append(
            "<tr>"
            f"<td>{t['index']:03d}</td>"
            f"<td>{html.escape(t.get('created_at_et') or '')}</td>"
            f"<td>{_a(doc_link, t['title'])}{'（已归档）' if t.get('archived') else ''}</td>"
            f"<td>{_a(t['url'], '原帖')}</td>"
            f"<td>{html.escape(t.get('author') or '')}</td>"
            f"<td>{t.get('message_count', '')}</td>"
            f"<td>{len(names)}</td>"
            f"<td>{html.escape(brief)}</td>"
            "</tr>")
    head = "".join(f"<th>{h}</th>" for h in
                   ("编号", "发布时间 (ET)", "标题（Google Doc）", "Discord", "作者", "消息数", "附件数", "附件"))
    srows = "".join(f"<tr><th align='left'>{k}</th><td>{v}</td></tr>" for k, v in summary)
    return (f"<html><head><meta charset='utf-8'>{_STYLE}</head><body>"
            f"<h1>{html.escape(title)}</h1><table>{srows}</table><hr>"
            f"<table><tr>{head}</tr>{''.join(rows)}</table></body></html>")


# ── Google Drive ─────────────────────────────────────────────────────────────

def build_service(a):
    try:
        from googleapiclient.discovery import build
    except ImportError:
        sys.exit("missing libraries: python -m pip install --user google-api-python-client google-auth-oauthlib")
    scopes = ["https://www.googleapis.com/auth/drive"] if a.parent_id else \
             ["https://www.googleapis.com/auth/drive.file"]
    sa = a.service_account or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    if sa:
        from google.oauth2 import service_account
        creds = service_account.Credentials.from_service_account_file(sa, scopes=scopes)
    else:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        client = Path(a.credentials or os.environ.get("GOOGLE_OAUTH_CLIENT_SECRETS") or DEFAULT_CLIENT)
        token = Path(a.token or os.environ.get("GOOGLE_OAUTH_TOKEN") or DEFAULT_TOKEN)
        creds = None
        if token.exists():
            creds = Credentials.from_authorized_user_file(str(token))
            if not set(scopes) <= set(creds.scopes or []):
                creds = None  # stored token lacks the scope this run needs
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception:
                creds = None
        if not creds or not creds.valid:
            if not client.exists():
                sys.exit(f"OAuth client file not found: {client}\n"
                         "Create a Desktop OAuth client in Google Cloud Console and pass --credentials.")
            creds = InstalledAppFlow.from_client_secrets_file(str(client), scopes).run_local_server(port=0)
            token.parent.mkdir(parents=True, exist_ok=True)
            token.write_text(creds.to_json(), encoding="utf-8")
            try:
                os.chmod(token, 0o600)
            except OSError:
                pass
    return build("drive", "v3", credentials=creds, cache_discovery=False)


class Drive:
    def __init__(self, service):
        self.s = service

    def _x(self, req):
        return req.execute(num_retries=6)  # retries 429 / 5xx with backoff

    def find(self, name: str, parent: str | None, mime: str | None = None) -> dict | None:
        esc = name.replace("\\", "\\\\").replace("'", "\\'")
        q = [f"name = '{esc}'", "trashed = false", f"'{parent or 'root'}' in parents"]
        if mime:
            q.append(f"mimeType = '{mime}'")
        r = self._x(self.s.files().list(q=" and ".join(q), fields="files(id,name,webViewLink,size)",
                                        pageSize=10, supportsAllDrives=True, includeItemsFromAllDrives=True))
        files = r.get("files") or []
        return files[0] if files else None

    def alive(self, fid: str) -> bool:
        try:
            r = self._x(self.s.files().get(fileId=fid, fields="id,trashed", supportsAllDrives=True))
            return not r.get("trashed")
        except Exception:
            return False

    def folder(self, name: str, parent: str | None) -> dict:
        hit = self.find(name, parent, FOLDER)
        if hit:
            return hit
        body = {"name": name, "mimeType": FOLDER, **({"parents": [parent]} if parent else {})}
        return self._x(self.s.files().create(body=body, fields="id,webViewLink", supportsAllDrives=True))

    def upload(self, path: Path, name: str, parent: str) -> dict:
        from googleapiclient.http import MediaFileUpload
        mime = mimetypes.guess_type(name)[0] or (
            "text/plain" if path.suffix.lower() in TEXT_EXTS else "application/octet-stream")
        big = path.stat().st_size > RESUMABLE_OVER
        media = MediaFileUpload(str(path), mimetype=mime, resumable=big, chunksize=8 * 1024 * 1024)
        req = self.s.files().create(body={"name": name, "parents": [parent]}, media_body=media,
                                    fields="id,webViewLink,size", supportsAllDrives=True)
        if not big:
            return self._x(req)
        resp = None
        while resp is None:
            _, resp = req.next_chunk(num_retries=6)
        return resp

    def put_doc(self, html_text: str, name: str, parent: str, doc_id: str | None) -> dict:
        from googleapiclient.http import MediaIoBaseUpload
        media = MediaIoBaseUpload(io.BytesIO(html_text.encode("utf-8")), mimetype="text/html", resumable=False)
        if doc_id:
            return self._x(self.s.files().update(fileId=doc_id, body={"name": name}, media_body=media,
                                                 fields="id,webViewLink", supportsAllDrives=True))
        return self._x(self.s.files().create(body={"name": name, "mimeType": GDOC, "parents": [parent]},
                                             media_body=media, fields="id,webViewLink", supportsAllDrives=True))


# ── State ────────────────────────────────────────────────────────────────────

def load_state(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"version": 1, "posts": {}}


def save_state(path: Path, state: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def _log(**kw) -> None:
    print(json.dumps(kw, ensure_ascii=False), flush=True)


# ── Main ─────────────────────────────────────────────────────────────────────

def run(a) -> int:
    root = Path(a.export_dir).resolve()
    manifest = json.loads((root / "export_manifest.json").read_text(encoding="utf-8"))
    forum = manifest["forum"]
    fname = forum.get("name") or "forum"
    top_name = a.folder_name or f"{fname}归档 ({forum['id']})"
    index_name = a.index_name or f"00_{fname}总目录"
    threads = sorted(manifest["threads"], key=lambda t: t["index"])
    if a.only:
        threads = [t for t in threads if t["index"] in a.only]

    if a.dry_run:
        out = root / "_drive_preview"
        out.mkdir(exist_ok=True)
        fake = {"posts": {}}
        for t in threads:
            msgs = parse_post((root / t["post_file"]).read_text(encoding="utf-8")) if not t.get("error") else []
            if not t.get("error") and len(msgs) != t.get("message_count"):
                _log(step="warn", index=t["index"], parsed=len(msgs), expected=t.get("message_count"))
            (out / f"{safe_name(Path(t['path']).name, 80)}.html").write_text(
                render_post_html(t, fname, msgs, {}), encoding="utf-8")
        (out / f"{safe_name(index_name)}.html").write_text(
            render_index_html(manifest, index_name, fake), encoding="utf-8")
        _log(step="dry_run", out=str(out), docs=len(threads) + 1, drive_folder=top_name)
        return 0

    state_path = Path(a.state) if a.state else root / STATE_NAME
    state = load_state(state_path)
    if state.get("forum_id") not in (None, forum["id"]):
        sys.exit(f"{state_path} belongs to another forum ({state['forum_id']}); pass --state")
    state["forum_id"] = forum["id"]
    drive = Drive(build_service(a))
    parent = a.parent_id

    def ensure_folder(key: str, name: str, under: str | None, holder: dict) -> str:
        fid = holder.get(key)
        if fid and (not a.verify or drive.alive(fid)):
            return fid
        holder[key] = drive.folder(name, under)["id"]
        save_state(state_path, state)
        return holder[key]

    top = ensure_folder("top_folder", top_name, parent, state)
    posts_dir = ensure_folder("posts_folder", "Posts", top, state)
    stats = {"uploaded": 0, "skipped": 0, "failed": 0, "docs_written": 0, "docs_unchanged": 0}

    for t in threads:
        tid, folder_name = t["thread_id"], Path(t["path"]).name
        st = state["posts"].setdefault(tid, {"files": {}})
        pf = ensure_folder("folder", folder_name, posts_dir, st)
        files = st["files"]

        for att in t.get("attachments") or []:
            path = att.get("path")
            if not path:
                continue
            rel = path.split("/", 1)[1]  # "attachments/<file>"
            local = root / path
            rec = files.get(rel)
            if rec and rec.get("id") and (not a.verify or drive.alive(rec["id"])):
                stats["skipped"] += 1
                continue
            if not local.exists():
                stats["failed"] += 1
                _log(step="missing_local", index=t["index"], file=path)
                continue
            name = Path(rel).name
            try:
                hit = drive.find(name, pf)
                if hit and str(hit.get("size")) == str(local.stat().st_size):
                    r = hit
                    stats["skipped"] += 1
                else:
                    r = drive.upload(local, name, pf)
                    stats["uploaded"] += 1
                files[rel] = {"id": r["id"], "link": r.get("webViewLink"), "name": name}
                save_state(state_path, state)
            except Exception as e:
                stats["failed"] += 1
                _log(step="upload_failed", index=t["index"], file=path, error=str(e)[:300])

        msgs = parse_post((root / t["post_file"]).read_text(encoding="utf-8")) if not t.get("error") else []
        doc_html = render_post_html(t, fname, msgs, files)
        if st.get("doc") and st.get("doc_sha") == _sha(doc_html) and not a.verify:
            stats["docs_unchanged"] += 1
        else:
            doc_id = st.get("doc")
            if doc_id and a.verify and not drive.alive(doc_id):
                doc_id = None
            if not doc_id:
                hit = drive.find(folder_name, pf, GDOC)
                doc_id = hit["id"] if hit else None
            r = drive.put_doc(doc_html, folder_name, pf, doc_id)
            st.update(doc=r["id"], doc_link=r.get("webViewLink"), doc_sha=_sha(doc_html))
            save_state(state_path, state)
            stats["docs_written"] += 1
        _log(step="post_done", index=t["index"], title=t["title"], attachments=len(t.get("attachments") or []))

    idx_html = render_index_html(manifest, index_name, state)
    idx_id = state.get("index_doc")
    if not idx_id:
        hit = drive.find(index_name, top, GDOC)
        idx_id = hit["id"] if hit else None
    r = drive.put_doc(idx_html, index_name, top, idx_id)
    state.update(index_doc=r["id"], index_link=r.get("webViewLink"))
    save_state(state_path, state)

    _log(step="done", folder=f"https://drive.google.com/drive/folders/{top}",
         index=state.get("index_link"), posts=len(threads), **stats)
    return 1 if stats["failed"] else 0


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    p = argparse.ArgumentParser(description="Upload a Discord forum export to Google Drive / Docs.")
    p.add_argument("export_dir", nargs="?", default="exported_forum",
                   help="folder with export_manifest.json (default: ./exported_forum)")
    p.add_argument("--parent-id", help="Drive folder id to create the archive in (default: My Drive root)")
    p.add_argument("--folder-name", help="archive folder name (default: '<forum>归档 (<forum_id>)')")
    p.add_argument("--index-name", help="index doc name (default: '00_<forum>总目录')")
    p.add_argument("--credentials", help=f"OAuth desktop client JSON (default: {DEFAULT_CLIENT})")
    p.add_argument("--token", help=f"where to keep the OAuth token (default: {DEFAULT_TOKEN})")
    p.add_argument("--service-account", help="service-account key JSON (needs --parent-id in a Shared Drive)")
    p.add_argument("--state", help=f"state file (default: <export_dir>/{STATE_NAME})")
    p.add_argument("--only", type=int, nargs="+", metavar="N", help="only these post indexes, e.g. --only 1 2 3")
    p.add_argument("--verify", action="store_true", help="check saved ids still exist in Drive (slower)")
    p.add_argument("--dry-run", action="store_true",
                   help="write the Doc HTML to <export_dir>/_drive_preview/ and stop (no Google login)")
    return run(p.parse_args())


if __name__ == "__main__":
    sys.exit(main())
