"""Tela de login lembra o último usuário que entrou (só o usuário, nunca a senha). Somente dados fictícios."""
import re

from app import db
from tests.test_app import SENHA, BaseTeste


class TesteLoginLembrado(BaseTeste):
    def campo_usuario(self, html):
        return re.search(r'<input id="u"[^>]*>', html).group(0)

    def campo_senha(self, html):
        return re.search(r'<input id="s"[^>]*>', html).group(0)

    def entrar_e_sair(self, login):
        c = self.logar(login)
        c.get("/sair")
        return c

    def config(self):
        with self.app.app_context():
            return [dict(r) for r in db.conexao().execute("SELECT chave, valor FROM configuracoes")]

    def test_primeira_vez_vem_em_branco_com_foco_no_usuario(self):
        html = self.html(self.c, "/login")
        self.assertIn('value=""', self.campo_usuario(html))
        self.assertIn("autofocus", self.campo_usuario(html))
        self.assertNotIn("autofocus", self.campo_senha(html))
        self.assertNotIn("Trocar usuário", html)

    def test_depois_de_entrar_lembra_o_usuario_e_pede_so_a_senha(self):
        c = self.entrar_e_sair("fono")
        html = self.html(c, "/login")
        self.assertIn('value="fono"', self.campo_usuario(html))
        self.assertNotIn("autofocus", self.campo_usuario(html))
        self.assertIn("autofocus", self.campo_senha(html))
        self.assertIn("Não é você? Trocar usuário", html)
        # vale também em outra janela/sessão (fica no banco local, não no navegador)
        self.assertIn('value="fono"', self.campo_usuario(self.html(self.app.test_client(), "/login")))

    def test_lembra_o_ultimo_que_entrou(self):
        self.entrar_e_sair("fono")
        self.entrar_e_sair("psi")
        self.assertIn('value="psi"', self.campo_usuario(self.html(self.c, "/login")))

    def test_trocar_usuario_mostra_em_branco_sem_esquecer(self):
        self.entrar_e_sair("fono")
        html = self.html(self.c, "/login?trocar=1")
        self.assertIn('value=""', self.campo_usuario(html))
        self.assertIn("autofocus", self.campo_usuario(html))
        self.assertIn('value="fono"', self.campo_usuario(self.html(self.c, "/login")))

    def test_senha_errada_nao_muda_o_lembrado_nem_mostra_o_que_nao_existe(self):
        self.entrar_e_sair("fono")
        r = self.post("/login", {"u": "psi", "s": "errada-123"})
        self.assertIn('value="psi"', self.campo_usuario(r.get_data(as_text=True)))      # usuário existe: fica no campo
        r = self.post("/login", {"u": "senha-digitada-no-campo-errado", "s": "x"})
        html = r.get_data(as_text=True)
        self.assertNotIn("senha-digitada-no-campo-errado", html)
        self.assertIn('value="fono"', self.campo_usuario(html))
        self.assertIn('value="fono"', self.campo_usuario(self.html(self.c, "/login")))

    def test_nunca_guarda_a_senha(self):
        self.entrar_e_sair("fono")
        guardado = " ".join("%s=%s" % (c["chave"], c["valor"]) for c in self.config())
        self.assertIn("ultimo_login=fono", guardado)
        self.assertNotIn(SENHA, guardado)

    def test_usuario_desativado_nao_e_sugerido(self):
        self.entrar_e_sair("fono")
        with self.app.app_context():
            u = db.obter_usuario("fono")
            db.atualizar_usuario(u["id"], u["nome"], u["perfil"], u["especialidade_id"], False)
        self.assertIn('value=""', self.campo_usuario(self.html(self.c, "/login")))

    def test_trocar_usuario_mantem_a_volta_para_a_tela_anterior(self):
        self.entrar_e_sair("fono")
        html = self.html(self.c, "/login?next=/agenda")
        self.assertIn("trocar=1", html)
        self.assertIn("next=/agenda", html.replace("%2F", "/"))
        r = self.post("/login?trocar=1&next=/agenda", {"u": "psi", "s": SENHA})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/agenda"))
