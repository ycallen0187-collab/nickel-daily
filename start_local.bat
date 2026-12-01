@echo off
setlocal
cd /d "%~dp0"
py --version >nul 2>&1
if errorlevel 1 (
  echo Python is required. Install Python 3.12 or later from python.org.
  pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  py -m venv .venv
  if errorlevel 1 goto failed
)
if not exist ".venv\nickel_ready_v84" (
  echo First run: installing Playwright, timezone data and Chromium...
  .venv\Scripts\python.exe -m pip install playwright==1.58.0 tzdata yfinance
  if errorlevel 1 goto failed
  .venv\Scripts\python.exe -m playwright install chromium
  if errorlevel 1 goto failed
  echo ready> .venv\nickel_ready_v84
)
.venv\Scripts\python.exe scripts\local_server.py
if errorlevel 1 goto failed
exit /b 0
:failed
echo Setup or startup failed. Please share the error shown above.
pause
exit /b 1
