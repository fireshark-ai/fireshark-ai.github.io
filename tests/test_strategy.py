from dataclasses import replace
from datetime import date, timedelta

import pandas as pd
import pytest

from nqbot.backtest import backtest
from nqbot.market_calendar import close_time, is_trading_day
from nqbot.risk import position_size, risk_amount
from nqbot.runner import Bot
from nqbot.config import Settings
from nqbot.strategy import NY, Params, closed_bars, run_day, run_day_all, trend_side

DAY = date(2026, 12, 15)  # een dinsdag
FIVE = timedelta(minutes=5)


def make_bars(day, rows, start="09:30"):
    """rows: lijst van (open, high, low, close), elke 5 minuten vanaf `start`."""
    t0 = pd.Timestamp(f"{day} {start}").tz_localize(NY)
    idx = [t0 + i * FIVE for i in range(len(rows))]
    return pd.DataFrame(rows, index=pd.DatetimeIndex(idx), columns=["open", "high", "low", "close"])


def flat(n, price=100.0):
    return [(price, price + 0.02, price - 0.02, price)] * n


# Opening range 09:30-09:45: high 100.10, low 99.90, midden 100.00 (range 0.2%)
OR = [(100.0, 100.10, 99.95, 100.05), (100.05, 100.08, 99.90, 100.0), (100.0, 100.05, 99.95, 100.0)]
P = Params(or_minutes=15, rr=2.0, trend_days=0, max_range_pct=1.0, min_range_pct=0.01)


def test_long_breakout_hits_target():
    rows = OR + [(100.0, 100.25, 100.0, 100.20)]   # 09:45 sluit boven 100.10 -> long op 100.20
    rows += [(100.20, 100.65, 100.15, 100.60)]       # doel = 100.20 + 2 * 0.20 = 100.60
    t = run_day(make_bars(DAY, rows), DAY, P, FIVE)
    assert t.side == "long" and t.entry == 100.20 and t.stop == 100.0
    assert t.target == pytest.approx(100.60)
    assert t.reason == "target" and t.exit == pytest.approx(100.60)
    assert t.r_multiple() == pytest.approx(2.0)


def test_short_breakout_hits_stop():
    rows = OR + [(100.0, 100.0, 99.75, 99.80)]       # short op 99.80, stop 100.00
    rows += [(99.80, 100.05, 99.78, 100.02)]
    t = run_day(make_bars(DAY, rows), DAY, P, FIVE)
    assert t.side == "short" and t.reason == "stop" and t.exit == 100.0
    assert t.r_multiple() == pytest.approx(-1.0)


def test_stop_first_when_bar_hits_both():
    rows = OR + [(100.0, 100.25, 100.0, 100.20), (100.20, 100.70, 99.95, 100.30)]
    t = run_day(make_bars(DAY, rows), DAY, P, FIVE)
    assert t.reason == "stop"


def test_gap_through_stop_fills_at_open():
    rows = OR + [(100.0, 100.25, 100.0, 100.20), (99.90, 99.95, 99.80, 99.85)]
    t = run_day(make_bars(DAY, rows), DAY, P, FIVE)
    assert t.reason == "stop" and t.exit == 99.90


def test_no_breakout_no_trade():
    rows = OR + [(100.0, 100.09, 99.91, 100.0)] * 30
    assert run_day(make_bars(DAY, rows), DAY, P, FIVE) is None


def test_no_entry_after_deadline():
    rows = OR + flat(21) + [(100.0, 100.30, 100.0, 100.25)]  # pas om 11:30 een breakout
    assert run_day(make_bars(DAY, rows), DAY, P, FIVE) is None


def test_time_exit():
    rows = OR + [(100.0, 100.25, 100.0, 100.20)] + flat(76, 100.30)  # tot en met de bar van 15:55
    t = run_day(make_bars(DAY, rows), DAY, P, FIVE)
    assert t.reason == "time" and t.exit == 100.30
    assert t.exit_time == pd.Timestamp(f"{DAY} 15:55").tz_localize(NY)


def test_wide_range_skipped():
    rows = [(100, 102, 99, 100)] + OR[1:] + [(100, 103, 100, 102.5)]
    assert run_day(make_bars(DAY, rows), DAY, replace(P, max_range_pct=0.8), FIVE) is None


def test_incomplete_opening_range_no_trade():
    assert run_day(make_bars(DAY, OR[:2]), DAY, P, FIVE) is None


