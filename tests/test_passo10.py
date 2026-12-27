"""Passo 10: evolução (o registro do atendimento escrito no sistema pelo profissional), dados fictícios."""
import re
import shutil
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from app import auditoria, db
from tests.test_agenda_grade import BaseGrade
from tests.test_app import HASH_TESTE
from tests.test_visual import AMANHA, HOJE, ONTEM

SEGREDO_FAMILIA = "ORIENTACAO-SECRETA-777"


class BaseEvolucao(BaseGrade):
    def evolucao(self, cliente, aid=None, pid=1, **extra):
        dados = {"pid": str(pid), "aid": str(aid or ""), "data": HOJE, "tipo": "ABA", "objetivos": "Pedidos com apoio visual",
                 "desempenho": "Com ajuda parcial", "observacoes": "Boa adesão.", "orientacao_familia": ""}
        dados.update(extra)
        return self.post("/relatorio/novo", dados, cliente=cliente)

    def linhas(self, sql="SELECT * FROM relatorios ORDER BY id"):
        with self.app.app_context():
            return [dict(r) for r in db.conexao().execute(sql)]

    def msg(self, resposta):
        self.assertEqual(resposta.status_code, 302)
        return re.search(r"msg=([a-z_]+)", resposta.headers["Location"]).group(1)


# ======================================================================
class TesteNomesNaTela(BaseEvolucao):
    def test_ficha_fala_em_evolucoes_e_nao_em_relatorios_de_sessao(self):
        html = self.html(self.logar("psi"), "/paciente/1")
        self.assertIn("Nova evolução", html)
        self.assertIn("aba=evolucoes", html)
        for antigo in ("Novo relatório", "Relatórios de sessão"):
            self.assertNotIn(antigo, html)

    def test_aba_antiga_cai_na_aba_de_dados(self):
        html = self.html(self.logar("psi"), "/paciente/1?aba=relatorios")
        self.assertIn("Dados", html)
        self.assertNotIn("Nenhuma evolução registrada", html)

    def test_aba_vazia_e_formulario(self):
        psi = self.logar("psi")
        self.assertIn("Nenhuma evolução registrada", self.html(psi, "/paciente/1?aba=evolucoes"))
        form = self.html(psi, "/relatorio/novo?pid=1")
        for esperado in ("Nova evolução", "Salvar evolução", "Orientações para a família", 'name="orientacao_familia"'):
            self.assertIn(esperado, form)

    def test_recepcao_nao_tem_a_aba_de_evolucoes(self):
        html = self.html(self.logar("recep"), "/paciente/1")
        self.assertNotIn("aba=evolucoes", html)
        self.assertNotIn("Nova evolução", html)

    def test_rotulos_de_auditoria(self):
        self.assertEqual(auditoria.rotulo("relatorio_criado"), "Escreveu uma evolução")
        self.assertEqual(auditoria.rotulo("relatorio_editado"), "Editou uma evolução")
        self.assertEqual(auditoria.rotulo("relatorios_abertos"), "Abriu as evoluções de um paciente")

    def test_pagina_de_especialidades_fala_em_evolucoes(self):
        html = self.html(self.logar("admin"), "/admin/especialidades")
        self.assertIn("trava de evoluções", html)
        self.assertIn("Restringir evoluções e relatórios desta especialidade", html)


