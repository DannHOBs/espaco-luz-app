"""Passo 18: fechamento do mês, horários livres, "para retomar", lista de espera e modo de esconder nomes."""
import re
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from app import calendario as cal
from app import contatos, db, fechamento
from tests.test_app import BaseTeste

HOJE = date.today()
MES_PASSADO = HOJE.replace(day=1) - timedelta(days=1)
MES = MES_PASSADO.isoformat()[:7]


class Base18(BaseTeste):
    def sessao(self, dia, status="realizado", prof="psi", pid=1, mes=MES, hora="09:00"):
        prof_id = self.uid(prof)
        with self.app.app_context():
            aid = db.criar_agendamento(pid, "%s-%02d" % (mes, dia), hora, "ABA", prof_id)
            if status != "agendado":
                db.mudar_status(aid, status)
        return aid

    def valor(self, centavos=18000, pid=1):
        with self.app.app_context():
            db.definir_valor_sessao(pid, centavos)

    def contas(self, pid=None):
        with self.app.app_context():
            return fechamento.agrupar(db.listar_sessoes_do_mes(MES, None, pid))

    def fechar(self, c, **extra):
        d = {"mes": MES, "vencimento": HOJE.isoformat()}
        d.update(extra)
        return self.post("/fechamento/fechar", d, cliente=c)

    def eventos(self, evento):
        with self.app.app_context():
            return db.buscar_acessos(eventos=[evento])[0]


