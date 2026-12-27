"""Confere o número da versão antes de publicar.

Uso:
    python scripts/conferir_versao.py            só confere se app/versao.py tem um número válido (ex.: 0.7.0)
    python scripts/conferir_versao.py v0.7.0     confere também se o rótulo (tag) do GitHub é igual ao do programa

Imprime o número da versão (sem o "v") quando está tudo certo. Sai com erro se algo não bate.
Assim ninguém publica o "v0.7.0" com um programa que ainda se diz 0.6.0.
"""
import re
import sys
from pathlib import Path

PADRAO = re.compile(r"^\d+\.\d+\.\d+$")


def versao_do_programa(raiz):
    texto = (Path(raiz) / "app" / "versao.py").read_text(encoding="utf-8")
    achou = re.search(r'^VERSAO\s*=\s*"([^"]+)"', texto, re.M)
    if not achou:
        raise SystemExit("ERRO: não achei VERSAO em app/versao.py")
    return achou.group(1)


def main(argv, raiz=None):
    raiz = raiz or Path(__file__).resolve().parent.parent
    versao = versao_do_programa(raiz)
    if not PADRAO.match(versao):
        raise SystemExit("ERRO: a versão '%s' em app/versao.py precisa ter o formato 1.2.3" % versao)
    if len(argv) > 1:
        rotulo = argv[1].strip()
        if not re.match(r"^v\d+\.\d+\.\d+$", rotulo):
            raise SystemExit("ERRO: o rótulo '%s' precisa ter o formato v1.2.3" % rotulo)
        if rotulo[1:] != versao:
            raise SystemExit("ERRO: o rótulo é %s mas app/versao.py diz %s. Corrija um dos dois." % (rotulo, versao))
    print(versao)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
