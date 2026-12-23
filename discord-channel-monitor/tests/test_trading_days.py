"""NYSE trading days."""
import unittest
from datetime import date, datetime

from trading_days import NY_TZ, is_trading_day, recent_trading_days

NOW = datetime(2026, 9, 28, 12, tzinfo=NY_TZ)


class TestTradingDays(unittest.TestCase):
    def test_calendar_skips_weekend_and_market_holiday(self):
        self.assertEqual([str(d) for d in recent_trading_days(NOW)],
                         ['2026-09-24', '2026-09-25', '2026-09-28'])
        holiday = datetime(2026, 9, 7, 12, tzinfo=NY_TZ)
        self.assertEqual([str(d) for d in recent_trading_days(holiday)],
                         ['2026-09-02', '2026-09-03', '2026-09-04'])
        for closed in (date(2026, 1, 1), date(2026, 4, 3), date(2026, 6, 19), date(2026, 7, 3), date(2026, 12, 25),
                       date(2027, 6, 18), date(2027, 7, 5), date(2027, 12, 24)):
            self.assertFalse(is_trading_day(closed), closed)
        for open_ in (date(2027, 12, 31), date(2026, 11, 27), date(2026, 12, 24)):   # New Year on a Saturday; half days
            self.assertTrue(is_trading_day(open_), open_)


if __name__ == "__main__":
    unittest.main()
