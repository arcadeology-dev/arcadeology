@echo off
rem Starts the Arcadeology desktop app with the project's virtual environment (double-click from Explorer).
rem pythonw.exe runs it without a console window; use "Arcadeology.cmd /console" to see errors in a console.
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo Ambiente Python del progetto non trovato: %~dp0.venv
  echo Ricrealo con:
  echo   "%%LOCALAPPDATA%%\Programs\Python\Python312\python.exe" -m venv .venv
  echo   .venv\Scripts\python.exe -m pip install -r requirements.txt
  pause
  exit /b 1
)

if /i "%~1"=="/console" (
  ".venv\Scripts\python.exe" app.py
  if errorlevel 1 pause
  exit /b %errorlevel%
)

start "" ".venv\Scripts\pythonw.exe" app.py
