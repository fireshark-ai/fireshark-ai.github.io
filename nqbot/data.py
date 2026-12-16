"""Koersdata ophalen. Elke functie geeft een DataFrame met kolommen open, high, low, close,
en de starttijd van elke bar als index in New Yorkse tijd."""

from __future__ import annotations

import pandas as pd
import requests

from .strategy import NY

COLUMNS = ["open", "high", "low", "close"]
UA = {"User-Agent": "Mozilla/5.0 (nq-bot)"}


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    df = df[COLUMNS].astype(float).dropna()
    df = df[~df.index.duplicated(keep="last")].sort_index()
    return df


def yahoo_bars(symbol: str = "^NDX", interval: str = "5m", range_: str = "60d") -> pd.DataFrame:
    """Candles van Yahoo Finance. ^NDX (de Nasdaq 100-index) is daar realtime; dat is ook
    de index die NAS100-PERP op Vest volgt. Futures zoals NQ=F lopen ongeveer 10 minuten
    achter: niet geschikt voor live signalen. Yahoo geeft 5-minuten-data voor maximaal
    de laatste 60 dagen."""
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
    r = requests.get(url, params={"interval": interval, "range": range_}, headers=UA, timeout=30)
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    idx = pd.to_datetime(res["timestamp"], unit="s", utc=True).tz_convert(NY)
    df = pd.DataFrame({c: q[c] for c in COLUMNS}, index=idx)
    # Yahoo zet soms een losse "nu"-koers achteraan met een scheve tijd (bijv. 14:47:42).
    # Alleen bars die op een vast raster liggen (gerekend vanaf de eerste bar) tellen mee.
    if interval[-1] in "mh" and len(df):
        step = int(interval[:-1]) * (60 if interval.endswith("h") else 1)
        minutes = (df.index - df.index[0]).total_seconds() / 60
        df = df[(df.index.second == 0) & (minutes % step == 0)]
    return _clean(df)


def daily_series(daily_bars: pd.DataFrame) -> pd.Series:
    """Slotkoersen per dag (datum als index) uit dagcandles."""
    return pd.Series(daily_bars["close"].values, index=daily_bars.index.date)


def csv_bars(path: str) -> pd.DataFrame:
    """Candles uit een CSV met kolommen time, open, high, low, close."""
    df = pd.read_csv(path)
    idx = pd.to_datetime(df["time"], utc=True).dt.tz_convert(NY)
    return _clean(df.set_index(idx))


def save_csv(df: pd.DataFrame, path: str) -> None:
    out = df.copy()
    out.index = out.index.tz_convert("UTC")
    out.index.name = "time"
    out.to_csv(path)


def get_bars(source: str, symbol: str, interval: str = "5m", range_: str = "60d") -> pd.DataFrame:
    if source == "yahoo":
        return yahoo_bars(symbol, interval, range_)
    if source == "vest":
        return vest_bars(symbol, interval)
    if source.endswith(".csv"):
        return csv_bars(source)
    raise ValueError(f"onbekende databron: {source}")


VEST_API = "https://api-gateway.hz.vestmarkets.com"


def vest_bars(symbol: str = "NDX-USD-PERP", interval: str = "1h") -> pd.DataFrame:
    """Candles van Vest zelf (NAS100-PERP heet intern NDX-USD-PERP). Vest geeft alleen de
    laatste 500 candles terug, dus dit is voor de live bot, niet voor een lange backtest.

    De uurcandles van Vest beginnen op het hele uur (10:00, 11:00). De strategie wil uren
    vanaf de opening (09:30, 10:30), dus we halen 5-minuten-candles op en voegen die samen."""
    step = int(interval[:-1]) * (60 if interval.endswith("h") else 1)
    r = requests.get(f"{VEST_API}/v2/klines", params={"symbol": symbol, "interval": "5m"},
                     headers=UA, timeout=30)
    r.raise_for_status()
    rows = r.json()["data"]  # [open_ms, open, high, low, close, volume, close_ms, ...]
    idx = pd.to_datetime([row[0] for row in rows], unit="ms", utc=True).tz_convert(NY)
    df = _clean(pd.DataFrame([row[1:5] for row in rows], index=idx, columns=COLUMNS))
    return resample_session(df, step) if step != 5 else df


def resample_session(df: pd.DataFrame, minutes: int) -> pd.DataFrame:
    """Voeg candles samen tot blokken van `minutes`, gerekend vanaf 09:30 New Yorkse tijd.
    Alleen blokken die helemaal compleet zijn of nog lopen komen terug; de bot kijkt zelf
    of een blok al gesloten is."""
    out = []
    for day, g in df.groupby(df.index.date):
        anchor = pd.Timestamp(f"{day} 09:30").tz_localize(NY)
        offset = ((g.index - anchor).total_seconds() // (minutes * 60)).astype(int)
        start = anchor + pd.to_timedelta(offset * minutes, unit="min")
        agg = g.groupby(start).agg(open=("open", "first"), high=("high", "max"),
                                    low=("low", "min"), close=("close", "last"))
        out.append(agg)
    res = pd.concat(out)
    res.index = pd.DatetimeIndex(res.index).tz_convert(NY)
    return res.sort_index()
