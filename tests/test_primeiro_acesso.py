"""Primeiro acesso: criar o administrador dentro do programa instalado (sem o criar-admin.bat)."""
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app import create_app, db, seguranca

SENHA = "uma-senha-bem-longa-1"


class BasePrimeiroAcesso(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.mkdtemp()
        self.app = create_app(pasta_dados=self.pasta)      # banco novo, sem nenhum usuário
        self.c = self.app.test_client()

    def tearDown(self):
        shutil.rmtree(self.pasta, ignore_errors=True)

    def enviar(self, cliente=None, **campos):
        cliente = cliente or self.c
        with cliente.session_transaction() as s:
            s.setdefault("csrf", "token-teste")
            token = s["csrf"]
        dados = {"csrf": token, "nome": "Danilo Teste", "u": "danilo", "s": SENHA, "r": SENHA}
        dados.update(campos)
        return cliente.post("/primeiro-acesso", data=dados)

    def usuarios(self):
        conn = sqlite3.connect(Path(self.pasta) / "espacoluz.db")
        try:
            return conn.execute("SELECT usuario, nome, perfil, ativo, senha_hash FROM usuarios").fetchall()
        finally:
            conn.close()

    def acessos(self):
        conn = sqlite3.connect(Path(self.pasta) / "espacoluz.db")
        try:
            return conn.execute("SELECT usuario, evento, detalhe FROM registro_acessos").fetchall()
        finally:
            conn.close()


class TesteTelaDePrimeiroAcesso(BasePrimeiroAcesso):
    def test_login_sem_usuarios_leva_para_o_primeiro_acesso(self):
        for metodo in (self.c.get, lambda u: self.c.post(u, data={"u": "x", "s": "y"})):
            r = metodo("/login")
            self.assertEqual(r.status_code, 302)
            self.assertTrue(r.headers["Location"].endswith("/primeiro-acesso"))

    def test_tela_aparece_com_formulario_completo_e_sem_pedir_arquivo_bat(self):
        r = self.c.get("/primeiro-acesso")
        html = r.get_data(as_text=True)
        self.assertEqual(r.status_code, 200)
        for campo in ('name="nome"', 'name="u"', 'name="s"', 'name="r"', 'name="csrf"'):
            self.assertIn(campo, html)
        self.assertNotIn("criar-admin", html)
        self.assertIn("Anote a senha", html)

    def test_marcacao_segura_e_campos_com_rotulo(self):
        html = self.c.get("/primeiro-acesso").get_data(as_text=True)
        self.assertNotIn("style=", html)
        self.assertNotRegex(html, r"<script")
        for campo in ("nome", "u", "s", "r"):
            self.assertIn('for="%s"' % campo, html)
        self.assertIn("Content-Security-Policy", self.c.get("/primeiro-acesso").headers)

    def test_cria_administrador_ativo_com_senha_em_hash(self):
        r = self.enviar()
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/login"))
        (usuario, nome, perfil, ativo, hash_), = self.usuarios()
        self.assertEqual((usuario, nome, perfil, ativo), ("danilo", "Danilo Teste", "administrador", 1))
        self.assertNotIn(SENHA, hash_)
        self.assertTrue(hash_.startswith("scrypt$"))
        self.assertTrue(seguranca.verificar_hash(hash_, SENHA))

    def test_depois_de_criar_entra_normalmente(self):
        self.enviar()
        html = self.c.get("/login").get_data(as_text=True)
        self.assertIn("Administrador criado", html)
        with self.c.session_transaction() as s:
            token = s["csrf"]
        r = self.c.post("/login", data={"csrf": token, "u": "danilo", "s": SENHA})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.c.get("/").status_code, 200)

    def test_registra_na_auditoria_sem_senha(self):
        self.enviar()
        eventos = [a for a in self.acessos() if a[1] == "primeiro_administrador_criado"]
        self.assertEqual(len(eventos), 1)
        self.assertEqual(eventos[0][0], "danilo")
        self.assertNotIn(SENHA, str(self.acessos()))


