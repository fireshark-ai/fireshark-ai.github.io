"""De bot zelf: houdt NAS100 in de gaten, handelt (als AUTO_TRADE=true) en stuurt berichten.

    python -m nqbot.runner                     # live, tot je hem stopt met Ctrl+C
    python -m nqbot.runner --test-telegram     # stuur een testbericht
    python -m nqbot.runner --replay 2026-12-16 # speel een dag na (handelt nooit)

Met AUTO_TRADE=false stuurt de bot alleen signalen. Met AUTO_TRADE=true en DRY_RUN=true vult
hij het orderformulier op Vest in zonder te verzenden. Pas met DRY_RUN=false handelt hij echt.
Staat er een bestand STOP in deze map, dan opent de bot geen nieuwe trades.
"""

from __future__ import annotations

import argparse
import json
import time as systime
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from .config import Settings, settings
from .data import daily_series, get_bars, yahoo_bars
from .market_calendar import is_trading_day, params_for
from .notify import auto_message, entry_message, exit_message, send
from .risk import position_size, risk_amount
from .strategy import NY, Trade, _at, closed_bars, run_day_all, trend_side

STATE_FILE = Path("state.json")
STOP_FILE = Path("STOP")
MAX_DELAY = timedelta(minutes=10)  # een signaal dat ouder is, gebruiken we niet meer


def parse_interval(text: str) -> timedelta:
    units = {"m": "minutes", "h": "hours"}
    return timedelta(**{units[text[-1]]: int(text[:-1])})


