"""Passo 12: cobranças, pagamentos (totais e parciais), estorno, cancelamento e recibo para impressão. Dados fictícios."""
import re
import shutil
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from app import auditoria, db, financeiro, permissoes
from tests.test_agenda_grade import BaseGrade
from tests.test_visual import AMANHA, HOJE, ONTEM

MES_PASSADO = (date.today().replace(day=1) - timedelta(days=5)).isoformat()


class BaseFin(BaseGrade):
    def cobranca(self, valor=15000, pid=1, aid=None, venc=None, desc="Sessão de ABA"):
        with self.app.app_context():
            return db.criar_cobranca(pid, aid, desc, valor, venc or AMANHA, "teste", "2030-01-01 10:00:00")

    def pagar(self, cid, valor=15000, forma="pix", data=None):
        with self.app.app_context():
            pgid, erro = db.registrar_pagamento(cid, valor, forma, data or HOJE, "teste", "2030-01-01 10:00:00")
        self.assertIsNone(erro)
        return pgid

    def linhas(self, sql):
        with self.app.app_context():
            return [dict(r) for r in db.conexao().execute(sql)]

    def msg(self, resposta):
        self.assertEqual(resposta.status_code, 302)
        return re.search(r"msg=([a-z_]+)", resposta.headers["Location"]).group(1)

    def liberar_financeiro(self, login="fono"):
        with self.app.app_context():
            conn = db.conexao()
            with conn:
                conn.execute("UPDATE usuarios SET acesso_financeiro = 1 WHERE usuario = ?", (login,))

    def eventos(self, evento):
        return self.linhas("SELECT * FROM registro_acessos WHERE evento = '%s' ORDER BY id" % evento)


# ======================================================================
class TesteValores(unittest.TestCase):
    def test_leitura_de_valores_validos(self):
        casos = {"150": 15000, "150,5": 15050, "150,50": 15050, "1.250,50": 125050, "R$ 150,00": 15000,
                 "1.250": 125000, "0,01": 1, " 80 ": 8000, "999.999,99": 99999999}
        for texto, esperado in casos.items():
            self.assertEqual(financeiro.ler_valor(texto), (esperado, None), texto)

    def test_leitura_recusa_o_que_e_ambiguo_ou_invalido(self):
        for texto in ("150.5", "1,234", "abc", "-5", "0", "0,00", "", None, "1.000.000,00", "12,345", "1.2", "1,"):
            valor, erro = financeiro.ler_valor(texto)
            self.assertIsNone(valor, texto)
            self.assertTrue(erro, texto)

    def test_formatar_valor(self):
        self.assertEqual(financeiro.formatar_valor(0), "R$ 0,00")
        self.assertEqual(financeiro.formatar_valor(5), "R$ 0,05")
        self.assertEqual(financeiro.formatar_valor(12550), "R$ 125,50")
        self.assertEqual(financeiro.formatar_valor(125000), "R$ 1.250,00")
        self.assertEqual(financeiro.formatar_valor(99999999), "R$ 999.999,99")

    def test_valor_para_campo_volta_a_ser_lido(self):
        for c in (1, 100, 12550, 125000):
            self.assertEqual(financeiro.ler_valor(financeiro.valor_para_campo(c)), (c, None))

    def test_por_extenso(self):
        casos = {1: "um centavo", 100: "um real", 101: "um real e um centavo", 12550: "cento e vinte e cinco reais e cinquenta centavos",
                 10000: "cem reais", 10100: "cento e um reais", 100000: "mil reais", 100100: "mil e um reais",
                 110000: "mil e cem reais", 125000: "mil duzentos e cinquenta reais", 250000: "dois mil e quinhentos reais",
                 2000000: "vinte mil reais", 15000: "cento e cinquenta reais", 2100: "vinte e um reais"}
        for centavos, texto in casos.items():
            self.assertEqual(financeiro.por_extenso(centavos), texto, centavos)

    def test_por_extenso_recusa_fora_do_limite(self):
        for c in (0, -1, financeiro.LIMITE_CENTAVOS + 1):
            with self.assertRaises(ValueError):
                financeiro.por_extenso(c)

    def test_situacao_e_a_ordem_de_prioridade(self):
        base = {"status": "ativa", "valor_centavos": 1000, "pago": 0, "vencimento": "2030-06-10"}
        self.assertEqual(financeiro.situacao(base, "2030-06-10"), "aberta")
        self.assertEqual(financeiro.situacao(base, "2030-06-11"), "vencida")
        self.assertEqual(financeiro.situacao(dict(base, pago=400), "2030-06-09"), "parcial")
        self.assertEqual(financeiro.situacao(dict(base, pago=400), "2030-06-11"), "vencida")
        self.assertEqual(financeiro.situacao(dict(base, pago=1000), "2030-06-11"), "paga")
        self.assertEqual(financeiro.situacao(dict(base, status="cancelada", pago=0), "2030-06-11"), "cancelada")
        self.assertEqual(financeiro.saldo(1000, 400), 600)


