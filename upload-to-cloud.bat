@echo off
rem Uploads your downloaded price data (and local journal) to the online Neon database.
setlocal
cd /d "%~dp0"
title Forex Pattern Lab - upload to cloud
echo.
echo  === Upload data to the online database (Neon) ===
echo.
if not exist "backend\data\candles\*_H1.pkl" (
  echo  No local price data yet. Double-click load-real-data.bat first.
  echo.
  pause
  exit /b 1
)
call "%~dp0_setup.bat" || exit /b 1
pushd backend
".venv\Scripts\python.exe" -m scripts.upload_to_cloud
popd
echo.
pause