class TesteFechamento(Base18):
    def test_so_as_realizadas_viram_cobranca_e_fechar_de_novo_nao_duplica(self):
        self.valor()
        for dia, st in ((3, "realizado"), (10, "realizado"), (17, "faltou"), (18, "cancelado"), (24, "agendado")):
            self.sessao(dia, st)
        c = self.logar("recep")
        self.assertIn("msg=fechado", self.fechar(c).headers["Location"])
        self.assertEqual(self.contar("cobrancas"), 2)
        conta = self.contas()[0]
        self.assertEqual((conta["realizadas"], conta["faltas"], conta["saldo"], conta["situacao"]), (2, 1, 36000, "a_receber"))
        self.assertIn("msg=nada", self.fechar(c).headers["Location"])
        self.assertEqual(self.contar("cobrancas"), 2)
        self.assertEqual(len(self.eventos("cobranca_criada")), 2)

    def test_falta_so_entra_se_a_pessoa_marcar(self):
        self.valor()
        self.sessao(3)
        self.sessao(10, "faltou")
        self.fechar(self.logar("admin"), faltas="1")
        self.assertEqual(self.contas()[0]["cobrado"], 36000)

    def test_sem_valor_ou_de_convenio_nao_fecha(self):
        self.sessao(3)
        c = self.logar("recep")
        self.fechar(c)
        self.assertEqual(self.contar("cobrancas"), 0)
        self.assertEqual(self.contas()[0]["situacao"], "sem_valor")
        self.valor()
        with self.app.app_context():
            conn = db.conexao()
            with conn:
                conn.execute("UPDATE pacientes SET forma_pagamento = 'convenio'")
        self.fechar(c)
        self.assertEqual(self.contar("cobrancas"), 0)
        self.assertEqual(self.contas()[0]["situacao"], "convenio")

    def test_mudar_o_valor_nao_mexe_no_que_ja_foi_fechado(self):
        self.valor()
        self.sessao(3)
        c = self.logar("recep")
        self.fechar(c)
        self.assertIn("valor_ok", self.post("/fechamento/valor", {"mes": MES, "pid": "1", "valor": "200,00"}, cliente=c).headers["Location"])
        self.sessao(10)
        conta = self.contas()[0]
        self.assertEqual((conta["cobrado"], conta["a_fechar"], conta["total"], conta["situacao"]), (18000, 20000, 38000, "a_fechar"))
        self.assertIn("R$ 180,00 -> R$ 200,00", self.eventos("valor_sessao_alterado")[0]["detalhe"])
        for ruim in ("", "abc", "0", "150.5", "-3"):
            self.assertIn("valor_invalido", self.post("/fechamento/valor", {"mes": MES, "pid": "1", "valor": ruim}, cliente=c).headers["Location"])

    def test_receber_quita_tudo_uma_vez_so(self):
        self.valor()
        self.sessao(3)
        self.sessao(10)
        c = self.logar("recep")
        self.fechar(c)
        d = {"mes": MES, "pid": "1", "esperado": "36000", "forma": "pix", "data": HOJE.isoformat()}
        self.assertIn("msg=recebido", self.post("/fechamento/receber", d, cliente=c).headers["Location"])
        self.assertEqual(self.contas()[0]["situacao"], "recebido")
        self.assertIn("msg=mudou", self.post("/fechamento/receber", d, cliente=c).headers["Location"])
        self.assertEqual(self.contar("pagamentos"), 2)
        self.assertEqual(len(self.eventos("pagamento_registrado")), 2)

    def test_saldo_diferente_do_que_estava_na_tela_nao_grava_nada(self):
        self.valor()
        self.sessao(3)
        self.sessao(10)
        c = self.logar("recep")
        self.fechar(c)
        with self.app.app_context():
            db.registrar_pagamento(1, 5000, "pix", HOJE.isoformat(), "recep", "agora")
        d = {"mes": MES, "pid": "1", "esperado": "36000", "forma": "pix", "data": HOJE.isoformat()}
        self.assertIn("msg=mudou", self.post("/fechamento/receber", d, cliente=c).headers["Location"])
        self.assertEqual(self.contar("pagamentos"), 1)
        for ruim in ({"forma": "fiado"}, {"data": (HOJE + timedelta(days=1)).isoformat()}, {"esperado": "x"}):
            self.assertIn("pg_invalido", self.post("/fechamento/receber", dict(d, **ruim), cliente=c).headers["Location"])

    def test_quem_pode(self):
        self.valor()
        self.sessao(3)
        self.assertEqual(self.logar("psi").get("/fechamento").status_code, 403)
        with self.app.app_context():
            conn = db.conexao()
            with conn:
                conn.execute("UPDATE usuarios SET acesso_financeiro = 1 WHERE usuario IN ('psi', 'fono')")
        psi, fono = self.logar("psi"), self.logar("fono")
        self.assertIn("conta-mes", self.html(psi, "/fechamento?mes=" + MES))
        self.assertNotIn("conta-mes", self.html(fono, "/fechamento?mes=" + MES))      # só as sessões dele
        self.assertNotIn("Fechar contas", self.html(psi, "/fechamento?mes=" + MES))
        for url in ("fechar", "receber", "valor", "pix"):
            self.assertEqual(self.post("/fechamento/" + url, {"mes": MES, "pid": "1"}, cliente=psi).status_code, 403, url)
        self.assertEqual(self.post("/fechamento/pix", {"pix": "golpe"}, cliente=self.logar("recep")).status_code, 403)
        self.assertEqual(self.contar("cobrancas"), 0)
        self.assertEqual(self.logar("admin").post("/fechamento/fechar", data={"mes": MES}).status_code, 400)

    def test_mensagem_leva_pix_e_so_o_primeiro_nome(self):
        self.valor()
        self.sessao(3)
        self.sessao(10)
        admin = self.logar("admin")
        self.post("/fechamento/pix", {"mes": MES, "pix": "clinica@exemplo.com"}, cliente=admin)
        self.fechar(admin)
        html = self.html(admin, "/fechamento?mes=" + MES)
        texto = re.search(r"<textarea[^>]*>([^<]+)</textarea>", html).group(1)
        self.assertIn("2 sessões (dias 3 e 10), total de R$ 360,00. A chave Pix é clinica@exemplo.com.", texto)
        self.assertNotIn("ABA", texto)
        self.assertNotIn("clinica@exemplo.com", str(self.eventos("pix_alterado")))

    def test_ler_mes(self):
        h = date(2026, 12, 27)
        self.assertEqual(fechamento.ler_mes("2026-11", h), "2026-11")
        for ruim in (None, "", "2026-13", "2027-01", "1999-12", "abcd-ef", "2026-1", "2026-11-01"):
            self.assertEqual(fechamento.ler_mes(ruim, h), "2026-12", ruim)
        self.assertEqual(self.logar("admin").get("/fechamento?mes=x'--").status_code, 200)


