"""Abre o Espaço Luz em janela própria.

Uso:
    python desktop.py --demo        dados FICTÍCIOS (usuários: teste, psi, fono, recep / senha luz2026-demo)
    python desktop.py               dados reais
    python desktop.py --navegador   abre no navegador (só para diagnóstico)
    python desktop.py --autoteste   confere se o programa está completo (usado ao gerar o instalador)
"""
import multiprocessing
import os
import sys

# O programa instalado não tem janela de terminal: nesse caso sys.stdout/sys.stderr são None
# e qualquer print ou aviso de biblioteca derrubaria o programa. Aponta para "lugar nenhum".
for _nome in ("stdout", "stderr"):
    if getattr(sys, _nome) is None:
        setattr(sys, _nome, open(os.devnull, "w", encoding="utf-8"))

from app.janela import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
