@echo off
rem ASCII and CRLF on purpose. cmd.exe on Japanese Windows reads a batch
rem file as Shift-JIS. A UTF-8 character can swallow the next newline,
rem so the following line runs as a broken command.
setlocal
cd /d "%~dp0"

rem The py launcher, then python on PATH. A machine-specific folder is not
rem checked: a missing drive letter makes cmd report "path not found".
where py >nul 2>&1
if not errorlevel 1 (
  set "PY=py -3"
) else (
  where python >nul 2>&1
  if errorlevel 1 (
    echo Install Python, and turn on "Add python.exe to PATH".
    echo https://www.python.org/downloads/
    pause
    exit /b 1
  )
  set "PY=python"
)

where node >nul 2>&1
if errorlevel 1 (
  echo Install Node.js:
  echo https://nodejs.org/
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  %PY% -m venv .venv
  if errorlevel 1 goto fail
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto fail

rem Rebuild the screen only when a source is newer than the last build.
".venv\Scripts\python.exe" -c "import sys; from pathlib import Path; root=Path('web'); dist=root/'dist'/'index.html'; files=[p for p in list((root/'src').rglob('*'))+[root/'package.json', root/'package-lock.json'] if p.is_file()]; newest=max((p.stat().st_mtime for p in files), default=0); sys.exit(0 if dist.is_file() and dist.stat().st_mtime>=newest else 1)"
if errorlevel 1 (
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
exit /b 0

:fail
echo.
echo Could not start. Read the messages above.
pause
exit /b 1