class TesteHorariosLivres(Base18):
    def test_calculo(self):
        h = lambda *x: [cal.minutos(i) for i in x]
        faixas = [(480, 720), (780, 1020)]
        self.assertEqual(cal.horarios_livres(faixas, []), h("08:00", "09:00", "10:00", "11:00", "13:00", "14:00", "15:00", "16:00"))
        self.assertEqual(cal.horarios_livres([(480, 720)], [(570, 615)]), h("08:00", "10:15"))
        self.assertEqual(cal.horarios_livres([(480, 720)], [], a_partir_de=cal.minutos("09:30")), h("10:00", "11:00"))
        self.assertEqual(cal.horarios_livres([], []), [])

    def test_na_agenda_a_busca_nao_libera_horario_ocupado(self):
        segunda = HOJE + timedelta(days=7 - HOJE.weekday())
        with self.app.app_context():
            db.salvar_disponibilidade(self.uid("psi"), [(0, "08:00", "11:00")])
            db.criar_agendamento(1, segunda.isoformat(), "09:00", "ABA", db.obter_usuario("psi")["id"])
        c = self.logar("psi")
        for extra in ("", "&q=ninguem", "&filtrado=1&status=faltou"):
            html = self.html(c, "/agenda?ref=%s%s" % (segunda.isoformat(), extra))
            self.assertEqual(re.findall(r'data-livre="([\d:]+)"', html), ["08:00", "10:00"], extra)
        self.assertIn("Segunda, dia %d: 8h e 10h" % segunda.day, html)
        self.assertIn("De qual profissional?", self.html(self.logar("recep"), "/agenda"))


class TesteRetomar(Base18):
    def test_aparece_so_para_quem_escreveu(self):
        for prof in ("psi", "fono"):
            self.sessao(HOJE.day, "agendado", prof, mes=HOJE.isoformat()[:7], hora="09:00" if prof == "psi" else "10:00")
        self.relatorio(self.logar("psi"), retomar="TREINAR-PEDIDO")
        self.assertIn("TREINAR-PEDIDO", self.html(self.logar("psi"), "/"))
        for outro in ("fono", "admin", "recep"):
            c = self.logar(outro)
            self.assertNotIn("TREINAR-PEDIDO", self.html(c, "/"), outro)
            self.assertNotIn("TREINAR-PEDIDO", self.html(c, "/paciente/1?aba=evolucoes"), outro)
        psi = self.logar("psi")
        self.post("/relatorio/1/editar", {"data": HOJE.isoformat(), "tipo": "ABA", "objetivos": "x", "desempenho": "Com ajuda parcial",
                                          "retomar": "TREINAR-PEDIDO 2"}, cliente=psi)
        self.assertIn("TREINAR-PEDIDO", self.html(psi, "/relatorio/1/historico"))
        with self.app.app_context():                     # mesmo sem a trava da especialidade, o lembrete é só do autor
            db.salvar_regra(self.esp["Psicólogo"], False, True, [])
        html = self.html(self.logar("fono"), "/relatorio/1/historico")
        self.assertIn("Histórico da evolução", html)
        self.assertNotIn("TREINAR-PEDIDO", html)
        self.relatorio(self.logar("psi"))                    # a evolução seguinte, sem lembrete, encerra o anterior
        self.assertNotIn("TREINAR-PEDIDO", self.html(self.logar("psi"), "/"))

    def test_editar_mantem_e_corta(self):
        c = self.logar("psi")
        self.relatorio(c, retomar="  um   dois ")
        self.assertIn('value="um dois"', self.html(c, "/relatorio/1/editar"))
        self.relatorio(c, retomar="x" * 500)
        with self.app.app_context():
            self.assertEqual(len(db.obter_relatorio(2)["retomar"]), 160)


