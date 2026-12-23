"""Parsing entries, updates and replies of option alerts."""
import unittest

from alert_parser import AlertBook, format_gain, parse_entry, parse_reply_gain, parse_update


class TestAlertParser(unittest.TestCase):
    def test_bto_entry_with_ticker_and_expiry(self):
        e = parse_entry("BTO $QQQ 720p 10/19 @0.70")
        self.assertEqual((e["ticker"], e["strike"], e["right"], e["expiry"], e["entry"]),
                         ("QQQ", "720", "P", "10/19", 0.70))

    def test_lotto_entry_in_cents_and_plain_strike(self):
        self.assertEqual(parse_entry("Lotto 715P @ 50")["entry"], 0.50)
        e = parse_entry("715C @ 0.50")
        self.assertEqual((e["ticker"], e["strike"], e["right"], e["entry"]), ("", "715", "C", 0.50))

    def test_update_line(self):
        u = parse_update("$QQQ @1.23 from 0.70 | +75%")
        self.assertEqual((u["ticker"], u["price"], u["entry"], u["gain"]), ("QQQ", 1.23, 0.70, 75.0))
        self.assertAlmostEqual(parse_update("$QQQ @1.40 from 0.70")["gain"], 100.0)

    def test_reply_gain_and_noise(self):
        self.assertEqual(parse_reply_gain("256% 2 baggs"), {"gain": 256.0, "note": "2 baggs"})
        self.assertIsNone(parse_entry("good morning everyone"))
        self.assertIsNone(parse_update("QQQ looks weak"))
        self.assertEqual(format_gain(100.0), "+100%")

    def test_updates_edit_in_place_without_duplicates(self):
        book = AlertBook()
        alert, kind = book.ingest({"id": "1", "channel_id": "9", "content": "BTO $QQQ 720p 10/19 @0.70"})
        self.assertEqual((kind, alert.label, alert.entry), ("created", "$QQQ 720P", 0.70))
        for i, line in enumerate(["$QQQ @0.92 from 0.70 | +31%", "$QQQ @1.23 from 0.70 | +75%",
                                  "$QQQ @1.40 from 0.70 | +100%"], start=2):
            _a, kind = book.ingest({"id": str(i), "channel_id": "9", "content": line})
            self.assertEqual(kind, "updated")
        self.assertEqual(len(book), 1)
        self.assertEqual(book.alerts[0].gain_text, "+100%")
        # Same update replayed (reconnect / history) is ignored; other channels do not match.
        self.assertEqual(book.ingest({"id": "4", "channel_id": "9", "content": "$QQQ @1.40 from 0.70 | +100%"}), (None, ""))
        self.assertEqual(book.ingest({"id": "5", "channel_id": "8", "content": "$QQQ @1.40 from 0.70"}), (None, ""))

    def test_reply_updates_by_referenced_message(self):
        book = AlertBook()
        book.ingest({"id": "10", "channel_id": "9", "content": "Lotto 715P @ 50"})
        for i, text in enumerate(["34%", "84%", "256% 2 baggs"], start=11):
            alert, kind = book.ingest({"id": str(i), "channel_id": "9", "content": text,
                                       "referenced_message": {"id": "10", "content": "Lotto 715P @ 50"}})
            self.assertEqual(kind, "updated")
        self.assertEqual(len(book), 1)
        self.assertEqual((alert.label, alert.entry, alert.gain_text, alert.note),
                         ("715P", 0.50, "+256%", "2 baggs"))

    def test_reply_to_unseen_entry_creates_it(self):
        book = AlertBook()
        alert, kind = book.ingest({"id": "21", "channel_id": "9", "content": "84%",
                                   "referenced_message": {"id": "20", "content": "715C @ 0.50"}})
        self.assertEqual((kind, alert.alert_id, alert.gain_text), ("updated", "20", "+84%"))


if __name__ == "__main__":
    unittest.main()
