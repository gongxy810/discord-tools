import zoneinfo
from datetime import datetime, time, timedelta
from functools import lru_cache
import exchange_calendars as xcals

NY_TZ = zoneinfo.ZoneInfo("America/New_York")

@lru_cache(maxsize=4)
def market_calendar(year: int):
    return xcals.get_calendar("XNYS", start=f"{year - 1}-01-01", end=f"{year + 1}-12-31")

def recent_trading_days(now=None):
    """The current NY session (if any) and the preceding sessions, three total."""
    now = (now or datetime.now(NY_TZ)).astimezone(NY_TZ)
    sessions = market_calendar(now.year).sessions_in_range(
        now.date() - timedelta(days=30), now.date())
    return tuple(s.date() for s in sessions[-3:])

def history_window_start(now=None):
    return datetime.combine(recent_trading_days(now)[0], time.min, NY_TZ)
