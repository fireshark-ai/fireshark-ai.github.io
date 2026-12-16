# NQ-bot

Een bot die de Nasdaq 100 (NAS100-PERP) op Vest Markets **zelf verhandelt** en je via Telegram
op de hoogte houdt. Vest heeft op Vest Capital-accounts (funded, evaluation en Instant) geen
API, dus de bot bedient de website van Vest in een browser, net als jij met de muis.

**Eerlijk vooraf:** Vest ondersteunt dit niet officieel. In de voorwaarden van Vest
(oktober 2026) staat geen verbod op het automatisch plaatsen van je eigen orders; bots zijn
alleen verboden voor koersmanipulatie. Vest kan een account wel altijd sluiten als het iets
niet vertrouwt. Gebruik het op eigen risico. Wil je dat niet, zet dan `AUTO_TRADE=false`:
dan stuurt de bot alleen berichten en klik je zelf.

## Snel starten

**Mac:** pak de zip uit en dubbelklik **start.command**. Weigert je Mac hem ("onbekende
ontwikkelaar"), klik dan met rechts op start.command en kies **Open**.
**Windows:** dubbelklik **start.bat**.

De eerste keer installeert hij alles (een paar minuten) en loopt hij met je door:
1. Telegram koppelen: plak het token van @BotFather (overslaan mag)
2. Inloggen op Vest en je funded account kiezen: dat kun alleen jij
3. Een testorder van ongeveer $2,65 openen en sluiten, om te zien dat alles werkt
4. Kiezen of de bot echt mag handelen

Daarna start de bot. Volgende keren: gewoon weer dubbelklikken.

## De strategie

Een "opening range breakout" met een trendfilter. Tijden in Nederlandse tijd:

1. **15:30–16:30**: de Amerikaanse beurs opent. De bot onthoudt de hoogste en de laagste
   koers van dat eerste uur.
2. **Trend**: stond de slotkoers van gisteren boven het gemiddelde van de laatste 20 dagen,
   dan zoeken we alleen een long. Stond hij eronder, dan alleen een short.
3. **17:30**: sluit het tweede uur boven de top van het eerste uur (bij een opwaartse trend)
   of onder de bodem (bij een neerwaartse trend), dan opent de bot een trade. Anders is er die
   dag geen trade.
4. **Stop-loss** in het midden van het eerste uur. **Take-profit** op 1,5 keer die afstand.
5. **21:55**: staat de trade nog open, dan sluit de bot hem.

Er is geen maximum aantal trades per dag (`MAX_TRADES=0`). In de praktijk is het er hooguit
één per dag, want er is maar één instapmoment. Langer instappen toestaan gaf meer trades,
maar een slechtere backtest (zie hieronder). Gemiddeld is er ongeveer één trade per week. Op Amerikaanse feestdagen en in het
weekend doet de bot niets. Op halve beursdagen sluit hij eerder.

## Wat de backtest zegt

Getest op de Nasdaq 100 (^NDX), uurcandles van januari 2024 tot december 2026, met 0,01%
kosten per kant:

| | trades | gewonnen | gem. per trade | totaal | grootste daling |
|---|---|---|---|---|---|
| met trendfilter (standaard) | 163 | 53% | +0,10R | +15,9R | 8,2R |
| zonder trendfilter | 304 | 50% | +0,01R | +3,4R | 18,2R |
| instappen tot 19:30 NL, onbeperkt | 259 | 49% | +0,03R | +7,9R | 9,9R |
| instappen tot 21:00 NL, onbeperkt | 287 | 49% | +0,02R | +4,5R | 13,5R |

"R" is wat je per trade riskeert. Bij $1 per trade is +15,9R dus ongeveer +$16 in drie jaar.

Lees dit eerlijk:
- **Het voordeel is klein en niet bewezen.** +0,10R per trade over 163 trades kan ook toeval zijn.
  Wel zijn alle varianten mét trendfilter positief en die zonder rond nul
  (`python -m nqbot.backtest --grid`).
- **Ook goede perioden wisselen af met slechte.** De laatste vijf signalen (nov–dec 2026)
  waren alle vijf verlies.
- Niet meegerekend: de funding op Vest (elk uur een kleine betaling) en een prijs op Vest die
  iets afwijkt van de index.
- Een strategie met 15 minuten in plaats van een uur **verloor** in de laatste 60 dagen
  (−8,8R over 47 trades). Daarom gebruikt de bot een uur.

## Je account: maximaal $10 verlies

Het Instant Account van $10 heeft $500 startkapitaal en een **vaste bodem van $490**. Zakt je
accountwaarde daar ooit onder, ook tijdens een open trade, dan wordt het account meteen en
voorgoed gesloten. Daarom:

- De bodem blijft op $490, ook als je winst maakt. Daarom riskeert de bot per trade **15% van
  wat je boven $490 hebt** (`BUFFER_RISK_PCT=15`). Bij de start is dat 15% van $10 = $1,50.
  Win je, dan groeit het mee; verlies je, dan wordt het vanzelf kleiner. Met
  `BUFFER_RISK_PCT=0` riskeert hij een vast bedrag (`RISK_PCT=0.2` = $1). De fee is maar
  0,0025%: ongeveer 1 cent op een positie van $500.
- **Onder $493 accountwaarde opent de bot niets meer** (`MIN_ACCOUNT_VALUE`). De grootste daling
  in de backtest was 8,2R ($8,20), dus in een slechte reeks stopt de bot voordat je account
  sluit. Daarna beslis jij.
- Zet op Vest een **Personal Limit** (daily loss limit) van bijvoorbeeld $2. Gaat er iets mis,
  bijvoorbeeld een stop die doorschiet, dan sluit Vest je posities voordat je account in gevaar komt.
- Kijk voor je order plaatst naar de **Fail Price** in het orderscherm. Die moet ver weg liggen.

Wat dat in de backtest (2024–2026) opleverde, per los jaar, beginnend met $500:

| risico per trade | 2024 | 2025 | 2026 | slechtste jaar ooit |
|---|---|---|---|---|
| vast $1 | +$11,70 | +$6,90 | −$2,40 | −$1,00 |
| 15% van de buffer (standaard) | +$22,80 | +$7,40 | −$5,40 | −$4,60 |
| 20% van de buffer | +$28,00 | +$7,00 | −$7,10 | −$6,40 |
| 30% van de buffer | +$30,20 | +$1,60 | −$9,10 | −$8,90 |

Meer dan 15% helpt niet: de goede jaren worden iets beter, de slechte veel slechter.
Over de hele drie jaar kwam 15% op hetzelfde uit als vast $1 (ongeveer +$16). De winst
blijft dus klein; dit account is vooral om te testen of de bot live net zo werkt als in de
backtest.

## Installeren

**Mac:** open Terminal en ga naar de uitgepakte map (typ `cd ` en sleep de map in het venster):
```
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
cp .env.example .env
open -e .env
```
Geen Python? Installeer het eerst van python.org (3.11 of nieuwer).

**Windows:** installeer Python van python.org (vink "Add Python to PATH" aan) en doe in de map:
```
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m playwright install chromium
copy .env.example .env
```

**Telegram:**
- Stuur in Telegram een bericht naar **@BotFather**, typ `/newbot` en volg de stappen. Je
  krijgt een token: zet dat achter `TELEGRAM_TOKEN=` in `.env`.
- Stuur je nieuwe bot een willekeurig bericht. Open daarna in je browser
  `https://api.telegram.org/bot<JOUW_TOKEN>/getUpdates`. Zoek `"chat":{"id":` en zet dat
  getal achter `TELEGRAM_CHAT_ID=`.
- Test: `python -m nqbot.runner --test-telegram`

Open je later een nieuw Terminal-venster, activeer de omgeving dan eerst opnieuw:
`source .venv/bin/activate` (Mac) of `.venv\Scripts\activate` (Windows).

## Zelf laten handelen: in vier stappen

Doe deze stappen in volgorde en ga pas verder als de vorige goed ging.

1. **Inloggen:** `python -m nqbot.trader --login`. Er opent een browser. Log in op Vest, kies
   rechtsboven je **funded account** (niet je Primary Account) en druk in Terminal op
   Enter. De bot laat zien of hij ingelogd is en welke Account Value hij ziet. Dat moet
   ongeveer $500 zijn.
2. **Proef zonder verzenden:** `python -m nqbot.trader --fill-only`. De bot vult het formulier
   in met de kleinste grootte en verstuurt niets. Kijk in de map `screenshots` of alles klopt.
3. **Echte testorder:** `python -m nqbot.trader --test-order`. De bot opent een long van
   0,0001 NAS100 (ongeveer $2,65, risico een paar cent) en sluit hem na 3 seconden weer.
   Kijk mee in de browser. Gaat er iets mis, stuur me dan de screenshots uit `screenshots`.
   De knopnamen komen uit de code van Vest zelf, maar echt verzenden en sluiten met een
   ingelogd account kon ik niet testen.
4. **Live:** zet in `.env` `AUTO_TRADE=true`. Laat de bot eerst een paar dagen draaien met
   `DRY_RUN=true`: hij vult dan alleen in. Gaat dat goed, zet dan `DRY_RUN=false` en start
   `python -m nqbot.runner`.

**Noodstop:** maak een leeg bestand `STOP` in de botmap. Dan opent de bot geen nieuwe trades.
Een open positie sluit je op Vest zelf. Stoppen kan ook met Ctrl+C.

## Gebruiken

Activeer eerst de omgeving (zie hierboven), daarna:

| Wat | Opdracht |
|---|---|
| De bot live laten draaien | `python -m nqbot.runner` |
| Inloggen op Vest / controleren | `python -m nqbot.trader --login` / `--check` |
| Een dag naspelen (Vest: alleen gisteren en vandaag) | `python -m nqbot.runner --replay 2026-12-16` |
| Een oudere dag naspelen | `python -m nqbot.runner --replay 2026-11-17 --source yahoo` |
| Backtest | `python -m nqbot.backtest` |
| Backtest met elke trade en varianten | `python -m nqbot.backtest --trades --grid` |
| Tests | `python -m pytest` |

De bot moet aan staan van 15:30 tot 22:00 (NL) op beursdagen. Laat je computer aan staan (op een
Mac: zet slaapstand uit, of start de bot met `caffeinate -i python -m nqbot.runner`). Stop hem met Ctrl+C. De bot onthoudt in `state.json` welke
berichten al zijn verstuurd, dus opnieuw starten levert geen dubbele berichten op. Start je
hem pas na een signaal, dan slaat hij dat oude signaal over.

## Wat de bot op Vest doet

- **17:30 (NL), bij een signaal:** de bot herlaadt de pagina en controleert dat je ingelogd
  bent, dat je Account Value minstens $493 is en dat er nog geen NAS100-positie open staat.
  Dan plaatst hij een marktorder (grootte in NAS100-PERP) met TP/SL op prijs: stop en doel op
  dezelfde afstand als in de strategie, gerekend vanaf de koers op Vest op dat moment. Je
  krijgt een bericht met een screenshot.
- **Stop of doel geraakt:** dat regelt Vest met de TP/SL-orders. De bot stuurt je een bericht.
- **21:55 (NL):** staat de positie nog open, dan sluit de bot hem.
- **Gaat er iets mis** (niet ingelogd, knop niet gevonden, order niet zichtbaar)? Dan probeert
  de bot het niet opnieuw. Je krijgt een bericht met wat je zelf kunt doen. Hij plaatst dus
  nooit per ongeluk twee orders.

## Bestanden

- `nqbot/strategy.py`: de regels van de strategie
- `nqbot/backtest.py`: testen op oude koersen
- `nqbot/runner.py`: de live bot
- `nqbot/notify.py`: de Telegram-berichten
- `nqbot/risk.py`: de positiegrootte
- `nqbot/market_calendar.py`: Amerikaanse beursdagen en halve dagen
- `nqbot/trader.py`: Vest bedienen in de browser
- `nqbot/data.py`: koersen ophalen van Vest (live) en Yahoo Finance (backtest en trend)
