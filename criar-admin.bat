@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo O ambiente .venv nao foi encontrado. Rode primeiro: instalar.bat
  pause
  exit /b 1
)
".venv\Scripts\python.exe" run.py --criar-admin
pause
