"""Ícone da janela do Windows com o logo da clínica.

O ícone definitivo (arquivo .exe, atalhos e instalador) é gravado na hora de gerar o instalador.
Este módulo cuida do ícone da janela enquanto o programa roda: pede ao Windows para usar o logo
no canto da janela e na barra de tarefas. É um ajuste "de cortesia": se algo falhar, o programa
segue normalmente, só com o ícone padrão.
"""
import logging
import sys
import threading
import time
from pathlib import Path

CAMINHO_ICONE = Path(__file__).parent / "static" / "logo.ico"
log = logging.getLogger("espacoluz.icone")


class _Win32:
    """Chamadas ao Windows (user32). Só existe no Windows."""
    WM_SETICON, ICON_SMALL, ICON_BIG = 0x0080, 0, 1
    IMAGE_ICON, LR_LOADFROMFILE = 1, 0x0010
    SM_CXICON, SM_CYICON, SM_CXSMICON, SM_CYSMICON = 11, 12, 49, 50
    GW_OWNER = 4

    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.ctypes, self.wintypes = ctypes, wintypes
        u = ctypes.WinDLL("user32", use_last_error=True)
        self.enumerar_tipo = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        u.EnumWindows.argtypes, u.EnumWindows.restype = [self.enumerar_tipo, wintypes.LPARAM], wintypes.BOOL
        u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        u.GetWindowThreadProcessId.restype = wintypes.DWORD
        u.IsWindowVisible.argtypes, u.IsWindowVisible.restype = [wintypes.HWND], wintypes.BOOL
        u.GetWindow.argtypes, u.GetWindow.restype = [wintypes.HWND, wintypes.UINT], wintypes.HWND
        u.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        u.LoadImageW.restype = wintypes.HANDLE
        u.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        u.SendMessageW.restype = ctypes.c_ssize_t
        u.GetSystemMetrics.argtypes, u.GetSystemMetrics.restype = [ctypes.c_int], ctypes.c_int
        self.u = u

    def janelas_do_processo(self, pid):
        """Janelas principais (visíveis e sem "dono") que pertencem a este programa."""
        achadas = []

        def olhar(hwnd, _):
            dono_pid = self.wintypes.DWORD(0)
            self.u.GetWindowThreadProcessId(hwnd, self.ctypes.byref(dono_pid))
            if dono_pid.value == pid and self.u.IsWindowVisible(hwnd) and not self.u.GetWindow(hwnd, self.GW_OWNER):
                achadas.append(hwnd)
            return True

        retorno = self.enumerar_tipo(olhar)           # mantém a referência enquanto o Windows chama
        self.u.EnumWindows(retorno, 0)
        return achadas

    def tamanhos(self):
        m = self.u.GetSystemMetrics
        return (m(self.SM_CXICON), m(self.SM_CYICON)), (m(self.SM_CXSMICON), m(self.SM_CYSMICON))

    def carregar(self, caminho, largura, altura):
        return self.u.LoadImageW(None, str(caminho), self.IMAGE_ICON, largura, altura, self.LR_LOADFROMFILE)

    def aplicar(self, hwnd, grande, pequeno):
        if grande:
            self.u.SendMessageW(hwnd, self.WM_SETICON, self.ICON_BIG, grande)
        if pequeno:
            self.u.SendMessageW(hwnd, self.WM_SETICON, self.ICON_SMALL, pequeno)


def definir_icone_da_janela(pid, caminho=CAMINHO_ICONE, win32=None, tentativas=60, espera=0.25, dormir=time.sleep):
    """Põe o logo nas janelas deste programa. Espera a janela aparecer. Retorna True se aplicou."""
    caminho = Path(caminho)
    if not caminho.exists():
        log.warning("Arquivo do ícone não encontrado: %s", caminho)
        return False
    if win32 is None:
        if sys.platform != "win32":
            return False
        win32 = _Win32()
    for _ in range(tentativas):
        janelas = win32.janelas_do_processo(pid)
        if janelas:
            (gl, ga), (pl, pa) = win32.tamanhos()
            grande, pequeno = win32.carregar(caminho, gl, ga), win32.carregar(caminho, pl, pa)
            if not grande and not pequeno:
                log.warning("O Windows não conseguiu carregar o ícone")
                return False
            for hwnd in janelas:
                win32.aplicar(hwnd, grande, pequeno)
            return True
        dormir(espera)
    return False


def definir_icone_em_segundo_plano(pid=None, **opcoes):
    """Roda o ajuste do ícone sem travar a abertura da janela. Não faz nada fora do Windows."""
    if sys.platform != "win32" and opcoes.get("win32") is None:
        return None
    import os

    def tarefa():
        try:
            definir_icone_da_janela(os.getpid() if pid is None else pid, **opcoes)
        except Exception:
            log.exception("Não foi possível definir o ícone da janela")

    fio = threading.Thread(target=tarefa, name="icone-da-janela", daemon=True)
    fio.start()
    return fio