class TesteListaDeEspera(Base18):
    def test_fluxo_e_permissao(self):
        c = self.logar("recep")
        d = {"nome": "<b>Bia</b>", "telefone": "(12) 91234-5678", "servico": "ABA", "horario": "Terça", "origem": "Site"}
        self.assertIn("msg=ok", self.post("/espera/nova", d, cliente=c).headers["Location"])
        html = self.html(c, "/espera")
        self.assertIn("&lt;b&gt;Bia", html)
        self.assertIn("https://wa.me/5512912345678?text=", html)
        self.assertIn("msg=nome", self.post("/espera/nova", {"nome": " "}, cliente=c).headers["Location"])
        self.assertIn("msg=telefone", self.post("/espera/nova", {"nome": "A", "telefone": "123"}, cliente=c).headers["Location"])
        self.post("/espera/1/situacao", {"situacao": "chamado"}, cliente=c)
        with self.app.app_context():
            self.assertEqual((db.contar_espera(), len(db.listar_espera())), (0, 1))
        self.post("/espera/1/situacao", {"situacao": "encerrado"}, cliente=c)
        self.assertNotIn("Bia", self.html(c, "/espera"))
        self.assertEqual(self.contar("lista_espera"), 1)
        self.assertNotIn("Bia", str(self.eventos("espera_criada") + self.eventos("espera_alterada")))
        psi = self.logar("psi")
        self.assertEqual(psi.get("/espera").status_code, 403)
        self.assertEqual(self.post("/espera/nova", d, cliente=psi).status_code, 403)


class TesteModoPrivadoEWhatsApp(Base18):
    def test_cookie_ja_abre_borrado_e_sem_o_nome_no_balao(self):
        self.sessao(HOJE.day, "agendado", mes=HOJE.isoformat()[:7])
        c = self.logar("psi")
        self.assertNotIn('class="privado"', self.html(c, "/agenda"))
        c.set_cookie("luz_privado", "1")
        html = self.html(c, "/agenda")
        self.assertIn('<body class="privado"', html)
        self.assertRegex(html, r'title="09h00-10h00"')

    def test_link(self):
        self.assertEqual(contatos.link_whatsapp("a & b"), "https://wa.me/?text=a%20%26%20b")
        self.assertTrue(contatos.link_whatsapp("oi", "1236221234").startswith("https://wa.me/551236221234?"))