def test_closed_bars_drops_running_bar():
    bars = make_bars(DAY, OR)
    now = pd.Timestamp(f"{DAY} 09:43").tz_localize(NY)
    assert len(closed_bars(bars, now, FIVE)) == 2


def test_position_size_and_leverage_cap():
    s = position_size(account=1000, risk_pct=1, entry=20000, stop=19980, max_leverage=10)
    assert s.units == pytest.approx(0.5) and s.capped is False      # $10 risico / 20 punten
    s = position_size(account=10, risk_pct=1, entry=20000, stop=19999, max_leverage=10)
    assert s.capped and s.leverage == pytest.approx(10)


def test_calendar():
    assert not is_trading_day(date(2026, 12, 25))   # kerst
    assert not is_trading_day(date(2026, 12, 19))   # zaterdag
    assert close_time(date(2026, 11, 27)).hour == 13  # dag na Thanksgiving


def test_backtest_skips_holidays():
    day = date(2026, 12, 25)
    rows = OR + [(100.0, 100.25, 100.0, 100.20), (100.20, 100.65, 100.15, 100.60)]
    trades, st = backtest(make_bars(day, rows), P)
    assert trades == [] and st["dagen"] == 0


def _settings():
    return Settings(params=P, source="csv", symbol="^NDX", trade_symbol="NAS100-PERP", interval="5m",
                    account_size=1000, risk_pct=1, max_leverage=10, cost_pct=0.0,
                    telegram_token="", telegram_chat_id="", buffer_risk_pct=0)


def test_bot_sends_entry_and_exit_once(capsys):
    rows = OR + [(100.0, 100.25, 100.0, 100.20), (100.20, 100.65, 100.15, 100.60)] + flat(3, 100.6)
    bars = make_bars(DAY, rows)
    bot = Bot(_settings(), state_file=None)
    for minute in range(30, 60):
        bot.check(bars, pd.Timestamp(f"{DAY} 09:{minute:02d}").tz_localize(NY))
    out = capsys.readouterr().out
    assert out.count("NQ-signaal: LONG") == 1
    assert out.count("doel geraakt") == 1


def test_bot_skips_stale_signal(capsys):
    rows = OR + [(100.0, 100.25, 100.0, 100.20)] + flat(10, 100.3)
    bot = Bot(_settings(), state_file=None)
    bot.check(make_bars(DAY, rows), pd.Timestamp(f"{DAY} 10:30").tz_localize(NY))
    out = capsys.readouterr().out
    assert "NQ-signaal" not in out and "gemist" in out


def test_breakout_against_trend_means_no_trade():
    rows = OR + [(100.0, 100.25, 100.0, 100.20), (100.20, 100.65, 100.15, 100.60)]
    bars = make_bars(DAY, rows)
    assert run_day(bars, DAY, P, FIVE, allowed_side="long").side == "long"
    assert run_day(bars, DAY, P, FIVE, allowed_side="short") is None


def test_trend_side_uses_only_earlier_days():
    days = [date(2026, 12, d) for d in range(1, 12)]
    up = pd.Series([100 + i for i in range(11)], index=days)
    assert trend_side(up, date(2026, 12, 12), 5) == "long"
    assert trend_side(-up, date(2026, 12, 12), 5) == "short"
    assert trend_side(up, date(2026, 12, 3), 5) is None      # te weinig eerdere dagen
    # de koers van de dag zelf telt niet mee
    spike = pd.concat([up, pd.Series([0.0], index=[date(2026, 12, 12)])])
    assert trend_side(spike, date(2026, 12, 12), 5) == "long"


def test_hourly_breakout_with_trend_filter_in_bot(capsys):
    hour = timedelta(hours=1)
    t0 = pd.Timestamp(f"{DAY} 09:30").tz_localize(NY)
    rows = [(100.0, 100.20, 99.80, 100.0), (100.0, 100.40, 100.0, 100.35)] + [(100.35, 100.5, 100.3, 100.4)] * 5
    bars = pd.DataFrame(rows, index=pd.DatetimeIndex([t0 + i * hour for i in range(7)]),
                        columns=["open", "high", "low", "close"])
    s = _settings()
    s.interval, s.params = "1h", Params(or_minutes=60, trend_days=3, max_range_pct=1.0)
    daily = pd.Series([90.0, 95.0, 99.0], index=[date(2026, 12, d) for d in (10, 11, 14)])
    bot = Bot(s, state_file=None)
    bot.check(bars, pd.Timestamp(f"{DAY} 11:30").tz_localize(NY), daily)
    assert "NQ-signaal: LONG" in capsys.readouterr().out
    bot = Bot(s, state_file=None)
    bot.check(bars, pd.Timestamp(f"{DAY} 11:30").tz_localize(NY), -daily)
    assert "NQ-signaal" not in capsys.readouterr().out