# ======================================================================
class TesteOrientacaoParaAFamilia(BaseEvolucao):
    def setUp(self):
        super().setUp()
        self.psi = self.logar("psi")

    def test_e_opcional_e_fica_vazia_quando_nao_preenchida(self):
        self.assertEqual(self.msg(self.evolucao(self.psi)), "ok")
        [r] = self.linhas()
        self.assertIsNone(r["orientacao_familia"])
        self.assertNotIn("Orientações para a família", self.html(self.psi, "/paciente/1?aba=evolucoes"))

    def test_grava_e_aparece_na_ficha(self):
        self.evolucao(self.psi, orientacao_familia="  Praticar o pedido com figuras todos os dias.  ")
        [r] = self.linhas()
        self.assertEqual(r["orientacao_familia"], "Praticar o pedido com figuras todos os dias.")
        html = self.html(self.psi, "/paciente/1?aba=evolucoes")
        self.assertIn("Orientações para a família", html)
        self.assertIn("Praticar o pedido com figuras", html)

    def test_limite_de_tamanho(self):
        self.evolucao(self.psi, orientacao_familia="x" * 3000)
        self.assertEqual(len(self.linhas()[0]["orientacao_familia"]), 1000)

    def test_edicao_muda_e_limpa_o_campo(self):
        self.evolucao(self.psi, orientacao_familia="Primeira orientação")
        rid = self.linhas()[0]["id"]
        form = self.html(self.psi, "/relatorio/%d/editar" % rid)
        self.assertIn("Primeira orientação", form)
        dados = {"data": HOJE, "tipo": "ABA", "objetivos": "Obj", "desempenho": "Com ajuda parcial", "observacoes": "",
                 "orientacao_familia": "Segunda orientação"}
        self.assertEqual(self.msg(self.post("/relatorio/%d/editar" % rid, dados, cliente=self.psi)), "editado")
        self.assertEqual(self.linhas()[0]["orientacao_familia"], "Segunda orientação")
        dados["orientacao_familia"] = ""
        self.post("/relatorio/%d/editar" % rid, dados, cliente=self.psi)
        self.assertIsNone(self.linhas()[0]["orientacao_familia"])

    def test_evolucao_restrita_nao_vaza_a_orientacao_para_outra_especialidade(self):
        admin = self.logar("admin")
        self.regra(admin, "Psicólogo")
        self.evolucao(self.psi, orientacao_familia=SEGREDO_FAMILIA, objetivos="OBJETIVO-SECRETO")
        for login in ("fono", "recep", "admin"):
            html = self.html(self.logar(login), "/paciente/1?aba=evolucoes")
            self.assertNotIn(SEGREDO_FAMILIA, html, login)
            self.assertNotIn("OBJETIVO-SECRETO", html, login)
        self.assertIn(SEGREDO_FAMILIA, self.html(self.psi, "/paciente/1?aba=evolucoes"))

    def test_nao_vai_para_o_registro_de_acessos(self):
        self.evolucao(self.psi, orientacao_familia=SEGREDO_FAMILIA)
        with self.app.app_context():
            todos = " ".join(str(dict(r)) for r in db.conexao().execute("SELECT * FROM registro_acessos"))
        self.assertNotIn(SEGREDO_FAMILIA, todos)