# ======================================================================
class TesteBancoProtegido(BaseFin):
    """O banco recusa o que mudaria dinheiro já lançado, mesmo se alguém mexer fora do programa."""

    def executar(self, sql, params=()):
        with self.app.app_context():
            conn = db.conexao()
            with conn:
                conn.execute(sql, params)

    def test_o_banco_novo_ja_nasce_na_versao_atual_com_as_tabelas_do_passo_12(self):
        with self.app.app_context():
            self.assertEqual(db.conexao().execute("PRAGMA user_version").fetchone()[0], db.VERSAO_ESQUEMA)
        self.assertGreaterEqual(db.VERSAO_ESQUEMA, 9)

    def test_nao_apaga_cobranca_nem_pagamento(self):
        cid = self.cobranca()
        pgid = self.pagar(cid, 1000)
        with self.assertRaises(sqlite3.DatabaseError):
            self.executar("DELETE FROM pagamentos WHERE id = ?", (pgid,))
        with self.assertRaises(sqlite3.DatabaseError):
            self.executar("DELETE FROM cobrancas WHERE id = ?", (cid,))
        self.assertEqual(self.contar("pagamentos"), 1)
        self.assertEqual(self.contar("cobrancas"), 1)

    def test_valor_e_vencimento_da_cobranca_nao_mudam(self):
        cid = self.cobranca()
        for sql in ("UPDATE cobrancas SET valor_centavos = 1 WHERE id = ?", "UPDATE cobrancas SET vencimento = '2000-01-01' WHERE id = ?",
                    "UPDATE cobrancas SET descricao = 'outra' WHERE id = ?", "UPDATE cobrancas SET paciente_id = 2 WHERE id = ?"):
            with self.assertRaises(sqlite3.DatabaseError, msg=sql):
                self.executar(sql, (cid,))

    def test_pagamento_so_pode_ser_estornado(self):
        pgid = self.pagar(self.cobranca())
        for sql in ("UPDATE pagamentos SET valor_centavos = 1 WHERE id = ?", "UPDATE pagamentos SET forma = 'dinheiro' WHERE id = ?",
                    "UPDATE pagamentos SET pago_em = '2000-01-01' WHERE id = ?", "UPDATE pagamentos SET cobranca_id = 99 WHERE id = ?"):
            with self.assertRaises(sqlite3.DatabaseError, msg=sql):
                self.executar(sql, (pgid,))

    def test_estorno_e_cancelamento_acontecem_uma_vez_so(self):
        cid = self.cobranca()
        pgid = self.pagar(cid, 1000)
        with self.app.app_context():
            self.assertTrue(db.estornar_pagamento(pgid, "duplicado", "adm", "2030-01-02 10:00:00"))
            self.assertFalse(db.estornar_pagamento(pgid, "outro", "adm", "2030-01-03 10:00:00"))
            self.assertTrue(db.cancelar_cobranca(cid, "duplicada", "adm", "2030-01-02 10:00:00"))
            self.assertFalse(db.cancelar_cobranca(cid, "outro", "adm", "2030-01-03 10:00:00"))
        with self.assertRaises(sqlite3.DatabaseError):
            self.executar("UPDATE pagamentos SET motivo_estorno = 'trocado' WHERE id = ?", (pgid,))
        with self.assertRaises(sqlite3.DatabaseError):
            self.executar("UPDATE cobrancas SET status = 'ativa' WHERE id = ?", (cid,))

    def test_valor_zero_ou_negativo_e_recusado_pelo_banco(self):
        for v in (0, -5):
            with self.assertRaises(sqlite3.DatabaseError):
                self.cobranca(valor=v)
        cid = self.cobranca()
        with self.app.app_context(), self.assertRaises(sqlite3.DatabaseError):
            conn = db.conexao()
            with conn:
                conn.execute("INSERT INTO pagamentos (cobranca_id, valor_centavos, forma, pago_em, recebido_por, criado_em) "
                             "VALUES (?, 0, 'pix', ?, 'x', 'y')", (cid, HOJE))


# ======================================================================
class TesteRegrasDoBanco(BaseFin):
    def test_pagamento_parcial_e_total(self):
        cid = self.cobranca(10000)
        with self.app.app_context():
            self.assertEqual(db.registrar_pagamento(cid, 4000, "pix", HOJE, "r", "2030-01-01 10:00:00")[1], None)
            c = db.obter_cobranca(cid)
            self.assertEqual((c["valor_centavos"], c["pago"]), (10000, 4000))
            self.assertEqual(db.registrar_pagamento(cid, 6000, "dinheiro", HOJE, "r", "2030-01-01 10:00:00")[1], None)
            self.assertEqual(db.obter_cobranca(cid)["pago"], 10000)

    def test_nao_aceita_acima_do_saldo_nem_em_cobranca_paga_ou_cancelada(self):
        cid = self.cobranca(10000)
        with self.app.app_context():
            self.assertEqual(db.registrar_pagamento(cid, 10001, "pix", HOJE, "r", "x")[1], "acima_do_saldo")
            db.registrar_pagamento(cid, 10000, "pix", HOJE, "r", "x")
            self.assertEqual(db.registrar_pagamento(cid, 1, "pix", HOJE, "r", "x")[1], "ja_paga")
            self.assertEqual(db.registrar_pagamento(999, 1, "pix", HOJE, "r", "x")[1], "cobranca_inexistente")
        cancelada = self.cobranca(5000)
        with self.app.app_context():
            db.cancelar_cobranca(cancelada, "outro", "adm", "x")
            self.assertEqual(db.registrar_pagamento(cancelada, 1, "pix", HOJE, "r", "x")[1], "cobranca_cancelada")
        self.assertEqual(self.contar("pagamentos"), 1)

    def test_estorno_devolve_o_saldo(self):
        cid = self.cobranca(10000)
        pgid = self.pagar(cid, 10000)
        with self.app.app_context():
            self.assertEqual(db.obter_cobranca(cid)["pago"], 10000)
            db.estornar_pagamento(pgid, "devolucao", "adm", "x")
            self.assertEqual(db.obter_cobranca(cid)["pago"], 0)
            self.assertIsNone(db.registrar_pagamento(cid, 10000, "pix", HOJE, "r", "x")[1])

    def test_nao_cancela_com_pagamento_ativo(self):
        cid = self.cobranca()
        pgid = self.pagar(cid, 100)
        with self.app.app_context():
            self.assertFalse(db.cancelar_cobranca(cid, "outro", "adm", "x"))
            db.estornar_pagamento(pgid, "outro", "adm", "x")
            self.assertTrue(db.cancelar_cobranca(cid, "outro", "adm", "x"))

    def test_dois_pagamentos_seguidos_nao_ultrapassam_o_valor(self):
        cid = self.cobranca(10000)
        with self.app.app_context():
            a = db.registrar_pagamento(cid, 7000, "pix", HOJE, "r", "x")
            b = db.registrar_pagamento(cid, 7000, "pix", HOJE, "r", "x")
        self.assertIsNone(a[1])
        self.assertEqual(b[1], "acima_do_saldo")

    def test_resumo_nao_conta_cancelada_e_separa_vencido(self):
        a = self.cobranca(10000, venc=ONTEM)             # vencida, nada pago
        b = self.cobranca(20000, venc=AMANHA)            # em aberto, paga em parte
        self.pagar(b, 5000)
        c = self.cobranca(30000)
        with self.app.app_context():
            db.cancelar_cobranca(c, "outro", "adm", "x")
            r = db.resumo_financeiro(HOJE, HOJE[:7])
        self.assertEqual(r["a_receber"], 10000 + 15000)
        self.assertEqual((r["vencido"], r["vencidas"]), (10000, 1))
        self.assertEqual(r["recebido_no_mes"], 5000)

    def test_recebido_no_mes_usa_a_data_do_pagamento_e_ignora_estorno(self):
        cid = self.cobranca(10000)
        self.pagar(cid, 3000, data=MES_PASSADO)
        pg = self.pagar(cid, 2000, data=HOJE)
        with self.app.app_context():
            self.assertEqual(db.resumo_financeiro(HOJE, HOJE[:7])["recebido_no_mes"], 2000)
            db.estornar_pagamento(pg, "outro", "adm", "x")
            self.assertEqual(db.resumo_financeiro(HOJE, HOJE[:7])["recebido_no_mes"], 0)

    def test_filtros_da_lista(self):
        vencida = self.cobranca(1000, venc=ONTEM)
        aberta = self.cobranca(2000, venc=AMANHA)
        paga = self.cobranca(3000)
        self.pagar(paga, 3000)
        cancelada = self.cobranca(4000)
        with self.app.app_context():
            db.cancelar_cobranca(cancelada, "outro", "adm", "x")

            def ids(situacao, **kw):
                return sorted(c["id"] for c in db.listar_cobrancas(situacao, hoje=HOJE, **kw))
            self.assertEqual(ids("abertas"), sorted([vencida, aberta]))
            self.assertEqual(ids("vencidas"), [vencida])
            self.assertEqual(ids("pagas"), [paga])
            self.assertEqual(ids("canceladas"), [cancelada])
            self.assertEqual(len(ids("todas")), 4)
            self.assertEqual(ids("todas", pid=2), [])
            self.assertEqual(db.contar_cobrancas("abertas", hoje=HOJE), 2)
            self.assertEqual(ids("todas", busca="paciente teste"), sorted([vencida, aberta, paga, cancelada]))
            self.assertEqual(ids("todas", busca="inexistente"), [])
            self.assertEqual(ids("todas", de=AMANHA, ate=AMANHA), sorted([aberta, paga, cancelada]))

    def test_busca_com_curingas_nao_vira_padrao(self):
        self.cobranca()
        with self.app.app_context():
            self.assertEqual(db.listar_cobrancas("todas", busca="%"), [])
            self.assertEqual(db.contar_cobrancas("todas", busca="_"), 0)

    def test_escopo_do_profissional(self):
        meu = self.ag(HOJE, "09:00", prof="fono")
        alheio = self.ag(HOJE, "10:00", prof="psi")
        c1, c2, c3 = self.cobranca(aid=meu), self.cobranca(aid=alheio), self.cobranca()
        with self.app.app_context():
            fono = self.uid("fono")
            self.assertEqual([c["id"] for c in db.listar_cobrancas("todas", prof_id=fono)], [c1])
            self.assertEqual(db.resumo_financeiro(HOJE, HOJE[:7], fono)["a_receber"], 15000)
            self.assertEqual(db.resumo_financeiro(HOJE, HOJE[:7])["a_receber"], 45000)
            self.assertEqual(db.obter_cobranca_do_atendimento(meu)["id"], c1)
            self.assertIsNone(db.obter_cobranca_do_atendimento(9999))
            self.assertNotIn(c2 + c3, [c1])

    def test_responsavel_financeiro_vem_primeiro(self):
        with self.app.app_context():
            conn = db.conexao()
            with conn:
                conn.execute("INSERT INTO responsaveis (paciente_id, nome, financeiro) VALUES (1, 'Mãe', 0)")
                conn.execute("INSERT INTO responsaveis (paciente_id, nome, financeiro) VALUES (1, 'Pai', 1)")
            self.assertEqual(db.obter_responsavel_financeiro(1)["nome"], "Pai")
            self.assertIsNone(db.obter_responsavel_financeiro(2))


