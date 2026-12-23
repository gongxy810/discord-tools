"""Strong keywords: whole-word matching, and upgrades of saved lists."""
import unittest

import ui_window as ui


class TestNewKeywords(unittest.TestCase):
    def rules(self):
        from keyword_rules import KeywordRules
        return KeywordRules()

    def test_new_words_match_case_insensitive_with_typos(self):
        r = self.rules()
        for text in ("EMA 21 holding", "Support at 6000", "suport 5990", "FLIP to long", "Resistance 6100",
                     "resistence 6100", "rejected? no, REJECT at highs", "I'm out", "sizing out", "scaled out"):
            self.assertEqual(r.classify(text), "strong", text)

    def test_out_needs_a_whole_word(self):
        r = self.rules()
        for text in ("about the outlook", "without a doubt", "checkout later", "bout of volatility"):
            self.assertEqual(r.classify(text), "", text)

    def test_hits_reported_for_popup_and_bark(self):
        from keyword_rules import strong_hits
        self.assertEqual(strong_hits(self.rules(), "Resistence broke, flip here, ema ok"), ["RESISTENCE", "FLIP", "EMA"])

    def test_merge_keeps_custom_words(self):
        from keyword_rules import merge_new_keywords
        merged = merge_new_keywords("ENTRY|MYWORD|support")
        self.assertTrue(merged.startswith("ENTRY|MYWORD|support|"))
        self.assertEqual(merged.lower().split("|").count("support"), 1)
        for w in ("ema", "suport", "flip", "resistance", "resistence", "reject", "out"):
            self.assertIn(w, merged.split("|"))
        self.assertEqual(merge_new_keywords(""), "")
        self.assertEqual(merge_new_keywords(merged), merged)

    def test_saved_config_migrated_once_and_rest_preserved(self):
        import json, tempfile, os
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "c.json")
            with open(path, "w") as f:
                json.dump({"strong_keywords": "ENTRY|MYWORD", "font_scale": 1.3, "bark_group": "g", "window_width": 500}, f)
            with mock.patch.object(ui, "CONFIG_PATH", path), mock.patch.object(ui, "get_default_discord_token", return_value=""):
                cfg = ui.load_config()
                self.assertTrue(cfg["strong_keywords"].startswith("ENTRY|MYWORD|"))
                self.assertIn("resistence", cfg["strong_keywords"])
                self.assertEqual((cfg["font_scale"], cfg["bark_group"]), (1.3, "g"))
                cfg["strong_keywords"] = "ENTRY|MYWORD"           # user removes the new words later
                with open(path, "w") as f:
                    json.dump(cfg, f)
                self.assertEqual(ui.load_config()["strong_keywords"], "ENTRY|MYWORD")


class TestTickerAndDirectionKeywords(unittest.TestCase):
    def rules(self):
        from keyword_rules import KeywordRules
        return KeywordRules()

    def test_hits(self):
        r = self.rules()
        for text in ("$MU breakout", "MU", "mu 100c", "Call", "CALLS", "puts", "going LONG", "short here", "$TSLA", "NVDA",
                     "amzn", "AAPL 230c", "$SPY 600C", "iwm", "QQQ", "spy 691P"):
            self.assertEqual(r.classify(text), "strong", text)

    def test_no_false_positives_inside_words(self):
        r = self.rules()
        for text in ("must", "much", "recall", "called", "output", "input", "along", "belong", "shortly", "shortage",
                     "calling", "muted", "spyware", "iwmx"):
            self.assertEqual(r.classify(text), "", text)

    def test_contracts_still_recognised(self):
        from signal_tools import extract_contract
        self.assertEqual(extract_contract("SPY 600C"), "SPY 600c")
        self.assertEqual(extract_contract("258p"), "258p")

    def test_hit_labels(self):
        from keyword_rules import strong_hits
        self.assertEqual(strong_hits(self.rules(), "$NVDA calls, going long"), ["NVDA", "CALLS", "LONG"])

    def test_migration_from_each_version(self):
        from keyword_rules import migrate_keywords
        v1 = migrate_keywords("ENTRY|MYWORD", 1)
        self.assertTrue(v1.startswith("ENTRY|MYWORD|"))
        for w in ("resistence", "out", "calls?", "mu", "aapl"):
            self.assertIn(w, v1.split("|"))
        v2 = migrate_keywords("ENTRY|ema|MYWORD", 2)           # set 2 not re-added
        self.assertNotIn("support", v2.split("|"))
        self.assertIn("nvda", v2.split("|"))
        self.assertEqual(migrate_keywords("ENTRY|call|SPY", 2).lower().split("|").count("spy"), 1)
        self.assertEqual(migrate_keywords("ENTRY|calls?|mu", 2).split("|").count("calls?"), 1)
        self.assertEqual(migrate_keywords("", 1), "")
        self.assertEqual(migrate_keywords(v1, 3), v1)


class TestActionAndExtremeKeywords(unittest.TestCase):
    def rules(self):
        from keyword_rules import KeywordRules
        return KeywordRules()

    def test_hits(self):
        r = self.rules()
        for text in ("Enter here", "ENTER", "add on dip", "Add", "HOLD", "hold 600", "Candle close", "candles", "LOD", "lod held",
                     "HOD break", "new hod!", "Entry 600c"):
            self.assertEqual(r.classify(text), "strong", text)

    def test_no_false_positives_inside_words(self):
        r = self.rules()
        for text in ("entered", "enterprise", "center", "address", "added", "adding", "holding", "threshold", "withhold",
                     "candlestick", "plod", "shod", "method", "holds", "holder"):
            self.assertEqual(r.classify(text), "", text)

    def test_v4_migration_keeps_choices(self):
        from keyword_rules import migrate_keywords, KEYWORDS_VERSION
        self.assertEqual(KEYWORDS_VERSION, 4)
        v3 = migrate_keywords("TRIM|MYWORD|mu", 3)                  # user dropped ENTRY earlier
        self.assertTrue(v3.startswith("TRIM|MYWORD|mu|"))
        self.assertNotIn("ENTRY", v3.upper().split("|"))
        for w in ("enter", "add", "hold", "candles?", "lod", "hod"):
            self.assertIn(w, v3.split("|"))
        self.assertNotIn("support", v3.split("|"))                 # older sets are not re-added
        self.assertEqual(migrate_keywords("ADD|hod", 3).lower().split("|").count("add"), 1)
        self.assertEqual(migrate_keywords(v3, 4), v3)


if __name__ == "__main__":
    unittest.main()
