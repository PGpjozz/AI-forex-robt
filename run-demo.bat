@echo off
rem Forex Pattern Lab - one-click demo launcher for Windows.
rem Starts the backend (synthetic demo data, no database) and the frontend, then opens the app.
setlocal
cd /d "%~dp0"
title Forex Pattern Lab setup
echo.
echo  === Forex Pattern Lab (demo mode) ===
echo.

python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if errorlevel 1 (
  echo  Python 3.10 or newer was not found.
  echo  Install it from https://www.python.org/downloads/
  echo  IMPORTANT: tick "Add python.exe to PATH" in the installer, then run this file again.
  echo.
  pause
  exit /b 1
)
where npm >nul 2>nul
if errorlevel 1 (
  echo  Node.js was not found.
  echo  Install the LTS version from https://nodejs.org/ then run this file again.
  echo.
  pause
  exit /b 1
)

if not exist "backend\.venv\Scripts\python.exe" (
  echo  Creating the Python environment...
  python -m venv backend\.venv
  if errorlevel 1 ( pause & exit /b 1 )
)
echo  Installing backend packages (the first run takes a few minutes)...
"backend\.venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r backend\requirements.txt
if errorlevel 1 ( echo  Backend install failed - see the message above. & pause & exit /b 1 )

if not exist "frontend\node_modules" (
  echo  Installing frontend packages...
  pushd frontend
  call npm install --no-audit --no-fund
  if errorlevel 1 ( popd & echo  Frontend install failed - see the message above. & pause & exit /b 1 )
  popd
)

rem Child windows inherit this setting.
set "FOREX_DEMO=1"
echo  Starting the backend on http://localhost:8000 ...
start "Forex backend (close to stop)" /D "%~dp0backend" cmd /k .venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
echo  Starting the frontend on http://localhost:5173 ...
start "Forex frontend (close to stop)" /D "%~dp0frontend" cmd /k npm run dev

echo  Waiting for the backend to finish starting...
set /a tries=0
:waitloop
curl -s -o nul http://127.0.0.1:8000/health && goto ready
set /a tries+=1
if %tries% geq 90 goto ready
timeout /t 1 /nobreak >nul
goto waitloop
:ready
timeout /t 2 /nobreak >nul
start "" http://localhost:5173
echo.
echo  The app should now be open in your browser: http://localhost:5173
echo  To stop it, close the two black windows called "Forex backend" and "Forex frontend".
echo.
pause