# ======================================================================
class TesteUmaEvolucaoPorAtendimento(BaseEvolucao):
    def setUp(self):
        super().setUp()
        self.psi = self.logar("psi")
        self.a = self.ag(HOJE, "09:00", prof="psi", pid=1)

    def test_primeira_evolucao_marca_o_atendimento_como_realizado(self):
        self.assertEqual(self.msg(self.evolucao(self.psi, self.a)), "ok")
        self.assertEqual(self.status_agendamento(self.a), "realizado")
        self.assertEqual(self.linhas()[0]["agendamento_id"], self.a)

    def test_segunda_evolucao_do_mesmo_atendimento_e_recusada(self):
        self.evolucao(self.psi, self.a)
        r = self.evolucao(self.psi, self.a, objetivos="Outro texto")
        self.assertEqual(self.msg(r), "evolucao_ja_existe")
        self.assertIn("/agenda/%d" % self.a, r.headers["Location"])
        self.assertEqual(len(self.linhas()), 1)
        r = self.psi.get("/relatorio/novo?aid=%d" % self.a)                    # nem o formulário abre
        self.assertEqual(self.msg(r), "evolucao_ja_existe")

    def test_atendimento_realizado_sem_evolucao_aceita_uma_e_continua_realizado(self):
        feito = self.ag(ONTEM, "09:00", prof="psi", pid=2, status="realizado")
        self.assertEqual(self.psi.get("/relatorio/novo?aid=%d" % feito).status_code, 200)
        self.assertEqual(self.msg(self.evolucao(self.psi, feito, pid=2, data=ONTEM)), "ok")
        self.assertEqual(self.status_agendamento(feito), "realizado")

    def test_faltou_e_cancelado_nao_recebem_evolucao(self):
        for status in ("faltou", "cancelado"):
            aid = self.ag(ONTEM, "10:00", prof="psi", pid=2, status=status)
            self.assertEqual(self.msg(self.psi.get("/relatorio/novo?aid=%d" % aid)), "evolucao_sem_atendimento", status)
            self.assertEqual(self.msg(self.evolucao(self.psi, aid, pid=2, data=ONTEM)), "evolucao_sem_atendimento", status)
            self.assertEqual(self.status_agendamento(aid), status)
        self.assertEqual(self.linhas(), [])

    def test_o_aviso_aparece_na_tela_do_atendimento(self):
        self.evolucao(self.psi, self.a)
        html = self.html(self.psi, "/agenda/%d?msg=evolucao_ja_existe" % self.a)
        self.assertIn("já tem evolução registrada", html)

    def test_evolucao_avulsa_pela_ficha_continua_possivel_e_pode_repetir(self):
        self.assertEqual(self.msg(self.evolucao(self.psi)), "ok")
        self.assertEqual(self.msg(self.evolucao(self.psi, objetivos="Outra do mesmo dia")), "ok")
        self.assertEqual(len(self.linhas()), 2)

    def test_atendimento_de_outro_profissional_continua_negado(self):
        fono = self.logar("fono")
        self.assertEqual(self.evolucao(fono, self.a).status_code, 403)
        self.assertEqual(fono.get("/relatorio/novo?aid=%d" % self.a).status_code, 403)
        self.assertEqual(self.linhas(), [])


# ======================================================================
class TesteEvolucaoNaTelaDoAtendimento(BaseEvolucao):
    def setUp(self):
        super().setUp()
        self.a = self.ag(HOJE, "09:00", prof="psi", pid=1)

    def test_profissional_ve_o_botao_e_depois_o_registro(self):
        psi = self.logar("psi")
        html = self.html(psi, "/agenda/%d" % self.a)
        self.assertIn("Ainda não há evolução deste atendimento", html)
        self.assertIn('href="/relatorio/novo?aid=%d"' % self.a, html)
        self.evolucao(psi, self.a)
        html = self.html(psi, "/agenda/%d" % self.a)
        self.assertIn("Evolução registrada em %s" % date.today().strftime("%d/%m/%Y"), html)
        self.assertNotIn("Ainda não há evolução", html)
        self.assertNotIn("OBJETIVO", html)

    def test_recepcao_nao_ve_a_secao_de_evolucao(self):
        self.evolucao(self.logar("psi"), self.a)
        html = self.html(self.logar("recep"), "/agenda/%d" % self.a)
        self.assertNotIn("Evolução registrada", html)
        self.assertNotIn("Registrar evolução", html)
        self.assertNotIn('id="t-evolucao"', html)

    def test_administrador_ve_que_existe_mas_nao_registra(self):
        admin = self.logar("admin")
        self.assertNotIn('id="t-evolucao"', self.html(admin, "/agenda/%d" % self.a))
        self.evolucao(self.logar("psi"), self.a)
        html = self.html(admin, "/agenda/%d" % self.a)
        self.assertIn("Evolução registrada em", html)
        self.assertNotIn("Registrar evolução", html)

    def test_sem_botao_para_cancelado_faltou_ou_paciente_arquivado(self):
        psi = self.logar("psi")
        for status in ("cancelado", "faltou"):
            aid = self.ag(ONTEM, "10:00", prof="psi", pid=2, status=status)
            self.assertNotIn("Registrar evolução", self.html(psi, "/agenda/%d" % aid), status)
        self.post("/paciente/1/arquivar", cliente=self.logar("admin"))
        self.assertNotIn("Registrar evolução", self.html(psi, "/agenda/%d" % self.a))

    def test_profissional_sem_especialidade_nao_registra(self):
        with self.app.app_context():
            db.criar_usuario("semesp", "Sem Especialidade", HASH_TESTE, "profissional", None)
        c = self.logar("semesp")
        aid = self.ag(HOJE, "13:00", prof="semesp", pid=2)
        self.assertNotIn("Registrar evolução", self.html(c, "/agenda/%d" % aid))