class TesteMigracaoParaAVersao15(BaseTeste):
    def test_banco_da_versao_14_ganha_os_campos_sem_perder_nada(self):
        import tempfile
        import sqlite3
        with tempfile.TemporaryDirectory() as pasta:
            banco = Path(pasta) / "espacoluz.db"
            with mock.patch.object(db, "VERSAO_ESQUEMA", 14):
                db.preparar_banco(str(banco))
            conn = sqlite3.connect(banco)
            conn.execute("INSERT INTO pacientes (nome, nome_chave) VALUES ('Antigo', 'antigo')")
            conn.execute("INSERT INTO relatorios (paciente_id, data, tipo, objetivos, desempenho) VALUES (1, '2026-01-01', 'ABA', 'texto', 'x')")
            conn.commit()
            conn.close()
            db.preparar_banco(str(banco))
            conn = sqlite3.connect(banco)
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], db.VERSAO_ESQUEMA)
            self.assertEqual(conn.execute("SELECT nome, valor_sessao_centavos FROM pacientes").fetchall(), [("Antigo", None)])
            self.assertEqual(conn.execute("SELECT objetivos, retomar FROM relatorios").fetchall(), [("texto", None)])
            conn.close()
            conn = sqlite3.connect(banco)            # o histórico de edição continua funcionando e guarda o campo novo
            conn.execute("UPDATE relatorios SET retomar = 'a'")
            conn.execute("UPDATE relatorios SET retomar = 'b', objetivos = 'outro'")
            self.assertEqual(conn.execute("SELECT versao, objetivos, retomar FROM relatorios_versoes ORDER BY versao").fetchall(),
                             [(1, "texto", None), (2, "texto", "a")])
            conn.close()
            self.assertEqual(len(list((Path(pasta) / "backups").glob("antes-da-migracao-v14-para-v15-*.db"))), 1)

    def _banco(self, pasta, versao, sql):
        import sqlite3
        banco = Path(pasta) / "espacoluz.db"
        with mock.patch.object(db, "VERSAO_ESQUEMA", versao):
            db.preparar_banco(str(banco))
        conn = sqlite3.connect(banco)
        conn.execute("INSERT INTO pacientes (nome, nome_chave) VALUES ('Antigo', 'antigo')")
        conn.execute("INSERT INTO relatorios (paciente_id, data, tipo, objetivos, desempenho) VALUES (1, '2026-01-01', 'ABA', 'texto', 'x')")
        conn.commit()
        conn.executescript(sql)
        conn.close()
        return banco

    def _conferir(self, banco, diferencas=()):
        import sqlite3
        conn = sqlite3.connect(banco)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], db.VERSAO_ESQUEMA)
        modelo = db._banco_modelo()
        self.assertEqual(db.diferencas_de_estrutura(conn, modelo), list(diferencas))
        objetos = "SELECT type, name FROM sqlite_master WHERE type IN ('index', 'trigger') ORDER BY 1, 2"
        self.assertEqual(conn.execute(objetos).fetchall(), modelo.execute(objetos).fetchall())
        modelo.close()
        self.assertEqual(conn.execute("SELECT objetivos FROM relatorios").fetchall(), [("texto",)])
        conn.execute("UPDATE relatorios SET objetivos = 'novo'")
        self.assertEqual(conn.execute("SELECT versao, objetivos FROM relatorios_versoes").fetchall(), [(1, "texto")])
        with self.assertRaises(sqlite3.DatabaseError):
            conn.execute("DELETE FROM relatorios")
        conn.close()

    SEM_HISTORICO = """DROP TRIGGER relatorios_guarda_versao; DROP TRIGGER relatorios_versoes_nao_altera;
        DROP TRIGGER relatorios_versoes_nao_apaga; DROP TABLE relatorios_versoes;"""

    def test_banco_sem_o_historico_das_evolucoes_e_consertado(self):
        """Caso real (27/12/2026): 'no such table: relatorios_versoes'. Com ou sem a coluna editado_por."""
        import tempfile
        for versao in (12, 14):
            for extra in ("", "DROP TRIGGER relatorios_nao_apaga; DROP TRIGGER relatorios_dono_fixo; "
                              "ALTER TABLE relatorios DROP COLUMN editado_por;"):
                with self.subTest(versao=versao, extra=extra), tempfile.TemporaryDirectory() as pasta:
                    banco = self._banco(pasta, versao, self.SEM_HISTORICO + extra + "CREATE TABLE coisa_antiga (id INTEGER, x TEXT);")
                    with self.assertLogs("espacoluz.db", "INFO") as registro:
                        db.preparar_banco(str(banco))
                    self._conferir(banco, ["tabela a mais: coisa_antiga (id, x)"])
                    self.assertIn("coisa_antiga", " ".join(registro.output))
                    self.assertNotIn("Antigo", " ".join(registro.output))
                    db.preparar_banco(str(banco))          # abrir de novo não muda nada

    def test_outras_tabelas_que_faltam_tambem_sao_criadas(self):
        """Banco marcado como v14 por outro caminho, sem as tabelas dos passos 15, 17 e do RH."""
        import tempfile
        with tempfile.TemporaryDirectory() as pasta:
            banco = self._banco(pasta, 11, "PRAGMA user_version = 14;")
            db.preparar_banco(str(banco))
            self._conferir(banco)

    def test_banco_que_ja_tem_os_campos_novos(self):
        import tempfile
        with tempfile.TemporaryDirectory() as pasta:
            banco = self._banco(pasta, 11, """ALTER TABLE relatorios ADD COLUMN retomar TEXT;
                ALTER TABLE pacientes ADD COLUMN valor_sessao_centavos INTEGER;
                CREATE TABLE lista_espera (id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT NOT NULL, telefone TEXT, servico TEXT,
                    melhor_horario TEXT, origem TEXT, situacao TEXT NOT NULL DEFAULT 'esperando', criado_em TEXT NOT NULL,
                    criado_por TEXT NOT NULL, atualizado_em TEXT);
                PRAGMA user_version = 12;""")
            db.preparar_banco(str(banco))
            self._conferir(banco)


if __name__ == "__main__":
    unittest.main()
