@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo O ambiente .venv nao foi encontrado. Rode primeiro: instalar.bat
  pause
  exit /b 1
)
echo Modo de diagnostico: abre no navegador. Feche com Ctrl+C.
".venv\Scripts\python.exe" desktop.py --demo --navegador
if errorlevel 1 pause
