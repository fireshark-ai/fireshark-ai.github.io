@echo off
rem Dubbelklik dit bestand (Windows). De eerste keer installeert het alles; daarna start het de bot.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Eerste keer: installeren. Dit duurt een paar minuten...
  py -m venv .venv || (echo Python ontbreekt: installeer het van python.org & pause & exit /b 1)
  .venv\Scripts\python -m pip install -q -r requirements.txt || (pause & exit /b 1)
  .venv\Scripts\python -m playwright install chromium || (pause & exit /b 1)
)
.venv\Scripts\python -m nqbot.wizard || (pause & exit /b 1)
.venv\Scripts\python -m nqbot.runner
pause