# ======================================================================
class TesteQuemAcessa(BaseFin):
    def test_sem_login_vai_para_o_login(self):
        for url in ("/cobrancas", "/cobrancas/nova", "/cobrancas/1", "/pagamentos/1/recibo"):
            r = self.c.get(url)
            self.assertEqual(r.status_code, 302, url)
            self.assertIn("/login", r.headers["Location"])

    def test_profissional_sem_liberacao_e_barrado_em_tudo(self):
        cid = self.cobranca()
        pgid = self.pagar(cid, 100)
        fono = self.logar("fono")
        for url in ("/cobrancas", "/cobrancas/nova", "/cobrancas/%d" % cid, "/pagamentos/%d/recibo" % pgid):
            self.assertEqual(fono.get(url).status_code, 403, url)
        for url in ("/cobrancas/nova", "/cobrancas/%d/pagamento" % cid, "/cobrancas/%d/cancelar" % cid, "/pagamentos/%d/estornar" % pgid):
            self.assertEqual(self.post(url, {}, cliente=fono).status_code, 403, url)
        self.assertNotIn("Cobranças", self.html(fono, "/"))
        self.assertNotIn("aba=financeiro", self.html(fono, "/paciente/1"))

    def test_menu_aparece_para_recepcao_e_admin(self):
        for login in ("admin", "recep"):
            self.assertIn('title="Cobranças e pagamentos"', self.html(self.logar(login), "/"))

    def test_profissional_liberado_so_consulta(self):
        self.liberar_financeiro()
        meu = self.ag(HOJE, "09:00", prof="fono")
        cid = self.cobranca(aid=meu)
        pgid = self.pagar(cid, 100)
        fono = self.logar("fono")
        self.assertEqual(fono.get("/cobrancas").status_code, 200)
        self.assertEqual(fono.get("/cobrancas/%d" % cid).status_code, 200)
        self.assertEqual(fono.get("/pagamentos/%d/recibo" % pgid).status_code, 200)
        self.assertEqual(fono.get("/cobrancas/nova").status_code, 403)
        antes = (self.contar("cobrancas"), self.contar("pagamentos"))
        for url, dados in (("/cobrancas/nova", {"pid": "1", "descricao": "x", "valor": "10", "vencimento": HOJE}),
                           ("/cobrancas/%d/pagamento" % cid, {"valor": "10", "forma": "pix", "data": HOJE}),
                           ("/cobrancas/%d/cancelar" % cid, {"motivo": "outro"}),
                           ("/pagamentos/%d/estornar" % pgid, {"motivo": "outro"})):
            self.assertEqual(self.post(url, dados, cliente=fono).status_code, 403, url)
        self.assertEqual(antes, (self.contar("cobrancas"), self.contar("pagamentos")))
        html = self.html(fono, "/cobrancas/%d" % cid)
        for ausente in ("Registrar pagamento", "Cancelar cobrança", "Estornar"):
            self.assertNotIn(ausente, html)
        self.assertNotIn("Nova cobrança", self.html(fono, "/cobrancas"))

    def test_profissional_liberado_nao_ve_cobranca_de_outro_profissional(self):
        self.liberar_financeiro()
        alheio = self.ag(HOJE, "10:00", prof="psi")
        sem_atendimento = self.cobranca()
        c_alheia = self.cobranca(aid=alheio, desc="Cobranca-da-psi")
        pgid = self.pagar(c_alheia, 100)
        fono = self.logar("fono")
        for url in ("/cobrancas/%d" % c_alheia, "/cobrancas/%d" % sem_atendimento, "/pagamentos/%d/recibo" % pgid):
            self.assertEqual(fono.get(url).status_code, 403, url)
        lista = self.html(fono, "/cobrancas?situacao=todas")
        self.assertNotIn("Cobranca-da-psi", lista)
        self.assertIn("Nenhuma cobrança", lista)
        self.assertNotIn("Cobranca-da-psi", self.html(fono, "/paciente/1?aba=financeiro"))

    def test_recepcao_gerencia_mas_nao_estorna(self):
        cid = self.cobranca(10000)
        recep = self.logar("recep")
        self.assertEqual(self.msg(self.post("/cobrancas/%d/pagamento" % cid, {"valor": "100,00", "forma": "pix", "data": HOJE}, recep)), "pagamento_ok")
        with self.app.app_context():
            pgid = db.listar_pagamentos(cid)[0]["id"]
        self.assertEqual(self.post("/pagamentos/%d/estornar" % pgid, {"motivo": "outro"}, recep).status_code, 403)
        self.assertNotIn("Estornar", self.html(recep, "/cobrancas/%d" % cid))
        self.assertIsNone(self.linhas("SELECT estornado_em FROM pagamentos")[0]["estornado_em"])
        admin = self.logar("admin")
        self.assertIn("Estornar", self.html(admin, "/cobrancas/%d" % cid))
        self.assertEqual(self.msg(self.post("/pagamentos/%d/estornar" % pgid, {"motivo": "outro"}, admin)), "estornado")

    def test_acao_sem_csrf_e_recusada(self):
        cid = self.cobranca()
        admin = self.logar("admin")
        for url in ("/cobrancas/nova", "/cobrancas/%d/pagamento" % cid, "/cobrancas/%d/cancelar" % cid, "/pagamentos/1/estornar"):
            self.assertEqual(admin.post(url, data={"valor": "10", "motivo": "outro"}).status_code, 400, url)
        self.assertEqual(self.contar("pagamentos"), 0)

    def test_acesso_negado_fica_no_registro(self):
        self.logar("fono").get("/cobrancas")
        self.assertTrue(any("GET /cobrancas" in e["detalhe"] for e in self.eventos("acesso_negado")))


