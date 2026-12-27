"""Testes da parte desktop: servidor local, instância única, token da janela e tratamento de erros.

A janela real (pywebview) e o waitress só são testados se estiverem instalados.
"""
import http.cookiejar
import importlib.util
import logging
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import types
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from app import create_app, janela
from app.instancia import InstanciaUnica
from app.servidor import Servidor

RAIZ = Path(__file__).resolve().parent.parent
TEM_WAITRESS = importlib.util.find_spec("waitress") is not None
TEM_WEBVIEW = importlib.util.find_spec("webview") is not None


def porta_fechada(porta):
    try:
        socket.create_connection(("127.0.0.1", porta), timeout=0.5).close()
        return False
    except OSError:
        return True


class BasePasta(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.pasta, ignore_errors=True)


class TesteInstanciaUnica(BasePasta):
    def test_segunda_instancia_e_recusada_e_liberar_permite_de_novo(self):
        a, b = InstanciaUnica(self.pasta), InstanciaUnica(self.pasta)
        self.assertTrue(a.adquirir())
        self.assertFalse(b.adquirir())
        a.liberar()
        self.assertTrue(b.adquirir())
        b.liberar()

    def test_pastas_diferentes_nao_se_atrapalham(self):
        outra = tempfile.mkdtemp()
        try:
            a, b = InstanciaUnica(self.pasta), InstanciaUnica(outra)
            self.assertTrue(a.adquirir())
            self.assertTrue(b.adquirir())
            a.liberar()
            b.liberar()
        finally:
            shutil.rmtree(outra, ignore_errors=True)

    def test_outro_processo_tambem_e_barrado(self):
        a = InstanciaUnica(self.pasta)
        self.assertTrue(a.adquirir())
        codigo = ("import sys; from app.instancia import InstanciaUnica; "
                  "i = InstanciaUnica(sys.argv[1]); print('LIVRE' if i.adquirir() else 'BLOQUEADO')")
        saida = subprocess.run([sys.executable, "-c", codigo, self.pasta], cwd=RAIZ,
                               capture_output=True, text=True, timeout=30).stdout.strip()
        self.assertEqual(saida, "BLOQUEADO")
        a.liberar()
        saida = subprocess.run([sys.executable, "-c", codigo, self.pasta], cwd=RAIZ,
                               capture_output=True, text=True, timeout=30).stdout.strip()
        self.assertEqual(saida, "LIVRE")

    def test_liberar_sem_adquirir_nao_quebra(self):
        InstanciaUnica(self.pasta).liberar()


def _criar_usuario_qualquer(app):
    from app import db, seguranca
    with app.app_context():
        db.criar_usuario("fulano", "Fulano", seguranca.criar_hash("senha-qualquer-1"), "administrador")


