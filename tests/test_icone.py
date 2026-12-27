"""Ícone da janela do Windows (logo da clínica)."""
import struct
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

from app import icone, janela

RAIZ = Path(__file__).resolve().parent.parent
ICO = RAIZ / "app" / "static" / "logo.ico"


class Win32Falso:
    """Simula o Windows: guarda o que o programa pediu."""
    def __init__(self, janelas_por_tentativa=(), carregar_ok=True):
        self.respostas = list(janelas_por_tentativa)
        self.carregar_ok = carregar_ok
        self.consultas, self.carregados, self.aplicados = 0, [], []

    def janelas_do_processo(self, pid):
        self.consultas += 1
        self.pid_consultado = pid
        return self.respostas.pop(0) if self.respostas else []

    def tamanhos(self):
        return (32, 32), (16, 16)

    def carregar(self, caminho, largura, altura):
        self.carregados.append((str(caminho), largura, altura))
        return (1000 + largura) if self.carregar_ok else 0

    def aplicar(self, hwnd, grande, pequeno):
        self.aplicados.append((hwnd, grande, pequeno))


class TesteArquivoDoIcone(unittest.TestCase):
    def test_ico_valido_com_todos_os_tamanhos_do_windows(self):
        dados = ICO.read_bytes()
        reservado, tipo, quantidade = struct.unpack("<HHH", dados[:6])
        self.assertEqual((reservado, tipo), (0, 1))
        lados = [(dados[6 + 16 * i] or 256) for i in range(quantidade)]
        self.assertEqual(sorted(lados), [16, 24, 32, 48, 64, 128, 256])

    def test_cada_imagem_do_ico_esta_dentro_do_arquivo(self):
        dados = ICO.read_bytes()
        quantidade = struct.unpack("<H", dados[4:6])[0]
        for i in range(quantidade):
            tamanho, deslocamento = struct.unpack("<II", dados[6 + 16 * i + 8: 6 + 16 * i + 16])
            self.assertGreater(tamanho, 0)
            self.assertLessEqual(deslocamento + tamanho, len(dados))

    def test_ico_e_o_mesmo_logo_do_programa(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow não instalado")
        grande = Image.open(ICO)
        self.assertEqual(max(grande.info.get("sizes", {(256, 256)})), (256, 256))
        img = Image.open(RAIZ / "app" / "static" / "logo.png").convert("RGBA").resize((16, 16))
        ico16 = Image.open(ICO)
        ico16.size = (16, 16)
        ico16 = ico16.convert("RGBA")
        # as cores médias do ícone pequeno e do logo são parecidas (é o mesmo desenho)
        def media(im):
            pixels = [p for p in im.convert("RGBA").tobytes() and zip(*[iter(im.convert("RGBA").tobytes())] * 4) if p[3] > 128]
            return [sum(p[c] for p in pixels) / max(1, len(pixels)) for c in range(3)]
        for a, b in zip(media(img), media(ico16)):
            self.assertLess(abs(a - b), 25)

    def test_arquivo_vai_junto_com_o_programa(self):
        self.assertEqual(icone.CAMINHO_ICONE.resolve(), ICO.resolve())
        self.assertTrue(icone.CAMINHO_ICONE.exists())


class TesteAplicarIcone(unittest.TestCase):
    def test_aplica_nas_janelas_do_programa(self):
        w = Win32Falso([[111, 222]])
        self.assertTrue(icone.definir_icone_da_janela(4321, win32=w, dormir=lambda s: None))
        self.assertEqual(w.pid_consultado, 4321)
        self.assertEqual(w.carregados, [(str(ICO), 32, 32), (str(ICO), 16, 16)])
        self.assertEqual(w.aplicados, [(111, 1032, 1016), (222, 1032, 1016)])

    def test_espera_a_janela_aparecer(self):
        esperas = []
        w = Win32Falso([[], [], [], [555]])
        self.assertTrue(icone.definir_icone_da_janela(1, win32=w, dormir=esperas.append, espera=0.25))
        self.assertEqual(w.consultas, 4)
        self.assertEqual(esperas, [0.25, 0.25, 0.25])
        self.assertEqual([a[0] for a in w.aplicados], [555])

    def test_desiste_depois_de_algumas_tentativas(self):
        w = Win32Falso([])
        self.assertFalse(icone.definir_icone_da_janela(1, win32=w, tentativas=5, dormir=lambda s: None))
        self.assertEqual(w.consultas, 5)
        self.assertEqual(w.aplicados, [])

    def test_windows_que_nao_carrega_o_icone_nao_quebra(self):
        w = Win32Falso([[1]], carregar_ok=False)
        self.assertFalse(icone.definir_icone_da_janela(1, win32=w, dormir=lambda s: None))
        self.assertEqual(w.aplicados, [])

    def test_arquivo_de_icone_ausente_nao_quebra(self):
        w = Win32Falso([[1]])
        self.assertFalse(icone.definir_icone_da_janela(1, caminho=RAIZ / "nao_existe.ico", win32=w))
        self.assertEqual(w.consultas, 0)

    @unittest.skipIf(sys.platform == "win32", "só vale fora do Windows")
    def test_fora_do_windows_nao_faz_nada(self):
        self.assertFalse(icone.definir_icone_da_janela(1))
        self.assertIsNone(icone.definir_icone_em_segundo_plano())

    def test_em_segundo_plano_aplica_e_encerra(self):
        w = Win32Falso([[9]])
        fio = icone.definir_icone_em_segundo_plano(pid=77, win32=w, dormir=lambda s: None)
        fio.join(timeout=5)
        self.assertFalse(fio.is_alive())
        self.assertTrue(fio.daemon)
        self.assertEqual(w.aplicados, [(9, 1032, 1016)])

    def test_erro_dentro_do_ajuste_e_engolido_e_registrado(self):
        class Quebrado(Win32Falso):
            def janelas_do_processo(self, pid):
                raise OSError("falha qualquer do Windows")
        with self.assertLogs("espacoluz.icone", level="ERROR"):
            fio = icone.definir_icone_em_segundo_plano(pid=1, win32=Quebrado(), dormir=lambda s: None)
            fio.join(timeout=5)
        self.assertFalse(fio.is_alive())


class TesteJanelaUsaOIcone(unittest.TestCase):
    def webview_falso(self):
        ordem = []
        modulo = types.ModuleType("webview")
        modulo.create_window = lambda *a, **k: ordem.append(("create_window", a, k))
        modulo.start = lambda *a, **k: ordem.append(("start", a, k))
        return modulo, ordem

    def test_janela_abre_e_pede_o_icone_antes_de_ficar_esperando(self):
        modulo, ordem = self.webview_falso()
        with mock.patch.dict(sys.modules, {"webview": modulo}), \
                mock.patch("app.janela.icone.definir_icone_em_segundo_plano",
                           side_effect=lambda *a, **k: ordem.append(("icone", a, k))):
            janela.abrir_janela_webview("http://127.0.0.1:5000/__iniciar?t=x")
        self.assertEqual([o[0] for o in ordem], ["create_window", "icone", "start"])
        titulo, url = ordem[0][1][:2]
        self.assertEqual((titulo, url), ("Espaço Luz", "http://127.0.0.1:5000/__iniciar?t=x"))
        self.assertEqual(ordem[2][2], {"private_mode": True})


if __name__ == "__main__":
    unittest.main()