# ======================================================================
class TesteNovaCobranca(BaseFin):
    def setUp(self):
        super().setUp()
        self.rec = self.logar("recep")

    def criar(self, **extra):
        dados = {"pid": "1", "descricao": "Sessão de ABA", "valor": "150,00", "vencimento": AMANHA}
        dados.update(extra)
        return self.post("/cobrancas/nova", dados, self.rec)

    def test_cria_e_registra_na_auditoria_sem_dado_clinico(self):
        r = self.criar()
        self.assertEqual(self.msg(r), "cobranca_criada")
        [c] = self.linhas("SELECT * FROM cobrancas")
        self.assertEqual((c["paciente_id"], c["valor_centavos"], c["vencimento"], c["status"], c["criado_por"]),
                         (1, 15000, AMANHA, "ativa", "recep"))
        [e] = self.eventos("cobranca_criada")
        self.assertIn("R$ 150,00", e["detalhe"])
        self.assertEqual(e["paciente_id"], 1)

    def test_formulario_abre_pelo_paciente_e_pelo_atendimento(self):
        aid = self.ag(HOJE, "09:00", prof="fono", tipo="Fonoaudiologia")
        html = self.html(self.rec, "/cobrancas/nova?pid=1")
        self.assertIn("Paciente Teste", html)
        html = self.html(self.rec, "/cobrancas/nova?aid=%d" % aid)
        self.assertIn('name="aid" value="%d"' % aid, html)
        self.assertIn("Fonoaudiologia em", html)
        self.assertIn('<select id="c-pid"', self.html(self.rec, "/cobrancas/nova"))

    def test_valores_invalidos_nao_criam(self):
        for valor in ("", "abc", "0", "-10", "150.5", "1.000.000,00"):
            r = self.criar(valor=valor)
            self.assertEqual(r.status_code, 400, valor)
            self.assertIn("erro-campo", r.get_data(as_text=True))
        self.assertEqual(self.contar("cobrancas"), 0)

    def test_outros_campos_invalidos(self):
        for extra in ({"descricao": "   "}, {"vencimento": "31/12/2030"}, {"vencimento": ""}, {"vencimento": "1900-01-01"},
                      {"pid": ""}, {"pid": "999"}, {"pid": "abc"}):
            self.assertEqual(self.criar(**extra).status_code, 400, extra)
        self.assertEqual(self.contar("cobrancas"), 0)

    def test_paciente_arquivado_nao_recebe_cobranca(self):
        with self.app.app_context():
            conn = db.conexao()
            with conn:
                conn.execute("UPDATE pacientes SET ativo = 0 WHERE id = 1")
        self.assertEqual(self.criar().status_code, 400)
        self.assertEqual(self.contar("cobrancas"), 0)

    def test_descricao_longa_e_cortada_no_limite(self):
        self.criar(descricao="x" * 500)
        [c] = self.linhas("SELECT descricao FROM cobrancas")
        self.assertEqual(len(c["descricao"]), financeiro.LIMITE_DESCRICAO)

    def test_uma_cobranca_ativa_por_atendimento(self):
        aid = self.ag(HOJE, "09:00", prof="fono")
        self.assertEqual(self.msg(self.criar(aid=str(aid))), "cobranca_criada")
        self.assertEqual(self.criar(aid=str(aid)).status_code, 400)
        self.assertEqual(self.contar("cobrancas"), 1)
        # cancelada, libera de novo
        cid = self.linhas("SELECT id FROM cobrancas")[0]["id"]
        self.post("/cobrancas/%d/cancelar" % cid, {"motivo": "lancamento_errado"}, self.rec)
        self.assertEqual(self.msg(self.criar(aid=str(aid))), "cobranca_criada")
        self.assertEqual(self.contar("cobrancas"), 2)

    def test_atendimento_cancelado_ou_de_outro_paciente_nao_vira_cobranca(self):
        cancelado = self.ag(HOJE, "09:00", status="cancelado")
        de_outro = self.ag(HOJE, "10:00", pid=2)
        self.assertEqual(self.criar(aid=str(cancelado)).status_code, 400)
        self.assertEqual(self.criar(aid=str(de_outro)).status_code, 400)
        self.assertEqual(self.criar(aid="999").status_code, 400)
        self.assertEqual(self.contar("cobrancas"), 0)
        self.assertEqual(self.rec.get("/cobrancas/nova?aid=%d" % cancelado).status_code, 302)

    def test_cobrar_atendimento_que_faltou_e_permitido(self):
        faltou = self.ag(ONTEM, "09:00", status="faltou")
        self.assertEqual(self.msg(self.criar(aid=str(faltou))), "cobranca_criada")


