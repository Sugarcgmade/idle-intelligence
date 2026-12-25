@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
python -c "import sys; raise SystemExit(sys.version_info < (3, 11))" >nul 2>&1
if errorlevel 1 goto try_py
set "PYTHON=python"
goto run_idle
:try_py
py -3 -c "import sys; raise SystemExit(sys.version_info < (3, 11))" >nul 2>&1
if errorlevel 1 goto missing_python
set "PYTHON=py -3"
:run_idle
%PYTHON% idle.py board --open
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" pause
endlocal & exit /b %RESULT%

:missing_python
echo 未找到可用的 Python 3.11 或更高版本。请安装 Python 并重新打开。
pause
endlocal
exit /b 1
