"""Impede abrir o Espaço Luz duas vezes ao mesmo tempo (dois programas mexendo no mesmo banco).

Usa um arquivo de trava na pasta de dados. O próprio Windows libera a trava se o
programa fechar de forma inesperada, então não sobra "trava velha".
"""
import sys
from pathlib import Path


class InstanciaUnica:
    def __init__(self, pasta):
        self.caminho = Path(pasta) / "espacoluz.lock"
        self._arquivo = None

    def adquirir(self):
        """True se este é o único programa aberto; False se já existe outro."""
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        arquivo = open(self.caminho, "a+")
        try:
            if sys.platform == "win32":
                import msvcrt
                arquivo.seek(0)
                msvcrt.locking(arquivo.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(arquivo.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            arquivo.close()
            return False
        self._arquivo = arquivo
        return True

    def liberar(self):
        if self._arquivo is None:
            return
        try:
            if sys.platform == "win32":
                import msvcrt
                self._arquivo.seek(0)
                msvcrt.locking(self._arquivo.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._arquivo.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            self._arquivo.close()
            self._arquivo = None