class Bot:
    def __init__(self, s: Settings, state_file: Path | None = STATE_FILE, trader=None):
        """`trader`: een VestTrader (of iets wat zich zo gedraagt). Zonder trader alleen berichten."""
        self.s = s
        self.interval = parse_interval(s.interval)
        self.state_file = state_file
        self.trader = trader
        self.sent: set[str] = set()
        if state_file and state_file.exists():
            self.sent = set(json.loads(state_file.read_text()))

    def _mark(self, key: str) -> None:
        self.sent.add(key)
        if self.state_file:
            self.state_file.write_text(json.dumps(sorted(self.sent)))

    def _say(self, text: str) -> None:
        send(text, self.s.telegram_token, self.s.telegram_chat_id)

    def _once(self, key: str, text: str) -> None:
        if key not in self.sent:
            self._mark(key)
            self._say(text)

    # ---------- handelen ----------
    def _open(self, t: Trade, today: date, p) -> None:
        """Plaats de order op Vest. Elke fout wordt een bericht met wat je zelf moet doen."""
        manual = entry_message(t, position_size(self.s.account_size, self.s.risk_pct, t.entry,
                                                t.stop, self.s.max_leverage),
                               self.s.trade_symbol, self._exit_nl(today, p))
        if self.trader is None:
            self._say(manual)
            return
        if STOP_FILE.exists():
            self._say("STOP-bestand gevonden: geen order geplaatst.\n\n" + manual)
            return
        try:
            self.trader.reload()
            if self.trader.has_position():
                self._say("Nieuw signaal, maar de vorige NAS100-trade staat nog open op Vest. "
                          "Deze slaan we over.")
                return
            value = self.trader.account_value()
            if value is None or value < self.s.min_account_value:
                self._say(f"Geen order: accountwaarde ${value} is onder ${self.s.min_account_value:g}. "
                          f"Zo blijft je account boven de $490-bodem.")
                return
            # Afstanden uit de strategie, toegepast op de koers van dit moment op Vest.
            mid = self.trader.mid_price()
            stop_dist, target_dist = t.risk, abs(t.target - t.entry)
            sign = 1 if t.side == "long" else -1
            stop, target = mid - sign * stop_dist, mid + sign * target_dist
            risk = risk_amount(value, self.s.floor, self.s.buffer_risk_pct,
                               self.s.account_size, self.s.risk_pct)
            size = position_size(value, 0, mid, stop, self.s.max_leverage, risk_usd=risk)
            shot = self.trader.open_position(t.side, size.units, stop, target)
            self._say(auto_message(t.side, size, mid, stop, target, value, shot,
                                   self.trader.dry_run, self._exit_nl(today, p)))
        except Exception as exc:
            self._say(f"Order plaatsen MISLUKT: {exc}\nPlaats hem zelf als je wilt:\n\n{manual}")

    def _close(self, t: Trade) -> None:
        if self.trader is None:
            self._say(exit_message(t))
            return
        try:
            shot = self.trader.close_position()
            if shot is None:
                self._say("Einde van de dag: er stond geen NAS100-positie meer open.")
            else:
                verb = "zou nu sluiten (proef)" if self.trader.dry_run else "gesloten"
                self._say(f"Einde van de dag: NAS100-positie {verb}.\nScreenshot: {shot}")
        except Exception as exc:
            self._say(f"Positie sluiten MISLUKT: {exc}\nSluit hem zelf op Vest!")

    @staticmethod
    def _exit_nl(today: date, p) -> str:
        return f"{_at(today, p.exit_at).tz_convert('Europe/Amsterdam'):%H:%M}"

    # ---------- elke paar seconden ----------
    def check(self, bars: pd.DataFrame, now: pd.Timestamp, daily: pd.Series | None = None) -> None:
        """Bekijk de gesloten bars van vandaag en doe wat er nog niet gedaan is.
        `daily`: slotkoersen per dag, nodig voor het trendfilter."""
        today = now.date()
        if not is_trading_day(today):
            return
        p = params_for(today, self.s.params)
        side = None
        if p.trend_days > 0:
            side = trend_side(daily if daily is not None else pd.Series(dtype=float), today, p.trend_days)
            if side is None:
                if f"{today}:notrend" not in self.sent:
                    print(f"[{now:%H:%M}] te weinig dagkoersen voor het trendfilter; vandaag geen trade.")
                    self._mark(f"{today}:notrend")
                return
        day_bars = closed_bars(bars[bars.index.date == today], now, self.interval)
        if day_bars.empty:
            return
        for t in run_day_all(day_bars, today, p, self.interval, side):
            self._handle(t, today, now, day_bars, p)

    def _handle(self, t: Trade, today: date, now: pd.Timestamp, day_bars: pd.DataFrame, p) -> None:
        tag = f"{today}:{t.entry_time:%H%M}"
        entry_key, exit_key = f"{tag}:entry", f"{tag}:exit"
        if entry_key not in self.sent:
            self._mark(entry_key)  # eerst markeren: bij een fout nooit een tweede order
            if now - t.entry_time > MAX_DELAY:
                # De bot stond uit toen het signaal kwam. Een oud signaal gebruiken we niet.
                print(f"[{now:%H:%M}] signaal van {t.entry_time:%H:%M} gemist; overgeslagen.")
                self._mark(exit_key)
                return
            self._open(t, today, p)

        if exit_key in self.sent:
            return
        if not t.is_open:
            # Stop of doel geraakt. Op Vest regelen de TP/SL-orders dat al.
            self._once(exit_key, exit_message(t, t.entry * self.s.cost_pct / 100 * 2))
        elif now >= _at(today, p.exit_at):
            self._mark(exit_key)
            t.exit, t.exit_time, t.reason = float(day_bars["close"].iloc[-1]), now, "time"
            self._close(t)


def get_daily(s: Settings) -> pd.Series:
    return daily_series(yahoo_bars(s.trend_symbol, "1d", "6mo"))


def make_trader(s: Settings):
    if not s.auto_trade:
        return None
    from .trader import VestTrader
    return VestTrader(s.vest_profile, headless=s.headless, dry_run=s.dry_run).start()


