"""Passo 14 (Lote A): bloqueio por inatividade, sessões encerradas ao trocar a senha, run.py protegido,
documentos barrados no GitHub e versões fixas das bibliotecas. Somente dados fictícios."""
import io
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import run
from app import auditoria, db, seguranca
from scripts import verificar_segredos
from tests.test_app import SENHA, BaseTeste, cadastro

RAIZ = Path(__file__).resolve().parent.parent
PERFIS = (("admin", "administrador"), ("fono", "profissional"), ("recep", "recepcao"))
MINUTO = 60


class BaseRelogio(BaseTeste):
    """Controla o relógio da sessão para "avançar o tempo" sem esperar."""

    def setUp(self):
        super().setUp()
        self.agora = time.time()
        p = mock.patch.object(seguranca, "relogio", lambda: self.agora)
        p.start()
        self.addCleanup(p.stop)

    def passar(self, minutos):
        self.agora += minutos * MINUTO

    def eventos(self, evento):
        with self.app.app_context():
            return [dict(r) for r in db.conexao().execute(
                "SELECT usuario, detalhe FROM registro_acessos WHERE evento = ? ORDER BY id", (evento,))]


# ======================================================================
class TesteBloqueioPorInatividade(BaseRelogio):
    def test_cada_perfil_e_bloqueado_depois_de_15_minutos_parado(self):
        for login, perfil in PERFIS:
            with self.subTest(perfil=perfil):
                c = self.logar(login)
                self.passar(14)
                self.assertEqual(c.get("/").status_code, 200)
                self.passar(15.5)
                r = c.get("/agenda")
                self.assertEqual(r.status_code, 302)
                self.assertIn("/login?next=/agenda", r.headers["Location"])
                self.assertEqual(c.get("/").status_code, 302)          # a sessão acabou mesmo
                self.assertIn({"usuario": login, "detalhe": "inatividade"}, self.eventos("sessao_bloqueada"))

    def test_quem_continua_usando_nao_e_bloqueado(self):
        c = self.logar("recep")
        for _ in range(8):                                             # 80 minutos, uma tela a cada 10
            self.passar(10)
            self.assertEqual(c.get("/pacientes").status_code, 200)
        self.assertEqual(self.eventos("sessao_bloqueada"), [])

    def test_aviso_de_digitacao_mantem_a_sessao(self):
        c = self.logar("fono")
        for _ in range(4):
            self.passar(10)
            self.assertEqual(c.get("/sessao/ativa").status_code, 204)
        self.assertEqual(c.get("/").status_code, 200)

    def test_aviso_de_digitacao_sem_login_nao_reabre_a_sessao(self):
        r = self.c.get("/sessao/ativa")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login", r.headers["Location"])
        c = self.logar("fono")
        self.passar(16)
        self.assertEqual(c.get("/sessao/ativa").status_code, 302)
        self.assertEqual(c.get("/").status_code, 302)

    def test_ao_entrar_de_novo_volta_para_a_mesma_tela_com_o_aviso(self):
        c = self.logar("fono")
        self.passar(16)
        r = c.get("/paciente/1?aba=evolucoes")
        self.assertIn("next=/paciente/1?aba%3Devolucoes", r.headers["Location"])
        tela = c.get(r.headers["Location"]).get_data(as_text=True)
        self.assertIn("15 minutos sem uso", tela)
        r = self.post("/login?next=/paciente/1?aba%3Devolucoes", {"u": "fono", "s": SENHA}, cliente=c)
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/paciente/1?aba=evolucoes"))

    def test_formulario_enviado_depois_do_bloqueio_nao_grava_nada(self):
        c = self.logar("recep")
        antes = self.contar("pacientes")
        self.passar(16)
        r = self.post("/novo", cadastro("Paciente Ficticio Bloqueado"), cliente=c)
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/login"))      # POST não guarda endereço de volta
        self.assertEqual(self.contar("pacientes"), antes)

    def test_rota_bloquear_encerra_registra_e_lembra_a_tela(self):
        c = self.logar("admin")
        r = c.get("/bloquear?voltar=/agenda?vista%3Ddia")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login?next=/agenda?vista%3Ddia", r.headers["Location"])
        self.assertEqual(c.get("/").status_code, 302)
        self.assertEqual(self.eventos("sessao_bloqueada"), [{"usuario": "admin", "detalhe": "inatividade"}])

    def test_rota_bloquear_recusa_endereco_de_fora(self):
        c = self.logar("admin")
        for ruim in ("//site-malicioso.example", "http://site-malicioso.example/", "/\\site-malicioso.example"):
            with self.subTest(ruim):
                r = c.get("/bloquear", query_string={"voltar": ruim})
                self.assertTrue(r.headers["Location"].endswith("/login"), r.headers["Location"])

    def test_login_com_destino_de_fora_vai_para_o_inicio(self):
        c = self.app.test_client()
        r = self.post("/login?next=//site-malicioso.example", {"u": "fono", "s": SENHA}, cliente=c)
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/"))
        self.assertNotIn("malicioso", r.headers["Location"])

    def test_sessao_de_versao_antiga_sem_marca_deixa_de_valer(self):
        c = self.app.test_client()
        with c.session_transaction() as s:
            s.update(ok=True, uid=self.uid("admin"), t=self.agora, ult=self.agora)
        self.assertEqual(c.get("/").status_code, 302)

    def test_auditoria_conhece_o_evento_e_nao_e_sensivel(self):
        self.assertEqual(auditoria.rotulo("sessao_bloqueada"), "Sistema bloqueado por inatividade")
        self.assertEqual(auditoria.categoria("sessao_bloqueada"), "acesso")
        self.assertFalse(auditoria.eh_sensivel("sessao_bloqueada"))


