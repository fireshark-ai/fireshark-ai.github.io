"""Hoe groot de positie mag zijn."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Size:
    units: float      # aantal contracten (1 contract = 1x de indexkoers in dollar)
    notional: float   # waarde van de positie in dollar
    leverage: float   # notional / account
    risk: float       # verlies in dollar als de stop geraakt wordt
    capped: bool      # True als de maximale hefboom de positie kleiner maakte


def risk_amount(value: float | None, floor: float, buffer_pct: float,
                account_size: float, risk_pct: float) -> float:
    """Hoeveel dollar deze trade mag kosten als de stop geraakt wordt.
    Met `buffer_pct` > 0: dat percentage van wat je boven de bodem (`floor`) hebt.
    Win je, dan groeit het mee; verlies je, dan wordt het kleiner. Anders vast:
    `risk_pct` procent van `account_size`."""
    if buffer_pct > 0 and value is not None:
        return buffer_pct / 100 * max(value - floor, 0.0)
    return account_size * risk_pct / 100


def position_size(account: float, risk_pct: float, entry: float, stop: float,
                  max_leverage: float, risk_usd: float | None = None) -> Size:
    """Zo groot dat je bij de stop `risk_pct` procent van je account verliest (of
    `risk_usd` dollar, als je dat meegeeft), maar nooit met meer hefboom dan `max_leverage`."""
    distance = abs(entry - stop)
    if distance <= 0 or account <= 0:
        raise ValueError("ongeldige stop of account")
    risk = account * risk_pct / 100 if risk_usd is None else risk_usd
    units = risk / distance
    capped = False
    if units * entry > account * max_leverage:
        units = account * max_leverage / entry
        capped = True
    notional = units * entry
    return Size(units, notional, notional / account, units * distance, capped)
