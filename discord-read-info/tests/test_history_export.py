"""Unit tests for history_export / `cli.py export-history` (stdlib unittest, no network).

Run:  python -m unittest discover -s tests -v
"""

import io
import json
import os
import sys
import tempfile
import unittest
import urllib.parse
from contextlib import redirect_stderr
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import discord_api  # noqa: E402
import forum_export  # noqa: E402
import history_export as he  # noqa: E402

GUILD = "500000000000000001"
UTC = timezone.utc


def sf(dt: datetime, seq: int = 0) -> str:
    """Snowflake for *dt* (aware UTC), like Discord's ids."""
    return str(discord_api.snowflake_from_datetime(dt) + seq)


def et_noon(d: date) -> datetime:
    lo, _ = he.et_day_bounds(d, d)
    return lo + timedelta(hours=12)


class FakeDiscord:
    """Minimal in-memory Discord REST API."""

    def __init__(self):
        self.channels: dict[str, dict] = {}
        self.messages: dict[str, list[dict]] = {}
        self.archived: dict[str, list[dict]] = {}
        self.active: list[dict] = []
        self.forbidden: set[str] = set()
        self.guild_active_refused = False
        self.requests: list[str] = []
        self.fail_next: list[Exception] = []

    def channel(self, cid, name, typ, parent=None, **kw):
        c = {"id": cid, "name": name, "type": typ, "guild_id": GUILD, **kw}
        if parent:
            c["parent_id"] = parent
        self.channels[cid] = c
        return c

    def msg(self, cid, dt, author="1", content="", seq=0, **kw):
        m = {"id": sf(dt, seq), "channel_id": cid, "timestamp": dt.isoformat(),
             "author": {"id": author, "username": f"user{author}", "global_name": f"User {author}"},
             "content": content, **kw}
        self.messages.setdefault(cid, []).append(m)
        return m

    def __call__(self, url, token, attempts=4):
        self.requests.append(url)
        if self.fail_next:
            raise self.fail_next.pop(0)
        p = urllib.parse.urlparse(url)
        q = dict(urllib.parse.parse_qsl(p.query))
        parts = p.path.split("/api/v9/")[1].split("/")
        if parts[0] == "guilds" and parts[2] == "channels":
            return list(self.channels.values())
        if parts[0] == "guilds" and parts[2:] == ["threads", "active"]:
            if self.guild_active_refused:
                raise RuntimeError("HTTP 403: refused")
            return {"threads": self.active}
        cid = parts[1]
        if cid in self.forbidden:
            raise RuntimeError('HTTP 403: {"message": "Missing Access", "code": 50001}')
        if len(parts) == 2:
            return self.channels[cid]
        if parts[2] == "messages":
            before = int(q["before"])
            msgs = sorted((m for m in self.messages.get(cid, []) if int(m["id"]) < before),
                          key=lambda m: int(m["id"]), reverse=True)
            return msgs[: int(q["limit"])]
        if parts[2:] == ["threads", "archived", "public"]:
            ts = sorted(self.archived.get(cid, []), key=lambda t: t["thread_metadata"]["archive_timestamp"],
                        reverse=True)
            if "before" in q:
                ts = [t for t in ts if t["thread_metadata"]["archive_timestamp"] < q["before"]]
            page = ts[: int(q["limit"])]
            return {"threads": page, "has_more": len(ts) > len(page)}
        if parts[2:] == ["threads", "search"]:
            return {"threads": [t for t in self.active if t["parent_id"] == cid], "has_more": False}
        raise AssertionError(f"unexpected url {url}")

    def message_requests(self, cid):
        return [u for u in self.requests if f"/channels/{cid}/messages" in u]


class FakeCDN:
    def __init__(self):
        self.calls = 0
        self.fail = set()

    def __call__(self, req, timeout=None):
        self.calls += 1
        url = req.full_url
        if any(f in url for f in self.fail):
            raise forum_export.urllib.error.HTTPError(url, 404, "gone", {}, None)
        body = url.rsplit("/", 1)[-1].encode()
        return io.BytesIO(body)


