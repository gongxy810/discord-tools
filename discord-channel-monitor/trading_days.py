"""NYSE trading days, from the exchange's holiday rules. A calendar library would load pandas and
numpy (~650 MB reserved, ~50 MB of RAM, 1 s at start) just to answer this. One-off closures
(e.g. a day of mourning) are not known: that day then counts as a trading day."""
import zoneinfo
from datetime import date, datetime, time, timedelta
from functools import lru_cache

NY_TZ = zoneinfo.ZoneInfo("America/New_York")


def _nth_weekday(year, month, weekday, n):
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))


def _easter(year):
    a, b, c = year % 19, year // 100, year % 100
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    k = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * k) // 451
    month, day = divmod(h + k - 7 * m + 114, 31)
    return date(year, month, day + 1)


@lru_cache(maxsize=4)
def market_holidays(year: int) -> frozenset:
    """Weekdays of `year` on which the NYSE is closed all day (rules since 2022)."""
    days = {
        _nth_weekday(year, 1, 0, 3),                           # Martin Luther King Jr. Day
        _nth_weekday(year, 2, 0, 3),                           # Washington's Birthday
        _easter(year) - timedelta(days=2),                     # Good Friday
        _nth_weekday(year, 6, 0, 1) - timedelta(days=7),       # Memorial Day: last Monday of May
        _nth_weekday(year, 9, 0, 1),                           # Labor Day
        _nth_weekday(year, 11, 3, 4),                          # Thanksgiving
    }
    for month, day in ((1, 1), (6, 19), (7, 4), (12, 25)):
        fixed = date(year, month, day)
        if fixed.weekday() == 6:                               # Sunday: closed on Monday
            fixed += timedelta(days=1)
        elif fixed.weekday() == 5 and month != 1:              # Saturday: Friday; not for New Year
            fixed -= timedelta(days=1)
        days.add(fixed)
    return frozenset(days)


def is_trading_day(day: date) -> bool:
    return day.weekday() < 5 and day not in market_holidays(day.year)


@lru_cache(maxsize=8)
def _trading_days_until(day: date) -> tuple:
    days = []
    while len(days) < 3:
        if is_trading_day(day):
            days.append(day)
        day -= timedelta(days=1)
    return tuple(reversed(days))


def recent_trading_days(now=None):
    """The current NY session (if any) and the preceding sessions, three total."""
    return _trading_days_until((now or datetime.now(NY_TZ)).astimezone(NY_TZ).date())


def history_window_start(now=None):
    return datetime.combine(recent_trading_days(now)[0], time.min, NY_TZ)
