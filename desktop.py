"""Abre o Espaço Luz em janela própria.

Uso:
    python desktop.py --demo        dados FICTÍCIOS (usuários: teste, psi, fono, recep / senha luz2026-demo)
    python desktop.py               dados reais
    python desktop.py --navegador   abre no navegador (só para diagnóstico)
"""
import sys

from app.janela import main

if __name__ == "__main__":
    sys.exit(main())
