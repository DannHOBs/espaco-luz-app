@echo off
cd /d "%~dp0"
echo === Espaco Luz: instalacao ===
if not exist ".venv\Scripts\python.exe" (
  echo Criando o ambiente .venv ...
  python -m venv .venv
  if errorlevel 1 goto sem_python
)
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto erro_pip
echo.
echo Pronto. Agora use iniciar-demo.bat
pause
exit /b 0
:sem_python
echo ERRO: o Python nao foi encontrado. Instale o Python marcando "Add python.exe to PATH".
pause
exit /b 1
:erro_pip
echo ERRO na instalacao. Copie as mensagens acima e envie ao suporte.
pause
exit /b 1