class Base(unittest.TestCase):
    def setUp(self):
        self.api = FakeDiscord()
        self.cdn = FakeCDN()
        self.tmp = Path(tempfile.mkdtemp())
        patches = [
            mock.patch.object(he, "_request_json", self.api),
            mock.patch.object(he.time, "sleep", lambda s: None),
            mock.patch.object(forum_export.time, "sleep", lambda s: None),
            mock.patch.object(forum_export.urllib.request, "urlopen", self.cdn),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def run_export(self, d1, d2, **kw):
        with redirect_stderr(io.StringIO()):
            return he.export_history("tok", str(self.tmp / "out"), d1, d2, **kw)


class TestTimeWindow(unittest.TestCase):
    def check(self):
        lo, hi = he.et_day_bounds(date(2026, 1, 15), date(2026, 1, 15))
        self.assertEqual(lo, datetime(2026, 1, 15, 5, tzinfo=UTC))
        self.assertEqual(hi, datetime(2026, 1, 16, 4, 59, 59, 999999, tzinfo=UTC))
        lo, hi = he.et_day_bounds(date(2026, 7, 4), date(2026, 7, 4))
        self.assertEqual(lo, datetime(2026, 7, 4, 4, tzinfo=UTC))
        # range that spans the March DST switch: starts EST, ends EDT
        lo, hi = he.et_day_bounds(date(2026, 3, 7), date(2026, 3, 8))
        self.assertEqual(lo, datetime(2026, 3, 7, 5, tzinfo=UTC))
        self.assertEqual(hi, datetime(2026, 3, 9, 3, 59, 59, 999999, tzinfo=UTC))
        # November switch: Nov 1 2026 ends at 05:00Z (EST)
        _, hi = he.et_day_bounds(date(2026, 11, 1), date(2026, 11, 1))
        self.assertEqual(hi, datetime(2026, 11, 2, 4, 59, 59, 999999, tzinfo=UTC))

    def test_with_tzdata(self):
        self.check()

    def test_without_tzdata(self):
        with mock.patch.object(forum_export, "_ET", None):
            self.check()

    def test_reversed_range(self):
        with self.assertRaises(ValueError):
            he.et_day_bounds(date(2026, 3, 2), date(2026, 3, 1))


class TestPaging(Base):
    def setUp(self):
        super().setUp()
        self.api.channel("10", "general", he.TEXT)
        # 3 messages a day, Mar 1–20, plus exact-boundary messages
        for d in range(1, 21):
            noon = et_noon(date(2026, 3, d))
            for k in range(3):
                self.api.msg("10", noon + timedelta(minutes=k), content=f"d{d}-{k}", author=str(1 + k % 2))
        lo, hi = he.et_day_bounds(date(2026, 3, 5), date(2026, 3, 7))
        self.api.msg("10", lo, content="first instant")
        self.api.msg("10", hi.replace(microsecond=999000), content="last instant")
        self.api.msg("10", hi + timedelta(microseconds=1), content="next day 00:00", seq=1)
        self.api.msg("10", lo - timedelta(milliseconds=1), content="previous day", seq=1)

    def test_window_and_early_stop(self):
        with mock.patch.object(he, "PAGE", 4):
            m = self.run_export(date(2026, 3, 5), date(2026, 3, 7), channel_ids=["10"])
        texts = [r["content"] for r in m["messages"]]
        self.assertEqual(len(texts), 11)
        self.assertEqual(texts[0], "first instant")
        self.assertEqual(texts[-1], "last instant")
        self.assertNotIn("next day 00:00", texts)
        self.assertNotIn("previous day", texts)
        self.assertEqual(texts, sorted(texts, key=lambda t: texts.index(t)))  # chronological
        reqs = self.api.message_requests("10")
        # first page starts right after the window; never pages back past Mar 4
        first_before = int(dict(urllib.parse.parse_qsl(urllib.parse.urlparse(reqs[0]).query))["before"])
        _, hi = he.et_day_bounds(date(2026, 3, 5), date(2026, 3, 7))
        self.assertEqual(first_before, discord_api.snowflake_from_datetime(hi + timedelta(milliseconds=1)))
        self.assertLessEqual(len(reqs), 4)  # 12 candidate msgs / 4 per page, then stop
        self.assertTrue(m["complete"])
        r = m["messages"][1]
        self.assertTrue(r["timestamp_et"].startswith("2026-03-05 12:00:00 EST"))
        self.assertEqual(r["timestamp_utc"], "2026-03-05T17:00:00+00:00")

    def test_author_filter(self):
        m = self.run_export(date(2026, 3, 5), date(2026, 3, 7), channel_ids=["10"], author_id="2")
        self.assertEqual({r["author_id"] for r in m["messages"]}, {"2"})
        self.assertEqual(len(m["messages"]), 3)
        self.assertEqual(m["stats"]["messages_scanned"], 11)

    def test_retries_429_and_5xx(self):
        self.api.fail_next = [discord_api._RateLimited(0.01), RuntimeError("HTTP 502: bad gateway"),
                              RuntimeError("Request failed after 4 attempts: reset")]
        m = self.run_export(date(2026, 3, 5), date(2026, 3, 5), channel_ids=["10"])
        self.assertEqual(m["stats"]["channels_failed"], 0)
        self.assertEqual(len(m["messages"]), 4)


class TestGuildDiscovery(Base):
    def setUp(self):
        super().setUp()
        a = self.api
        day = date(2026, 5, 10)
        noon = et_noon(day)
        self.lo, _ = he.et_day_bounds(day, day)
        a.channel("1", "rules", 4)                     # category → ignored
        a.channel("2", "general", he.TEXT)
        a.channel("3", "news", he.ANNOUNCEMENT)
        a.channel("4", "ideas", he.FORUM)
        a.channel("5", "voice", 2)                     # voice → ignored
        a.channel("6", "staff", he.TEXT)
        a.forbidden.add("6")
        a.msg("2", noon, content="hello")
        a.msg("3", noon, content="announcement")
        # active thread under #general, archived forum post in range, archived post before range
        t_active = {"id": sf(noon - timedelta(days=3), 1), "name": "chat thread", "type": 11, "parent_id": "2",
                    "guild_id": GUILD, "last_message_id": sf(noon, 9),
                    "thread_metadata": {"archived": False}}
        t_in = {"id": sf(noon - timedelta(days=1), 2), "name": "post in range", "type": 11, "parent_id": "4",
                "guild_id": GUILD, "last_message_id": sf(noon, 8),
                "thread_metadata": {"archived": True, "archive_timestamp": (noon + timedelta(days=2)).isoformat()}}
        t_old = {"id": sf(noon - timedelta(days=30), 3), "name": "old post", "type": 11, "parent_id": "4",
                 "guild_id": GUILD, "last_message_id": sf(noon - timedelta(days=29)),
                 "thread_metadata": {"archived": True, "archive_timestamp": (noon - timedelta(days=20)).isoformat()}}
        a.active = [t_active]
        a.archived["4"] = [t_in, t_old]
        for t in (t_active, t_in, t_old):
            a.channels[t["id"]] = t
        self.t_active, self.t_in, self.t_old = t_active, t_in, t_old
        a.msg(t_active["id"], noon + timedelta(minutes=5), content="in thread", seq=9)
        a.msg(t_in["id"], noon + timedelta(minutes=6), content="forum reply", seq=8,
              attachments=[{"filename": "chart.png", "content_type": "image/png", "size": 9,
                            "url": "https://cdn.test/chart.png"}])
        a.msg(t_old["id"], noon - timedelta(days=29), content="old")

    def test_guild_walk(self):
        m = self.run_export(date(2026, 5, 10), date(2026, 5, 10), guild_id=GUILD)
        got = {r["content"]: r for r in m["messages"]}
        self.assertEqual(set(got), {"hello", "announcement", "in thread", "forum reply"})
        self.assertEqual(got["forum reply"]["parent_channel_name"], "ideas")
        self.assertTrue(got["forum reply"]["thread"])
        self.assertEqual(got["forum reply"]["url"],
                         f"https://discord.com/channels/{GUILD}/{self.t_in['id']}/{got['forum reply']['id']}")
        self.assertEqual(self.api.message_requests(self.t_old["id"]), [])   # skipped without reading
        self.assertEqual(self.api.message_requests("1") + self.api.message_requests("5"), [])
        s = m["stats"]
        self.assertEqual(s["channels_no_access"], 1)
        self.assertEqual(s["channels_failed"], 0)
        self.assertEqual(s["threads_read"], 2)
        self.assertEqual(s["attachments"], 1)
        staff = next(c for c in m["channels"] if c["id"] == "6")
        self.assertEqual(staff["status"], "no_access")

    def test_active_threads_fallback_and_forum_channel_id(self):
        self.api.guild_active_refused = True
        m = self.run_export(date(2026, 5, 10), date(2026, 5, 10), channel_ids=["2", "4"])
        self.assertEqual({r["content"] for r in m["messages"]}, {"hello", "in thread", "forum reply"})

    def test_thread_id_directly(self):
        m = self.run_export(date(2026, 5, 10), date(2026, 5, 10), channel_ids=[self.t_in["id"]])
        self.assertEqual([r["content"] for r in m["messages"]], ["forum reply"])
        self.assertEqual(m["messages"][0]["parent_channel_name"], "ideas")

    def test_guild_and_channel_overlap_not_duplicated(self):
        m = self.run_export(date(2026, 5, 10), date(2026, 5, 10), guild_id=GUILD, channel_ids=["2"])
        self.assertEqual(sum(r["content"] == "hello" for r in m["messages"]), 1)


class TestRecordsAttachmentsOutput(Base):
    def setUp(self):
        super().setUp()
        self.day = date(2026, 6, 1)
        noon = et_noon(self.day)
        self.api.channel("20", "signals", he.TEXT)
        self.api.msg(
            "20", noon, author="7", content="see https://example.com/a?x=1, and https://example.com/b。",
            embeds=[{"type": "rich", "title": "SPX", "description": "plan https://tv.test/c",
                     "url": "https://card.test/x", "fields": [{"name": "Entry", "value": "5000"}],
                     "image": {"url": "https://img.test/i.png"}}],
            attachments=[
                {"filename": "a b?.pdf", "content_type": "application/pdf", "size": 5, "url": "https://cdn.test/a.pdf"},
                {"filename": "clip.mp4", "content_type": "video/mp4", "size": 8, "url": "https://cdn.test/clip.mp4"},
                {"filename": "gone.zip", "content_type": "application/zip", "size": 5, "url": "https://cdn.test/gone.zip"},
            ],
            referenced_message={"id": "1", "author": {"username": "bob"}, "content": "question"},
        )
        self.api.msg("20", noon + timedelta(minutes=1), author="8", content="", seq=1,
                     message_snapshots=[{"message": {
                         "content": "forwarded text https://fw.test/z", "timestamp": "2026-05-01T00:00:00+00:00",
                         "attachments": [{"filename": "fw.png", "content_type": "image/png", "size": 6,
                                          "url": "https://cdn.test/fw.png"}]}}])
        self.cdn.fail.add("gone.zip")

    def test_record_and_files(self):
        m = self.run_export(self.day, self.day, channel_ids=["20"])
        r, fw = m["messages"]
        self.assertEqual(r["links"], ["https://example.com/a?x=1", "https://example.com/b",
                                      "https://card.test/x", "https://tv.test/c"])
        self.assertEqual(r["embeds"][0]["fields"], [{"name": "Entry", "value": "5000"}])
        self.assertEqual(r["embeds"][0]["image_url"], "https://img.test/i.png")
        self.assertEqual(r["reply_to"]["author_name"], "bob")
        self.assertEqual(r["author_id"], "7")
        paths = [a.get("path") for a in r["attachments"]]
        self.assertEqual(paths[0], f"attachments/20/{r['id']}_0_a b_.pdf")
        self.assertEqual(paths[1], f"attachments/20/{r['id']}_1_clip.mp4")
        self.assertIsNone(paths[2])
        self.assertIn("404", r["attachments"][2]["error"])
        out = self.tmp / "out"
        self.assertEqual((out / paths[0]).read_bytes(), b"a.pdf")
        self.assertEqual(fw["forwarded"][0]["content"], "forwarded text https://fw.test/z")
        self.assertIn("https://fw.test/z", fw["links"])
        self.assertTrue(fw["attachments"][0]["forwarded"])
        s = m["stats"]
        self.assertEqual((s["attachments"], s["attachments_downloaded"], s["attachments_failed"]), (4, 3, 1))

        manifest = json.loads((out / "history_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["params"]["from_date"], "2026-06-01")
        self.assertEqual(len(manifest["messages"]), 2)
        md = (out / "summary.md").read_text(encoding="utf-8")
        self.assertIn("## #signals", md)
        self.assertIn("2026-06-01 12:00:00 EDT — User 7 (`7`)", md)
        self.assertIn("**SPX · https://card.test/x**", md)
        self.assertIn("Entry: 5000", md)
        self.assertIn("**Forwarded:**", md)
        self.assertIn("a b?.pdf — application/pdf, 5 B — [attachments/20/", md)
        self.assertIn("gone.zip — application/zip, 5 B — not downloaded", md)

    def test_rerun_skips_downloaded(self):
        self.run_export(self.day, self.day, channel_ids=["20"])
        calls = self.cdn.calls
        m = self.run_export(self.day, self.day, channel_ids=["20"])
        self.assertEqual(self.cdn.calls - calls, 1)  # only the 404 file is tried again (once: 404 is not retried)
        self.assertEqual(m["stats"]["attachments_skipped_existing"], 3)
        self.assertEqual(m["stats"]["attachments_downloaded"], 0)

    def test_rerun_skips_when_reported_size_is_wrong(self):
        # Discord reports the WebP size but serves the original PNG.
        att = self.api.messages["20"][0]["attachments"][1]
        att["size"] = 3
        self.run_export(self.day, self.day, channel_ids=["20"])
        m = self.run_export(self.day, self.day, channel_ids=["20"])
        self.assertEqual(m["stats"]["attachments_downloaded"], 0)
        self.assertEqual(m["messages"][0]["attachments"][1]["local_size"], len(b"clip.mp4"))

    def test_partial_file_is_redownloaded(self):
        self.run_export(self.day, self.day, channel_ids=["20"])
        r = json.loads((self.tmp / "out" / "history_manifest.json").read_text(encoding="utf-8"))["messages"][0]
        p = self.tmp / "out" / r["attachments"][0]["path"]
        p.write_bytes(b"x")  # truncated
        m = self.run_export(self.day, self.day, channel_ids=["20"])
        self.assertEqual(m["stats"]["attachments_downloaded"], 1)
        self.assertEqual(p.read_bytes(), b"a.pdf")

    def test_no_attachments_flag(self):
        m = self.run_export(self.day, self.day, channel_ids=["20"], download=False)
        self.assertEqual(self.cdn.calls, 0)
        self.assertEqual(m["stats"]["attachments"], 4)


class TestCli(unittest.TestCase):
    def setUp(self):
        import cli
        self.cli = cli

    def parse(self, *argv):
        return self.cli.build_parser().parse_args(list(argv))

    def test_alias_and_args(self):
        a = self.parse("export-range", "--channel-id", "111111111111111111", "222222222222222222",
                       "--from-date", "2026-03-05", "--to-date", "2026-03-07", "--author-id", "9")
        self.assertIs(a.handler, self.cli.cmd_export_history)
        self.assertEqual(a.channel_ids, ["111111111111111111", "222222222222222222"])
        self.assertEqual(a.from_date, date(2026, 3, 5))
        self.assertIsNone(a.out)

    def test_bad_date_and_missing_dates(self):
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                self.parse("export-history", "--guild-id", "1", "--from-date", "2026/03/05", "--to-date", "2026-03-07")
            with self.assertRaises(SystemExit):
                self.parse("export-history", "--guild-id", "1", "--from-date", "2026-03-05")

    def test_requires_a_source_and_ordered_dates(self):
        err = io.StringIO()
        with redirect_stderr(err):
            rc = self.cli.cmd_export_history(self.parse(
                "export-history", "--from-date", "2026-03-05", "--to-date", "2026-03-07"))
            rc2 = self.cli.cmd_export_history(self.parse(
                "export-history", "--guild-id", "1", "--from-date", "2026-03-07", "--to-date", "2026-03-05"))
        self.assertEqual((rc, rc2), (2, 2))

    def test_default_out_and_end_to_end(self):
        api = FakeDiscord()
        cid = "300000000000000030"
        api.channel(cid, "x", he.TEXT)
        api.msg(cid, et_noon(date(2026, 4, 2)), content="hi")
        cwd = os.getcwd()
        tmp = tempfile.mkdtemp()
        os.chdir(tmp)
        try:
            with mock.patch.object(he, "_request_json", api), \
                 mock.patch.object(he.time, "sleep", lambda s: None), \
                 mock.patch.object(discord_api, "get_token", lambda: "tok"), \
                 mock.patch.object(self.cli, "CONFIG_PATH", Path(tmp, "none.yaml")), \
                 redirect_stderr(io.StringIO()):
                out = io.StringIO()
                with mock.patch("sys.stdout", out):
                    rc = self.cli.cmd_export_history(self.parse(
                        "export-history", "--channel-id", cid, "--from-date", "2026-04-01", "--to-date", "2026-04-03"))
            self.assertEqual(rc, 0)
            res = json.loads(out.getvalue())
            self.assertEqual(res["messages"], 1)
            self.assertTrue(Path(tmp, "exported_history_2026-04-01_to_2026-04-03", "summary.md").exists())
        finally:
            os.chdir(cwd)


if __name__ == "__main__":
    unittest.main()
