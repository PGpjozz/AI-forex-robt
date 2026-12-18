@echo off
cd /d "%~dp0"
echo  Stopping the Forex Pattern Lab database (your data is kept)...
docker compose stop
echo.
pause
