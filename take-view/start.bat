@echo off
setlocal
cd /d "%~dp0"

where py >nul 2>&1
if %errorlevel%==0 (
  set "PY=py -3"
) else if exist "Z:\miniconda3\python.exe" (
  set "PY=Z:\miniconda3\python.exe"
) else (
  where python >nul 2>&1
  if errorlevel 1 (
    echo Python をインストールしてください。
    echo https://www.python.org/downloads/
    echo インストール時に Add python.exe to PATH をオンにしてください。
    pause
    exit /b 1
  )
  set "PY=python"
)

where node >nul 2>&1
if errorlevel 1 (
  echo Node.js をインストールしてください。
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
echo 起動できませんでした。
pause
exit /b 1
