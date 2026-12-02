@echo off
setlocal
cd /d "%~dp0"
if exist ".venv314\Scripts\python.exe" goto install

py -3.14 -c "import sys" >nul 2>&1
if not errorlevel 1 (
    py -3.14 -m venv .venv314
    if errorlevel 1 goto failed
    goto install
)
python -c "import sys; sys.exit(sys.version_info[:2] != (3, 14))" >nul 2>&1
if errorlevel 1 goto missing_python
python -m venv .venv314
if errorlevel 1 goto failed

:install
if exist ".venv314
escue-ready" goto start
echo First setup downloads the Python packages. Keep this window open.
".venv314\Scripts\python.exe" -m pip install torch==2.9.1+cpu torchvision==0.24.1+cpu --index-url https://download.pytorch.org/whl/cpu
if errorlevel 1 goto failed
".venv314\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failed
echo ready>".venv314
escue-ready"

:start
".venv314\Scripts\python.exe" run.py --open
if errorlevel 1 goto failed
exit /b 0

:missing_python
echo Install 64-bit Python 3.14 from python.org, then run this file again.
pause
exit /b 1

:failed
echo Setup or startup stopped. See the error above.
pause
exit /b 1
