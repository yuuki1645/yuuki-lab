@echo off
rem ASCII and CRLF on purpose. cmd.exe on Japanese Windows reads a batch
rem file as Shift-JIS. A UTF-8 character can swallow the next newline,
rem so the following line runs as a broken command.
setlocal
cd /d "%~dp0"

rem Choose a bootstrap interpreter only. bootstrap.py checks the actual venv.
set "CHECK=import sys; sys.exit(sys.version_info < (3, 8))"
set "BOOT=python"
python -I -c "%CHECK%" >nul 2>&1
if not errorlevel 1 goto prepare
set "BOOT=py -3"
py -3 -I -c "%CHECK%" >nul 2>&1
if not errorlevel 1 goto prepare
set BOOT="%USERPROFILE%\miniconda3\python.exe"
if exist %BOOT% goto prepare
set BOOT=".venv\Scripts\python.exe"
if exist %BOOT% goto prepare
echo Install Python 3.10+ and enable Add Python to PATH.
echo https://www.python.org/downloads/
goto fail

:prepare
%BOOT% -I bootstrap.py
if errorlevel 1 goto fail

rem Rebuild the screen only when a source is newer than the last build.
".venv\Scripts\python.exe" -c "import sys; from pathlib import Path; root=Path('web'); dist=root/'dist'/'index.html'; files=[p for p in list((root/'src').rglob('*'))+[root/'package.json', root/'package-lock.json'] if p.is_file()]; newest=max((p.stat().st_mtime for p in files), default=0); sys.exit(0 if dist.is_file() and dist.stat().st_mtime>=newest else 1)"
if errorlevel 1 (
  where npm >nul 2>&1
  if errorlevel 1 (
    echo Install Node.js and npm: https://nodejs.org/
    goto fail
  )
  pushd web
  call npm install
  if errorlevel 1 (
    popd
    goto fail
  )
  call npm run build
  if errorlevel 1 (
    popd
    goto fail
  )
  popd
)

set TAKE_VIEW_OPEN=1
".venv\Scripts\python.exe" serve.py
if errorlevel 1 goto fail
exit /b 0

:fail
echo.
echo Could not start. Read the messages above.
pause
exit /b 1
