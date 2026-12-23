"""Entry / trim / stop-out / comment detection, also from embeds, and what Favorites do with it."""
import tempfile
import unittest
from pathlib import Path

from alert_parser import classify_message, embed_text, message_text
from discord_listener import with_embed_text
from favorites import FavoritesModel
from history_store import HistoryStore

FAV = "1300000000000000001"


def embed_msg(title, description="", fields=None, i=1, content=""):
    return {"id": str(2000 + i), "channel_id": FAV, "content": content,
            "timestamp": f"2026-12-10T15:{i:02d}:00+00:00", "author": {"username": "RyansTrading Alert Bot"},
            "embeds": [{"title": title, "description": description, "fields": fields or []}]}


class TestSignalClassification(unittest.TestCase):
    def check(self, cases):
        for item, want in cases:
            self.assertEqual(classify_message(item), want, item)

    def test_spoken_and_priced_entries(self):
        self.check([
            ("@everyone I'm taking IWM 266p", "entry"),
            ("$SPX 7430c @ 2.4", "entry"),
            ("calls spx 7430 @ 2.4", "entry"),
            ("Lotto 715P @ 50", "entry"),
            ("BTO $QQQ 720p 10/19 @0.70", "entry"),
            ("long SPY 600c", "entry"),
            ("short QQQ 500p here", "entry"),
            ("puts SPY 590 @ .80", "entry"),
            ("IWM C 266 in", "entry"),
        ])

    def test_updates_and_recaps_are_not_entries(self):
        self.check([
            ("34%", ""), ("84%", ""), ("256% 2 baggs", ""),
            ("Monday = SPY for 100%+", ""),
            ("$QQQ @1.23 from 0.70 | +75%", ""),
            ("looking at 715P maybe", ""), ("gm", ""), ("", ""),
        ])

    def test_trim_and_stop_out(self):
        self.check([
            ("Great start! Let's break these lows for a trim", "trim"),
            ("Trimming half here", "trim"),
            ("trimmed 720p here", "trim"),
            ("scaling out, leaving runners", "trim"),
            ("Stopped out at b/e", "stop_out"),
            ("Stop out here", "stop_out"),
            ("stop hit", "stop_out"),
            ("hit my stop on that one", "stop_out"),
            ("All out", "stop_out"),
            ("STC 715P @ 1.80", "stop_out"),
        ])
        self.assertNotEqual(classify_message("Trimming half here"), "entry")

    def test_comment_embed_is_never_an_entry(self):
        for text in ("Watchujg calls off 5m 9ema", "Watching 10m for entry now", "SPX 7430c looks good"):
            m = embed_msg("COMMENT", text)
            self.assertEqual(classify_message(m), "comment", text)
            self.assertNotEqual(classify_message(m), "entry")

    def test_entry_embed_is_an_entry(self):
        self.assertEqual(classify_message(embed_msg("ENTRY", "$SPX 7430c @ 2.4")), "entry")
        self.assertEqual(classify_message(embed_msg("ENTRY", "Adding here off 15m @ 1.3")), "entry")
        self.assertEqual(classify_message(embed_msg("ENTRY", "", [{"name": "Contract", "value": "SPX 7430C"}])), "entry")
        self.assertEqual(classify_message(embed_msg("ENTRY", "no contract or price yet")), "")

    def test_embed_text_extraction(self):
        m = embed_msg("ENTRY", "$SPX 7430c @ 2.4", [{"name": "Risk", "value": "small size"}], content="@everyone")
        m["embeds"][0]["footer"] = {"text": "RyansTrading"}
        text = embed_text(m)
        for part in ("ENTRY", "$SPX 7430c @ 2.4", "Risk: small size", "RyansTrading"):
            self.assertIn(part, text)
        self.assertTrue(message_text(m).startswith("@everyone"))
        self.assertIn("ENTRY", with_embed_text(dict(m))["embed_text"])
        self.assertNotIn("embed_text", with_embed_text({"content": "plain"}))

    def test_history_keeps_embed_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = HistoryStore(str(Path(tmp) / "h.sqlite3"))
            store.save(FAV, [embed_msg("ENTRY", "$SPX 7430c @ 2.4")])
            row = store.recent(FAV, 5)[0]
            self.assertIn("$SPX 7430c @ 2.4", row["embed_text"])
            self.assertEqual(classify_message(row), "entry")

    def test_favorites_pin_entry_embed_but_not_comment_or_trim(self):
        m = FavoritesModel([{"channel_id": FAV}])
        self.assertFalse(m.add_message(embed_msg("COMMENT", "Watching 10m for entry now", i=1)))
        self.assertIsNone(m.pin(FAV))
        self.assertTrue(m.add_message(embed_msg("ENTRY", "$SPX 7430c @ 2.4", i=2)))
        self.assertIn("$SPX 7430c @ 2.4", m.pin(FAV)["content"])     # embed text is shown
        self.assertFalse(m.add_message(embed_msg("COMMENT", "Watchujg calls off 5m 9ema", i=3)))
        self.assertFalse(m.add_message({"id": "2004", "channel_id": FAV, "content": "Trimming half here"}))
        self.assertIn("$SPX 7430c @ 2.4", m.pin(FAV)["content"])
        self.assertEqual(m.feed(FAV)[0]["kind"], "trim")
        self.assertTrue(m.add_message({"id": "2005", "channel_id": FAV, "content": "Stopped out at b/e"}))
        self.assertEqual(m.pin(FAV)["status"], "stop_out")
        self.assertIn("$SPX 7430c @ 2.4", m.pin(FAV)["content"])     # still the same entry


if __name__ == "__main__":
    unittest.main()
