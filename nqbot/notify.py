"""Berichten sturen via Telegram. Zonder token wordt het bericht alleen geprint."""

from __future__ import annotations

import requests

from .risk import Size
from .strategy import Trade


def send(text: str, token: str = "", chat_id: str = "") -> None:
    print(text, flush=True)
    if not token or not chat_id:
        return
    try:
        r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                          json={"chat_id": chat_id, "text": text}, timeout=15)
        r.raise_for_status()
    except requests.RequestException as exc:
        # Het token zit in de URL: noem alleen het soort fout, nooit de hele URL.
        print(f"[telegram] versturen mislukt: {type(exc).__name__}", flush=True)


def _px(x: float) -> str:
    return f"{x:,.2f}".replace(",", " ")


def entry_message(t: Trade, size: Size, symbol: str, exit_nl: str = "21:55") -> str:
    """De stop en het doel staan in punten vanaf je eigen instapprijs: de koers op Vest
    kan iets afwijken van de index, maar de afstanden blijven gelijk."""
    long = t.side == "long"
    stop_pts = abs(t.entry - t.stop)
    target_pts = abs(t.target - t.entry)
    nl = t.entry_time.tz_convert("Europe/Amsterdam")
    lines = [
        f"NQ-signaal: {'LONG (kopen)' if long else 'SHORT (verkopen)'} {symbol}",
        f"{nl:%d-%m %H:%M} Nederlandse tijd",
        "",
        f"1. Marktorder {'Buy/Long' if long else 'Sell/Short'}, grootte {size.units:.4f} NAS100",
        f"   (~${size.notional:,.0f} positie, {size.leverage:.1f}x)",
        "2. Zet TP/SL aan, vanaf je instapprijs op Vest:",
        f"   Stop-loss: {stop_pts:.1f} punten {'ONDER' if long else 'BOVEN'} je instap",
        f"   Take-profit: {target_pts:.1f} punten {'BOVEN' if long else 'ONDER'} je instap",
        f"Verlies bij de stop: ~${size.risk:,.2f}",
    ]
    if size.capped:
        lines.append("Let op: positie verkleind tot je maximale hefboom.")
    lines += [
        "",
        f"Strategie: instap {_px(t.entry)}, stop {_px(t.stop)}, doel {_px(t.target)}",
        "Ben je meer dan 10 minuten te laat? Sla deze trade dan over.",
        f"Staat de positie om {exit_nl} (NL) nog open, dan krijg je bericht om hem te sluiten.",
    ]
    return "\n".join(lines)


def exit_message(t: Trade, cost_points: float = 0.0) -> str:
    why = {"stop": "stop-loss geraakt", "target": "doel geraakt",
           "time": "einde van de dag: sluit je positie NU (als die nog open staat)",
           "eod": "einde data"}[t.reason]
    return (f"NQ {t.side.upper()} afgelopen: {why}.\n"
            f"Uit: ~{_px(t.exit)} ({t.points():+.1f} punten, {t.r_multiple(cost_points):+.2f}R)")


def auto_message(side: str, size: Size, mid: float, stop: float, target: float,
                 account_value: float, screenshot: str, dry_run: bool, exit_nl: str) -> str:
    head = ("PROEF: order ingevuld op Vest, NIET verzonden" if dry_run
            else f"Order GEPLAATST op Vest: {side.upper()} NAS100-PERP")
    return "\n".join([
        head,
        f"Grootte: {size.units:.4f} NAS100 (~${size.notional:,.0f}) rond {_px(mid)}",
        f"Stop-loss: {_px(stop)}   Take-profit: {_px(target)}",
        f"Verlies bij de stop: ~${size.risk:,.2f}. Accountwaarde vooraf: ${account_value:,.2f}",
        f"Staat hij om {exit_nl} (NL) nog open, dan sluit de bot hem.",
        f"Screenshot: {screenshot}",
    ])
