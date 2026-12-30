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

set TAKE_VIEW_OPEN=1
".venv\Scripts\python.exe" serve.py
if errorlevel 1 goto fail
exit /b 0

:fail
echo.
echo Could not start. Read the messages above.
pause
exit /b 1