# ======================================================================
class TesteEvolucoesParaRegistrar(BaseEvolucao):
    def setUp(self):
        super().setUp()
        self.psi = self.logar("psi")

    def bloco(self, cliente):
        html = self.html(cliente, "/")
        return html.split('id="t-sem-evolucao"')[1].split("</section>")[0] if 'id="t-sem-evolucao"' in html else ""

    def dias_atras(self, n):
        return (date.today() - timedelta(days=n)).isoformat()

    def test_lista_so_os_realizados_do_proprio_profissional_sem_evolucao(self):
        meu = self.ag(ONTEM, "09:00", prof="psi", pid=1, status="realizado")
        dele = self.ag(ONTEM, "09:00", prof="fono", pid=2, status="realizado")
        agendado = self.ag(HOJE, "15:00", prof="psi", pid=2)
        cancelado = self.ag(ONTEM, "11:00", prof="psi", pid=2, status="cancelado")
        faltou = self.ag(ONTEM, "12:00", prof="psi", pid=2, status="faltou")
        bloco = self.bloco(self.psi)
        self.assertIn("relatorio/novo?aid=%d" % meu, bloco)
        for outro in (dele, agendado, cancelado, faltou):
            self.assertNotIn("aid=%d\"" % outro, bloco)
        self.assertIn("1 atendimento realizado nos últimos 30 dias sem evolução", bloco)

    def test_some_quando_a_evolucao_e_registrada(self):
        meu = self.ag(ONTEM, "09:00", prof="psi", pid=1, status="realizado")
        self.assertNotEqual(self.bloco(self.psi), "")
        self.evolucao(self.psi, meu, data=ONTEM)
        self.assertEqual(self.bloco(self.psi), "")

    def test_marcar_como_realizado_sem_evolucao_entra_na_lista(self):
        aid = self.ag(HOJE, "09:00", prof="psi", pid=1)
        self.assertEqual(self.bloco(self.psi), "")
        self.post("/agenda/%d/status" % aid, {"status": "realizado"}, cliente=self.psi)
        self.assertIn("aid=%d\"" % aid, self.bloco(self.psi))

    def test_so_olha_os_ultimos_30_dias(self):
        dentro = self.ag(self.dias_atras(30), "09:00", prof="psi", pid=1, status="realizado")
        fora = self.ag(self.dias_atras(31), "09:00", prof="psi", pid=2, status="realizado")
        bloco = self.bloco(self.psi)
        self.assertIn("aid=%d\"" % dentro, bloco)
        self.assertNotIn("aid=%d\"" % fora, bloco)

    def test_mostra_no_maximo_10_e_diz_o_total(self):
        for i in range(12):
            self.ag(self.dias_atras(1 + i), "09:00", prof="psi", pid=1 if i % 2 else 2, status="realizado")
        bloco = self.bloco(self.psi)
        self.assertEqual(bloco.count("Registrar evolução"), 10)
        self.assertIn("12 atendimentos realizados nos últimos 30 dias sem evolução (mostrando 10)", bloco)

    def test_so_o_profissional_que_registra_evolucao_ve_o_bloco(self):
        self.ag(ONTEM, "09:00", prof="psi", pid=1, status="realizado")
        self.assertEqual(self.bloco(self.logar("recep")), "")
        self.assertEqual(self.bloco(self.logar("admin")), "")
        self.assertEqual(self.bloco(self.logar("fono")), "")

    def test_profissional_sem_especialidade_nao_ve_o_bloco_porque_nao_pode_registrar(self):
        with self.app.app_context():
            db.criar_usuario("semesp", "Sem Especialidade", HASH_TESTE, "profissional", None)
        self.ag(ONTEM, "09:00", prof="semesp", pid=1, status="realizado")
        self.assertEqual(self.bloco(self.logar("semesp")), "")

    def test_outro_profissional_registrar_nao_tira_da_lista_de_quem_nao_registrou(self):
        meu = self.ag(ONTEM, "09:00", prof="psi", pid=1, status="realizado")
        self.evolucao(self.logar("fono"), pid=1, data=ONTEM)                      # evolução avulsa de outro, sem ligar ao atendimento
        self.assertIn("aid=%d\"" % meu, self.bloco(self.psi))

    def test_funcoes_do_banco(self):
        meu = self.ag(ONTEM, "09:00", prof="psi", pid=1, status="realizado")
        with self.app.app_context():
            desde = self.dias_atras(30)
            self.assertEqual(db.contar_sem_evolucao(self.uid("psi"), desde), 1)
            self.assertEqual([a["id"] for a in db.listar_sem_evolucao(self.uid("psi"), desde)], [meu])
            self.assertEqual(db.contar_sem_evolucao(self.uid("fono"), desde), 0)


