"""Instellingen uit het bestand .env (zie .env.example) of uit omgevingsvariabelen."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import time
from pathlib import Path

from .strategy import Params


def load_dotenv(path: str | Path = ".env") -> None:
    """Lees KEY=waarde-regels uit .env. Bestaande omgevingsvariabelen gaan voor."""
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.split(" #")[0].strip().strip('"').strip("'"))


def _bool(value: str) -> bool:
    return value.strip().lower() in ("1", "true", "ja", "yes", "aan", "on")


def _time(value: str) -> time:
    h, m = value.split(":")
    return time(int(h), int(m))


@dataclass
class Settings:
    params: Params
    source: str              # "vest", "yahoo" of een pad naar een CSV-bestand
    symbol: str              # wat de bot ophaalt: NDX-USD-PERP (Vest) of ^NDX (Yahoo)
    trade_symbol: str        # waar jij handelt, standaard NAS100-PERP op Vest
    interval: str            # bijvoorbeeld "5m"
    account_size: float
    risk_pct: float
    max_leverage: float
    cost_pct: float          # kosten per kant (fee + slippage) in % van de koers
    telegram_token: str
    telegram_chat_id: str
    auto_trade: bool = False         # True: de bot plaatst zelf orders op Vest
    dry_run: bool = True             # True: formulier invullen maar niet verzenden
    vest_profile: str = "vest-profiel"
    headless: bool = False           # True: browser onzichtbaar
    min_account_value: float = 493.0  # onder deze accountwaarde geen nieuwe trades
    floor: float = 490.0             # de bodem van Vest: daaronder sluit je account
    buffer_risk_pct: float = 15.0    # risico per trade in % van (accountwaarde - bodem); 0 = vast
    trend_symbol: str = "^NDX"       # Yahoo-dagkoersen voor het trendfilter


def settings() -> Settings:
    load_dotenv()
    e = os.environ.get
    params = Params(
        or_minutes=int(e("OR_MINUTES", "60")),
        entry_until=_time(e("ENTRY_UNTIL", "11:30")),
        exit_at=_time(e("EXIT_AT", "15:55")),
        stop_mode=e("STOP_MODE", "mid"),
        rr=float(e("RR", "1.5")),
        max_range_pct=float(e("MAX_RANGE_PCT", "1.5")),
        min_range_pct=float(e("MIN_RANGE_PCT", "0.05")),
        trend_days=int(e("TREND_DAYS", "20")),
        max_trades=int(e("MAX_TRADES", "0")),
        reentry=e("REENTRY", "reset"),
    )
    return Settings(
        params=params,
        source=e("DATA_SOURCE", "vest"),
        symbol=e("SYMBOL", "NDX-USD-PERP"),
        trade_symbol=e("TRADE_SYMBOL", "NAS100-PERP"),
        interval=e("INTERVAL", "1h"),
        account_size=float(e("ACCOUNT_SIZE", "500")),
        risk_pct=float(e("RISK_PCT", "0.2")),
        max_leverage=float(e("MAX_LEVERAGE", "10")),
        cost_pct=float(e("COST_PCT", "0.01")),
        telegram_token=e("TELEGRAM_TOKEN", ""),
        telegram_chat_id=e("TELEGRAM_CHAT_ID", ""),
        auto_trade=_bool(e("AUTO_TRADE", "false")),
        dry_run=_bool(e("DRY_RUN", "true")),
        vest_profile=e("VEST_PROFILE", "vest-profiel"),
        headless=_bool(e("HEADLESS", "false")),
        min_account_value=float(e("MIN_ACCOUNT_VALUE", "493")),
        floor=float(e("FLOOR", "490")),
        buffer_risk_pct=float(e("BUFFER_RISK_PCT", "15")),
        trend_symbol=e("TREND_SYMBOL", "^NDX"),
    )
