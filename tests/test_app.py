"""Testes automáticos do Espaço Luz (somente dados fictícios).

Rodar:  python -m unittest discover -s tests -t . -v
"""
import shutil
import sqlite3
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

from flask import template_rendered

from app import create_app, db, seguranca

SENHA = "senha-de-teste-123"
HASH_TESTE = seguranca.criar_hash(SENHA)  # calculado uma vez só, para os testes ficarem rápidos

USUARIOS = (
    # login, nome, perfil, especialidade
    ("admin", "Admin Teste", "administrador", None),
    ("psi", "Psi Teste", "profissional", "Psicólogo"),
    ("fono", "Fono Teste", "profissional", "Fonoaudiólogo"),
    ("neuro", "Neuro Teste", "profissional", "Neuropsicólogo"),
    ("recep", "Recep Teste", "recepcao", None),
)


def amanha():
    return (date.today() + timedelta(days=1)).isoformat()


def ontem():
    return (date.today() - timedelta(days=1)).isoformat()


def cadastro(nome, anos=8, **extra):
    """Formulário mínimo e válido do novo cadastro (dados fictícios)."""
    nasc = date.today() - timedelta(days=int(365.25 * anos) + 30)
    d = {"nome": nome, "data_nascimento": nasc.isoformat(), "servico": "ABA",
         "r1_nome": "Responsável Fictício", "r1_telefone": "(12) 91234-5678"}
    d.update(extra)
    return d


