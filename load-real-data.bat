@echo off
rem Downloads free 1-minute history from HistData.com (about 5 years, 4 pairs) for run-app.bat.
setlocal
cd /d "%~dp0"
title Forex Pattern Lab - loading real price data
echo.
echo  === Loading real price data from HistData.com ===
echo  Pairs: EURUSD GBPUSD USDJPY USDCHF, about the last 5 years.
echo  This downloads roughly 150-250 MB and can take 10-30 minutes. Safe to re-run:
echo  files already downloaded are reused.
echo.
call "%~dp0_setup.bat" || exit /b 1
pushd backend
".venv\Scripts\python.exe" -m scripts.download_histdata %*
set "rc=%errorlevel%"
popd
echo.
if "%rc%"=="0" (
  echo  Finished. Now double-click run-app.bat to use the app on real data.
) else (
  echo  Nothing could be downloaded - see the messages above.
)
echo.
pause
