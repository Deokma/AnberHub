@echo off
cd /d "%~dp0"
if exist "..\build\link-venv\Scripts\python.exe" (
  "..\build\link-venv\Scripts\python.exe" AnberHubLink.py
) else (
  python AnberHubLink.py
)