# ======================================================================
class TesteFluxoDePagamento(BaseFin):
    def setUp(self):
        super().setUp()
        self.rec = self.logar("recep")
        self.cid = self.cobranca(10000)

    def pagar_tela(self, **extra):
        dados = {"valor": "100,00", "forma": "pix", "data": HOJE}
        dados.update(extra)
        return self.post("/cobrancas/%d/pagamento" % self.cid, dados, self.rec)

    def test_pagamento_total(self):
        self.assertEqual(self.msg(self.pagar_tela()), "pagamento_ok")
        [p] = self.linhas("SELECT * FROM pagamentos")
        self.assertEqual((p["valor_centavos"], p["forma"], p["pago_em"], p["recebido_por"]), (10000, "pix", HOJE, "recep"))
        self.assertIn("Paga", self.html(self.rec, "/cobrancas/%d" % self.cid))
        self.assertNotIn("Registrar pagamento", self.html(self.rec, "/cobrancas/%d" % self.cid))

    def test_pagamento_parcial_deixa_saldo_e_o_formulario_sugere_o_saldo(self):
        self.pagar_tela(valor="25,50")
        html = self.html(self.rec, "/cobrancas/%d" % self.cid)
        self.assertIn("Pago em parte", html)
        self.assertIn('value="74,50"', html)
        self.assertIn("R$ 74,50", html)

    def test_valor_acima_do_saldo_e_recusado(self):
        self.assertEqual(self.msg(self.pagar_tela(valor="100,01")), "pg_acima")
        self.assertEqual(self.contar("pagamentos"), 0)

    def test_entradas_invalidas(self):
        for extra in ({"valor": "abc"}, {"valor": "0"}, {"forma": "cheque"}, {"forma": ""}, {"data": AMANHA}, {"data": "ontem"}, {"data": ""}):
            self.assertEqual(self.msg(self.pagar_tela(**extra)), "pg_invalido", extra)
        self.assertEqual(self.contar("pagamentos"), 0)

    def test_nao_paga_cobranca_ja_paga_nem_cancelada(self):
        self.pagar_tela()
        self.assertEqual(self.msg(self.pagar_tela(valor="1,00")), "pg_ja_paga")
        outra = self.cobranca(500)
        self.post("/cobrancas/%d/cancelar" % outra, {"motivo": "outro"}, self.rec)
        r = self.post("/cobrancas/%d/pagamento" % outra, {"valor": "1,00", "forma": "pix", "data": HOJE}, self.rec)
        self.assertEqual(self.msg(r), "pg_cancelada")
        self.assertEqual(self.contar("pagamentos"), 1)

    def test_cobranca_inexistente_volta_para_a_lista(self):
        r = self.post("/cobrancas/999/pagamento", {"valor": "1", "forma": "pix", "data": HOJE}, self.rec)
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/cobrancas"))
        self.assertEqual(self.rec.get("/cobrancas/999").status_code, 302)

    def test_auditoria_do_pagamento(self):
        self.pagar_tela(valor="40,00", forma="dinheiro")
        [e] = self.eventos("pagamento_registrado")
        self.assertIn("cobranca %d" % self.cid, e["detalhe"])
        self.assertIn("R$ 40,00", e["detalhe"])
        self.assertIn("Dinheiro", e["detalhe"])
        self.assertEqual(e["usuario"], "recep")

    def test_cancelamento_exige_motivo_valido_e_nenhum_pagamento(self):
        self.assertEqual(self.msg(self.post("/cobrancas/%d/cancelar" % self.cid, {"motivo": "qualquer"}, self.rec)), "cancelamento_invalido")
        self.pagar_tela(valor="10,00")
        self.assertEqual(self.msg(self.post("/cobrancas/%d/cancelar" % self.cid, {"motivo": "outro"}, self.rec)), "tem_pagamento")
        self.assertEqual(self.linhas("SELECT status FROM cobrancas")[0]["status"], "ativa")

    def test_cancelamento_funciona_e_deixa_rastro(self):
        self.assertEqual(self.msg(self.post("/cobrancas/%d/cancelar" % self.cid, {"motivo": "desistencia"}, self.rec)), "cancelada")
        [c] = self.linhas("SELECT * FROM cobrancas")
        self.assertEqual((c["status"], c["cancelada_por"], c["motivo_cancelamento"]), ("cancelada", "recep", "desistencia"))
        [e] = self.eventos("cobranca_cancelada")
        self.assertIn("Desistência", e["detalhe"])
        self.assertIn("Cancelada", self.html(self.rec, "/cobrancas/%d" % self.cid))
        # cancelar de novo não muda nada
        self.assertEqual(self.msg(self.post("/cobrancas/%d/cancelar" % self.cid, {"motivo": "outro"}, self.rec)), "pg_cancelada")
        self.assertEqual(len(self.eventos("cobranca_cancelada")), 1)

    def test_estorno_pelo_admin_reabre_o_saldo(self):
        self.pagar_tela()
        admin = self.logar("admin")
        pgid = self.linhas("SELECT id FROM pagamentos")[0]["id"]
        self.assertEqual(self.msg(self.post("/pagamentos/%d/estornar" % pgid, {"motivo": "devolucao"}, admin)), "estornado")
        [p] = self.linhas("SELECT * FROM pagamentos")
        self.assertEqual((p["estornado_por"], p["motivo_estorno"]), ("admin", "devolucao"))
        html = self.html(admin, "/cobrancas/%d" % self.cid)
        self.assertIn("Estornado", html)
        self.assertIn("Registrar pagamento", html)
        [e] = self.eventos("pagamento_estornado")
        self.assertIn("Devolução", e["detalhe"])
        self.assertEqual(self.msg(self.post("/pagamentos/%d/estornar" % pgid, {"motivo": "outro"}, admin)), "estorno_nao_feito")
        self.assertEqual(self.msg(self.post("/pagamentos/%d/estornar" % pgid, {"motivo": "xx"}, admin)), "estorno_invalido")

    def test_estornar_pagamento_inexistente(self):
        r = self.post("/pagamentos/999/estornar", {"motivo": "outro"}, self.logar("admin"))
        self.assertEqual(r.status_code, 302)

    def test_abrir_a_cobranca_fica_no_registro(self):
        self.html(self.rec, "/cobrancas/%d" % self.cid)
        [e] = self.eventos("cobranca_aberta")
        self.assertEqual((e["detalhe"], e["paciente_id"]), ("cobranca %d" % self.cid, 1))