class BaseTeste(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.mkdtemp()
        self.app = create_app(pasta_dados=self.pasta)
        with self.app.app_context():
            self.esp = {e["nome"]: e["id"] for e in db.listar_especialidades()}
            for login, nome, perfil, e in USUARIOS:
                db.criar_usuario(login, nome, HASH_TESTE, perfil, self.esp.get(e))
            db.inserir_paciente("Paciente Teste", 7, "ABA")
        self.c = self.app.test_client()  # sem login

    def tearDown(self):
        shutil.rmtree(self.pasta, ignore_errors=True)

    # --- auxiliares ---
    def post(self, url, dados=None, cliente=None):
        cliente = cliente or self.c
        with cliente.session_transaction() as s:
            s.setdefault("csrf", "token-teste")
            token = s["csrf"]
        d = {"csrf": token}
        d.update(dados or {})
        return cliente.post(url, data=d)

    def logar(self, login):
        c = self.app.test_client()
        r = self.post("/login", {"u": login, "s": SENHA}, cliente=c)
        self.assertEqual(r.status_code, 302, "login de %s falhou" % login)
        return c

    def uid(self, login):
        with self.app.app_context():
            return db.obter_usuario(login)["id"]

    def html(self, cliente, url):
        return cliente.get(url).get_data(as_text=True)

    def contar(self, tabela):
        with self.app.app_context():
            return db.conexao().execute("SELECT COUNT(*) FROM " + tabela).fetchone()[0]

    def status_agendamento(self, aid):
        with self.app.app_context():
            return db.obter_agendamento(aid)["status"]

    def relatorio(self, cliente, **extra):
        d = {"pid": "1", "aid": "", "data": date.today().isoformat(), "tipo": "ABA",
             "objetivos": "Pedidos com apoio visual", "desempenho": "Com ajuda parcial",
             "observacoes": "Boa adesão."}
        d.update(extra)
        return self.post("/relatorio/novo", d, cliente=cliente)

    def regra(self, admin, nome_esp, restrito=True, leitores=(), admin_le=False, ativa=True):
        d = {"leitores": [str(self.esp[n]) for n in leitores]}
        if restrito:
            d["restrito"] = "1"
        if admin_le:
            d["admin_le"] = "1"
        if ativa:
            d["ativa"] = "1"
        r = self.post("/admin/especialidades/%d" % self.esp[nome_esp], d, cliente=admin)
        self.assertEqual(r.status_code, 302)


# ======================================================================
class TesteLogin(BaseTeste):
    def test_rotas_protegidas_redirecionam_para_login(self):
        for url in ("/", "/agenda", "/paciente/1?aba=evolucoes", "/relatorio/novo?pid=1", "/minha-senha",
                    "/admin/usuarios", "/admin/especialidades", "/admin/acessos"):
            r = self.c.get(url)
            self.assertEqual(r.status_code, 302, url)
            self.assertIn("/login", r.headers["Location"])

    def test_posts_protegidos_sem_login(self):
        for url in ("/novo", "/agenda/novo", "/agenda/1/status", "/relatorio/novo",
                    "/admin/usuarios/novo", "/admin/usuarios/1", "/admin/usuarios/1/senha",
                    "/admin/especialidades/nova", "/admin/especialidades/1"):
            r = self.post(url, {})
            self.assertEqual(r.status_code, 302, url)
            self.assertIn("/login", r.headers["Location"])

    def test_senha_errada_nao_entra(self):
        r = self.post("/login", {"u": "admin", "s": "errada"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("incorretos", r.get_data(as_text=True))
        self.assertEqual(self.c.get("/").status_code, 302)

    def test_usuario_inexistente_nao_entra(self):
        r = self.post("/login", {"u": "ninguem", "s": SENHA})
        self.assertIn("incorretos", r.get_data(as_text=True))

    def test_login_sem_csrf_e_recusado(self):
        r = self.c.post("/login", data={"u": "admin", "s": SENHA})
        self.assertEqual(r.status_code, 200)
        self.assertIn("expirada", r.get_data(as_text=True))
        self.assertEqual(self.c.get("/").status_code, 302)

    def test_login_correto_e_sair(self):
        c = self.logar("admin")
        self.assertEqual(c.get("/").status_code, 200)
        c.get("/sair")
        self.assertEqual(c.get("/").status_code, 302)

    def test_login_ignora_maiusculas_e_espacos(self):
        c = self.app.test_client()
        r = self.post("/login", {"u": "  FONO ", "s": SENHA}, cliente=c)
        self.assertEqual(r.status_code, 302)

    def test_usuario_desativado_perde_acesso_na_hora(self):
        c = self.logar("fono")
        with self.app.app_context():
            conn = db.conexao()
            with conn:
                conn.execute("UPDATE usuarios SET ativo = 0 WHERE usuario = 'fono'")
        self.assertEqual(c.get("/").status_code, 302)

    def test_hash_de_senha(self):
        h = seguranca.criar_hash("abc1234567")
        self.assertTrue(h.startswith("scrypt$"))
        self.assertNotIn("abc1234567", h)
        self.assertTrue(seguranca.verificar_hash(h, "abc1234567"))
        self.assertFalse(seguranca.verificar_hash(h, "outra"))
        self.assertFalse(seguranca.verificar_hash("lixo", "abc1234567"))
        self.assertNotEqual(h, seguranca.criar_hash("abc1234567"))

    def test_regra_de_senha_nova(self):
        self.assertIsNotNone(seguranca.validar_senha_nova("curta"))
        self.assertIsNone(seguranca.validar_senha_nova("uma-senha-longa"))

    def test_cabecalhos_de_seguranca(self):
        r = self.c.get("/login")
        self.assertEqual(r.headers["X-Frame-Options"], "DENY")
        self.assertIn("default-src 'self'", r.headers["Content-Security-Policy"])
        self.assertEqual(r.headers["Cache-Control"], "no-store")

    def test_arquivo_de_estilo_carrega(self):
        r = self.c.get("/static/estilo.css")
        self.assertEqual(r.status_code, 200)
        r.close()


class TesteBloqueioDeLogin(BaseTeste):
    T0 = datetime(2026, 10, 24, 10, 0, 0)

    def errar(self, vezes, login="fono"):
        for _ in range(vezes):
            self.post("/login", {"u": login, "s": "errada"})

    def test_cinco_falhas_bloqueiam_ate_com_senha_certa(self):
        with mock.patch("app.seguranca.agora", return_value=self.T0):
            self.errar(5)
            r = self.post("/login", {"u": "fono", "s": SENHA})
            self.assertEqual(r.status_code, 200)
            self.assertIn("Muitas tentativas", r.get_data(as_text=True))

    def test_bloqueio_termina_depois_do_prazo(self):
        with mock.patch("app.seguranca.agora", return_value=self.T0):
            self.errar(5)
        with mock.patch("app.seguranca.agora", return_value=self.T0 + timedelta(minutes=16)):
            r = self.post("/login", {"u": "fono", "s": SENHA})
            self.assertEqual(r.status_code, 302)

    def test_quatro_falhas_nao_bloqueiam_e_sucesso_zera_a_conta(self):
        with mock.patch("app.seguranca.agora", return_value=self.T0):
            self.errar(4)
            self.assertEqual(self.post("/login", {"u": "fono", "s": SENHA}).status_code, 302)
            self.errar(4)
            self.assertEqual(self.post("/login", {"u": "fono", "s": SENHA}).status_code, 302)

    def test_bloqueio_vale_so_para_o_usuario_errado(self):
        with mock.patch("app.seguranca.agora", return_value=self.T0):
            self.errar(5, "fono")
            self.assertEqual(self.post("/login", {"u": "psi", "s": SENHA}).status_code, 302)

    def test_bloqueio_tambem_vale_para_nome_inexistente(self):
        with mock.patch("app.seguranca.agora", return_value=self.T0):
            self.errar(5, "ninguem")
            r = self.post("/login", {"u": "ninguem", "s": "x"})
            self.assertIn("Muitas tentativas", r.get_data(as_text=True))


class TesteRegistroDeAcessos(BaseTeste):
    def test_eventos_sao_registrados_e_so_admin_ve(self):
        self.post("/login", {"u": "fono", "s": "errada"})
        self.logar("fono")
        admin = self.logar("admin")
        html = self.html(admin, "/admin/acessos")
        self.assertIn("login_ok", html)
        self.assertIn("login_falha", html)
        self.assertEqual(self.html(self.logar("fono"), "/admin/acessos").count("login_ok"), 0)
        self.assertEqual(self.logar("fono").get("/admin/acessos").status_code, 403)

    def test_registro_nao_guarda_senha_digitada_no_campo_de_usuario(self):
        segredo = "minha-senha-secreta-123"
        self.post("/login", {"u": segredo, "s": "x"})
        with self.app.app_context():
            linhas = db.listar_acessos()
            tentativas = [dict(r) for r in db.conexao().execute("SELECT * FROM tentativas_login")]
        self.assertTrue(linhas)
        self.assertNotIn(segredo, str(linhas))
        self.assertNotIn(segredo, str(tentativas))

    def test_abrir_ficha_fica_registrado_sem_conteudo_clinico(self):
        c = self.logar("fono")
        self.relatorio(c, objetivos="CONTEUDO-CLINICO-XYZ")
        c.get("/paciente/1?aba=evolucoes")
        with self.app.app_context():
            registros = str(db.listar_acessos())
        self.assertIn("ficha_aberta", registros)
        self.assertNotIn("CONTEUDO-CLINICO-XYZ", registros)

    def test_acesso_negado_fica_registrado(self):
        self.logar("recep").get("/relatorio/novo?pid=1")
        with self.app.app_context():
            self.assertIn("acesso_negado", str(db.listar_acessos()))


class TesteSenhaPropria(BaseTeste):
    def test_trocar_a_propria_senha(self):
        c = self.logar("fono")
        r = self.post("/minha-senha", {"atual": SENHA, "nova": "outra-senha-longa", "repita": "outra-senha-longa"}, cliente=c)
        self.assertIn("Senha alterada", r.get_data(as_text=True))
        novo = self.app.test_client()
        self.assertEqual(self.post("/login", {"u": "fono", "s": SENHA}, cliente=novo).status_code, 200)
        self.assertEqual(self.post("/login", {"u": "fono", "s": "outra-senha-longa"}, cliente=novo).status_code, 302)

    def test_senha_atual_errada_ou_nova_fraca_ou_diferente(self):
        c = self.logar("fono")
        casos = [
            ({"atual": "errada", "nova": "outra-senha-longa", "repita": "outra-senha-longa"}, "incorreta"),
            ({"atual": SENHA, "nova": "curta", "repita": "curta"}, "pelo menos"),
            ({"atual": SENHA, "nova": "outra-senha-longa", "repita": "diferente-123456"}, "diferentes"),
        ]
        for dados, trecho in casos:
            self.assertIn(trecho, self.post("/minha-senha", dados, cliente=c).get_data(as_text=True))
        self.assertEqual(self.post("/login", {"u": "fono", "s": SENHA}, cliente=self.app.test_client()).status_code, 302)


# ======================================================================
class TestePermissoes(BaseTeste):
    def test_recepcao_cadastra_paciente_e_agenda(self):
        c = self.logar("recep")
        self.post("/novo", cadastro("Maria"), cliente=c)
        self.assertEqual(self.contar("pacientes"), 2)
        r = self.post("/agenda/novo", {"pid": "1", "data": amanha(), "hora": "09:00", "tipo": "ABA"}, cliente=c)
        self.assertIn("msg=ok", r.headers["Location"])

    def test_recepcao_nao_registra_relatorio(self):
        c = self.logar("recep")
        self.assertEqual(c.get("/relatorio/novo?pid=1").status_code, 403)
        self.assertEqual(self.relatorio(c).status_code, 403)
        self.assertEqual(self.contar("relatorios"), 0)

    def test_recepcao_nao_ve_conteudo_clinico(self):
        self.relatorio(self.logar("fono"), objetivos="CONTEUDO-FONO-ABC")
        html = self.html(self.logar("recep"), "/paciente/1?aba=evolucoes")
        self.assertNotIn("CONTEUDO-FONO-ABC", html)
        self.assertNotIn("Nova evolução", html)
        self.assertNotIn("Relatórios de sessão", html)  # a aba nem aparece para a recepção
        self.assertIn("não é exibido", html)

    def test_recepcao_nao_ve_link_registrar_sessao_mas_profissional_ve(self):
        # (passo 8) o profissional só vê os atendimentos dele: o atendimento é do "fono"
        self.post("/agenda/novo", {"pid": "1", "data": amanha(), "hora": "09:00", "tipo": "ABA",
                                   "prof": str(self.uid("fono"))}, cliente=self.logar("recep"))
        self.assertNotIn("Registrar evolução", self.html(self.logar("recep"), "/agenda?vista=lista"))
        self.assertIn("Registrar evolução", self.html(self.logar("fono"), "/agenda?vista=lista"))

    def test_so_administrador_acessa_area_administrativa(self):
        for login in ("psi", "fono", "recep"):
            c = self.logar(login)
            for url in ("/admin/usuarios", "/admin/especialidades", "/admin/acessos", "/admin/usuarios/1"):
                self.assertEqual(c.get(url).status_code, 403, "%s %s" % (login, url))
        admin = self.logar("admin")
        for url in ("/admin/usuarios", "/admin/especialidades", "/admin/acessos"):
            self.assertEqual(admin.get(url).status_code, 200)

    def test_profissional_nao_cria_usuario_nem_muda_regra(self):
        c = self.logar("fono")
        r = self.post("/admin/usuarios/novo", {"login": "intruso", "nome": "I", "perfil": "administrador", "senha": "senha-bem-longa"}, cliente=c)
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.post("/admin/especialidades/%d" % self.esp["Psicólogo"], {"ativa": "1"}, cliente=c).status_code, 403)
        with self.app.app_context():
            self.assertIsNone(db.obter_usuario("intruso"))
            self.assertTrue(db.obter_regras()[self.esp["Psicólogo"]]["restrito"])

    def test_administrador_nao_escreve_relatorio(self):
        c = self.logar("admin")
        self.assertEqual(self.relatorio(c).status_code, 403)
        self.assertEqual(self.contar("relatorios"), 0)

    def test_menu_mostra_area_admin_so_para_admin(self):
        self.assertIn("/admin/usuarios", self.html(self.logar("admin"), "/"))
        self.assertNotIn("/admin/usuarios", self.html(self.logar("fono"), "/"))
        self.assertNotIn("/admin/usuarios", self.html(self.logar("recep"), "/"))

    def test_post_administrativo_sem_csrf_e_recusado(self):
        admin = self.logar("admin")
        r = admin.post("/admin/usuarios/novo", data={"login": "semtoken", "nome": "X", "perfil": "recepcao", "senha": "senha-bem-longa"})
        self.assertEqual(r.status_code, 400)
        with self.app.app_context():
            self.assertIsNone(db.obter_usuario("semtoken"))


class TesteTravaDeRelatorios(BaseTeste):
    """A trava: relatórios de Psicologia só para psicólogos (configurável pelo administrador)."""

    def setUp(self):
        super().setUp()
        self.psi = self.logar("psi")
        self.relatorio(self.psi, objetivos="SEGREDO-PSI-111")
        self.fono = self.logar("fono")
        self.relatorio(self.fono, objetivos="ABERTO-FONO-222")
        self.admin = self.logar("admin")

    def test_padrao_psicologia_so_para_psicologos(self):
        with self.app.app_context():
            db.criar_usuario("psi2", "Outra Psi", HASH_TESTE, "profissional", self.esp["Psicólogo"])
        html_fono = self.html(self.logar("fono"), "/paciente/1?aba=evolucoes")
        self.assertNotIn("SEGREDO-PSI-111", html_fono)
        self.assertIn("Restrito", html_fono)
        self.assertNotIn("SEGREDO-PSI-111", self.html(self.logar("neuro"), "/paciente/1?aba=evolucoes"))
        self.assertNotIn("SEGREDO-PSI-111", self.html(self.logar("recep"), "/paciente/1?aba=evolucoes"))
        self.assertNotIn("SEGREDO-PSI-111", self.html(self.admin, "/paciente/1?aba=evolucoes"))
        self.assertIn("SEGREDO-PSI-111", self.html(self.logar("psi"), "/paciente/1?aba=evolucoes"))
        self.assertIn("SEGREDO-PSI-111", self.html(self.logar("psi2"), "/paciente/1?aba=evolucoes"))

    def test_rota_nao_entrega_conteudo_restrito_nem_ao_template(self):
        """Defesa em camadas: mesmo antes do HTML, o texto restrito não sai da rota."""
        capturado = []

        def guardar(sender, template, context, **extra):
            if template.name == "ficha.html":
                capturado.append(context["relatorios"])

        template_rendered.connect(guardar, self.app)
        try:
            self.logar("fono").get("/paciente/1?aba=evolucoes")
            self.logar("recep").get("/paciente/1?aba=evolucoes")
        finally:
            template_rendered.disconnect(guardar, self.app)
        self.assertEqual(len(capturado), 2)
        self.assertNotIn("SEGREDO-PSI-111", str(capturado[0]))  # fono: restrito não chega
        self.assertIn("ABERTO-FONO-222", str(capturado[0]))
        self.assertEqual(capturado[1], [])  # recepção: nenhuma linha clínica

    def test_relatorio_de_outra_especialidade_continua_aberto_aos_profissionais(self):
        self.assertIn("ABERTO-FONO-222", self.html(self.logar("psi"), "/paciente/1?aba=evolucoes"))
        self.assertIn("ABERTO-FONO-222", self.html(self.logar("neuro"), "/paciente/1?aba=evolucoes"))
        self.assertIn("ABERTO-FONO-222", self.html(self.admin, "/paciente/1?aba=evolucoes"))

    def test_conteudo_restrito_nem_chega_a_pagina(self):
        html = self.html(self.logar("fono"), "/paciente/1?aba=evolucoes")
        self.assertNotIn("SEGREDO", html)
        self.assertNotIn("Psi Teste", html)  # nem o nome do autor

    def test_administrador_libera_outra_especialidade(self):
        self.regra(self.admin, "Psicólogo", leitores=("Neuropsicólogo",))
        self.assertIn("SEGREDO-PSI-111", self.html(self.logar("neuro"), "/paciente/1?aba=evolucoes"))
        self.assertNotIn("SEGREDO-PSI-111", self.html(self.logar("fono"), "/paciente/1?aba=evolucoes"))

    def test_administrador_pode_incluir_a_si_mesmo_como_leitor(self):
        self.regra(self.admin, "Psicólogo", admin_le=True)
        self.assertIn("SEGREDO-PSI-111", self.html(self.admin, "/paciente/1?aba=evolucoes"))
        self.assertNotIn("SEGREDO-PSI-111", self.html(self.logar("fono"), "/paciente/1?aba=evolucoes"))

    def test_administrador_remove_a_trava(self):
        self.regra(self.admin, "Psicólogo", restrito=False)
        self.assertIn("SEGREDO-PSI-111", self.html(self.logar("fono"), "/paciente/1?aba=evolucoes"))
        self.assertNotIn("SEGREDO-PSI-111", self.html(self.logar("recep"), "/paciente/1?aba=evolucoes"))  # recepção nunca

    def test_administrador_liga_a_trava_para_outra_especialidade(self):
        self.regra(self.admin, "Fonoaudiólogo")
        self.assertNotIn("ABERTO-FONO-222", self.html(self.logar("psi"), "/paciente/1?aba=evolucoes"))
        self.assertIn("ABERTO-FONO-222", self.html(self.logar("fono"), "/paciente/1?aba=evolucoes"))

    def test_trava_segue_o_relatorio_quando_profissional_muda_de_especialidade(self):
        with self.app.app_context():
            db.criar_usuario("psi2", "Outra Psi", HASH_TESTE, "profissional", self.esp["Psicólogo"])
        r = self.post("/admin/usuarios/%d" % self.uid("psi"), {
            "nome": "Psi Teste", "perfil": "profissional", "ativo": "1",
            "especialidade": str(self.esp["Fonoaudiólogo"])}, cliente=self.admin)
        self.assertEqual(r.status_code, 302)
        # o relatório antigo continua restrito à Psicologia para quem não é psicólogo...
        self.assertNotIn("SEGREDO-PSI-111", self.html(self.logar("fono"), "/paciente/1?aba=evolucoes"))
        self.assertIn("SEGREDO-PSI-111", self.html(self.logar("psi2"), "/paciente/1?aba=evolucoes"))
        # ...mas o próprio autor continua lendo o que escreveu
        self.assertIn("SEGREDO-PSI-111", self.html(self.logar("psi"), "/paciente/1?aba=evolucoes"))

    def test_relatorio_antigo_sem_autor_fica_aberto_aos_profissionais_e_fechado_a_recepcao(self):
        with self.app.app_context():
            db.criar_relatorio(1, None, date.today().isoformat(), "ABA", "LEGADO-333", "Com ajuda total", "")
        self.assertIn("LEGADO-333", self.html(self.logar("fono"), "/paciente/1?aba=evolucoes"))
        self.assertNotIn("LEGADO-333", self.html(self.logar("recep"), "/paciente/1?aba=evolucoes"))

    def test_regra_padrao_criada_na_migracao(self):
        with self.app.app_context():
            regras = db.obter_regras()
        self.assertTrue(regras[self.esp["Psicólogo"]]["restrito"])
        self.assertFalse(regras[self.esp["Psicólogo"]]["admin_le"])
        self.assertNotIn(self.esp["Fonoaudiólogo"], regras)


class TesteUsuariosAdmin(BaseTeste):
    def setUp(self):
        super().setUp()
        self.admin = self.logar("admin")

    def novo(self, **extra):
        d = {"login": "novo.user", "nome": "Novo Usuário", "perfil": "profissional",
             "especialidade": str(self.esp["Aplicador ABA"]), "senha": "senha-provisoria-1"}
        d.update(extra)
        return self.post("/admin/usuarios/novo", d, cliente=self.admin)

    def test_criar_profissional_com_especialidade_e_ele_consegue_entrar(self):
        self.assertIn("msg=criado", self.novo().headers["Location"])
        c = self.app.test_client()
        self.assertEqual(self.post("/login", {"u": "novo.user", "s": "senha-provisoria-1"}, cliente=c).status_code, 302)
        self.assertIn("Aplicador ABA", self.html(c, "/"))

    def test_criar_recepcao_e_administrador_sem_especialidade(self):
        self.assertIn("msg=criado", self.novo(login="recep2", perfil="recepcao", especialidade="").headers["Location"])
        self.assertIn("msg=criado", self.novo(login="admin2", perfil="administrador", especialidade="").headers["Location"])
        with self.app.app_context():
            self.assertIsNone(db.obter_usuario("recep2")["especialidade_id"])

    def test_profissional_exige_especialidade(self):
        self.assertIn("msg=invalido", self.novo(especialidade="").headers["Location"])
        self.assertIn("msg=invalido", self.novo(especialidade="999").headers["Location"])

    def test_dados_invalidos_sao_recusados(self):
        casos = [{"perfil": "chefe"}, {"login": "ab"}, {"login": "com espaço"}, {"nome": "  "}]
        for extra in casos:
            self.assertIn("msg=invalido", self.novo(**extra).headers["Location"], extra)
        self.assertIn("msg=senha_fraca", self.novo(senha="curta").headers["Location"])
        with self.app.app_context():
            self.assertIsNone(db.obter_usuario("novo.user"))

    def test_login_duplicado_e_recusado_sem_diferenciar_maiusculas(self):
        self.novo()
        self.assertIn("msg=duplicado", self.novo(login="NOVO.USER").headers["Location"])
        self.assertIn("msg=duplicado", self.novo(login="fono").headers["Location"])

    def test_senha_fica_guardada_como_hash(self):
        self.novo()
        with self.app.app_context():
            h = db.obter_usuario("novo.user")["senha_hash"]
        self.assertTrue(h.startswith("scrypt$"))
        self.assertNotIn("senha-provisoria-1", h)

    def test_desativar_usuario_impede_login(self):
        r = self.post("/admin/usuarios/%d" % self.uid("fono"), {
            "nome": "Fono Teste", "perfil": "profissional",
            "especialidade": str(self.esp["Fonoaudiólogo"])}, cliente=self.admin)  # sem "ativo"
        self.assertIn("msg=salvo", r.headers["Location"])
        r = self.post("/login", {"u": "fono", "s": SENHA}, cliente=self.app.test_client())
        self.assertEqual(r.status_code, 200)

    def test_admin_nao_desativa_nem_rebaixa_a_propria_conta(self):
        uid = self.uid("admin")
        r = self.post("/admin/usuarios/%d" % uid, {"nome": "Admin Teste", "perfil": "administrador"}, cliente=self.admin)
        self.assertIn("msg=proprio", r.headers["Location"])
        r = self.post("/admin/usuarios/%d" % uid, {"nome": "Admin Teste", "perfil": "recepcao", "ativo": "1"}, cliente=self.admin)
        self.assertIn("msg=proprio", r.headers["Location"])
        with self.app.app_context():
            u = db.obter_usuario("admin")
        self.assertEqual((u["perfil"], u["ativo"]), ("administrador", 1))

    def test_admin_pode_alterar_o_proprio_nome(self):
        r = self.post("/admin/usuarios/%d" % self.uid("admin"), {"nome": "Novo Nome", "perfil": "administrador", "ativo": "1"}, cliente=self.admin)
        self.assertIn("msg=salvo", r.headers["Location"])

    def test_redefinir_senha(self):
        r = self.post("/admin/usuarios/%d/senha" % self.uid("fono"), {"nova": "senha-redefinida-9"}, cliente=self.admin)
        self.assertIn("msg=senha", r.headers["Location"])
        c = self.app.test_client()
        self.assertEqual(self.post("/login", {"u": "fono", "s": SENHA}, cliente=c).status_code, 200)
        self.assertEqual(self.post("/login", {"u": "fono", "s": "senha-redefinida-9"}, cliente=c).status_code, 302)

    def test_redefinir_senha_fraca_e_recusado(self):
        r = self.post("/admin/usuarios/%d/senha" % self.uid("fono"), {"nova": "curta"}, cliente=self.admin)
        self.assertIn("msg=senha_fraca", r.headers["Location"])
        self.assertEqual(self.post("/login", {"u": "fono", "s": SENHA}, cliente=self.app.test_client()).status_code, 302)

    def test_editar_perfil_para_profissional_exige_especialidade(self):
        r = self.post("/admin/usuarios/%d" % self.uid("recep"), {"nome": "Recep", "perfil": "profissional", "ativo": "1", "especialidade": ""}, cliente=self.admin)
        self.assertIn("msg=invalido", r.headers["Location"])

    def test_telas_de_edicao_abrem(self):
        self.assertEqual(self.admin.get("/admin/usuarios/%d" % self.uid("fono")).status_code, 200)
        self.assertEqual(self.admin.get("/admin/usuarios/9999").status_code, 302)

    def test_senhas_nao_aparecem_nas_telas(self):
        html = self.html(self.admin, "/admin/usuarios") + self.html(self.admin, "/admin/usuarios/%d" % self.uid("fono"))
        self.assertNotIn("scrypt$", html)


class TesteEspecialidades(BaseTeste):
    def setUp(self):
        super().setUp()
        self.admin = self.logar("admin")

    def test_especialidades_iniciais(self):
        self.assertEqual(set(self.esp), {"Psicólogo", "Fonoaudiólogo", "Terapeuta Ocupacional", "Aplicador ABA", "Neuropsicólogo"})

    def test_acrescentar_nova_especialidade_e_usar_em_usuario(self):
        r = self.post("/admin/especialidades/nova", {"nome": "Psicopedagogo"}, cliente=self.admin)
        self.assertIn("msg=esp_criada", r.headers["Location"])
        html = self.html(self.admin, "/admin/usuarios")
        self.assertIn("Psicopedagogo", html)
        with self.app.app_context():
            eid = {e["nome"]: e["id"] for e in db.listar_especialidades()}["Psicopedagogo"]
        r = self.post("/admin/usuarios/novo", {"login": "psped", "nome": "Psico Ped", "perfil": "profissional",
                                                "especialidade": str(eid), "senha": "senha-bem-longa"}, cliente=self.admin)
        self.assertIn("msg=criado", r.headers["Location"])

    def test_especialidade_duplicada_ou_invalida(self):
        self.assertIn("msg=esp_duplicada", self.post("/admin/especialidades/nova", {"nome": "psicólogo"}, cliente=self.admin).headers["Location"])
        self.assertIn("msg=esp_invalida", self.post("/admin/especialidades/nova", {"nome": "X"}, cliente=self.admin).headers["Location"])

    def test_nova_especialidade_nasce_sem_trava(self):
        self.post("/admin/especialidades/nova", {"nome": "Psicopedagogo"}, cliente=self.admin)
        with self.app.app_context():
            eid = {e["nome"]: e["id"] for e in db.listar_especialidades()}["Psicopedagogo"]
            self.assertNotIn(eid, db.obter_regras())

    def test_especialidade_desativada_some_da_criacao_de_usuario(self):
        self.post("/admin/especialidades/%d" % self.esp["Aplicador ABA"], {}, cliente=self.admin)  # sem "ativa"
        html = self.html(self.admin, "/admin/usuarios")
        import re
        select = re.search(r'<select id="es".*?</select>', html, re.S).group(0)
        self.assertIn("Fonoaudiólogo", select)       # o trecho certo foi encontrado
        self.assertNotIn("Aplicador ABA", select)
        r = self.post("/admin/usuarios/novo", {"login": "aba1", "nome": "ABA", "perfil": "profissional",
                                                "especialidade": str(self.esp["Aplicador ABA"]), "senha": "senha-bem-longa"}, cliente=self.admin)
        self.assertIn("msg=invalido", r.headers["Location"])

    def test_leitor_invalido_na_regra_e_ignorado(self):
        r = self.post("/admin/especialidades/%d" % self.esp["Psicólogo"], {"restrito": "1", "ativa": "1", "leitores": ["abc", "9999"]}, cliente=self.admin)
        self.assertEqual(r.status_code, 302)
        with self.app.app_context():
            self.assertEqual(db.obter_regras()[self.esp["Psicólogo"]]["leitores"], set())


# ======================================================================
class TestePacientes(BaseTeste):
    def setUp(self):
        super().setUp()
        self.c = self.logar("recep")

    def test_cadastrar_paciente(self):
        self.post("/novo", cadastro("Maria Fictícia", servico="Avaliação"))
        self.assertIn("Maria Fictícia", self.c.get("/pacientes").get_data(as_text=True))
        self.assertEqual(self.contar("pacientes"), 2)

    def test_nome_vazio_ou_servico_invalido_nao_cadastra(self):
        self.post("/novo", cadastro("   "))
        self.post("/novo", cadastro("Xavier", servico="Inventado"))
        self.assertEqual(self.contar("pacientes"), 1)

    def test_data_de_nascimento_invalida_nao_cadastra(self):
        futuro = (date.today() + timedelta(days=5)).isoformat()
        for ruim in ("abc", "", "1800-01-01", futuro, "2020-02-30"):
            self.post("/novo", cadastro("Data Ruim", data_nascimento=ruim))
        self.assertEqual(self.contar("pacientes"), 1)

    def test_post_sem_csrf_e_recusado(self):
        r = self.c.post("/novo", data=cadastro("Sem Token"))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.contar("pacientes"), 1)

    def test_nome_com_html_e_escapado(self):
        self.post("/novo", cadastro("<script>alert(1)</script>"))
        html = self.c.get("/pacientes").get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_ficha_de_paciente_inexistente_volta_para_lista(self):
        self.assertEqual(self.c.get("/paciente/999").status_code, 302)


class TesteAgenda(BaseTeste):
    def setUp(self):
        super().setUp()
        self.c = self.logar("recep")

    def agendar(self, **extra):
        d = {"pid": "1", "data": amanha(), "hora": "09:00", "tipo": "ABA"}
        d.update(extra)
        return self.post("/agenda/novo", d)

    def test_agendar_com_sucesso(self):
        r = self.agendar()
        self.assertIn("msg=ok", r.headers["Location"])
        self.assertIn("Paciente Teste", self.c.get("/agenda?vista=lista").get_data(as_text=True))

    def test_conflito_mesmo_paciente_dia_e_hora(self):
        self.agendar()
        self.assertIn("msg=conflito", self.agendar().headers["Location"])
        self.assertEqual(self.contar("agendamentos"), 1)

    def test_cancelado_libera_o_horario(self):
        self.agendar()
        self.post("/agenda/1/status", {"status": "cancelado"})
        self.assertIn("msg=ok", self.agendar().headers["Location"])
        self.assertEqual(self.contar("agendamentos"), 2)

    def test_dados_invalidos_sao_recusados(self):
        casos = [{"data": ontem()}, {"pid": "999"}, {"pid": "abc"}, {"hora": "25:99"},
                 {"tipo": "Inventado"}, {"data": "2026-13-45"}]
        for extra in casos:
            self.assertIn("msg=invalido", self.agendar(**extra).headers["Location"], extra)
        self.assertEqual(self.contar("agendamentos"), 0)

    def test_agendar_com_profissional_mostra_nome_e_especialidade(self):
        r = self.agendar(prof=str(self.uid("fono")))
        self.assertIn("msg=ok", r.headers["Location"])
        html = self.c.get("/agenda?vista=lista").get_data(as_text=True)
        self.assertIn("com Fono Teste (Fonoaudiólogo)", html)

    def test_conflito_do_profissional_com_outro_paciente(self):
        with self.app.app_context():
            db.inserir_paciente("Outro Paciente", 5, "ABA")
        self.agendar(prof=str(self.uid("fono")))
        r = self.agendar(pid="2", prof=str(self.uid("fono")))
        self.assertIn("msg=conflito_prof", r.headers["Location"])
        self.assertIn("msg=ok", self.agendar(pid="2", prof=str(self.uid("psi"))).headers["Location"])

    def test_profissional_invalido_e_recusado(self):
        for prof in (str(self.uid("recep")), str(self.uid("admin")), "9999", "abc"):
            self.assertIn("msg=invalido", self.agendar(prof=prof).headers["Location"], prof)
        with self.app.app_context():
            conn = db.conexao()
            with conn:
                conn.execute("UPDATE usuarios SET ativo = 0 WHERE usuario = 'fono'")
        self.assertIn("msg=invalido", self.agendar(prof=str(self.uid("fono"))).headers["Location"])
        self.assertEqual(self.contar("agendamentos"), 0)

    def test_mudar_status(self):
        self.agendar()
        self.post("/agenda/1/status", {"status": "realizado"})
        self.assertEqual(self.status_agendamento(1), "realizado")

    def test_status_invalido_e_ignorado(self):
        self.agendar()
        self.post("/agenda/1/status", {"status": "apagado"})
        self.assertEqual(self.status_agendamento(1), "agendado")

    def test_status_de_agendamento_inexistente_nao_quebra(self):
        self.assertEqual(self.post("/agenda/999/status", {"status": "cancelado"}).status_code, 302)

    def test_atendimento_ja_realizado_nao_volta_a_mudar(self):
        self.agendar()
        self.post("/agenda/1/status", {"status": "realizado"})
        self.post("/agenda/1/status", {"status": "cancelado"})
        self.assertEqual(self.status_agendamento(1), "realizado")


class TesteRelatorios(BaseTeste):
    def setUp(self):
        super().setUp()
        self.c = self.logar("fono")

    def test_salvar_relatorio_aparece_na_ficha_com_autor(self):
        r = self.relatorio(self.c)
        self.assertEqual(r.status_code, 302)
        html = self.c.get("/paciente/1?aba=evolucoes").get_data(as_text=True)
        self.assertIn("Pedidos com apoio visual", html)
        self.assertIn("Fono Teste", html)
        with self.app.app_context():
            rel = db.listar_relatorios(1)[0]
        self.assertEqual(rel["autor_id"], self.uid("fono"))
        self.assertEqual(rel["autor_especialidade_id"], self.esp["Fonoaudiólogo"])

    def test_relatorio_de_agendamento_marca_como_realizado(self):
        self.post("/agenda/novo", {"pid": "1", "data": date.today().isoformat(), "hora": "10:00", "tipo": "ABA"})
        self.relatorio(self.c, aid="1")
        self.assertEqual(self.status_agendamento(1), "realizado")

    def test_objetivos_vazios_sao_recusados(self):
        self.assertEqual(self.relatorio(self.c, objetivos="  ").status_code, 400)
        self.assertEqual(self.contar("relatorios"), 0)

    def test_data_futura_e_recusada(self):
        self.assertEqual(self.relatorio(self.c, data=amanha()).status_code, 400)
        self.assertEqual(self.contar("relatorios"), 0)

    def test_desempenho_e_tipo_invalidos_sao_recusados(self):
        self.assertEqual(self.relatorio(self.c, desempenho="x").status_code, 400)
        self.assertEqual(self.relatorio(self.c, tipo="x").status_code, 400)

    def test_formulario_de_agendamento_inexistente_volta_para_agenda(self):
        self.assertEqual(self.c.get("/relatorio/novo?aid=999").status_code, 302)

    def test_formulario_abre_para_paciente(self):
        r = self.c.get("/relatorio/novo?pid=1")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Paciente Teste", r.get_data(as_text=True))

    def test_post_de_relatorio_sem_csrf_e_recusado(self):
        r = self.c.post("/relatorio/novo", data={"pid": "1", "data": date.today().isoformat(), "tipo": "ABA",
                                                  "objetivos": "x", "desempenho": "Com ajuda total"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.contar("relatorios"), 0)


# ======================================================================
class TestePersistenciaEMigracao(BaseTeste):
    def test_dados_continuam_depois_de_fechar_e_reabrir(self):
        c = self.logar("recep")
        self.post("/novo", cadastro("Persistente"), cliente=c)
        app2 = create_app(pasta_dados=self.pasta)  # "reabrir o programa"
        c2 = app2.test_client()
        self.post("/login", {"u": "recep", "s": SENHA}, cliente=c2)
        self.assertIn("Persistente", c2.get("/pacientes").get_data(as_text=True))

    def test_chave_da_sessao_e_mantida_entre_aberturas(self):
        chave1 = self.app.config["SECRET_KEY"]
        self.assertEqual(chave1, create_app(pasta_dados=self.pasta).config["SECRET_KEY"])
        self.assertGreaterEqual(len(chave1), 32)

    def test_banco_de_versao_mais_nova_nao_e_aberto(self):
        conn = sqlite3.connect(Path(self.pasta) / "espacoluz.db")
        conn.execute("PRAGMA user_version = 99")
        conn.commit()
        conn.close()
        with self.assertRaises(db.BancoMaisNovoError):
            create_app(pasta_dados=self.pasta)

    def test_versao_do_esquema_gravada(self):
        conn = sqlite3.connect(Path(self.pasta) / "espacoluz.db")
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], db.VERSAO_ESQUEMA)
        conn.close()

    def test_instalacao_nova_nao_cria_copia_de_seguranca(self):
        self.assertFalse((Path(self.pasta) / "backups").exists())

    def test_modo_demo_cria_dados_ficticios_e_o_cenario_da_trava(self):
        app = create_app(pasta_dados=Path(self.pasta) / "demo", demo=True)
        with app.app_context():
            self.assertEqual(db.contar_pacientes(), 2)
            self.assertEqual(db.contar_usuarios(), 4)
        self.assertIn("demonstração", app.test_client().get("/login").get_data(as_text=True))
        c = app.test_client()
        self.post("/login", {"u": "fono", "s": "luz2026-demo"}, cliente=c)
        html = c.get("/paciente/1?aba=evolucoes").get_data(as_text=True)
        self.assertNotIn("Psicologia – restrito", html)
        self.assertIn("Fonoaudiologia", html)


