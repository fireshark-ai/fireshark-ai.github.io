"""Plaatst en sluit orders op Vest door de website te bedienen, net als jij met de muis.

Vest heeft op Vest Capital-accounts geen API, dus dit is de enige manier om automatisch te
handelen. Vest ondersteunt dit niet officieel; gebruik het op eigen risico.

    python -m nqbot.trader --login        # browser openen, inloggen, funded account kiezen
    python -m nqbot.trader --check        # laat zien wat de bot ziet (ingelogd? account?)
    python -m nqbot.trader --fill-only    # formulier invullen zonder te verzenden
    python -m nqbot.trader --test-order   # kleinste order openen en weer sluiten (~$2,65)

De browser bewaart je login in de map `vest-profiel` (VEST_PROFILE). Deel die map met niemand.

De namen van knoppen en velden (data-testid) komen uit de website van Vest zelf
(next.vestmarkets.com, december 2026). Verandert Vest de site, dan kan dit stuk breken;
de bot stopt dan met een foutmelding en plaatst niets half.
"""

from __future__ import annotations

import argparse
import os
import re
import time
from datetime import datetime
from pathlib import Path

TRADE_URL = "https://next.vestmarkets.com/trade/NAS100-PERP"
TICK = 0.25          # kleinste prijsstap van NAS100-PERP
MIN_UNITS = 0.0001   # kleinste ordergrootte (4 decimalen)
CANCEL = re.compile(r"^\s*cancel\s*$", re.I)


def round_tick(price: float) -> float:
    return round(round(price / TICK) * TICK, 2)


def parse_money(text: str | None) -> float | None:
    if not text:
        return None
    m = re.search(r"(-?)\$?\s*([\d,]+(?:\.\d+)?)", text.replace("\u2212", "-"))
    return float(m.group(1) + m.group(2).replace(",", "")) if m else None


class TraderError(RuntimeError):
    pass