# ======================================================================
class TesteRecibo(BaseFin):
    def setUp(self):
        super().setUp()
        self.admin = self.logar("admin")
        with self.app.app_context():
            db.salvar_config("clinica_nome", "Clínica de Teste")
            db.salvar_config("clinica_documento", "00.000.000/0001-00")
            db.salvar_config("clinica_endereco", "Rua Fictícia, 10 - Taubaté")
        self.cid = self.cobranca(125000, desc="Pacote de sessões")
        self.pg = self.pagar(self.cid, 125000, forma="pix")

    def recibo(self, cliente=None, pg=None):
        return self.html(cliente or self.admin, "/pagamentos/%d/recibo" % (pg or self.pg))

    def test_traz_valor_extenso_forma_data_e_clinica(self):
        html = self.recibo()
        for esperado in ("Recibo nº %d" % self.pg, "R$ 1.250,00", "mil duzentos e cinquenta reais", "Pix", "Pacote de sessões",
                         "Paciente Teste", "Clínica de Teste", "00.000.000/0001-00", "Rua Fictícia, 10", "Quitada"):
            self.assertIn(esperado, html)
        self.assertIn("data-imprimir", html)
        self.assertNotIn("ª via", html)

    def test_pagamento_parcial_mostra_o_saldo_restante(self):
        cid = self.cobranca(10000)
        pg = self.pagar(cid, 4000)
        html = self.recibo(pg=pg)
        self.assertIn("Saldo restante: R$ 60,00", html)
        self.assertNotIn("Quitada", html)

    def test_pagador_e_o_responsavel_financeiro_com_cpf(self):
        with self.app.app_context():
            conn = db.conexao()
            with conn:
                conn.execute("INSERT INTO responsaveis (paciente_id, nome, cpf, financeiro) VALUES (1, 'Mãe Fictícia', '52998224725', 0)")
                conn.execute("INSERT INTO responsaveis (paciente_id, nome, cpf, financeiro) VALUES (1, 'Pai Fictício', '11144477735', 1)")
        html = self.recibo()
        self.assertIn("Pai Fictício", html)
        self.assertNotIn("Mãe Fictícia", html)
        self.assertRegex(html, r"CPF 111\.?444\.?777-?35")

    def test_sem_responsavel_o_pagador_e_o_paciente(self):
        self.assertIn("Recebemos de <strong>Paciente Teste</strong>", self.recibo())

    def test_cpf_so_aparece_para_quem_pode_ver_cpf_de_responsavel(self):
        with self.app.app_context():
            conn = db.conexao()
            with conn:
                conn.execute("INSERT INTO responsaveis (paciente_id, nome, cpf, financeiro) VALUES (1, 'Pai Fictício', '11144477735', 1)")
        self.liberar_financeiro()
        with self.app.app_context():
            u = db.obter_usuario("fono")
            visivel = permissoes.filtrar_responsaveis(u, db.listar_responsaveis(1))
        cpf_visivel = any(r.get("cpf") for r in visivel)
        # o recibo segue exatamente a regra do cadastro
        aid = self.ag(HOJE, "09:00", prof="fono")
        cid = self.cobranca(1000, aid=aid)
        pg = self.pagar(cid, 1000)
        html = self.recibo(self.logar("fono"), pg)
        self.assertEqual("CPF 111" in html or "CPF 11144477735" in html, cpf_visivel)
        self.assertIn("111", self.recibo())          # o administrador vê

    def test_segunda_via_depois_da_primeira_abertura(self):
        self.assertNotIn("ª via", self.recibo())
        self.assertIn("2ª via", self.recibo())
        self.assertIn("3ª via", self.recibo())
        outro = self.pagar(self.cobranca(2000), 2000)
        self.assertNotIn("ª via", self.recibo(pg=outro))
        self.assertEqual(len(self.eventos("recibo_aberto")), 4)

    def test_via_nao_confunde_pagamento_1_com_10(self):
        with self.app.app_context():
            self.assertEqual(db.contar_vias_do_recibo(1), 0)
            db.registrar_acesso("x", "recibo_aberto", "pagamento 10, cobranca 3", 1)
            db.registrar_acesso("x", "recibo_aberto", "pagamento 1, cobranca 3", 1)
            self.assertEqual(db.contar_vias_do_recibo(1), 1)
            self.assertEqual(db.contar_vias_do_recibo(10), 1)

    def test_recibo_estornado_sai_marcado_como_cancelado(self):
        with self.app.app_context():
            db.estornar_pagamento(self.pg, "outro", "admin", "2030-01-05 10:00:00")
        html = self.recibo()
        self.assertIn("RECIBO CANCELADO", html)
        self.assertIn("faixa-cancelado", html)

    def test_aviso_quando_faltam_cnpj_e_endereco(self):
        self.assertNotIn("ainda não foi preenchido", self.recibo())
        with self.app.app_context():
            db.salvar_config("clinica_documento", "")
        html = self.recibo()
        self.assertIn("ainda não foi preenchido", html)
        self.assertIn("Preencher agora", html)
        self.assertNotIn("Preencher agora", self.recibo(self.logar("recep")))

    def test_recibo_nao_traz_dado_clinico_nem_tem_texto_fiscal(self):
        with self.app.app_context():
            conn = db.conexao()
            with conn:
                conn.execute("UPDATE pacientes SET cid = 'F84.0' WHERE id = 1")
        html = self.recibo()
        self.assertNotIn("F84", html)
        self.assertNotIn("nota fiscal eletrônica", html.lower())

    def test_recibo_inexistente_volta_para_a_lista(self):
        self.assertEqual(self.admin.get("/pagamentos/999/recibo").status_code, 302)

    def test_abrir_o_recibo_fica_no_registro(self):
        self.recibo()
        [e] = self.eventos("recibo_aberto")
        self.assertEqual(e["detalhe"], "pagamento %d, cobranca %d" % (self.pg, self.cid))
        self.assertEqual(e["paciente_id"], 1)

    def test_nao_ha_pdf_nem_arquivo_guardado(self):
        self.recibo()
        pasta = Path(self.pasta)
        self.assertEqual([p for p in pasta.rglob("*") if p.suffix.lower() in (".pdf", ".html")], [])