def test_bot_sends_signal_within_ten_minutes_only(capsys):
    rows = OR + [(100.0, 100.25, 100.0, 100.20)] + flat(4, 100.3)   # instap om 09:50
    bars = make_bars(DAY, rows)
    Bot(_settings(), state_file=None).check(bars, pd.Timestamp(f"{DAY} 09:59").tz_localize(NY))
    assert "NQ-signaal" in capsys.readouterr().out
    Bot(_settings(), state_file=None).check(bars, pd.Timestamp(f"{DAY} 10:01").tz_localize(NY))
    assert "NQ-signaal" not in capsys.readouterr().out


class FakeTrader:
    """Doet alsof het de browser op Vest is."""
    def __init__(self, value=500.0, mid=26000.0, fail=False, position=False):
        self.value, self.mid, self.fail, self.dry_run = value, mid, fail, False
        self.opened, self.closed, self.position = [], 0, position

    def has_position(self):
        return self.position  # Vest sluit trades zelf via TP/SL

    def reload(self):
        pass

    def account_value(self):
        return self.value

    def mid_price(self):
        return self.mid

    def open_position(self, side, units, stop, target):
        if self.fail:
            raise RuntimeError("knop niet gevonden")
        self.opened.append((side, units, stop, target))
        return "shot.png"

    def close_position(self):
        self.closed += 1
        return "close.png"


def _auto_rows():
    # long op 100.20, stop 100.00 (0.20), doel 100.60 (0.40); daarna blijft hij hangen tot de avond
    return OR + [(100.0, 100.25, 100.0, 100.20)] + flat(76, 100.30)


def _run_day(bot, bars, until="16:05"):
    end = pd.Timestamp(f"{DAY} {until}").tz_localize(NY)
    now = pd.Timestamp(f"{DAY} 09:30").tz_localize(NY)
    while now <= end:
        bot.check(bars, now)
        now += FIVE


def test_auto_trade_uses_vest_price_and_distances(capsys):
    tr = FakeTrader(mid=100.0)
    bot = Bot(_settings(), state_file=None, trader=tr)
    _run_day(bot, make_bars(DAY, _auto_rows()))
    assert len(tr.opened) == 1
    side, units, stop, target = tr.opened[0]
    assert side == "long"
    assert stop == pytest.approx(100.0 - 0.20) and target == pytest.approx(100.0 + 0.40)
    assert units * 0.20 == pytest.approx(10.0)    # 1% van $1000 risico
    assert tr.closed == 1                           # om 15:55 gesloten
    assert "Order GEPLAATST" in capsys.readouterr().out


def test_no_trade_below_min_account_value(capsys):
    tr = FakeTrader(value=492.0)
    s = _settings()
    s.min_account_value = 493
    Bot(s, state_file=None, trader=tr).check(make_bars(DAY, _auto_rows()[:5]),
                                             pd.Timestamp(f"{DAY} 09:50").tz_localize(NY))
    assert tr.opened == [] and "Geen order" in capsys.readouterr().out


def test_failed_order_is_not_retried(capsys):
    tr = FakeTrader(fail=True)
    bot = Bot(_settings(), state_file=None, trader=tr)
    bars = make_bars(DAY, _auto_rows()[:6])
    for m in ("09:50", "09:51", "09:55"):
        bot.check(bars, pd.Timestamp(f"{DAY} {m}").tz_localize(NY))
    assert capsys.readouterr().out.count("MISLUKT") == 1


def test_stop_file_blocks_new_trades(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "STOP").write_text("")
    tr = FakeTrader()
    Bot(_settings(), state_file=None, trader=tr).check(make_bars(DAY, _auto_rows()[:5]),
                                                       pd.Timestamp(f"{DAY} 09:50").tz_localize(NY))
    assert tr.opened == [] and "STOP-bestand" in capsys.readouterr().out


