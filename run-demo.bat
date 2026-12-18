@echo off
rem Forex Pattern Lab - one-click demo launcher for Windows.
rem Starts the backend (synthetic demo data, no database) and the frontend, then opens the app.
setlocal
cd /d "%~dp0"
title Forex Pattern Lab setup
echo.
echo  === Forex Pattern Lab (demo mode) ===
echo.

call "%~dp0_setup.bat" || exit /b 1
curl -s -o nul http://127.0.0.1:8000/health && (
  echo  The app is already running. Close the two black "Forex backend" and "Forex frontend"
  echo  windows first, then run this again.
  echo.
  pause
  exit /b 1
)
rem Child windows inherit this setting.
set "FOREX_MODE=demo"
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
