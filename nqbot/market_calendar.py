"""Op welke dagen de Amerikaanse aandelenbeurs open is.

Vest-perpetuals kunnen ook handelen als Wall Street dicht is. Op die dagen is er geen
echte opening, dus de bot neemt dan geen trade.
"""

from __future__ import annotations

from datetime import date, time, timedelta

from pandas.tseries.holiday import (
    AbstractHolidayCalendar, GoodFriday, Holiday, USLaborDay, USMartinLutherKingJr,
    USMemorialDay, USPresidentsDay, USThanksgivingDay, nearest_workday, sunday_to_monday,
)


class NYSEHolidays(AbstractHolidayCalendar):
    rules = [
        Holiday("Nieuwjaar", month=1, day=1, observance=sunday_to_monday),
        USMartinLutherKingJr,
        USPresidentsDay,
        GoodFriday,
        USMemorialDay,
        Holiday("Juneteenth", month=6, day=19, start_date="2022-01-01", observance=nearest_workday),
        Holiday("Onafhankelijkheidsdag", month=7, day=4, observance=nearest_workday),
        USLaborDay,
        USThanksgivingDay,
        Holiday("Kerst", month=12, day=25, observance=nearest_workday),
    ]


_cache: dict[int, set[date]] = {}


def holidays(year: int) -> set[date]:
    if year not in _cache:
        hs = NYSEHolidays().holidays(f"{year}-01-01", f"{year}-12-31")
        _cache[year] = {d.date() for d in hs}
    return _cache[year]


def is_trading_day(day: date) -> bool:
    return day.weekday() < 5 and day not in holidays(day.year)


def close_time(day: date) -> time:
    """16:00, of 13:00 op de halve dagen rond Thanksgiving, kerst en 4 juli."""
    thanksgiving = next(d for d in holidays(day.year) if d.month == 11)
    half_days = {thanksgiving + timedelta(days=1)}
    for d in (date(day.year, 12, 24), date(day.year, 7, 3)):
        if d.weekday() < 5 and d not in holidays(day.year):
            half_days.add(d)
    return time(13, 0) if day in half_days else time(16, 0)


def params_for(day: date, p):
    """De strategie-instellingen voor deze dag: op een halve dag eerder sluiten."""
    from dataclasses import replace
    from datetime import datetime

    close = datetime.combine(day, close_time(day)) - timedelta(minutes=5)
    return replace(p, exit_at=min(p.exit_at, close.time()))
