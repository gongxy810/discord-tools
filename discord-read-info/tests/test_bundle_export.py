"""Unit tests for bundle_export (stdlib unittest, no network)."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bundle_export as be  # noqa: E402


def msg(mid, minute, content="", **kw):
    return {"id": str(mid), "channel_id": "1", "channel_name": "chat", "thread": False, "url": f"https://d/{mid}",
            "author_name": "A", "author_id": "9", "timestamp_utc": f"2026-12-01T15:{minute:02d}:00+00:00",
            "timestamp_et": f"2026-12-01 10:{minute:02d}:00 EST", "content": content,
            "embeds": [], "links": [], "attachments": [], **kw}


IMG = {"filename": "a.png", "content_type": "image/png"}


class TestBundle(unittest.TestCase):
    def test_topic_rules(self):
        t = be.classify([
            msg(1, 0, "gamma wall 在这里"), msg(2, 1, "哈哈"), msg(3, 5, "好的"),
            msg(4, 6, attachments=[IMG]), msg(5, 40, "嗯", reply_to={"author_name": "B", "content": "止损放哪"}),
            msg(6, 50, "<:gex:123456789012345678>")])
        self.assertEqual([(t[str(i)]["topic"], t[str(i)]["basis"]) for i in range(1, 7)], [
            ("gex_market_maker", "keywords"), ("gex_market_maker", "inherited"), ("other", "none"),
            ("gex_market_maker", "inherited"), ("trade_setups", "reply"), ("other", "none")])

    def test_build(self):
        out = Path(tempfile.mkdtemp())
        (out / "attachments").mkdir()
        for n in ("a.png", "b.pine"):
            (out / "attachments" / n).write_bytes(b"x")
        m = [msg(1, 0, "图", links=["https://x.test/1", "https://discord.com/y"], attachments=[
            {**IMG, "path": "attachments/a.png"}, {"filename": "b.pine", "path": "attachments/b.pine"},
            {"filename": "gone.mp4", "error": "404"}])]
        stats = dict(channels_read=1, threads_read=0, channels_with_messages=1, channels_no_access=0,
                     channels_failed=0, messages_scanned=1, attachments=3)
        (out / "history_manifest.json").write_text(json.dumps(
            {"complete": True, "params": {}, "stats": stats, "channels": [], "messages": m}), encoding="utf-8")
        s = be.build(out)
        self.assertEqual((s["images"], s["videos"], s["other_files"], s["attachments_failed"]), (1, 0, 1, 1))
        self.assertEqual((s["external_links"], s["discord_links"]), (1, 1))
        im = json.loads((out / "image_catalog.json").read_text(encoding="utf-8"))["images"][0]
        self.assertTrue(Path(im["local_path"]).is_file())
        self.assertEqual(im["text"], "图")


if __name__ == "__main__":
    unittest.main()
