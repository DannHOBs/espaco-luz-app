"""Passo 15 (Lote B): histórico de edição das evoluções.

O banco guarda sozinho a versão anterior a cada edição, recusa apagar evoluções e recusa mexer no histórico.
Quem pode ler a evolução vê o histórico; recepção nunca. Somente dados fictícios."""
import shutil
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from app import auditoria, create_app, db
from tests.test_app import BaseTeste

TEXTO_1 = "Objetivo ficticio ORIGINAL-AAA"
TEXTO_2 = "Objetivo ficticio CORRIGIDO-BBB"
TEXTO_3 = "Objetivo ficticio TERCEIRO-CCC"


def consultar(caminho, sql, params=()):
    conn = sqlite3.connect(caminho)
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


# ======================================================================
class TesteMigracaoParaAVersao12(unittest.TestCase):
    """Um banco da versão 11 (passo 13/14) é migrado sem perder nada e com cópia de segurança antes."""

    def setUp(self):
        self.pasta = tempfile.mkdtemp()
        self.caminho = str(Path(self.pasta) / "espacoluz.db")
        with mock.patch.object(db, "VERSAO_ESQUEMA", 11):
            db.preparar_banco(self.caminho)
        conn = sqlite3.connect(self.caminho)
        conn.execute("INSERT INTO pacientes (nome, servico, nome_chave) VALUES ('Ana Ficticia', 'ABA', 'ana ficticia')")
        conn.execute("INSERT INTO relatorios (paciente_id, data, tipo, objetivos, desempenho) "
                     "VALUES (1, '2026-10-01', 'ABA', 'Nunca editada', 'Independente')")
        conn.execute("INSERT INTO relatorios (paciente_id, data, tipo, objetivos, desempenho, editado_em) "
                     "VALUES (1, '2026-10-02', 'ABA', 'Editada na v0.14', 'Independente', '2026-10-03 09:00:00')")
        conn.commit()
        conn.close()

    def tearDown(self):
        shutil.rmtree(self.pasta, ignore_errors=True)

    def test_o_banco_de_antes_e_da_versao_11_sem_historico(self):
        self.assertEqual(consultar(self.caminho, "PRAGMA user_version")[0][0], 11)
        self.assertEqual(consultar(self.caminho, "SELECT name FROM sqlite_master WHERE name = 'relatorios_versoes'"), [])

    def test_a_versao_atual_e_a_12_ou_mais_nova(self):
        self.assertGreaterEqual(db.VERSAO_ESQUEMA, 12)

    def test_migra_preservando_as_evolucoes(self):
        db.preparar_banco(self.caminho)
        self.assertEqual(consultar(self.caminho, "PRAGMA user_version")[0][0], db.VERSAO_ESQUEMA)
        self.assertEqual(consultar(self.caminho, "SELECT objetivos, editado_em, editado_por FROM relatorios ORDER BY id"),
                         [("Nunca editada", None, None), ("Editada na v0.14", "2026-10-03 09:00:00", None)])
        self.assertEqual(consultar(self.caminho, "SELECT COUNT(*) FROM relatorios_versoes"), [(0,)])
        gatilhos = {r[0] for r in consultar(self.caminho, "SELECT name FROM sqlite_master WHERE type = 'trigger'")}
        self.assertTrue({"relatorios_nao_apaga", "relatorios_dono_fixo", "relatorios_guarda_versao",
                         "relatorios_versoes_nao_altera", "relatorios_versoes_nao_apaga"} <= gatilhos)

    def test_faz_copia_antes_de_migrar(self):
        db.preparar_banco(self.caminho)
        copias = list((Path(self.pasta) / "backups").glob("antes-da-migracao-v11-para-v%d-*.db" % db.VERSAO_ESQUEMA))
        self.assertEqual(len(copias), 1)
        self.assertEqual(consultar(str(copias[0]), "PRAGMA user_version")[0][0], 11)
        self.assertEqual(len(consultar(str(copias[0]), "SELECT id FROM relatorios")), 2)

    def test_migrar_duas_vezes_nao_estraga_nada(self):
        db.preparar_banco(self.caminho)
        db.preparar_banco(self.caminho)
        self.assertEqual(consultar(self.caminho, "PRAGMA user_version")[0][0], db.VERSAO_ESQUEMA)
        self.assertEqual(len(list((Path(self.pasta) / "backups").glob("antes-da-migracao-*.db"))), 1)

    def test_o_banco_novo_ja_nasce_com_o_historico(self):
        pasta = tempfile.mkdtemp()
        try:
            create_app(pasta_dados=pasta)
            caminho = str(Path(pasta) / "espacoluz.db")
            self.assertEqual(consultar(caminho, "PRAGMA user_version")[0][0], db.VERSAO_ESQUEMA)
            self.assertEqual(consultar(caminho, "SELECT COUNT(*) FROM relatorios_versoes"), [(0,)])
        finally:
            shutil.rmtree(pasta, ignore_errors=True)


