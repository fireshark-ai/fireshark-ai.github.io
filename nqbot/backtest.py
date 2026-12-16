"""Test de strategie op oude koersen.

    python -m nqbot.backtest                    # bron en markt uit .env
    python -m nqbot.backtest --source yahoo --symbol NQ=F --trades
    python -m nqbot.backtest --csv data.csv --grid
"""

from __future__ import annotations

import argparse
import itertools
from dataclasses import replace

import pandas as pd

from .config import settings
from .data import csv_bars, daily_series, get_bars, save_csv, yahoo_bars
from .market_calendar import is_trading_day, params_for
from .strategy import Params, Trade, infer_interval, run_day, split_days, trend_side


def cost_points(t: Trade, cost_pct: float) -> float:
    """Kosten van een hele trade (in en uit) in indexpunten."""
    return t.entry * cost_pct / 100 * 2


def daily_closes(bars: pd.DataFrame) -> pd.Series:
    """Slotkoers per dag: de laatste close van elke dag."""
    return bars["close"].groupby(bars.index.date).last()


def backtest(bars: pd.DataFrame, p: Params, cost_pct: float = 0.0,
             daily: pd.Series | None = None) -> tuple[list[Trade], dict]:
    """`daily`: slotkoersen per dag voor het trendfilter. Zonder `daily` worden ze uit de
    bars zelf gehaald; de eerste `trend_days` dagen hebben dan nog geen trend en tellen niet mee."""
    interval = infer_interval(bars)
    daily = daily_closes(bars) if daily is None else daily
    trades = []
    for day, group in split_days(bars):
        if not is_trading_day(day):
            continue
        side = None
        if p.trend_days > 0:
            side = trend_side(daily, day, p.trend_days)
            if side is None:
                continue
        t = run_day(group, day, params_for(day, p), interval, side)
        if t is None:
            continue
        if t.is_open:  # data hield op voor het einde van de dag
            t.exit, t.exit_time, t.reason = float(group["close"].iloc[-1]), group.index[-1], "eod"
        trades.append(t)
    n_days = sum(1 for d, _ in split_days(bars) if is_trading_day(d)
                 and (p.trend_days <= 0 or trend_side(daily, d, p.trend_days) is not None))
    return trades, stats(trades, cost_pct, n_days=n_days)


def stats(trades: list[Trade], cost_pct: float, n_days: int) -> dict:
    rs = pd.Series([t.r_multiple(cost_points(t, cost_pct)) for t in trades], dtype=float)
    if rs.empty:
        return {"dagen": n_days, "trades": 0}
    equity = rs.cumsum()
    gains, losses = rs[rs > 0].sum(), -rs[rs < 0].sum()
    return {
        "dagen": n_days,
        "trades": len(rs),
        "winst%": round((rs > 0).mean() * 100, 1),
        "gem_R": round(rs.mean(), 3),
        "totaal_R": round(rs.sum(), 2),
        "profit_factor": round(gains / losses, 2) if losses else float("inf"),
        "max_dd_R": round((equity.cummax().clip(lower=0) - equity).max(), 2),
        "long": sum(t.side == "long" for t in trades),
        "short": sum(t.side == "short" for t in trades),
        "uitkomst": pd.Series([t.reason for t in trades]).value_counts().to_dict(),
    }


def grid(bars: pd.DataFrame, base: Params, cost_pct: float, daily: pd.Series | None = None) -> pd.DataFrame:
    """Een paar varianten naast elkaar. Werkt alleen de beste variant goed en de rest
    slecht, dan is dat meestal toeval en geen echte voorsprong."""
    rows = []
    step = int(infer_interval(bars).total_seconds() // 60)
    lengths = [m for m in (15, 30, 60) if m % step == 0]
    for or_m, rr, stop, trend in itertools.product(lengths, [1.0, 1.5, 2.0], ["mid", "range"],
                                                    [base.trend_days, 0]):
        p = replace(base, or_minutes=or_m, rr=rr, stop_mode=stop, trend_days=trend)
        _, s = backtest(bars, p, cost_pct, daily)
        rows.append({"or_min": or_m, "rr": rr, "stop": stop, "trend": trend,
                     **{k: s.get(k) for k in ["trades", "winst%", "gem_R", "totaal_R",
                                              "profit_factor", "max_dd_R"]}})
    return pd.DataFrame(rows)


def main() -> None:
    s = settings()
    ap = argparse.ArgumentParser(description="Backtest van de NQ opening range breakout")
    ap.add_argument("--source", default="yahoo", help="databron (standaard yahoo: Vest bewaart maar ~2 dagen)")
    ap.add_argument("--symbol", default="^NDX", help="bijvoorbeeld ^NDX of NQ=F")
    ap.add_argument("--interval", default=None, help="5m of 1h (standaard: INTERVAL uit .env)")
    ap.add_argument("--range", default=None, help="hoe ver terug, bijv. 60d of 730d (1h kan tot 730d)")
    ap.add_argument("--csv", help="lees candles uit dit CSV-bestand")
    ap.add_argument("--save", help="sla de opgehaalde candles op als CSV")
    ap.add_argument("--trades", action="store_true", help="toon elke trade")
    ap.add_argument("--grid", action="store_true", help="vergelijk een paar varianten")
    a = ap.parse_args()

    interval = a.interval or s.interval
    daily = None
    if a.csv:
        bars = csv_bars(a.csv)
    else:
        source, symbol = a.source, a.symbol
        range_ = a.range or ("730d" if interval.endswith("h") else "60d")
        bars = get_bars(source, symbol, interval, range_)
        if source == "yahoo":
            daily = daily_series(yahoo_bars(symbol, "1d", "5y"))
    if a.save:
        save_csv(bars, a.save)
    print(f"Data: {len(bars)} bars, {bars.index[0]} t/m {bars.index[-1]}")
    print(f"Kosten: {s.cost_pct}% per kant\n")

    trades, st = backtest(bars, s.params, s.cost_pct, daily)
    if a.trades:
        for t in trades:
            r = t.r_multiple(cost_points(t, s.cost_pct))
            print(f"{t.day} {t.side:5} in {t.entry_time:%H:%M} {t.entry:9.2f} "
                  f"stop {t.stop:9.2f} doel {t.target:9.2f} -> {t.reason:6} {t.exit:9.2f} {r:+.2f}R")
        print()
    for k, v in st.items():
        print(f"{k:>14}: {v}")
    if trades:
        print(f"\nMet {s.risk_pct}% risico per trade is dat ongeveer "
              f"{st['totaal_R'] * s.risk_pct:+.1f}% op je account (zonder rente-op-rente).")
    if a.grid:
        print("\nVarianten:")
        print(grid(bars, s.params, s.cost_pct, daily).to_string(index=False))


if __name__ == "__main__":
    main()
