import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.notification.utils import get_rate_limit_wait


class TestRateLimitWait(unittest.TestCase):
    def test_uses_retry_after_with_buffer(self):
        self.assertEqual(get_rate_limit_wait(120, 5), (125, True))
        self.assertEqual(get_rate_limit_wait('30', 5), (35, True))
        self.assertEqual(get_rate_limit_wait(0.5, 5), (5.5, True))

    def test_fallback(self):
        for v in (None, 0, -3, 'abc', '', float('nan'), float('inf')):
            self.assertEqual(get_rate_limit_wait(v, 5), (300, False), v)