def live(s: Settings) -> None:
    trader = make_trader(s)
    bot = Bot(s, trader=trader)
    mode = ("ALLEEN SIGNALEN" if trader is None else
            "PROEF (vult in, verstuurt niet)" if trader.dry_run else "ECHT HANDELEN")
    if trader is not None and not trader.logged_in():
        raise SystemExit("Niet ingelogd op Vest. Doe eerst: python -m nqbot.trader --login")
    daily, daily_for = None, None
    risk = (f"{s.buffer_risk_pct:g}% van wat je boven ${s.floor:g} hebt" if s.buffer_risk_pct > 0
            else f"${s.account_size * s.risk_pct / 100:.2f}")
    bot._say(f"NQ-bot gestart: {mode}. {s.trade_symbol}, risico per trade: {risk}. "
             f"Geen nieuwe trades onder ${s.min_account_value:g}.")
    try:
        while True:
            now = pd.Timestamp.now(tz=NY)
            p = params_for(now.date(), s.params)
            active = (is_trading_day(now.date())
                      and _at(now.date(), p.session_open) <= now <= _at(now.date(), p.exit_at) + timedelta(minutes=5))
            if active:
                try:
                    if daily_for != now.date():  # de dagkoersen een keer per dag ophalen
                        daily, daily_for = get_daily(s), now.date()
                        print(f"Trend vandaag: {trend_side(daily, now.date(), s.params.trend_days) or 'onbekend'}")
                    bot.check(get_bars(s.source, s.symbol, s.interval, range_="1d"), now, daily)
                except Exception as exc:  # netwerk weg, rare data: even wachten en opnieuw
                    print(f"[{now:%H:%M:%S}] fout: {exc}", flush=True)
                systime.sleep(15)
            else:
                systime.sleep(60)
    finally:
        if trader is not None:
            trader.stop()


def replay(s: Settings, day: date) -> None:
    """Doe alsof het `day` is en loop de dag door, zoals de live bot. Handelt nooit."""
    range_ = "730d" if s.interval.endswith("h") else "60d"
    bars = get_bars(s.source, s.symbol, s.interval, range_)
    bars = bars[bars.index.date == day]
    if bars.empty:
        raise SystemExit(f"geen data voor {day} bij {s.source} (Vest bewaart maar ~2 dagen; "
                         f"probeer --source yahoo)")
    daily = get_daily(s) if s.params.trend_days > 0 else None
    s.telegram_token = s.telegram_chat_id = ""  # een replay stuurt niets naar Telegram
    bot = Bot(s, state_file=None)
    now = _at(day, s.params.session_open)
    end = _at(day, params_for(day, s.params).exit_at) + 2 * bot.interval
    trend = trend_side(daily, day, s.params.trend_days) if daily is not None else None
    print(f"Replay van {day} ({len(bars)} bars, trend: {trend or 'uit/onbekend'})\n")
    while now <= end:
        bot.check(bars, now, daily)
        now += timedelta(minutes=5)
    if not bot.sent - {f"{day}:notrend"}:
        print("Geen signaal op deze dag.")


def main() -> None:
    s = settings()
    ap = argparse.ArgumentParser(description="NAS100 opening range breakout op Vest")
    ap.add_argument("--test-telegram", action="store_true")
    ap.add_argument("--replay", type=date.fromisoformat, help="speel deze dag na (JJJJ-MM-DD)")
    ap.add_argument("--source", help="databron voor deze keer: vest of yahoo")
    a = ap.parse_args()
    if a.source:
        s.source = a.source
        s.symbol = "^NDX" if a.source == "yahoo" else "NDX-USD-PERP"
    if a.test_telegram:
        if not s.telegram_token or not s.telegram_chat_id:
            raise SystemExit("Vul eerst TELEGRAM_TOKEN en TELEGRAM_CHAT_ID in .env in.")
        send(f"Testbericht van je NQ-bot ({datetime.now():%H:%M}). Het werkt!",
             s.telegram_token, s.telegram_chat_id)
    elif a.replay:
        replay(s, a.replay)
    else:
        live(s)


if __name__ == "__main__":
    main()