class VestTrader:
    def __init__(self, profile_dir: str = "vest-profiel", headless: bool = False,
                 dry_run: bool = True, shots_dir: str = "screenshots"):
        self.profile_dir = profile_dir
        self.headless = headless
        self.dry_run = dry_run
        self.shots = Path(shots_dir)
        self.shots.mkdir(exist_ok=True)
        self._pw = self.ctx = self.page = None

    # ---------- browser ----------
    def start(self) -> "VestTrader":
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        extra = {}
        if os.environ.get("CHROMIUM_PATH"):
            extra["executable_path"] = os.environ["CHROMIUM_PATH"]
        self.ctx = self._pw.chromium.launch_persistent_context(
            self.profile_dir, headless=self.headless, viewport={"width": 1500, "height": 950}, **extra)
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        self.reload()
        return self

    def stop(self) -> None:
        if self.ctx:
            self.ctx.close()
        if self._pw:
            self._pw.stop()

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()

    def reload(self) -> None:
        self.page.goto(TRADE_URL, wait_until="domcontentloaded", timeout=60_000)
        self.page.get_by_test_id("order-form").wait_for(timeout=60_000)
        self.page.get_by_test_id("market-midPrice").wait_for(timeout=30_000)
        time.sleep(2)

    def screenshot(self, name: str) -> str:
        path = self.shots / f"{datetime.now():%Y%m%d-%H%M%S}-{name}.png"
        self.page.screenshot(path=str(path))
        return str(path)

    # ---------- lezen ----------
    def logged_in(self) -> bool:
        return self.page.get_by_role("button", name="Log In", exact=True).count() == 0

    def mid_price(self) -> float:
        price = parse_money(self.page.get_by_test_id("market-midPrice").inner_text())
        if not price:
            raise TraderError("kon de koers van NAS100-PERP niet lezen")
        return price

    def account_value(self) -> float | None:
        """De 'Account Value' van het gekozen account."""
        el = self.page.get_by_test_id("account-value")
        return parse_money(el.first.inner_text()) if el.count() else None

    def account_name(self) -> str:
        """Welk account rechtsboven gekozen is."""
        el = self.page.get_by_test_id("account-selector-trigger")
        return " ".join(el.first.inner_text().split()) if el.count() else "?"

    def _positions_rows(self):
        p = self.page
        p.get_by_test_id("account-tab-active-positions").click()
        group = p.get_by_test_id("positions-group-by-market")
        if group.count() and group.get_attribute("aria-checked") == "true":
            group.click()  # niet groeperen: dan heeft elke positie een eigen rij met Close-knop
        time.sleep(1)
        table = p.locator("table:has([data-testid=th-openPrice])")
        return table.locator("tbody tr").filter(has_text="NAS100").filter(
            has=p.locator("[data-testid^=position-close-], [data-testid^=position-entry-]"))

    def has_position(self) -> bool:
        return self._positions_rows().count() > 0

    # ---------- vensters ----------
    def _dialog(self, timeout_ms: int):
        dialog = self.page.get_by_role("dialog").first
        try:
            dialog.wait_for(timeout=timeout_ms)
            return dialog
        except Exception:
            return None

    def _cancel(self, dialog) -> None:
        cancel = dialog.get_by_role("button", name=CANCEL)
        if cancel.count():
            cancel.first.click()
        else:
            self.page.keyboard.press("Escape")
        time.sleep(1)

    def _after_open_submit(self) -> None:
        """Vensters na 'Buy/Long' of 'Sell/Short'.
        - Waarschuwing (weinig liquiditeit, veel slippage, te dicht bij je accountbodem,
          'Limits Breach Warning'): annuleren en melden. Nooit blind bevestigen.
        - Melding over een tijdelijke hefboomgrens: bevestigen (de bot gebruikt weinig hefboom).
        - Iets onbekends: annuleren en melden."""
        for _ in range(3):
            dialog = self._dialog(4000)
            if dialog is None:
                return
            lev = dialog.get_by_test_id("leverage-limit-confirm-submit")
            if lev.count():
                lev.click()
                time.sleep(1)
                continue
            text = " ".join(dialog.inner_text().split())
            shot = self.screenshot("waarschuwing")
            self._cancel(dialog)
            raise TraderError(f"Vest gaf een waarschuwing, order geannuleerd: {text[:220]} "
                              f"(screenshot: {shot})")

    def _after_close_submit(self) -> None:
        """Vensters bij het sluiten. Hier willen we er altijd uit, dus bevestigen:
        het sluitvenster ('Close ... Position'), 'Cancel All and Confirm' en waarschuwingen."""
        for _ in range(4):
            dialog = self._dialog(3000)
            if dialog is None:
                return
            for tid in ("close-submit", "close-all-submit", "confirm-order-submit",
                        "leverage-limit-confirm-submit"):
                btn = dialog.get_by_test_id(tid)
                if btn.count():
                    btn.first.click()
                    break
            else:
                btn = dialog.get_by_role("button", name=re.compile(r"confirm|close", re.I)).filter(
                    has_not_text=CANCEL)
                if btn.count() == 0:
                    raise TraderError("onbekend venster bij sluiten; screenshot: "
                                      + self.screenshot("sluiten-venster"))
                btn.last.click()
            time.sleep(1.5)

    # ---------- handelen ----------
    def open_position(self, side: str, units: float, stop: float, target: float) -> str:
        """Marktorder met TP/SL op prijs. Geeft het pad van de screenshot terug."""
        if side not in ("long", "short"):
            raise ValueError(side)
        units = round(units, 4)
        if units < MIN_UNITS:
            raise TraderError(f"positie te klein ({units} < {MIN_UNITS})")
        self.reload()
        if not self.logged_in():
            raise TraderError("niet ingelogd op Vest; start `python -m nqbot.trader --login`")
        if self.has_position():
            raise TraderError("er staat al een NAS100-positie open; geen nieuwe order geplaatst")
        self._fill_form(units, stop, target)

        p = self.page
        if p.get_by_test_id("market-closed-notice").count():
            raise TraderError("NAS100-PERP is nu niet te verhandelen (markt dicht of geblokkeerd)")
        if p.get_by_text("Not enough trading power").count():
            raise TraderError("'Not enough trading power': is rechtsboven je funded account gekozen?")
        if self.dry_run:
            return self.screenshot(f"PROEF-{side}")

        button = p.get_by_test_id("submit-long" if side == "long" else "submit-short")
        if not button.is_enabled():
            raise TraderError("de knop Buy/Sell is grijs; screenshot: " + self.screenshot("knop-grijs"))
        button.click()
        self._after_open_submit()
        for _ in range(10):  # tot 10 seconden wachten tot de positie zichtbaar is
            time.sleep(1)
            if self.has_position():
                return self.screenshot(f"geopend-{side}")
        shot = self.screenshot(f"MISLUKT-{side}")
        raise TraderError(f"positie niet gevonden na verzenden (screenshot: {shot})")

    def _fill_form(self, units: float, stop: float, target: float) -> None:
        p = self.page
        p.get_by_test_id("ordertype-tab-market").click()
        unit = p.get_by_test_id("size-unit-select")
        if "NAS100" not in unit.inner_text():
            unit.click()
            p.get_by_test_id("size-unit-option-token").click()
        p.get_by_test_id("size-input").fill(f"{units:.4f}")
        toggle = p.get_by_test_id("tpsl-toggle")
        if toggle.get_attribute("aria-checked") != "true":
            toggle.click()
        p.get_by_test_id("tpsl-unit-price").click()
        p.get_by_test_id("tpsl-input-tp").fill(f"{round_tick(target):.2f}")
        p.get_by_test_id("tpsl-input-sl").fill(f"{round_tick(stop):.2f}")
        time.sleep(0.5)

    def close_position(self) -> str | None:
        """Sluit de NAS100-positie met een marktorder. None als er niets open stond."""
        self.reload()
        rows = self._positions_rows()
        if rows.count() == 0:
            return None
        if self.dry_run:
            return self.screenshot("PROEF-sluiten")
        close = rows.first.locator("[data-testid^=position-close-]")
        if close.count() == 0:  # reserve: de knop Close All
            close = self.page.get_by_role("button", name="Close All", exact=True)
        close.first.click()
        dialog = self._dialog(3000)
        if dialog is not None:  # in het sluitvenster altijd met een marktorder sluiten
            market = dialog.get_by_test_id("ordertype-tab-market")
            if market.count():
                market.first.click()
        self._after_close_submit()
        for _ in range(10):
            time.sleep(1)
            if not self.has_position():
                return self.screenshot("gesloten")
        shot = self.screenshot("SLUITEN-MISLUKT")
        raise TraderError(f"positie staat nog open na sluiten (screenshot: {shot})")