class TesteRegrasDoPrimeiroAcesso(BasePrimeiroAcesso):
    def recusa(self, mensagem, **campos):
        r = self.enviar(**campos)
        self.assertEqual(r.status_code, 200)
        self.assertIn(mensagem, r.get_data(as_text=True))
        self.assertEqual(self.usuarios(), [])

    def test_senha_curta(self):
        self.recusa("pelo menos 10", s="curta", r="curta")

    def test_senhas_diferentes(self):
        self.recusa("senhas são diferentes", r=SENHA + "x")

    def test_usuario_invalido(self):
        for ruim in ("Da", "ab", "com espaço", "MAIUSCULO!", "a" * 41, "../x", "ã"):
            self.recusa("Usuário inválido", u=ruim)

    def test_nome_vazio(self):
        self.recusa("Informe o seu nome", nome="   ")

    def test_sem_csrf_recusa(self):
        r = self.c.post("/primeiro-acesso", data={"nome": "A", "u": "danilo", "s": SENHA, "r": SENHA, "csrf": "errado"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("Sessão expirada", r.get_data(as_text=True))
        self.assertEqual(self.usuarios(), [])

    def test_erro_mantem_o_que_foi_digitado_menos_a_senha(self):
        html = self.enviar(s="curta", r="curta").get_data(as_text=True)
        self.assertIn('value="danilo"', html)
        self.assertIn('value="Danilo Teste"', html)
        self.assertNotIn("curta", html.replace("pelo menos", ""))

    def test_login_digitado_em_maiusculas_vira_minusculas(self):
        self.enviar(u="Danilo")
        self.assertEqual(self.usuarios()[0][0], "danilo")


class TesteTravaDepoisDoPrimeiroUsuario(BasePrimeiroAcesso):
    def test_com_um_usuario_a_tela_some_e_nao_cria_outro_administrador(self):
        self.enviar()
        invasor = self.app.test_client()
        r = self.enviar(cliente=invasor, u="invasor", nome="Invasor")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/login"))
        self.assertEqual([u[0] for u in self.usuarios()], ["danilo"])
        self.assertEqual(invasor.get("/primeiro-acesso").status_code, 302)

    def test_sistema_com_usuario_antigo_nunca_mostra_a_tela(self):
        with self.app.app_context():
            db.criar_usuario("recep", "Recepção", seguranca.criar_hash(SENHA), "recepcao")
        r = self.enviar(u="novoadmin")
        self.assertEqual(r.status_code, 302)
        self.assertEqual([u[0] for u in self.usuarios()], ["recep"])

    def test_usuario_inativo_tambem_conta_como_existente(self):
        with self.app.app_context():
            uid = db.criar_usuario("antigo", "Antigo", seguranca.criar_hash(SENHA), "administrador")
            conn = db.conexao()
            with conn:
                conn.execute("UPDATE usuarios SET ativo = 0 WHERE id = ?", (uid,))
        self.enviar(u="novoadmin")
        self.assertEqual([u[0] for u in self.usuarios()], ["antigo"])

    def test_banco_recusa_o_segundo_mesmo_se_a_tela_fosse_burlada(self):
        with self.app.app_context():
            self.assertIsNotNone(db.criar_primeiro_administrador("um", "Um", "hash"))
            self.assertIsNone(db.criar_primeiro_administrador("dois", "Dois", "hash"))
        self.assertEqual([u[0] for u in self.usuarios()], ["um"])

    def test_nao_cria_perfil_diferente_de_administrador_por_parametro(self):
        self.enviar(**{"perfil": "recepcao", "papel": "recepcao", "administrador": "0"})
        self.assertEqual(self.usuarios()[0][2], "administrador")

    def test_continua_bloqueado_para_quem_nao_e_a_janela(self):
        """Com o código da janela ligado, a tela de primeiro acesso também exige o cookie da janela."""
        pasta = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, pasta, True)
        app = create_app(pasta_dados=pasta, token_janela="segredo-da-janela")
        c = app.test_client()
        self.assertEqual(c.get("/primeiro-acesso").status_code, 403)
        self.assertEqual(c.post("/primeiro-acesso", data={"u": "x"}).status_code, 403)
        c.get("/__iniciar?t=segredo-da-janela")
        self.assertEqual(c.get("/primeiro-acesso").status_code, 200)

    def test_caminho_real_da_janela_instalacao_nova_chega_ao_primeiro_acesso(self):
        """A janela abre /__iniciar > /login > /primeiro-acesso, sem ninguém digitar endereço nenhum."""
        pasta = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, pasta, True)
        c = create_app(pasta_dados=pasta, token_janela="segredo-da-janela").test_client()
        r = c.get("/__iniciar?t=segredo-da-janela", follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        self.assertIn("Primeiro acesso", r.get_data(as_text=True))
        self.assertTrue(r.request.path.endswith("/primeiro-acesso"))


if __name__ == "__main__":
    unittest.main()
