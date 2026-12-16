"""Opening Range Breakout (ORB) voor de Nasdaq 100.

Het idee in gewone woorden:
1. De Amerikaanse beurs opent om 09:30 New Yorkse tijd (15:30 in Nederland).
2. We kijken naar de hoogste en laagste koers van de eerste minuten: de "opening range".
3. Sluit een candle daarna boven de hoogste koers, dan gaan we long (koop).
   Sluit er een onder de laagste koers, dan gaan we short (verkoop).
4. Alleen in de richting van de trend: stond de slotkoers van gisteren boven het gemiddelde
   van de laatste 20 dagen, dan alleen long; stond hij eronder, dan alleen short. Is de
   eerste breakout van de dag tegen de trend in, dan doen we die dag niets.
5. De stop-loss ligt in het midden van de range, het doel op `rr` keer het risico.
6. Maximaal een trade per dag. Wat dan nog open staat, sluiten we voor het einde van de dag.

Alle functies werken op candles (bars) met een tijdzone-bewuste index in New Yorkse tijd.
Een bar heeft de starttijd als index en de kolommen open, high, low, close.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

import pandas as pd

NY = "America/New_York"


@dataclass(frozen=True)
class Params:
    session_open: time = time(9, 30)
    or_minutes: int = 60            # lengte van de opening range
    entry_until: time = time(11, 30)  # na dit tijdstip geen nieuwe instap meer
    exit_at: time = time(15, 55)    # alles wat nog open staat sluiten
    stop_mode: str = "mid"          # "mid": stop in het midden van de range, "range": aan de overkant
    rr: float = 1.5                 # doel = rr keer het risico
    max_range_pct: float = 1.5      # dag overslaan als de range breder is dan dit % van de koers
    min_range_pct: float = 0.05     # dag overslaan als de range smaller is dan dit %
    trend_days: int = 20            # trendfilter: gemiddelde over zoveel dagen (0 = uit)


@dataclass
class Trade:
    day: date
    side: str                 # "long" of "short"
    entry_time: pd.Timestamp  # sluittijd van de bar die de breakout gaf
    entry: float
    stop: float
    target: float
    range_high: float
    range_low: float
    exit_time: pd.Timestamp | None = None
    exit: float | None = None
    reason: str | None = None  # "stop", "target" of "time"

    @property
    def risk(self) -> float:
        return abs(self.entry - self.stop)

    @property
    def is_open(self) -> bool:
        return self.exit is None

    def points(self) -> float:
        if self.exit is None:
            raise ValueError("trade is nog open")
        sign = 1 if self.side == "long" else -1
        return sign * (self.exit - self.entry)

    def r_multiple(self, cost_points: float = 0.0) -> float:
        return (self.points() - cost_points) / self.risk


def _at(day: date, t: time) -> pd.Timestamp:
    return pd.Timestamp(datetime.combine(day, t)).tz_localize(NY)


def infer_interval(bars: pd.DataFrame) -> timedelta:
    """De lengte van een bar: de kleinste afstand tussen twee opeenvolgende starttijden."""
    if len(bars) < 2:
        raise ValueError("te weinig bars om de interval te bepalen")
    return pd.Series(bars.index).diff().dropna().min().to_pytimedelta()


def closed_bars(bars: pd.DataFrame, now: pd.Timestamp, interval: timedelta) -> pd.DataFrame:
    """Alleen bars die al gesloten zijn. De bar die nog loopt mag niet meetellen."""
    return bars[bars.index + interval <= now]


def opening_range(day_bars: pd.DataFrame, day: date, p: Params, interval: timedelta):
    """(high, low) van de opening range, of None als die nog niet compleet is."""
    start = _at(day, p.session_open)
    end = start + timedelta(minutes=p.or_minutes)
    rng = day_bars[(day_bars.index >= start) & (day_bars.index < end)]
    expected = int(timedelta(minutes=p.or_minutes) / interval)
    if len(rng) < expected or expected == 0:
        return None
    return float(rng["high"].max()), float(rng["low"].min())


def trend_side(daily_close: pd.Series, day: date, n: int) -> str | None:
    """"long" als de laatste slotkoers voor `day` boven het gemiddelde van de laatste `n`
    slotkoersen ligt, anders "short". None als er te weinig dagen zijn.
    `daily_close` heeft datums (date) als index."""
    prev = daily_close[[d < day for d in daily_close.index]]
    if n <= 0 or len(prev) < n:
        return None
    return "long" if prev.iloc[-1] > prev.iloc[-n:].mean() else "short"


def run_day(day_bars: pd.DataFrame, day: date, p: Params, interval: timedelta,
            allowed_side: str | None = None) -> Trade | None:
    """Speel een dag af. Geeft de trade terug (eventueel nog open), of None als er geen was.
    Met `allowed_side` ("long" of "short") telt alleen een eerste breakout in die richting.

    `day_bars` mogen alleen gesloten bars bevatten; dan geeft deze functie live
    precies hetzelfde antwoord als in de backtest.
    """
    rng = opening_range(day_bars, day, p, interval)
    if rng is None:
        return None
    hi, lo = rng
    mid = (hi + lo) / 2
    width_pct = (hi - lo) / mid * 100
    if width_pct > p.max_range_pct or width_pct < p.min_range_pct:
        return None

    or_end = _at(day, p.session_open) + timedelta(minutes=p.or_minutes)
    entry_deadline = _at(day, p.entry_until)
    exit_at = _at(day, p.exit_at)

    after = day_bars[day_bars.index >= or_end]
    trade = None
    for ts, bar in after.iterrows():
        close_time = ts + interval
        if close_time > entry_deadline:
            break
        side = "long" if bar["close"] > hi else "short" if bar["close"] < lo else None
        if side is None:
            continue
        if allowed_side and side != allowed_side:
            return None
        entry = float(bar["close"])
        if p.stop_mode == "mid":
            stop = mid
        else:
            stop = lo if side == "long" else hi
        risk = abs(entry - stop)
        target = entry + p.rr * risk if side == "long" else entry - p.rr * risk
        trade = Trade(day, side, close_time, entry, stop, target, hi, lo)
        break

    if trade is None:
        return None

    for ts, bar in day_bars[day_bars.index >= trade.entry_time].iterrows():
        if ts >= exit_at:
            trade.exit, trade.exit_time, trade.reason = float(bar["open"]), ts, "time"
            break
        o, h, l = float(bar["open"]), float(bar["high"]), float(bar["low"])
        if trade.side == "long":
            hit_stop, hit_target = l <= trade.stop, h >= trade.target
            stop_fill = min(o, trade.stop)    # bij een gat onder de stop: de openingskoers
            target_fill = max(o, trade.target)
        else:
            hit_stop, hit_target = h >= trade.stop, l <= trade.target
            stop_fill = max(o, trade.stop)
            target_fill = min(o, trade.target)
        # Raakt een bar beide, dan nemen we aan dat de stop eerst kwam (voorzichtig).
        if hit_stop:
            trade.exit, trade.exit_time, trade.reason = stop_fill, ts + interval, "stop"
            break
        if hit_target:
            trade.exit, trade.exit_time, trade.reason = target_fill, ts + interval, "target"
            break
    return trade


def split_days(bars: pd.DataFrame):
    """Groepeer bars per handelsdag (New Yorkse datum)."""
    for day, group in bars.groupby(bars.index.date):
        yield day, group