# ======================================================================
class BaseHistorico(BaseTeste):
    def setUp(self):
        super().setUp()
        self.fono = self.logar("fono")
        self.relatorio(self.fono, objetivos=TEXTO_1, observacoes="Obs ficticia")
        self.rid = self.ultimo_relatorio()

    def ultimo_relatorio(self):
        with self.app.app_context():
            return db.conexao().execute("SELECT MAX(id) FROM relatorios").fetchone()[0]

    def editar(self, cliente, rid=None, **campos):
        d = {"data": date.today().isoformat(), "tipo": "ABA", "objetivos": TEXTO_1,
             "desempenho": "Com ajuda parcial", "observacoes": "Obs ficticia", "orientacao_familia": ""}
        d.update(campos)
        return self.post("/relatorio/%d/editar" % (rid or self.rid), d, cliente=cliente)

    def versoes(self, rid=None):
        with self.app.app_context():
            return [dict(r) for r in db.conexao().execute(
                "SELECT versao, objetivos, escrita_por, substituida_por FROM relatorios_versoes "
                "WHERE relatorio_id = ? ORDER BY versao", (rid or self.rid,))]

    def sql(self, comando, params=()):
        with self.app.app_context():
            conn = db.conexao()
            with conn:
                conn.execute(comando, params)

    def eventos(self, evento):
        with self.app.app_context():
            return [dict(r) for r in db.conexao().execute(
                "SELECT usuario, detalhe FROM registro_acessos WHERE evento = ? ORDER BY id", (evento,))]


# ======================================================================
class TesteTravasDoBanco(BaseHistorico):
    """Mesmo quem mexer no banco sem passar pelas telas não apaga evolução nem histórico."""

    def test_editar_o_conteudo_guarda_a_versao_anterior(self):
        self.sql("UPDATE relatorios SET objetivos = ? WHERE id = ?", (TEXTO_2, self.rid))
        self.sql("UPDATE relatorios SET objetivos = ? WHERE id = ?", (TEXTO_3, self.rid))
        self.assertEqual([(v["versao"], v["objetivos"]) for v in self.versoes()], [(1, TEXTO_1), (2, TEXTO_2)])

    def test_mudar_so_a_data_da_edicao_nao_cria_versao(self):
        self.sql("UPDATE relatorios SET editado_em = '2026-11-01 10:00:00' WHERE id = ?", (self.rid,))
        self.assertEqual(self.versoes(), [])

    def test_evolucao_nao_pode_ser_apagada(self):
        with self.assertRaisesRegex(sqlite3.DatabaseError, "não podem ser apagadas"):
            self.sql("DELETE FROM relatorios WHERE id = ?", (self.rid,))
        self.assertEqual(self.contar("relatorios"), 1)

    def test_nao_muda_de_paciente_nem_de_autor(self):
        with self.app.app_context():
            db.inserir_paciente("Outro Paciente Ficticio", 6, "ABA")
        for comando in ("UPDATE relatorios SET paciente_id = 2", "UPDATE relatorios SET autor_id = %d" % self.uid("psi"),
                        "UPDATE relatorios SET autor_especialidade_id = NULL", "UPDATE relatorios SET criado = '2000-01-01'",
                        "UPDATE relatorios SET agendamento_id = 99"):
            with self.subTest(comando):
                with self.assertRaisesRegex(sqlite3.DatabaseError, "não mudam"):
                    self.sql(comando)

    def test_historico_nao_pode_ser_alterado_nem_apagado(self):
        self.sql("UPDATE relatorios SET objetivos = ? WHERE id = ?", (TEXTO_2, self.rid))
        with self.assertRaisesRegex(sqlite3.DatabaseError, "não pode ser alterado"):
            self.sql("UPDATE relatorios_versoes SET objetivos = 'adulterado'")
        with self.assertRaisesRegex(sqlite3.DatabaseError, "não pode ser apagado"):
            self.sql("DELETE FROM relatorios_versoes")
        self.assertEqual(self.versoes()[0]["objetivos"], TEXTO_1)


