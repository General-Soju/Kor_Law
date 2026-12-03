@echo off
setlocal
cd /d "%~dp0.."
if not exist ".venv-release\Scripts\python.exe" python -m venv .venv-release
if errorlevel 1 exit /b 1
set "BIMON_PYTHON=.venv-release\Scripts\python.exe"
"%BIMON_PYTHON%" -m pip install -r requirements-release-lock.txt
if errorlevel 1 exit /b 1
"%BIMON_PYTHON%" packaging\make_icon.py
if errorlevel 1 exit /b 1
"%BIMON_PYTHON%" packaging\collect_licenses.py
if errorlevel 1 exit /b 1
"%BIMON_PYTHON%" -m PyInstaller --clean --noconfirm packaging\BimOn-Law.spec
if errorlevel 1 exit /b 1
"%BIMON_PYTHON%" packaging\audit_distribution.py dist\BimOn-Law --report scratch\distribution-audit.json
if errorlevel 1 exit /b 1
echo Native application ready: dist\BimOn-Law
