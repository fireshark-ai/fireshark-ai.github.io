#!/bin/bash
# Dubbelklik dit bestand (Mac). De eerste keer installeert het alles; daarna start het de bot.
cd "$(dirname "$0")" || exit 1

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python ontbreekt. Installeer het van https://www.python.org/downloads/ en dubbelklik opnieuw."
  read -r -p "Druk op Enter om te sluiten." _
  exit 1
fi

if [ ! -x .venv/bin/python ]; then
  echo "Eerste keer: installeren. Dit duurt een paar minuten..."
  python3 -m venv .venv || { read -r -p "Installeren mislukt. Enter om te sluiten." _; exit 1; }
  .venv/bin/python -m pip install -q --upgrade pip
  .venv/bin/python -m pip install -q -r requirements.txt || { read -r -p "Installeren mislukt. Enter om te sluiten." _; exit 1; }
  .venv/bin/python -m playwright install chromium || { read -r -p "Browser installeren mislukt. Enter om te sluiten." _; exit 1; }
fi

.venv/bin/python -m nqbot.wizard || { read -r -p "Er ging iets mis. Enter om te sluiten." _; exit 1; }
# caffeinate houdt de Mac wakker zolang de bot draait
caffeinate -i .venv/bin/python -m nqbot.runner
read -r -p "De bot is gestopt. Druk op Enter om te sluiten." _
