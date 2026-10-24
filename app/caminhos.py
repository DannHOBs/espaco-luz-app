"""Onde os dados do Espaço Luz ficam gravados no computador.

O código do programa e os dados ficam SEMPRE em lugares separados:
assim, atualizar o programa nunca apaga o banco de dados.
"""
import os
import sys
from pathlib import Path


def pasta_dados(demo=False):
    """Retorna a pasta de dados.

    - Variável ESPACOLUZ_DADOS (se existir): usada em testes e em casos especiais.
    - Windows: %LOCALAPPDATA%\\EspacoLuz
    - Outros sistemas (só para desenvolvimento): ~/.local/share/EspacoLuz
    O modo demonstração usa uma subpasta própria, para nunca misturar
    dados fictícios com dados reais.
    """
    personalizada = os.environ.get("ESPACOLUZ_DADOS")
    if personalizada:
        base = Path(personalizada)
    elif sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "EspacoLuz"
    else:
        base = Path.home() / ".local" / "share" / "EspacoLuz"
    return base / "demo" if demo else base
