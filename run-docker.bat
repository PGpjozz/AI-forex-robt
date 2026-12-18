@echo off
rem Forex Pattern Lab - launcher using Docker (TimescaleDB). Needs Docker Desktop running.
rem Copies the data from load-real-data.bat (and your local journal) into the database on first run.
setlocal
cd /d "%~dp0"
title Forex Pattern Lab setup
echo.
echo  === Forex Pattern Lab (Docker / TimescaleDB) ===
echo.

docker info >nul 2>nul
if errorlevel 1 (
  echo  Docker Desktop is not running. Start Docker Desktop, wait until it shows
  echo  "Engine running", then run this file again.
  echo.
  pause
  exit /b 1
)
call "%~dp0_setup.bat" || exit /b 1
if not exist "backend\data\candles\*_H1.pkl" (
  echo  No real price data yet. Double-click load-real-data.bat first.
  echo.
  pause
  exit /b 1
)
curl -s -o nul http://127.0.0.1:8000/health && (
  echo  The app is already running. Close the two black "Forex backend" and "Forex frontend"
  echo  windows first, then run this again.
  echo.
  pause
  exit /b 1
)
echo  Starting the database. The first time, Docker downloads the TimescaleDB image,
echo  which takes a few minutes...
docker compose up -d
if errorlevel 1 ( echo  Could not start the database - see the message above. & pause & exit /b 1 )
echo  Copying price data and journal into the database where needed...
pushd backend
".venv\Scripts\python.exe" -m scripts.import_local_to_db
if errorlevel 1 ( popd & echo  Import failed - see the message above. & pause & exit /b 1 )
popd
rem Child windows inherit this setting.
set "FOREX_MODE=postgres"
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
echo  The database keeps running in Docker; stop-docker.bat stops it.
echo.
pause