class TesteDestinoInterno(unittest.TestCase):
    def test_aceita_telas_do_programa(self):
        for bom in ("/", "/agenda", "/paciente/1?aba=evolucoes", "/cobrancas?situacao=aberta"):
            self.assertEqual(seguranca.destino_interno(bom), bom)

    def test_recusa_sites_de_fora_e_telas_de_entrada(self):
        for ruim in (None, "", "agenda", "//site.example", "http://site.example/", "https://site.example",
                     "/\\site.example", "/agenda\r\nSet-Cookie: x", "/login", "/login?next=/", "/sair",
                     "/bloquear?voltar=/", "/sessao/ativa", "/__iniciar?t=x", "/primeiro-acesso",
                     "/static/app.js", "/" + "a" * 600):
            self.assertIsNone(seguranca.destino_interno(ruim), ruim)


class TesteMarcaNasTelas(BaseRelogio):
    def test_telas_logadas_levam_o_limite_para_o_app_js(self):
        for login, perfil in PERFIS:
            with self.subTest(perfil=perfil):
                html = self.html(self.logar(login), "/")
                self.assertIn('<body data-inatividade="900">', html)

    def test_folhas_de_impressao_tambem_bloqueiam(self):
        html = self.html(self.logar("recep"), "/paciente/1/termo")
        self.assertIn('data-inatividade="900"', html)

    def test_tela_de_entrada_nao_tem_contagem(self):
        self.assertNotIn("data-inatividade", self.html(self.c, "/login"))

    def test_app_js_tem_o_bloqueio(self):
        js = (RAIZ / "app" / "static" / "app.js").read_text(encoding="utf-8")
        for trecho in ("data-inatividade", "/bloquear?voltar=", "/sessao/ativa", "passouDoLimite"):
            self.assertIn(trecho, js)


# ======================================================================
class TesteSenhaTrocadaEncerraSessoes(BaseRelogio):
    def test_senha_redefinida_pelo_admin_derruba_a_sessao_aberta(self):
        fono = self.logar("fono")
        self.assertEqual(fono.get("/").status_code, 200)
        admin = self.logar("admin")
        self.post("/admin/usuarios/%d/senha" % self.uid("fono"), {"nova": "senha-nova-ficticia-1"}, cliente=admin)
        self.assertEqual(fono.get("/").status_code, 302)
        self.assertEqual(admin.get("/").status_code, 200)              # o administrador continua

    def test_redefinicao_recusada_nao_derruba_ninguem(self):
        fono = self.logar("fono")
        admin = self.logar("admin")
        self.post("/admin/usuarios/%d/senha" % self.uid("fono"), {"nova": "curta"}, cliente=admin)
        self.assertEqual(fono.get("/").status_code, 200)

    def test_admin_que_redefine_a_propria_senha_continua_logado(self):
        admin = self.logar("admin")
        outro = self.logar("admin")
        self.post("/admin/usuarios/%d/senha" % self.uid("admin"), {"nova": "senha-nova-ficticia-2"}, cliente=admin)
        self.assertEqual(admin.get("/").status_code, 200)
        self.assertEqual(outro.get("/").status_code, 302)

    def test_trocar_a_propria_senha_mantem_esta_sessao_e_encerra_as_outras(self):
        aqui = self.logar("recep")
        outra = self.logar("recep")
        r = self.post("/minha-senha", {"atual": SENHA, "nova": "senha-nova-ficticia-3",
                                       "repita": "senha-nova-ficticia-3"}, cliente=aqui)
        self.assertIn("Senha alterada", r.get_data(as_text=True))
        self.assertEqual(aqui.get("/").status_code, 200)
        self.assertEqual(outra.get("/").status_code, 302)

    def test_marca_da_sessao_nao_contem_a_senha_nem_o_resumo_guardado(self):
        c = self.logar("fono")
        with c.session_transaction() as s:
            marca = s["sh"]
        with self.app.app_context():
            guardado = db.obter_usuario("fono")["senha_hash"]
        self.assertNotIn(marca, guardado)
        self.assertNotIn(SENHA, marca)
        self.assertEqual(len(marca), 32)


