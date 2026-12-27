"""Mensagens para o usuário (caixas de diálogo do Windows, sem tela preta de erro)."""
import sys

ICONE_ERRO = 0x10
ICONE_INFO = 0x40


def mostrar(titulo, texto, erro=False):
    """No Windows abre uma caixa de mensagem; nos outros sistemas escreve no terminal."""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, texto, titulo, ICONE_ERRO if erro else ICONE_INFO)
            return
        except Exception:
            pass
    print("[%s] %s" % (titulo, texto), file=sys.stderr)