# ======================================================================
class TesteTelas(BaseFin):
    def test_lista_mostra_resumo_filtros_e_situacoes(self):
        self.cobranca(10000, venc=ONTEM, desc="Vencida-A")
        self.cobranca(20000, venc=AMANHA, desc="Aberta-B")
        paga = self.cobranca(3000, desc="Paga-C")
        self.pagar(paga, 3000)
        rec = self.logar("recep")
        html = self.html(rec, "/cobrancas")
        for esperado in ("Vencida-A", "Aberta-B", "A receber", "R$ 300,00", "Vencido", "Recebido neste mês", "Nova cobrança"):
            self.assertIn(esperado, html)
        self.assertNotIn("Paga-C", html)
        self.assertIn("Paga-C", self.html(rec, "/cobrancas?situacao=pagas"))
        self.assertIn("Vencida-A", self.html(rec, "/cobrancas?situacao=vencidas"))
        self.assertNotIn("Aberta-B", self.html(rec, "/cobrancas?situacao=vencidas"))
        self.assertIn("Aberta-B", self.html(rec, "/cobrancas?situacao=banana"))      # filtro inválido volta ao padrão

    def test_lista_vazia(self):
        self.assertIn("Nenhuma cobrança em aberto", self.html(self.logar("recep"), "/cobrancas"))

    def test_busca_por_paciente_e_datas(self):
        self.cobranca(1000, desc="Do-primeiro")
        self.cobranca(2000, pid=2, desc="Do-segundo")
        rec = self.logar("recep")
        html = self.html(rec, "/cobrancas?q=segundo")
        self.assertIn("Do-segundo", html)
        self.assertNotIn("Do-primeiro", html)
        self.assertNotIn("Do-segundo", self.html(rec, "/cobrancas?de=2000-01-01&ate=2000-01-02"))
        self.assertIn("Do-segundo", self.html(rec, "/cobrancas?de=lixo&ate=lixo"))   # data inválida é ignorada

    def test_paginacao(self):
        for i in range(55):
            self.cobranca(100 + i, desc="Item-%02d" % i)
        rec = self.logar("recep")
        p1 = self.html(rec, "/cobrancas")
        self.assertIn("Página 1 de 2", p1)
        self.assertIn("Próxima", p1)
        p2 = self.html(rec, "/cobrancas?pagina=2")
        self.assertIn("Anterior", p2)
        self.assertEqual(len(re.findall(r"Item-\d\d", p1)) + len(re.findall(r"Item-\d\d", p2)), 55)
        self.assertIn("Página 2 de 2", self.html(rec, "/cobrancas?pagina=99"))
        self.assertIn("Página 1 de 2", self.html(rec, "/cobrancas?pagina=abc"))

    def test_ficha_tem_aba_financeiro(self):
        self.cobranca(7000, desc="Cobranca-da-ficha")
        self.cobranca(8000, pid=2, desc="Cobranca-do-outro")
        rec = self.logar("recep")
        html = self.html(rec, "/paciente/1?aba=financeiro")
        self.assertIn("Cobranca-da-ficha", html)
        self.assertNotIn("Cobranca-do-outro", html)
        self.assertIn("Nova cobrança", html)
        self.assertIn("aba=financeiro", self.html(rec, "/paciente/1"))

    def test_atendimento_mostra_cobranca_ou_botao_para_criar(self):
        aid = self.ag(HOJE, "09:00", prof="fono")
        rec = self.logar("recep")
        html = self.html(rec, "/agenda/%d" % aid)
        self.assertIn("Criar cobrança", html)
        self.cobranca(9000, aid=aid)
        html = self.html(rec, "/agenda/%d" % aid)
        self.assertIn("Abrir cobrança", html)
        self.assertIn("R$ 90,00", html)
        self.assertNotIn("Criar cobrança", html)
        self.assertNotIn("Cobrança", self.html(self.logar("fono"), "/agenda/%d" % aid).replace("Cobranças", ""))

    def test_atendimento_cancelado_nao_oferece_cobranca(self):
        aid = self.ag(HOJE, "09:00", status="cancelado")
        self.assertNotIn("Criar cobrança", self.html(self.logar("recep"), "/agenda/%d" % aid))

    def test_inicio_avisa_de_cobrancas_vencidas_so_para_quem_ve_financeiro(self):
        propria = self.ag(ONTEM, "09:00", prof="fono", status="realizado")
        self.cobranca(10000, venc=ONTEM)                       # sem atendimento: só quem vê tudo enxerga
        self.cobranca(5000, venc=ONTEM, aid=propria)
        self.assertIn("2 cobranças vencidas", self.html(self.logar("recep"), "/"))
        self.assertNotIn("cobrança vencida", self.html(self.logar("fono"), "/"))        # sem liberação, nada
        self.assertNotIn("cobranças vencidas", self.html(self.logar("fono"), "/"))
        self.liberar_financeiro()
        html = self.html(self.logar("fono"), "/")
        self.assertIn("1 cobrança vencida", html)                                        # liberado: só a própria
        self.assertIn("R$ 50,00", html)

    def test_inicio_sem_vencidas_nao_mostra_aviso(self):
        self.cobranca(10000, venc=AMANHA)
        self.assertNotIn("cobrança vencida", self.html(self.logar("recep"), "/"))

    def test_dados_da_clinica_para_o_recibo_sao_salvos_pelo_admin(self):
        admin = self.logar("admin")
        self.post("/admin/termo/clinica", {"clinica_nome": "Espaço Luz", "clinica_documento": "12.345.678/0001-90",
                                           "clinica_endereco": "Rua A, 1"}, admin)
        with self.app.app_context():
            self.assertEqual(db.obter_config("clinica_documento"), "12.345.678/0001-90")
            self.assertEqual(db.obter_config("clinica_endereco"), "Rua A, 1")
        html = self.html(admin, "/admin/termo")
        self.assertIn("12.345.678/0001-90", html)
        self.assertIn("Rua A, 1", html)

    def test_html_do_nome_do_paciente_e_escapado(self):
        with self.app.app_context():
            db.inserir_paciente("<script>alert(1)</script>", 5, "ABA")
            pid = db.conexao().execute("SELECT MAX(id) FROM pacientes").fetchone()[0]
        cid = self.cobranca(1000, pid=pid, desc="<b>negrito</b>")
        pgid = self.pagar(cid, 1000)
        admin = self.logar("admin")
        for url in ("/cobrancas?situacao=todas", "/cobrancas/%d" % cid, "/pagamentos/%d/recibo" % pgid):
            html = self.html(admin, url)
            self.assertNotIn("<script>alert(1)", html, url)
            self.assertNotIn("<b>negrito</b>", html, url)


