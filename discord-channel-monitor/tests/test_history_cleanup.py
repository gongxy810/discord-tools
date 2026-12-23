"""The running app deletes stored messages after 10 days, at start and on a new trading day."""
import sqlite3
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

try:
    from window_case import FAV, MessageWindowCase, msg
except ImportError:
    from tests.window_case import FAV, MessageWindowCase, msg
import ui_window as ui


def aged(days, channel="123"):
    when = datetime.now(timezone.utc) - timedelta(days=days)
    return msg(ui.snowflake(when), channel=channel, timestamp=when.isoformat())


class TestHistoryCleanup(MessageWindowCase):
    def stored(self, w):
        return [m["id"] for m in w.history.recent("123", 100)]

    def test_start_removes_old_messages(self):
        w = self.window()
        old, new = aged(11), aged(9)
        w.history.save("123", [old, new])
        w.start_monitoring()
        w._stop_monitoring()
        self.assertEqual(self.stored(w), [new["id"]])

    def test_new_trading_day_removes_old_messages(self):
        w = self.window()
        old, new = aged(11), aged(9)
        w.history.save("123", [old, new])
        w._visible_days = ()
        with mock.patch.object(w, "start_monitoring"):
            w.check_market_status()
        self.assertEqual(self.stored(w), [new["id"]])

    def test_busy_database_does_not_stop_the_app(self):
        w = self.window()
        with mock.patch.object(w.history, "prune", side_effect=sqlite3.OperationalError("locked")):
            w.prune_history()

    def test_quiet_favorite_still_recovers_after_a_drop(self):
        """All its messages were cleaned up: one missed while offline must still be found."""
        w = self.window()
        w._fav_watermark = w.favorite_watermark()
        self.assertIn(FAV, w._fav_watermark)
        missed = aged(-0.001, FAV)
        w.history.save(FAV, [aged(1, FAV), missed])
        with mock.patch.object(w, "favorite_popup"):
            self.assertEqual([m["id"] for m in w.recover_missed_favorites()], [missed["id"]])


if __name__ == "__main__":
    unittest.main()