class TesteMigracaoV1(unittest.TestCase):
    """Um banco da versão 1 (passo 1) tem de ser migrado sem perder nada."""

    def setUp(self):
        self.pasta = tempfile.mkdtemp()
        self.caminho = Path(self.pasta) / "espacoluz.db"
        conn = sqlite3.connect(self.caminho)
        conn.executescript(db.ESQUEMA_V1)
        conn.execute("INSERT INTO usuarios (usuario, senha_hash) VALUES ('Antigo', ?)", (HASH_TESTE,))
        conn.execute("INSERT INTO pacientes (nome, idade, servico) VALUES ('Paciente Antigo', 8, 'ABA')")
        conn.execute("INSERT INTO agendamentos (paciente_id, data, hora, tipo) VALUES (1, '2026-10-30', '09:00', 'ABA')")
        conn.execute("INSERT INTO relatorios (paciente_id, data, tipo, objetivos, desempenho) "
                     "VALUES (1, '2026-10-01', 'ABA', 'RELATORIO-ANTIGO', 'Com ajuda total')")
        conn.execute("PRAGMA user_version = 1")
        conn.commit()
        conn.close()

    def tearDown(self):
        shutil.rmtree(self.pasta, ignore_errors=True)

    def consultar(self, sql, caminho=None):
        conn = sqlite3.connect(caminho or self.caminho)
        try:
            return conn.execute(sql).fetchall()
        finally:
            conn.close()

    def test_migracao_preserva_dados_e_cria_copia(self):
        app = create_app(pasta_dados=self.pasta)
        self.assertEqual(self.consultar("PRAGMA user_version")[0][0], db.VERSAO_ESQUEMA)
        self.assertEqual(self.consultar("SELECT nome, idade FROM pacientes"), [("Paciente Antigo", 8)])
        self.assertEqual(self.consultar("SELECT objetivos FROM relatorios"), [("RELATORIO-ANTIGO",)])
        self.assertEqual(self.consultar("SELECT hora, profissional_id FROM agendamentos"), [("09:00", None)])
        copias = list((Path(self.pasta) / "backups").glob("antes-da-migracao-v1-para-v%d-*.db" % db.VERSAO_ESQUEMA))
        self.assertEqual(len(copias), 1)
        self.assertEqual(self.consultar("PRAGMA user_version", copias[0])[0][0], 1)
        self.assertEqual(self.consultar("SELECT nome FROM pacientes", copias[0]), [("Paciente Antigo",)])
        # usuário antigo vira administrador e continua entrando
        self.assertEqual(self.consultar("SELECT usuario, nome, perfil FROM usuarios"), [("antigo", "Antigo", "administrador")])
        c = app.test_client()
        with c.session_transaction() as s:
            s["csrf"] = "t"
        r = c.post("/login", data={"csrf": "t", "u": "Antigo", "s": SENHA})
        self.assertEqual(r.status_code, 302)

    def test_migracao_cria_especialidades_e_regra_padrao(self):
        create_app(pasta_dados=self.pasta)
        self.assertEqual(self.consultar("SELECT COUNT(*) FROM especialidades")[0][0], 5)
        self.assertEqual(self.consultar(
            "SELECT e.nome, r.restrito FROM regras_relatorio r JOIN especialidades e ON e.id = r.especialidade_id"),
            [("Psicólogo", 1)])

    def test_relatorio_antigo_continua_legivel_para_profissional(self):
        app = create_app(pasta_dados=self.pasta)
        with app.app_context():
            db.criar_usuario("fono", "Fono", HASH_TESTE, "profissional", 2)
            db.criar_usuario("recep", "Recep", HASH_TESTE, "recepcao")
        for login, deve_ver in (("fono", True), ("recep", False)):
            c = app.test_client()
            with c.session_transaction() as s:
                s["csrf"] = "t"
            c.post("/login", data={"csrf": "t", "u": login, "s": SENHA})
            self.assertEqual("RELATORIO-ANTIGO" in c.get("/paciente/1?aba=evolucoes").get_data(as_text=True), deve_ver, login)

    def test_reabrir_depois_de_migrar_nao_repete_a_copia(self):
        create_app(pasta_dados=self.pasta)
        create_app(pasta_dados=self.pasta)
        self.assertEqual(len(list((Path(self.pasta) / "backups").glob("*.db"))), 1)

    def test_migracao_com_erro_desfaz_tudo_e_mantem_a_copia(self):
        with mock.patch.dict(db.MIGRACOES, {1: "CREATE TABLE lixo (a); INSERT INTO nao_existe VALUES (1);"}):
            with self.assertRaises(sqlite3.Error):
                create_app(pasta_dados=self.pasta)
        self.assertEqual(self.consultar("PRAGMA user_version")[0][0], 1)
        self.assertEqual(self.consultar("SELECT name FROM sqlite_master WHERE name = 'lixo'"), [])
        self.assertEqual(self.consultar("SELECT nome FROM pacientes"), [("Paciente Antigo",)])
        self.assertEqual(len(list((Path(self.pasta) / "backups").glob("*.db"))), 1)


if __name__ == "__main__":
    unittest.main()
