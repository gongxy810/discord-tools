#!/usr/bin/env python3
"""
Save the Google Docs / Gemini share pages listed in curated_analysis into
01_prompts_and_research_reports/linked_docs/. Public access only: Docs use the
export URL without credentials; Gemini pages are rendered in headless Chrome
with a new, empty profile.

    python fetch_linked_docs.py <export_dir>
"""
from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cli import _detect_chrome  # noqa: E402
from curate_export import redact  # noqa: E402
from forum_export import safe_name  # noqa: E402

UA = {"User-Agent": "Mozilla/5.0"}
BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "table", "ul", "ol"}


class GeminiText(HTMLParser):
    """Text of the user-query and message-content elements of a share page."""

    def __init__(self):
        super().__init__()
        self.turns, self.stack, self.skip = [], [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("user-query-content", "message-content"):
            self.stack.append(tag)
            self.turns.append(["Prompt" if tag.startswith("user") else "Gemini", []])
        if self.stack:
            if tag in ("button", "mat-icon", "style", "script"):
                self.skip += 1
            elif tag in BLOCK:
                head = {"li": "\n- ", "h1": "\n\n# ", "h2": "\n\n## ", "h3": "\n\n### ", "h4": "\n\n#### "}
                self.turns[-1][1].append(head.get(tag, "\n"))
            elif tag in ("td", "th"):
                self.turns[-1][1].append(" | ")
        math = dict(attrs).get("data-math")
        if self.stack and math:
            self.turns[-1][1].append(f" ${math}$ ")

    def handle_endtag(self, tag):
        if self.stack and tag == self.stack[-1]:
            self.stack.pop()
        elif self.skip and tag in ("button", "mat-icon", "style", "script"):
            self.skip -= 1

    def handle_data(self, data):
        if self.stack and not self.skip:
            self.turns[-1][1].append(data)


def gemini_markdown(dom: str) -> str:
    p = GeminiText()
    p.feed(dom)
    out = []
    for who, chunks in p.turns:
        text = re.sub(r"\n{3,}", "\n\n", "".join(chunks)).strip()
        if text:
            out.append(f"## {who}\n\n{text}")
    return "\n\n".join(out)


def fetch_doc(url: str) -> str:
    doc = re.search(r"/document/d/([\w-]+)", url).group(1)
    req = urllib.request.Request(f"https://docs.google.com/document/d/{doc}/export?format=md", headers=UA)
    with urllib.request.urlopen(req, timeout=420) as r:
        if "accounts.google.com" in r.url or "text/html" in r.headers.get("Content-Type", ""):
            raise RuntimeError("needs sign-in (not public)")
        return r.read().decode("utf-8", errors="replace")


# Deep Research shares render the report outside the message elements, so read the whole body.
_PAGE_JS = "document.body ? document.body.innerText : ''"


async def _page_text(ws_url: str) -> str:
    """Poll the rendered page until its text stops growing."""
    import websockets
    last, stable, text = -1, 0, ""
    async with websockets.connect(ws_url, max_size=None) as ws:
        for n in range(1, 61):
            await asyncio.sleep(2)
            await ws.send(json.dumps({"id": n, "method": "Runtime.evaluate",
                                      "params": {"expression": _PAGE_JS, "returnByValue": True}}))
            while True:
                msg = json.loads(await ws.recv())
                if msg.get("id") == n:
                    break
            text = msg.get("result", {}).get("result", {}).get("value") or ""
            stable = stable + 1 if len(text) == last else 0
            last = len(text)
            if stable >= 3 and len(text) > 1500:
                break
    return text


def fetch_gemini(url: str, chrome: str) -> str:
    """Rendered text of a share page, using a new, empty, signed-out profile."""
    profile = Path(tempfile.mkdtemp(prefix="linked-docs-"))
    proc = subprocess.Popen(
        [chrome, "--headless=new", "--disable-gpu", "--no-first-run", "--remote-debugging-port=0",
         f"--user-data-dir={profile}", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        port_file = profile / "DevToolsActivePort"
        for _ in range(60):
            if port_file.exists() and port_file.read_text().strip():
                break
            time.sleep(0.5)
        port = port_file.read_text().split()[0]
        for _ in range(30):
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=10) as resp:
                pages = json.load(resp)
            page = next((t for t in pages if t["type"] == "page" and "gemini" in t["url"]), None)
            if page:
                break
            time.sleep(1)
        if not page:
            raise RuntimeError("the browser never opened the share page")
        text = asyncio.run(_page_text(page["webSocketDebuggerUrl"]))
    finally:
        proc.terminate()
        proc.wait(timeout=30)
        time.sleep(1)
        shutil.rmtree(profile, ignore_errors=True)
    text = re.sub(r"(?:\s*(?:报告不安全的内容|在新窗口中打开|登录))+\s*$", "", text)  # page footer
    if len(text) <= 1500:
        raise RuntimeError("page rendered without report text (removed, private or blocked)")
    return text


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    d1 = Path(sys.argv[1]) / "curated_analysis" / "01_prompts_and_research_reports"
    links = json.loads((d1 / "index.json").read_text(encoding="utf-8"))["external_report_links"]
    out = d1 / "linked_docs"
    out.mkdir(exist_ok=True)
    chrome, results = _detect_chrome(), []
    prev = out / "index.json"
    done = {r["url"]: r for r in json.loads(prev.read_text(encoding="utf-8"))
            if r["status"] == "saved"} if prev.is_file() else {}
    for n, url in enumerate(links, 1):
        kind = "gdoc" if "docs.google.com" in url else "gemini"
        rec = {"n": n, "url": url, "kind": kind}
        if url in done and (out / done[url]["file"]).is_file():
            results.append(done[url])
            continue
        try:
            text = fetch_doc(url) if kind == "gdoc" else fetch_gemini(url, chrome)
            body = re.sub(r"^\[image\d+\]:.*$|data:image/\S+", "", text, flags=re.M)
            title = next((t for t in (re.sub(r"[#*\\>\[\]]", "", x).strip() for x in body.splitlines())
                          if t and t not in ("Prompt", "Gemini")), "untitled")
            name = f"{n:02d}_{kind}_{safe_name(title, 40)}.md"
            fetched = datetime.now(timezone.utc).isoformat(timespec="seconds")
            (out / name).write_text(redact(f"<!-- source: {url} | fetched {fetched} -->\n\n{text}\n"),
                                    encoding="utf-8", newline="\n")
            rec.update(status="saved", file=name, title=title[:100], chars=len(text))
        except Exception as e:
            rec.update(status="failed", error=str(e)[:200])
        results.append(rec)
        print(n, rec["status"], rec.get("chars", rec.get("error")), rec.get("title", ""))
    (out / "index.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    ok = sum(r["status"] == "saved" for r in results)
    lines = ["# Linked Google Docs / Gemini shares", "", f"Saved {ok} of {len(results)}.", "",
             "| # | Status | File or reason | Link |", "|---|---|---|---|"]
    lines += [f"| {r['n']} | {r['status']} | " + (f"[{r['title'].replace('|', '｜')}](<{r['file']}>)" if r["status"] == "saved"
              else r["error"].replace("|", "｜")) + f" | <{r['url']}> |" for r in results]
    (out / "index.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    idx = (d1 / "index.md").read_text(encoding="utf-8")
    idx = re.sub(r"## Google Docs / Gemini share links.*?(?=\n## Files)",
                 f"## Google Docs / Gemini share links\n\nSaved {ok} of {len(results)}: see "
                 "[linked_docs/index.md](linked_docs/index.md).\n", idx, flags=re.S)
    (d1 / "index.md").write_text(idx, encoding="utf-8", newline="\n")
    print(f"saved {ok} of {len(results)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