class TesteServidor(BasePasta):
    def setUp(self):
        super().setUp()
        self.app = create_app(pasta_dados=self.pasta)
        _criar_usuario_qualquer(self.app)      # banco sem usuário leva ao primeiro acesso (testado em test_primeiro_acesso)

    def baixar(self, url):
        return urllib.request.urlopen(url, timeout=5).read().decode()

    def _verificar_motor(self, **opcoes):
        srv = Servidor(self.app, **opcoes)
        porta = srv.iniciar()
        try:
            self.assertGreater(porta, 1023)
            self.assertIn("Entrar", self.baixar(srv.url_base + "/login"))
        finally:
            srv.parar()
        self.assertTrue(porta_fechada(porta))
        return srv

    def test_servidor_werkzeug_sobe_responde_e_para(self):
        self.assertEqual(self._verificar_motor(forcar_werkzeug=True).motor, "werkzeug")

    @unittest.skipUnless(TEM_WAITRESS, "waitress não instalado neste computador")
    def test_servidor_waitress_sobe_responde_e_para(self):
        self.assertEqual(self._verificar_motor().motor, "waitress")

    def test_porta_do_waitress_informada_como_texto_vira_numero(self):
        """O waitress devolve effective_port como texto. Simulamos isso (ele pode não estar instalado)."""
        from werkzeug.serving import make_server
        chamadas = {}

        class WaitressFalso:
            def __init__(self, app, host, port, threads):
                chamadas.update(host=host, port=port, threads=threads)
                self._s = make_server(host, port, app, threaded=True)
                self.effective_port = str(self._s.server_port)  # texto, como no waitress real
                self.socket = self._s.socket

            def run(self):
                self._s.serve_forever()

            def close(self):
                self._s.shutdown()
                self._s.server_close()

        modulo = types.ModuleType("waitress")
        modulo.create_server = lambda app, host, port, threads: WaitressFalso(app, host, port, threads)
        with mock.patch.dict(sys.modules, {"waitress": modulo}):
            srv = Servidor(self.app)
            porta = srv.iniciar()
            try:
                self.assertEqual(srv.motor, "waitress")
                self.assertIsInstance(porta, int)
                self.assertIsInstance(srv.porta, int)
                self.assertEqual(chamadas["host"], "127.0.0.1")
                self.assertIn("Entrar", self.baixar(srv.url_base + "/login"))
            finally:
                srv.parar()
        self.assertTrue(porta_fechada(porta))

    def test_servidor_so_escuta_neste_computador(self):
        srv = Servidor(self.app, forcar_werkzeug=True)
        srv.iniciar()
        try:
            self.assertEqual(srv._srv.socket.getsockname()[0], "127.0.0.1")
        finally:
            srv.parar()

    def test_portas_sao_escolhidas_livres_e_diferentes(self):
        a, b = Servidor(self.app, forcar_werkzeug=True), Servidor(self.app, forcar_werkzeug=True)
        try:
            self.assertNotEqual(a.iniciar(), b.iniciar())
        finally:
            a.parar()
            b.parar()

    def test_parar_duas_vezes_nao_quebra(self):
        srv = Servidor(self.app, forcar_werkzeug=True)
        srv.iniciar()
        srv.parar()
        srv.parar()


