@echo off
cd /d "%~dp0"
if not exist "..\build\link-v2-venv\Scripts\pythonw.exe" (
  echo Link 2.0 environment is not installed. See README.md.
  pause
  exit /b 1
)
start "" "..\build\link-v2-venv\Scripts\pythonw.exe" "%~dp0main.py"
