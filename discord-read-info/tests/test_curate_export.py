"""Unit tests for the curate_export filters (stdlib unittest, no network)."""

import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import curate_export as c  # noqa: E402


def m(content, **kw):
    return {"content": content, "embeds": [], **kw}


class TestFilters(unittest.TestCase):
    def test_noise(self):
        cases = {"<:emoji_48:1500000000000000001>": "emoji_only", "😂😂": "emoji_only", "哈哈哈": "reaction",
                 "好的": "reaction", "今天晚饭吃火锅": "off_topic", "会员费有优惠券": "off_topic",
                 "吃饭前先把止损挂上": None, "7400 put": None, "它俩不能叫背离": None, "tp": None, "": "no_text", "你得接券商": None, "今天行情难吃": None,
                 "live 接口不续费就得自己找": None}
        for text, want in cases.items():
            self.assertEqual(c.noise_reason(m(text)), want, text)

    def test_clean_text_keeps_numbers(self):
        self.assertEqual(c.clean_text("<a:x:123456789012345678> 7400 📈"), "7400")

    def test_names_come_from_a_local_file_only(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "curate.local.json"
            empty = c.local_rules(path)
            self.assertEqual((empty["chatter_channels"], empty["reviewed_charts"]), ([], []))
            self.assertIsNone(re.search(empty["service_text"], "any text"))
            path.write_text('{"chatter_channels": ["lounge"]}', encoding="utf-8")
            own = c.local_rules(path)
            self.assertEqual((own["chatter_channels"], own["report_threads"]), (["lounge"], []))

    def test_redact(self):
        for s in ("api_key = 'abcdEFGH1234567890'", "Authorization: Bearer abcdefghijklmnop123456",
                  "https://api.day.app/AbCdEfGh123456789/hi", "AIza" + "a" * 35):
            self.assertIn("[REDACTED]", c.redact(s), s)
        self.assertEqual(c.redact("token: ${API_TOKEN}"), "token: ${API_TOKEN}")

    def test_pack_never_cuts(self):
        blocks = ["x" * 30, "y" * 30, "z" * 100]
        parts = c.pack(blocks, limit=70)
        self.assertEqual([b for p in parts for b in p], blocks)
        self.assertEqual(len(parts), 2)

    def test_scenes_window(self):
        def at(i, minute):
            return {"id": str(i), "timestamp_utc": f"2026-12-01T15:{minute:02d}:00+00:00"}
        chan = [at(1, 0), at(2, 11), at(3, 20), at(4, 31), at(5, 45)]
        (group, ctx), = c.scenes([chan[2]], chan)
        self.assertEqual([x["id"] for x in ctx], ["2", "3"])


if __name__ == "__main__":
    unittest.main()