def main() -> None:
    from .config import settings

    s = settings()
    ap = argparse.ArgumentParser(description="Vest bedienen via de browser")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--login", action="store_true", help="browser openen om in te loggen")
    g.add_argument("--check", action="store_true", help="laat zien wat de bot ziet")
    g.add_argument("--fill-only", action="store_true", help="formulier invullen zonder te verzenden")
    g.add_argument("--test-order", action="store_true", help="kleinste order openen en weer sluiten")
    a = ap.parse_args()

    with VestTrader(s.vest_profile, headless=False, dry_run=not a.test_order) as t:
        if a.login:
            print("Log in op Vest in het browservenster en kies rechtsboven je funded account.")
            input("Druk daarna hier op Enter. ")
            t.reload()
        print(f"Ingelogd: {t.logged_in()}")
        print(f"Account: {t.account_name()}")
        print(f"Account Value: {t.account_value()}")
        print(f"Koers NAS100-PERP: {t.mid_price():,.2f}")
        print(f"NAS100-positie open: {t.has_position()}")
        if a.fill_only or a.test_order:
            mid = t.mid_price()
            # stop en doel ver weg: dit testorder hoort ze niet te raken
            shot = t.open_position("long", MIN_UNITS, stop=mid - 500, target=mid + 500)
            print(f"Order {'ingevuld, NIET verzonden' if t.dry_run else 'geopend'}: {shot}")
            if a.test_order:
                time.sleep(3)
                print(f"Gesloten: {t.close_position()}")
        print(f"Screenshot: {t.screenshot('check')}")


if __name__ == "__main__":
    main()
