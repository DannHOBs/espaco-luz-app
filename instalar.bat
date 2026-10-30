@echo off
cd /d "%~dp0"
echo === Espaco Luz: instalacao ===
echo.
set "PY="
py -3 --version >nul 2>&1 && set "PY=py -3"
if not defined PY (
  python --version >nul 2>&1 && set "PY=python"
)
if not defined PY goto sem_python
echo Python encontrado:
%PY% --version
echo.
if not exist ".venv\Scripts\python.exe" (
  echo Criando o ambiente .venv ...
  %PY% -m venv .venv
  if errorlevel 1 goto erro_venv
)
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto erro_pip
echo.
echo Pronto. Agora use iniciar-demo.bat
pause
exit /b 0

:sem_python
echo ERRO: o Python nao foi encontrado (ou esta quebrado) neste computador.
echo.
echo 1. Instale o Python 3.12 ou 3.13 em https://www.python.org/downloads/windows/
echo    e MARQUE a opcao "Add python.exe to PATH" na primeira tela do instalador.
echo 2. Se ja instalou e continua assim, desligue os atalhos da Microsoft Store:
echo    Configuracoes ^> Aplicativos ^> Configuracoes avancadas ^> Aliases de execucao
echo    e desligue "python.exe" e "python3.exe".
echo 3. Feche esta janela e rode instalar.bat de novo.
pause
exit /b 1

:erro_venv
echo ERRO ao criar o ambiente .venv. Copie as mensagens acima e envie ao suporte.
pause
exit /b 1

:erro_pip
echo ERRO na instalacao. Copie as mensagens acima e envie ao suporte.
pause
exit /b 1