def test_resample_session_starts_at_0930():
    from nqbot.data import resample_session
    t0 = pd.Timestamp(f"{DAY} 09:00").tz_localize(NY)
    idx = pd.DatetimeIndex([t0 + i * FIVE for i in range(24)])   # 09:00 t/m 10:55
    df = pd.DataFrame({"open": range(24), "high": range(24), "low": range(24), "close": range(24)},
                      index=idx, dtype=float)
    h = resample_session(df, 60)
    assert [str(t.time()) for t in h.index] == ["08:30:00", "09:30:00", "10:30:00"]
    first = h.loc[pd.Timestamp(f"{DAY} 09:30").tz_localize(NY)]
    assert first["open"] == 6 and first["close"] == 17 and first["high"] == 17


def test_wizard_env_helpers(tmp_path):
    from nqbot.wizard import chat_id_from_updates, get_env, set_env
    env = tmp_path / ".env"
    env.write_text("# uitleg\nDRY_RUN=true\nTELEGRAM_TOKEN=\n")
    set_env("DRY_RUN", "false", env)
    set_env("TELEGRAM_TOKEN", "123:abc", env)
    set_env("NIEUW", "1", env)
    assert get_env("DRY_RUN", env) == "false" and get_env("TELEGRAM_TOKEN", env) == "123:abc"
    assert env.read_text().startswith("# uitleg\n") and get_env("NIEUW", env) == "1"
    data = {"result": [{"message": {"chat": {"id": 1}}}, {"message": {"chat": {"id": 42}}}]}
    assert chat_id_from_updates(data) == "42" and chat_id_from_updates({"result": []}) is None


# Long op 100.20, stop geraakt (sluit binnen de range), daarna een nieuwe breakout en het doel.
TWO = OR + [(100.0, 100.25, 100.0, 100.20), (100.20, 100.22, 99.95, 100.05),
            (100.05, 100.25, 100.0, 100.20), (100.20, 100.65, 100.15, 100.60)] + flat(3, 100.6)


def test_second_trade_after_stop():
    ts = run_day_all(make_bars(DAY, TWO), DAY, P, FIVE)
    assert [t.reason for t in ts] == ["stop", "target"]
    assert ts[1].entry_time == pd.Timestamp(f"{DAY} 10:00").tz_localize(NY)


def test_max_trades_limits_trades():
    assert len(run_day_all(make_bars(DAY, TWO), DAY, replace(P, max_trades=1), FIVE)) == 1


def test_reset_needs_close_back_in_range():
    # Doel geraakt, maar de koers blijft boven de range: met "reset" geen tweede trade.
    rows = OR + [(100.0, 100.25, 100.0, 100.20), (100.20, 100.65, 100.15, 100.60)] + flat(5, 100.6)
    assert len(run_day_all(make_bars(DAY, rows), DAY, P, FIVE)) == 1
    assert len(run_day_all(make_bars(DAY, rows), DAY, replace(P, reentry="any"), FIVE)) == 2


def test_bot_opens_second_trade(capsys):
    tr = FakeTrader(mid=100.0)
    _run_day(Bot(_settings(), state_file=None, trader=tr), make_bars(DAY, TWO), until="10:30")
    assert len(tr.opened) == 2


def test_bot_skips_signal_while_position_open(capsys):
    tr = FakeTrader(mid=100.0, position=True)
    _run_day(Bot(_settings(), state_file=None, trader=tr), make_bars(DAY, TWO), until="10:30")
    assert tr.opened == [] and "staat nog open" in capsys.readouterr().out


def test_risk_grows_and_shrinks_with_buffer():
    assert risk_amount(500, 490, 15, 500, 0.2) == pytest.approx(1.5)
    assert risk_amount(520, 490, 15, 500, 0.2) == pytest.approx(4.5)
    assert risk_amount(494, 490, 15, 500, 0.2) == pytest.approx(0.6)
    assert risk_amount(489, 490, 15, 500, 0.2) == 0
    assert risk_amount(520, 490, 0, 500, 0.2) == pytest.approx(1.0)   # vast bedrag


def test_auto_trade_sizes_from_buffer(capsys):
    s = _settings()
    s.floor, s.buffer_risk_pct = 490, 15
    tr = FakeTrader(value=510.0, mid=100.0)
    _run_day(Bot(s, state_file=None, trader=tr), make_bars(DAY, _auto_rows()), until="09:55")
    side, units, stop, target = tr.opened[0]
    assert units * 0.20 == pytest.approx(3.0)        # 15% van $20 buffer
