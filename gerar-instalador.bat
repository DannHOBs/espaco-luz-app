@echo off
cd /d "%~dp0"
echo === Espaco Luz: gerar o programa e o instalador ===
echo (uso do desenvolvedor; para o dia a dia, use o instalador pronto)
echo.
if not exist ".venv\Scripts\python.exe" (
  echo Ambiente .venv nao encontrado. Rode instalar.bat primeiro.
  pause
  exit /b 1
)
echo Conferindo as bibliotecas do programa...
".venv\Scripts\python.exe" -m pip install -r requirements.txt pyinstaller==6.22.3 pyinstaller-hooks-contrib==2026.9
if errorlevel 1 goto erro
".venv\Scripts\python.exe" -c "import flask, waitress, webview, cryptography; print('Bibliotecas ok')"
if errorlevel 1 goto erro
for /f %%v in ('".venv\Scripts\python.exe" scripts\conferir_versao.py') do set VERSAO=%%v
if not defined VERSAO goto erro
echo Versao: %VERSAO%
echo.
echo [1/3] Gerando o programa (pode demorar alguns minutos)...
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean espacoluz.spec
if errorlevel 1 goto erro
echo.
echo [2/3] Autoteste do programa empacotado...
if exist "dist\autoteste" rmdir /s /q "dist\autoteste"
start /wait "" "dist\EspacoLuz\EspacoLuz.exe" --autoteste --saida "dist\autoteste"
type "dist\autoteste\autoteste.txt"
findstr /c:"TUDO CERTO" "dist\autoteste\autoteste.txt" >nul
if errorlevel 1 goto erro_teste
echo.
echo [3/3] Gerando o instalador...
set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" goto sem_inno
"%ISCC%" /DVersao=%VERSAO% installer\espacoluz.iss
if errorlevel 1 goto erro
echo.
echo PRONTO: dist-instalador\EspacoLuz-Setup-%VERSAO%.exe
pause
exit /b 0

:sem_inno
echo.
echo O programa foi gerado em dist\EspacoLuz, mas o Inno Setup 6 nao esta instalado,
echo entao o instalador nao foi criado. Baixe o Inno Setup 6 (gratuito) em
echo https://jrsoftware.org/isdl.php e rode este arquivo de novo.
pause
exit /b 1

:erro_teste
echo.
echo O AUTOTESTE FALHOU. Nao use este programa. Leia as linhas ERRO acima.
pause
exit /b 1

:erro
echo.
echo Algo deu errado. Leia as mensagens acima.
pause
exit /b 1