# ======================================================================
class TesteRunPy(unittest.TestCase):
    def rodar(self, argv, trava_livre=True):
        app = mock.Mock()
        app.config = {"PASTA_DADOS": "pasta-ficticia"}
        trava = mock.Mock()
        trava.adquirir.return_value = trava_livre
        saida = io.StringIO()
        with mock.patch.object(run, "create_app", return_value=app) as criar, \
                mock.patch.object(run, "InstanciaUnica", return_value=trava), redirect_stdout(saida):
            codigo = run.main(argv)
        return codigo, app, criar, trava, saida.getvalue()

    def test_dados_reais_nao_abrem_pelo_run_py(self):
        codigo, app, criar, trava, texto = self.rodar([])
        self.assertEqual(codigo, 1)
        criar.assert_not_called()
        app.run.assert_not_called()
        trava.adquirir.assert_not_called()
        self.assertIn("só abre os dados FICTÍCIOS", texto)

    def test_demo_usa_codigo_de_acesso_nome_do_site_e_so_este_computador(self):
        codigo, app, criar, trava, texto = self.rodar(["--demo", "--porta", "8899"])
        self.assertEqual(codigo, 0)
        kwargs = criar.call_args.kwargs
        self.assertTrue(kwargs["demo"])
        token = kwargs["token_janela"]
        self.assertGreaterEqual(len(token), 32)
        self.assertEqual(app.config["HOSTS_PERMITIDOS"], {"127.0.0.1:8899", "localhost:8899"})
        app.run.assert_called_once_with(host="127.0.0.1", port=8899, debug=False)
        self.assertIn("http://127.0.0.1:8899/__iniciar?t=" + token, texto)
        trava.liberar.assert_called_once()

    def test_demo_nao_abre_duas_vezes(self):
        codigo, app, criar, trava, texto = self.rodar(["--demo"], trava_livre=False)
        self.assertEqual(codigo, 1)
        app.run.assert_not_called()
        self.assertIn("já está aberto", texto)

    def test_criar_admin_continua_funcionando(self):
        with mock.patch.object(run, "create_app") as criar, mock.patch.object(run, "criar_admin", return_value=0) as ca:
            self.assertEqual(run.main(["--criar-admin"]), 0)
        criar.assert_called_once_with(demo=False)
        ca.assert_called_once()


# ======================================================================
class TesteDocumentosNaoVaoParaOGitHub(unittest.TestCase):
    def pasta(self, arquivos):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        for nome in arquivos:
            p = Path(d.name) / nome
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"ficticio")
        return d.name

    def test_barra_documentos_planilhas_e_fotos(self):
        for nome in ("laudo.pdf", "termo-assinado.docx", "antigo.doc", "lista.xlsx", "pacientes.csv", "foto.jpg",
                     "FOTO.JPEG", "scan.png", "tests/exemplo.png", "app/static/sub/x.png", "app/templates/x.png",
                     "relatorio.odt", "planilha.ods", "email.msg", "documento.rtf", "imagem.heic"):
            with self.subTest(nome):
                achados = verificar_segredos.procurar(self.pasta([nome]))
                self.assertEqual(len(achados), 1, achados)
                self.assertIn("documento, planilha ou foto", achados[0])

    def test_imagens_da_tela_do_programa_passam(self):
        self.assertEqual(verificar_segredos.procurar(self.pasta(["app/static/logo.png", "app/static/favicon.png",
                                                                 "app/static/logo.ico"])), [])

    def test_o_projeto_continua_limpo(self):
        self.assertEqual(verificar_segredos.procurar(RAIZ), [])

    def test_gitignore_barra_os_mesmos_tipos_e_libera_so_o_logo(self):
        gi = (RAIZ / ".gitignore").read_text(encoding="utf-8").splitlines()
        for ext in verificar_segredos.EXTENSOES_DE_DOCUMENTO:
            self.assertIn("*" + ext, gi, ext)
        liberados = [l for l in gi if l.startswith("!")]
        self.assertEqual(liberados, ["!app/static/*.png"])


# ======================================================================
class TesteVersoesFixas(unittest.TestCase):
    def test_todas_as_bibliotecas_tem_versao_exata(self):
        linhas = [l.strip() for l in (RAIZ / "requirements.txt").read_text(encoding="utf-8").splitlines()]
        pacotes = [l for l in linhas if l and not l.startswith("#")]
        self.assertGreaterEqual(len(pacotes), 4)
        for linha in pacotes:
            self.assertRegex(linha.split(";")[0].strip(), r"^[A-Za-z0-9_.-]+==\d+(\.\d+)*$", linha)
        nomes = {l.split("==")[0].lower() for l in pacotes}
        self.assertLessEqual({"flask", "waitress", "pywebview", "cryptography"}, nomes)

    def test_gerador_do_instalador_tambem_fixa_o_pyinstaller(self):
        for arquivo in ("gerar-instalador.bat", ".github/workflows/publicar.yml"):
            texto = (RAIZ / arquivo).read_text(encoding="utf-8")
            self.assertIn("-r requirements.txt pyinstaller==", texto, arquivo)
            self.assertIn("pyinstaller-hooks-contrib==", texto, arquivo)


if __name__ == "__main__":
    unittest.main()