# ======================================================================
class TesteEditarPelaTela(BaseHistorico):
    def test_autor_edita_e_a_versao_anterior_fica_guardada(self):
        r = self.editar(self.fono, objetivos=TEXTO_2)
        self.assertEqual(r.status_code, 302)
        self.assertIn("msg=editado", r.headers["Location"])
        fono_id = self.uid("fono")
        self.assertEqual(self.versoes(), [{"versao": 1, "objetivos": TEXTO_1, "escrita_por": fono_id,
                                           "substituida_por": fono_id}])
        with self.app.app_context():
            self.assertEqual(db.obter_relatorio(self.rid)["editado_por"], fono_id)
        ficha = self.html(self.fono, "/paciente/1?aba=evolucoes")
        self.assertIn(TEXTO_2, ficha)
        self.assertNotIn(TEXTO_1, ficha)                        # a ficha mostra só a versão atual
        self.assertIn("Ver histórico (1 versão anterior)", ficha)

    def test_salvar_sem_mudar_nada_nao_grava(self):
        r = self.editar(self.fono)
        self.assertIn("msg=sem_mudanca", r.headers["Location"])
        self.assertEqual(self.versoes(), [])
        self.assertEqual(self.eventos("relatorio_editado"), [])
        with self.app.app_context():
            self.assertIsNone(db.obter_relatorio(self.rid)["editado_em"])
        self.assertNotIn("Ver histórico", self.html(self.fono, "/paciente/1?aba=evolucoes"))

    def test_campo_vazio_ou_nulo_conta_como_igual(self):
        self.assertIn("msg=sem_mudanca", self.editar(self.fono, orientacao_familia="   ").headers["Location"])

    def test_registro_de_acessos_guarda_numeros_e_nunca_o_texto(self):
        self.editar(self.fono, objetivos=TEXTO_2)
        self.editar(self.fono, objetivos=TEXTO_3)
        self.html(self.fono, "/relatorio/%d/historico" % self.rid)
        self.assertEqual(self.eventos("relatorio_editado"), [
            {"usuario": "fono", "detalhe": "paciente 1, evolução %d, versão 2" % self.rid},
            {"usuario": "fono", "detalhe": "paciente 1, evolução %d, versão 3" % self.rid}])
        self.assertEqual(self.eventos("relatorio_historico_aberto"),
                         [{"usuario": "fono", "detalhe": "paciente 1, evolução %d" % self.rid}])
        with self.app.app_context():
            tudo = " ".join(str(r[0]) for r in db.conexao().execute("SELECT detalhe FROM registro_acessos"))
        for texto in (TEXTO_1, TEXTO_2, TEXTO_3, "ORIGINAL", "CORRIGIDO"):
            self.assertNotIn(texto, tudo)

    def test_tela_de_edicao_avisa_que_a_versao_fica_guardada(self):
        self.assertIn("fica guardada no histórico", self.html(self.fono, "/relatorio/%d/editar" % self.rid))

    def test_ninguem_alem_do_autor_edita(self):
        for login in ("admin", "neuro", "recep"):
            with self.subTest(login):
                self.assertEqual(self.editar(self.logar(login), objetivos="tentativa").status_code, 403)
        self.assertEqual(self.versoes(), [])


