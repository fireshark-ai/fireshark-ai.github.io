"""Alles klaarzetten in een keer. start.command (Mac) of start.bat (Windows) roept dit aan.

Stappen, elk alleen als het nog niet gedaan is:
1. Telegram koppelen (mag je overslaan)
2. Inloggen op Vest en je funded account kiezen
3. Een testorder van de kleinste grootte openen en sluiten
4. Vragen of de bot vanaf nu echt mag handelen
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import requests

ENV = Path(".env")
TESTED = Path(".testorder-gelukt")


def set_env(key: str, value: str, path: Path = ENV) -> None:
    """Zet KEY=value in .env: bestaande regel vervangen, anders onderaan toevoegen."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")
    for i, line in enumerate(lines):
        if pattern.match(line):
            lines[i] = f"{key}={value}"
            break
    else:
        lines.append(f"{key}={value}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def get_env(key: str, path: Path = ENV) -> str:
    if not path.exists():
        return ""
    for line in path.read_text(encoding="utf-8").splitlines():
        k, sep, v = line.partition("=")
        if sep and k.strip() == key:
            return v.split(" #")[0].strip()
    return ""


def chat_id_from_updates(data: dict) -> str | None:
    """Het chat-id van het laatste bericht aan de bot."""
    for update in reversed(data.get("result", [])):
        msg = update.get("message") or update.get("edited_message") or {}
        chat = msg.get("chat", {})
        if "id" in chat:
            return str(chat["id"])
    return None


def ask(question: str) -> str:
    try:
        return input(question).strip()
    except EOFError:  # geen toetsenbord (bijv. niet vanuit Terminal gestart)
        raise SystemExit("Start dit vanuit Terminal of met een dubbelklik op start.command.")


def yes(question: str) -> bool:
    return ask(question + " [j/n] ").lower() in ("j", "ja", "y", "yes")


def step_telegram() -> None:
    if get_env("TELEGRAM_TOKEN") and get_env("TELEGRAM_CHAT_ID"):
        return
    print("\n== 1. Telegram ==")
    print("Maak in Telegram een bot: stuur /newbot naar @BotFather en volg de stappen.")
    token = ask("Plak hier het token (of druk Enter om over te slaan): ")
    if not token:
        print("Overgeslagen: de bot print berichten alleen in dit venster.")
        return
    ask("Stuur nu in Telegram een willekeurig bericht naar je nieuwe bot en druk dan op Enter. ")
    try:
        r = requests.get(f"https://api.telegram.org/bot{token}/getUpdates", timeout=15)
        chat_id = chat_id_from_updates(r.json()) if r.ok else None
    except requests.RequestException:
        chat_id = None
    if not chat_id:
        print("Kon je chat niet vinden. Klopt het token, en heb je de bot een bericht gestuurd?")
        print("Je kunt dit later opnieuw doen; de bot werkt ook zonder Telegram.")
        return
    set_env("TELEGRAM_TOKEN", token)
    set_env("TELEGRAM_CHAT_ID", chat_id)
    from .notify import send
    send("Je NQ-bot is gekoppeld aan Telegram.", token, chat_id)
    print("Telegram werkt: je hebt een testbericht gekregen.")


def step_vest(min_value: float) -> bool:
    """Inloggen, account controleren en zo nodig de testorder. True als alles goed is."""
    from .config import settings
    from .trader import MIN_UNITS, VestTrader

    s = settings()
    print("\n== 2. Vest ==")
    print("Er opent een browser met Vest. Even geduld...")
    with VestTrader(s.vest_profile, headless=False, dry_run=True) as t:
        while not t.logged_in():
            print("Log in op Vest in het browservenster.")
            ask("Druk op Enter als je bent ingelogd. ")
            t.reload()
        while True:
            value = t.account_value()
            print(f"Gekozen account: {t.account_name()}  |  Account Value: ${value}")
            if value is not None and value >= min_value:
                break
            print(f"Dit lijkt niet je funded account (Account Value onder ${min_value:g}).")
            print("Kies rechtsboven in Vest je funded account.")
            ask("Druk op Enter als je het goede account hebt gekozen. ")
            t.reload()

        if TESTED.exists():
            print("Testorder is al eerder gelukt.")
            return True
        print("\n== 3. Testorder ==")
        print(f"De bot opent nu een long van {MIN_UNITS} NAS100 (ongeveer $2,65) en sluit hem")
        print("na 3 seconden weer. Kosten: een paar cent. Kijk mee in de browser.")
        if not yes("Testorder plaatsen?"):
            print("Geen testorder. De bot blijft in de proefstand (hij vult alleen in).")
            return False
        t.dry_run = False
        try:
            mid = t.mid_price()
            print("Geopend:", t.open_position("long", MIN_UNITS, stop=mid - 500, target=mid + 500))
            import time
            time.sleep(3)
            print("Gesloten:", t.close_position())
        except Exception as exc:
            print(f"\nTESTORDER MISLUKT: {exc}")
            print("Kijk in Vest of er nog een positie open staat en sluit die zelf.")
            print("Stuur de screenshots uit de map 'screenshots' naar Claude.")
            return False
        TESTED.write_text("ok\n")
        print("Testorder gelukt: openen en sluiten werken.")
        return True


def main() -> None:
    if not ENV.exists():
        ENV.write_text(Path(".env.example").read_text(encoding="utf-8"), encoding="utf-8")
    step_telegram()
    min_value = float(get_env("MIN_ACCOUNT_VALUE") or 493)
    ok = step_vest(min_value)

    print("\n== 4. Starten ==")
    if ok and get_env("DRY_RUN").lower() != "false":
        print("Vanaf nu kan de bot zelf handelen: 15% van wat je boven $490 hebt als risico")
        print("per trade (bij de start $1,50), geen nieuwe trades")
        print(f"onder ${min_value:g} accountwaarde.")
        if yes("Mag de bot vanaf nu echt handelen?"):
            set_env("AUTO_TRADE", "true")
            set_env("DRY_RUN", "false")
        else:
            set_env("AUTO_TRADE", "true")
            set_env("DRY_RUN", "true")
            print("Proefstand: de bot vult orders in maar verstuurt ze niet.")
    elif not ok:
        set_env("AUTO_TRADE", "true")
        set_env("DRY_RUN", "true")
    mode = "ECHT HANDELEN" if get_env("DRY_RUN").lower() == "false" else "PROEF (verstuurt niets)"
    print(f"\nDe bot start nu: {mode}. Laat dit venster open; stoppen met Ctrl+C.")
    print("Hij doet iets tussen 15:30 en 22:00 (NL) op beursdagen.\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
