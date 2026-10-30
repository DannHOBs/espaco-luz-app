# -*- mode: python ; coding: utf-8 -*-
"""Receita do PyInstaller: transforma o Espaço Luz em uma pasta com EspacoLuz.exe.

Uso (no Windows, com o ambiente .venv ligado):
    pyinstaller --noconfirm --clean espacoluz.spec
Resultado: dist\\EspacoLuz\\EspacoLuz.exe  (o instalador é criado depois, em installer\\espacoluz.iss)

Importante: esta receita NÃO inclui bancos de dados, chaves nem backups. Os dados da clínica
ficam em %LOCALAPPDATA%\\EspacoLuz, fora do programa.
"""
import importlib.util
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

raiz = Path(SPECPATH)

# Antes de empacotar, confere se o ambiente tem tudo. Sem isto o PyInstaller só avisa e gera um .exe
# incompleto (foi o que aconteceu quando faltava a biblioteca "cryptography").
_faltando = [m for m in ("flask", "waitress", "webview", "cryptography") if importlib.util.find_spec(m) is None]
if _faltando:
    raise SystemExit(
        "ERRO: faltam estas bibliotecas no ambiente (.venv): %s\n"
        "Rode instalar.bat (ou: .venv\\Scripts\\python.exe -m pip install -r requirements.txt) e tente de novo."
        % ", ".join(_faltando))

# Componentes que o PyInstaller nem sempre percebe sozinho (carregados só na hora de abrir a janela).
modulos_ocultos = ["waitress", "webview"]
modulos_ocultos += collect_submodules("webview")
modulos_ocultos += collect_submodules("waitress")
modulos_ocultos += collect_submodules("cryptography")     # criptografia do backup (AES-GCM e scrypt)

a = Analysis(
    [str(raiz / "desktop.py")],
    pathex=[str(raiz)],
    binaries=[],
    # telas (HTML), estilo, JavaScript e imagens: o Flask procura em app/templates e app/static
    datas=[
        (str(raiz / "app" / "templates"), "app/templates"),
        (str(raiz / "app" / "static"), "app/static"),
    ],
    hiddenimports=modulos_ocultos,
    hookspath=[],
    runtime_hooks=[],
    # coisas que o programa não usa e só deixariam o instalador maior
    excludes=["tkinter", "unittest", "pydoc", "test", "tests"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="EspacoLuz",
    icon=str(raiz / "app" / "static" / "logo.ico"),   # ícone do .exe = logo da clínica
    console=False,                                     # sem janela preta de terminal
    upx=False,                                         # UPX costuma disparar falso alarme em antivírus
    debug=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="EspacoLuz", upx=False)