# ======================================================================
class TesteEvolucaoDoAtendimentoNaoVazaConteudo(BaseEvolucao):
    def test_so_devolve_dados_de_identificacao(self):
        a = self.ag(HOJE, "09:00", prof="psi", pid=1)
        self.evolucao(self.logar("psi"), a, objetivos="CONTEUDO-CLINICO", orientacao_familia=SEGREDO_FAMILIA)
        with self.app.app_context():
            achada = db.obter_evolucao_do_atendimento(a)
            self.assertEqual(set(achada), {"id", "paciente_id", "autor_id", "data"})
            self.assertIsNone(db.obter_evolucao_do_atendimento(9999))


# ======================================================================
class TesteMigracaoParaAVersao8(unittest.TestCase):
    """Um banco da versão 7 (passo 9) é migrado sem perder nada e com cópia de segurança."""

    def setUp(self):
        self.pasta = tempfile.mkdtemp()
        self.caminho = Path(self.pasta) / "espacoluz.db"
        with mock.patch.object(db, "VERSAO_ESQUEMA", 7):
            db.preparar_banco(str(self.caminho))
        conn = sqlite3.connect(self.caminho)
        conn.execute("INSERT INTO pacientes (nome, servico, nome_chave) VALUES ('Ana', 'ABA', 'ana')")
        conn.execute("INSERT INTO relatorios (paciente_id, data, tipo, objetivos, desempenho, observacoes) "
                     "VALUES (1, '2026-10-01', 'ABA', 'Objetivo antigo', 'Com ajuda parcial', 'Obs antiga')")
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

    def test_o_banco_de_antes_e_da_versao_7_sem_o_campo(self):
        self.assertEqual(self.consultar("PRAGMA user_version")[0][0], 7)
        self.assertNotIn("orientacao_familia", [c[1] for c in self.consultar("PRAGMA table_info(relatorios)")])

    def test_migra_preservando_as_evolucoes_antigas(self):
        db.preparar_banco(str(self.caminho))
        self.assertEqual(self.consultar("PRAGMA user_version")[0][0], db.VERSAO_ESQUEMA)
        self.assertEqual(self.consultar("SELECT objetivos, observacoes, orientacao_familia FROM relatorios"),
                         [("Objetivo antigo", "Obs antiga", None)])

    def test_faz_copia_antes_de_migrar(self):
        db.preparar_banco(str(self.caminho))
        copias = list((Path(self.pasta) / "backups").glob("antes-da-migracao-v7-para-v%d-*.db" % db.VERSAO_ESQUEMA))
        self.assertEqual(len(copias), 1)
        self.assertEqual(self.consultar("PRAGMA user_version", copias[0])[0][0], 7)


if __name__ == "__main__":
    unittest.main()
