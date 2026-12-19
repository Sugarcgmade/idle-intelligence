@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
where python >nul 2>&1
if errorlevel 1 (
  py -3 idle.py run --open
) else (
  python idle.py run --open
)
if errorlevel 1 pause
endlocal