class TesteTokenDaJanela(BasePasta):
    def setUp(self):
        super().setUp()
        self.app = create_app(pasta_dados=self.pasta, token_janela="token-secreto-123")
        _criar_usuario_qualquer(self.app)
        self.c = self.app.test_client()

    def test_sem_cookie_tudo_e_recusado(self):
        for url in ("/login", "/", "/agenda", "/static/estilo.css", "/admin/usuarios"):
            r = self.c.get(url)
            self.assertEqual(r.status_code, 403, url)
            r.close()

    def test_token_errado_nao_libera(self):
        self.assertEqual(self.c.get("/__iniciar?t=errado").status_code, 403)
        self.assertEqual(self.c.get("/__iniciar").status_code, 403)
        self.assertEqual(self.c.get("/login").status_code, 403)

    def test_token_certo_libera_e_leva_ao_login(self):
        r = self.c.get("/__iniciar?t=token-secreto-123")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/login"))
        cookie = r.headers["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        self.assertEqual(self.c.get("/login").status_code, 200)

    def test_cookie_errado_e_recusado(self):
        self.c.set_cookie("espacoluz_janela", "outro-valor")
        self.assertEqual(self.c.get("/login").status_code, 403)

    def test_host_estranho_e_recusado(self):
        self.app.config["HOSTS_PERMITIDOS"] = {"127.0.0.1:5000"}
        self.c.get("/__iniciar?t=token-secreto-123", base_url="http://127.0.0.1:5000")
        ok = self.c.get("/login", base_url="http://127.0.0.1:5000")
        self.assertEqual(ok.status_code, 200)
        ruim = self.c.get("/login", base_url="http://site-malicioso.example:5000")
        self.assertEqual(ruim.status_code, 400)

    def test_sem_token_configurado_o_sistema_abre_normalmente(self):
        app_livre = create_app(pasta_dados=tempfile.mkdtemp())
        _criar_usuario_qualquer(app_livre)
        self.assertEqual(app_livre.test_client().get("/login").status_code, 200)


class TesteJanelaPrincipal(BasePasta):
    """Testa o roteiro completo de abrir e fechar, com uma "janela" falsa."""

    def rodar(self, argv=None, abrir=None, pasta=None):
        with mock.patch("app.janela.mensagens.mostrar") as aviso:
            codigo = janela.main(argv or ["--demo"], abrir_janela=abrir, pasta=pasta or self.pasta)
        return codigo, aviso

    def test_roteiro_completo_com_janela_falsa(self):
        visto = {}

        def janela_falsa(url):
            visto["url"] = url
            visto["porta"] = int(url.split(":")[2].split("/")[0])
            jar = http.cookiejar.CookieJar()
            abridor = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
            visto["login"] = abridor.open(url, timeout=5).read().decode()
            try:  # sem o cookie da janela, o servidor recusa
                urllib.request.urlopen("http://127.0.0.1:%d/login" % visto["porta"], timeout=5)
                visto["sem_cookie"] = 200
            except urllib.error.HTTPError as e:
                visto["sem_cookie"] = e.code
            req = urllib.request.Request("http://127.0.0.1:%d/login" % visto["porta"],
                                         headers={"Host": "site-malicioso.example"})
            try:
                abridor.open(req, timeout=5)
                visto["host_ruim"] = 200
            except urllib.error.HTTPError as e:
                visto["host_ruim"] = e.code
            # a trava de instância única está ativa enquanto a janela está aberta
            visto["segunda"] = InstanciaUnica(self.pasta).adquirir()

        codigo, aviso = self.rodar(abrir=janela_falsa)
        self.assertEqual(codigo, 0)
        aviso.assert_not_called()
        self.assertIn("/__iniciar?t=", visto["url"])
        self.assertIn("Entrar", visto["login"])          # abre na tela de login
        self.assertEqual(visto["sem_cookie"], 403)
        self.assertEqual(visto["host_ruim"], 400)
        self.assertFalse(visto["segunda"])
        # o código temporário da janela e os endereços acessados não vão para o registro técnico
        log = (Path(self.pasta) / "logs" / "espacoluz.log").read_text(encoding="utf-8")
        token = visto["url"].split("t=")[1]
        self.assertNotIn(token, log)
        self.assertNotIn("GET /", log)
        # encerramento correto: porta fechada, trava liberada
        self.assertTrue(porta_fechada(visto["porta"]))
        depois = InstanciaUnica(self.pasta)
        self.assertTrue(depois.adquirir())
        depois.liberar()

    def test_dados_ficam_depois_de_fechar_e_reabrir(self):
        self.rodar(abrir=lambda url: None)
        conn = sqlite3.connect(Path(self.pasta) / "espacoluz.db")
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM pacientes").fetchone()[0], 2)
        conn.close()
        self.rodar(abrir=lambda url: None)  # reabrir não duplica os dados de demonstração
        conn = sqlite3.connect(Path(self.pasta) / "espacoluz.db")
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM pacientes").fetchone()[0], 2)
        conn.close()

    def test_segunda_instancia_mostra_aviso_e_nao_abre(self):
        primeira = InstanciaUnica(self.pasta)
        self.assertTrue(primeira.adquirir())
        chamou = []
        codigo, aviso = self.rodar(abrir=lambda url: chamou.append(url))
        primeira.liberar()
        self.assertEqual(codigo, 1)
        self.assertEqual(chamou, [])
        self.assertIn("já está aberto", aviso.call_args[0][1])

    def test_banco_de_versao_mais_nova_mostra_aviso_claro_e_libera_tudo(self):
        conn = sqlite3.connect(Path(self.pasta) / "espacoluz.db")
        conn.execute("PRAGMA user_version = 99")
        conn.commit()
        conn.close()
        chamou = []
        codigo, aviso = self.rodar(abrir=lambda url: chamou.append(url))
        self.assertEqual(codigo, 1)
        self.assertEqual(chamou, [])
        self.assertIn("versão mais nova", aviso.call_args[0][1])
        self.assertTrue(aviso.call_args[1]["erro"])
        livre = InstanciaUnica(self.pasta)
        self.assertTrue(livre.adquirir())
        livre.liberar()

    def test_banco_corrompido_nao_e_apagado_nem_recriado(self):
        arquivo = Path(self.pasta) / "espacoluz.db"
        conteudo = b"isto nao e um banco de dados " * 50
        arquivo.write_bytes(conteudo)
        codigo, aviso = self.rodar(abrir=lambda url: None)
        self.assertEqual(codigo, 1)
        self.assertIn("NÃO foram apagados", aviso.call_args[0][1])
        self.assertEqual(arquivo.read_bytes(), conteudo)
        self.assertEqual(list(Path(self.pasta).glob("*.db")), [arquivo])

    def test_falha_ao_abrir_a_janela_mostra_aviso_e_encerra_o_servidor(self):
        portas = []

        def quebra(url):
            portas.append(int(url.split(":")[2].split("/")[0]))
            raise RuntimeError("WebView2 ausente")

        codigo, aviso = self.rodar(abrir=quebra)
        self.assertEqual(codigo, 1)
        self.assertIn("WebView2", aviso.call_args[0][1])
        self.assertTrue(porta_fechada(portas[0]))

    def test_roteiro_inteiro_funciona_com_porta_de_texto_como_no_waitress(self):
        """Mesmo roteiro do programa, com o waitress simulado devolvendo a porta como texto."""
        from werkzeug.serving import make_server

        class WaitressFalso:
            def __init__(self, app, host, port, threads):
                self._s = make_server(host, port, app, threaded=True)
                self.effective_port = str(self._s.server_port)
                self.socket = self._s.socket

            def run(self):
                self._s.serve_forever()

            def close(self):
                self._s.shutdown()
                self._s.server_close()

        modulo = types.ModuleType("waitress")
        modulo.create_server = lambda app, host, port, threads: WaitressFalso(app, host, port, threads)
        visto = {}

        def janela_falsa(url):
            visto["porta"] = int(url.split(":")[2].split("/")[0])
            abridor = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
            visto["login"] = abridor.open(url, timeout=5).read().decode()

        with mock.patch.dict(sys.modules, {"waitress": modulo}):
            codigo, aviso = self.rodar(abrir=janela_falsa)
        self.assertEqual(codigo, 0)
        aviso.assert_not_called()
        self.assertIn("Entrar", visto["login"])
        self.assertTrue(porta_fechada(visto["porta"]))

    def test_erro_inesperado_vira_mensagem_e_libera_tudo(self):
        with mock.patch("app.janela.Servidor.iniciar", side_effect=ValueError("falha qualquer")):
            codigo, aviso = self.rodar(abrir=lambda url: None)
        self.assertEqual(codigo, 1)
        self.assertIn("erro inesperado", aviso.call_args[0][1])
        self.assertIn("espacoluz.log", aviso.call_args[0][1])
        self.assertTrue(aviso.call_args[1]["erro"])
        log = (Path(self.pasta) / "logs" / "espacoluz.log").read_text(encoding="utf-8")
        self.assertIn("ValueError", log)
        livre = InstanciaUnica(self.pasta)
        self.assertTrue(livre.adquirir())
        livre.liberar()

    def test_pywebview_ausente_orienta_usar_o_modo_navegador(self):
        def sem_webview(url):
            raise ImportError("No module named 'webview'")

        codigo, aviso = self.rodar(abrir=sem_webview)
        self.assertEqual(codigo, 1)
        self.assertIn("--navegador", aviso.call_args[0][1])

    def test_modo_navegador_usa_a_funcao_de_diagnostico(self):
        urls = []
        with mock.patch("app.janela.abrir_no_navegador", side_effect=urls.append):
            codigo, _ = self.rodar(argv=["--demo", "--navegador"])
        self.assertEqual(codigo, 0)
        self.assertIn("/__iniciar?t=", urls[0])

    def test_registro_tecnico_e_gravado_sem_dados_de_pacientes(self):
        self.rodar(abrir=lambda url: None)
        log = (Path(self.pasta) / "logs" / "espacoluz.log").read_text(encoding="utf-8")
        self.assertIn("Iniciando Espaço Luz", log)
        self.assertIn("Espaço Luz encerrado", log)
        self.assertNotIn("Lucas Almeida", log)
        self.assertNotIn("luz2026-demo", log)
        self.assertNotIn("token", log.lower().replace("__iniciar", ""))

    def test_registro_tecnico_nao_deixa_arquivo_aberto(self):
        self.rodar(abrir=lambda url: None)
        handlers = [h for h in logging.getLogger().handlers if "espacoluz.log" in getattr(h, "baseFilename", "")]
        self.assertEqual(handlers, [])


@unittest.skipUnless(TEM_WEBVIEW, "pywebview não instalado neste computador")
class TestePywebviewInstalado(unittest.TestCase):
    def test_api_usada_pelo_programa_existe(self):
        import webview
        self.assertTrue(callable(webview.create_window))
        self.assertTrue(callable(webview.start))


if __name__ == "__main__":
    unittest.main()
