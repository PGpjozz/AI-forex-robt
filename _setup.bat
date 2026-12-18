@echo off
rem Shared setup for the launchers: checks Python/Node and installs packages.
cd /d "%~dp0"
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

exit /b 0
