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


def position_size(account: float, risk_pct: float, entry: float, stop: float,
                  max_leverage: float) -> Size:
    """Zo groot dat je bij de stop `risk_pct` procent van je account verliest,
    maar nooit met meer hefboom dan `max_leverage`."""
    distance = abs(entry - stop)
    if distance <= 0 or account <= 0:
        raise ValueError("ongeldige stop of account")
    units = account * risk_pct / 100 / distance
    capped = False
    if units * entry > account * max_leverage:
        units = account * max_leverage / entry
        capped = True
    notional = units * entry
    return Size(units, notional, notional / account, units * distance, capped)