# ======================================================================
class TesteAuditoriaDoFinanceiro(BaseFin):
    def test_rotulos_e_categoria(self):
        self.assertEqual(auditoria.rotulo("cobranca_criada"), "Criou uma cobrança")
        self.assertEqual(auditoria.rotulo("pagamento_registrado"), "Registrou um pagamento")
        self.assertEqual(auditoria.rotulo("recibo_aberto"), "Abriu um recibo para impressão")
        self.assertIn("financeiro", auditoria.CATEGORIAS)
        for evento in ("cobranca_cancelada", "pagamento_estornado"):
            self.assertTrue(auditoria.EVENTOS[evento][2], evento)          # pedem atenção
        for evento in ("cobranca_criada", "cobranca_aberta", "pagamento_registrado", "recibo_aberto"):
            self.assertFalse(auditoria.EVENTOS[evento][2], evento)

    def test_filtro_da_tela_de_acessos_por_categoria(self):
        cid = self.cobranca()
        admin = self.logar("admin")
        self.post("/cobrancas/%d/cancelar" % cid, {"motivo": "outro"}, admin)
        html = self.html(admin, "/admin/acessos?grupo=financeiro")
        self.assertIn("Cancelou uma cobrança", html)
        self.assertIn("Cobranças e pagamentos", html)

    def test_cadeia_de_selos_continua_integra(self):
        cid = self.cobranca(10000)
        admin = self.logar("admin")
        self.post("/cobrancas/%d/pagamento" % cid, {"valor": "50,00", "forma": "pix", "data": HOJE}, admin)
        self.html(admin, "/cobrancas/%d" % cid)
        self.assertIn("Registro íntegro", self.html(admin, "/admin/acessos"))

    def test_o_registro_nao_guarda_o_nome_do_paciente_nem_a_descricao(self):
        cid = self.cobranca(10000, desc="Descricao-SECRETA")
        admin = self.logar("admin")
        self.post("/cobrancas/%d/pagamento" % cid, {"valor": "50,00", "forma": "pix", "data": HOJE}, admin)
        tudo = " ".join((e["detalhe"] or "") for e in self.linhas("SELECT detalhe FROM registro_acessos"))
        self.assertNotIn("SECRETA", tudo)
        self.assertNotIn("Paciente Teste", tudo)


# ======================================================================
class TesteMigracaoParaAVersao9(unittest.TestCase):
    """Um banco da versão 8 (passo 10) é migrado sem perder nada e com cópia de segurança."""

    def setUp(self):
        self.pasta = tempfile.mkdtemp()
        self.caminho = Path(self.pasta) / "espacoluz.db"
        with mock.patch.object(db, "VERSAO_ESQUEMA", 8):
            db.preparar_banco(str(self.caminho))
        conn = sqlite3.connect(self.caminho)
        conn.execute("INSERT INTO pacientes (nome, servico, nome_chave) VALUES ('Ana', 'ABA', 'ana')")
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

    def test_o_banco_de_antes_nao_tem_as_tabelas(self):
        self.assertEqual(self.consultar("PRAGMA user_version")[0][0], 8)
        self.assertEqual(self.consultar("SELECT name FROM sqlite_master WHERE name IN ('cobrancas', 'pagamentos')"), [])

    def test_migra_criando_as_tabelas_e_preservando_os_pacientes(self):
        db.preparar_banco(str(self.caminho))
        self.assertEqual(self.consultar("PRAGMA user_version")[0][0], db.VERSAO_ESQUEMA)
        self.assertEqual(self.consultar("SELECT nome FROM pacientes"), [("Ana",)])
        nomes = {r[0] for r in self.consultar("SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertTrue({"cobrancas", "pagamentos"} <= nomes)
        gatilhos = {r[0] for r in self.consultar("SELECT name FROM sqlite_master WHERE type = 'trigger'")}
        self.assertTrue({"cobrancas_nao_apaga", "pagamentos_nao_apaga", "cobrancas_so_cancela", "pagamentos_so_estorna"} <= gatilhos)

    def test_faz_copia_antes_de_migrar(self):
        db.preparar_banco(str(self.caminho))
        copias = list((Path(self.pasta) / "backups").glob("antes-da-migracao-v8-para-v%d-*.db" % db.VERSAO_ESQUEMA))
        self.assertEqual(len(copias), 1)
        self.assertEqual(self.consultar("PRAGMA user_version", copias[0])[0][0], 8)

    def test_migrar_duas_vezes_nao_estraga_nada(self):
        db.preparar_banco(str(self.caminho))
        db.preparar_banco(str(self.caminho))
        self.assertEqual(self.consultar("PRAGMA user_version")[0][0], db.VERSAO_ESQUEMA)
        self.assertEqual(len(list((Path(self.pasta) / "backups").glob("antes-da-migracao-*.db"))), 1)


if __name__ == "__main__":
    unittest.main()