# ======================================================================
class TesteTelaDoHistorico(BaseHistorico):
    def url(self, rid=None):
        return "/relatorio/%d/historico" % (rid or self.rid)

    def test_mostra_todas_as_versoes_e_o_que_mudou(self):
        self.editar(self.fono, objetivos=TEXTO_2)
        r = self.editar(self.fono, objetivos=TEXTO_2, observacoes="Obs ficticia nova", desempenho="Com independência")
        self.assertEqual(r.status_code, 302)
        html = self.html(self.fono, self.url())
        for trecho in ("Versão 3 (atual)", "Versão 2", "Versão 1", TEXTO_1, TEXTO_2, "Obs ficticia nova",
                       "O que mudou em relação à versão 2:</strong> Desempenho, Observações.",
                       "O que mudou em relação à versão 1:</strong> Objetivos.", "Escrita em", "por Fono Teste"):
            self.assertIn(trecho, html)
        self.assertLess(html.index("Versão 3"), html.index("Versão 2"))      # da mais nova para a mais antiga
        self.assertLess(html.index("Versão 2"), html.index("Versão 1"))
        self.assertNotIn("antes de o programa guardar", html)

    def test_cada_perfil_conforme_a_trava(self):
        self.editar(self.fono, objetivos=TEXTO_2)
        esperado = {"fono": 200, "admin": 200, "neuro": 200, "psi": 200, "recep": 403}
        for login, codigo in esperado.items():
            with self.subTest(login):
                r = self.logar(login).get(self.url())
                self.assertEqual(r.status_code, codigo)
                html = r.get_data(as_text=True)
                self.assertEqual(TEXTO_1 in html, codigo == 200)

    def test_evolucao_restrita_so_para_quem_pode_ler(self):
        psi = self.logar("psi")
        self.relatorio(psi, objetivos="Psico ficticio RESTRITO-XYZ")
        rid = self.ultimo_relatorio()
        self.editar(psi, rid=rid, objetivos="Psico ficticio RESTRITO-XYZ v2")
        admin = self.logar("admin")
        self.regra(admin, "Psicólogo", restrito=True)
        for login, codigo in (("psi", 200), ("fono", 403), ("neuro", 403), ("admin", 403), ("recep", 403)):
            with self.subTest(login):
                r = self.logar(login).get(self.url(rid))
                self.assertEqual(r.status_code, codigo)
                if codigo == 403:
                    self.assertNotIn("RESTRITO-XYZ", r.get_data(as_text=True))
        # a ficha de quem não pode ler nem mostra o link
        self.assertNotIn("/relatorio/%d/historico" % rid, self.html(self.logar("fono"), "/paciente/1?aba=evolucoes"))
        self.regra(admin, "Psicólogo", restrito=True, admin_le=True)
        self.assertEqual(self.logar("admin").get(self.url(rid)).status_code, 200)

    def test_acesso_negado_fica_registrado(self):
        self.logar("recep").get(self.url())
        self.assertIn({"usuario": "recep", "detalhe": "GET /relatorio/%d/historico" % self.rid},
                      self.eventos("acesso_negado"))

    def test_sem_login_vai_para_a_entrada(self):
        r = self.c.get(self.url())
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login", r.headers["Location"])

    def test_evolucao_inexistente_volta_para_pacientes(self):
        r = self.fono.get("/relatorio/999/historico")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/pacientes"))

    def test_editada_antes_do_historico_avisa_que_o_original_nao_foi_guardado(self):
        self.sql("UPDATE relatorios SET editado_em = '2026-10-03 09:00:00' WHERE id = ?", (self.rid,))
        ficha = self.html(self.fono, "/paciente/1?aba=evolucoes")
        self.assertIn("Ver histórico", ficha)
        self.assertNotIn("versão anterior", ficha)
        html = self.html(self.fono, self.url())
        self.assertIn("editada em 03/10/2026 às 09:00, antes de o programa guardar o histórico", html)
        self.assertIn("Versão 1 (atual)", html)
        # depois de editar de novo, o aviso continua: a versão 1 guardada já não é o texto original
        self.editar(self.fono, objetivos=TEXTO_2)
        html = self.html(self.fono, self.url())
        self.assertIn("antes de o programa guardar o histórico", html)
        self.assertIn("Versão 2 (atual)", html)
        self.assertNotIn("Escrita em", html)

    def test_paciente_arquivado_continua_com_historico_mas_sem_editar(self):
        self.editar(self.fono, objetivos=TEXTO_2)
        with self.app.app_context():
            db.definir_paciente_ativo(1, False)
        self.assertEqual(self.fono.get(self.url()).status_code, 200)
        ficha = self.html(self.fono, "/paciente/1?aba=evolucoes")
        self.assertIn("Ver histórico", ficha)
        self.assertNotIn("Editar evolução", ficha)

    def test_profissional_nao_ve_dados_pessoais_do_paciente_no_historico(self):
        self.sql("UPDATE pacientes SET cpf = '52998224725' WHERE id = 1")
        self.editar(self.fono, objetivos=TEXTO_2)
        html = self.html(self.fono, self.url())
        self.assertNotIn("52998224725", html)
        self.assertNotIn("529.982.247-25", html)

    def test_auditoria_conhece_o_evento(self):
        self.assertEqual(auditoria.rotulo("relatorio_historico_aberto"), "Abriu o histórico de edições de uma evolução")
        self.assertEqual(auditoria.categoria("relatorio_historico_aberto"), "clinico")
        self.assertFalse(auditoria.eh_sensivel("relatorio_historico_aberto"))


if __name__ == "__main__":
    unittest.main()
