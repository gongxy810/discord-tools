import os
import sys
import unittest
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.notification.keyword_filter import collect_tweet_texts, dump_keywords, load_keywords, matches_keywords, parse_keywords


class TestParse(unittest.TestCase):
    def test_clear(self):
        for v in (None, '', '  ', 'clear', ' CLEAR ', ',,'):
            self.assertIsNone(parse_keywords(v))

    def test_split_and_dedupe(self):
        self.assertEqual(parse_keywords('SPY, QQQ ,spy，SPX,'), ['SPY', 'QQQ', 'SPX'])

    def test_roundtrip(self):
        kws = ['SPY', '美股']
        self.assertEqual(load_keywords(dump_keywords(kws)), kws)
        self.assertEqual(load_keywords(None), [])
        self.assertEqual(load_keywords('not json'), [])


class TestMatch(unittest.TestCase):
    def test_empty_keywords_match_all(self):
        self.assertTrue(matches_keywords(['anything'], []))

    def test_ticker(self):
        for text in ('SPY up', 'buy $SPY now', 'spy.', '(SPY)', 'x\nSPY'):
            self.assertTrue(matches_keywords([text], ['SPY']), text)
        for text in ('espy', 'spyder', 'SPYX', 'a_spy', 'no match'):
            self.assertFalse(matches_keywords([text], ['SPY']), text)

    def test_dollar_keyword(self):
        self.assertTrue(matches_keywords(['$SPY up'], ['$SPY']))

    def test_chinese_substring(self):
        self.assertTrue(matches_keywords(['今日美股大涨'], ['美股']))
        self.assertFalse(matches_keywords(['今日A股大涨'], ['美股']))

    def test_any_text_any_keyword(self):
        self.assertTrue(matches_keywords([None, 'hello', 'qqq rally'], ['SPY', 'QQQ']))
        self.assertFalse(matches_keywords([None, ''], ['SPY']))


class TestCollect(unittest.TestCase):
    def test_collect(self):
        tweet = NS(text='main', quoted_tweet=NS(text='quote'), retweeted_tweet=None)
        self.assertEqual(collect_tweet_texts(tweet, NS(text='parent')), ['main', 'quote', 'parent'])

    def test_missing_parts(self):
        tweet = NS(text='main', quoted_tweet=None, retweeted_tweet=None)
        self.assertEqual(collect_tweet_texts(tweet), ['main'])
        self.assertEqual(collect_tweet_texts(NS(text=None)), [])
