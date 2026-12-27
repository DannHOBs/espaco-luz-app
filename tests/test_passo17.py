"""Passo 17: registro de treino de habilidade (ABA). Somente dados fictícios.

Habilidades (só administrador), registros do paciente (profissionais e administrador), sessões com acertos de 0 até as
tentativas, gráfico de linha, trava por especialidade, histórico de edições e auditoria sem conteúdo clínico."""
import shutil
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from app import create_app, db
from app import habilidades as hab
from tests.test_app import BaseTeste

HOJE = date.today().isoformat()
AMANHA = (date.today() + timedelta(days=1)).isoformat()
ONTEM = (date.today() - timedelta(days=1)).isoformat()
OBJETIVO = "Apontar o SIM ficticio OBJ-SECRETO-123"


def consultar(caminho, sql, params=()):
    conn = sqlite3.connect(caminho)
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


# ======================================================================
class TesteCalculos(unittest.TestCase):
    def sessao(self, i, acertos, base=False, passo=None, data=None):
        return {"id": i, "acertos": acertos, "linha_de_base": 1 if base else 0, "passo": passo,
                "data": data or "2026-10-%02d" % i}

    def test_meta_arredonda_para_cima(self):
        self.assertEqual(hab.meta_de_acertos(90, 5), 5)     # 4,5 -> 5
        self.assertEqual(hab.meta_de_acertos(80, 5), 4)
        self.assertEqual(hab.meta_de_acertos(90, 3), 3)
        self.assertEqual(hab.meta_de_acertos(50, 5), 3)     # 2,5 -> 3
        self.assertEqual(hab.meta_de_acertos(100, 1), 1)
        self.assertEqual(hab.meta_de_acertos(1, 5), 1)

    def test_criterio_tres_sessoes_seguidas(self):
        s = [self.sessao(1, 5, base=True), self.sessao(2, 5), self.sessao(3, 5), self.sessao(4, 5)]
        self.assertEqual(hab.avaliar_criterio(s, 5, 3), [{"passo": None, "data": "2026-10-04", "sessao_id": 4}])

    def test_linha_de_base_nao_conta_e_sessao_ruim_zera(self):
        s = [self.sessao(1, 5, base=True), self.sessao(2, 5, base=True), self.sessao(3, 5), self.sessao(4, 4),
             self.sessao(5, 5), self.sessao(6, 5)]
        self.assertEqual(hab.avaliar_criterio(s, 5, 3), [])

    def test_troca_de_passo_zera_a_sequencia(self):
        s = [self.sessao(1, 5, passo=1), self.sessao(2, 5, passo=1), self.sessao(3, 5, passo=2),
             self.sessao(4, 5, passo=2), self.sessao(5, 5, passo=2)]
        self.assertEqual(hab.avaliar_criterio(s, 5, 3), [{"passo": 2, "data": "2026-10-05", "sessao_id": 5}])

    def test_rotulos(self):
        s = hab.rotular_sessoes([self.sessao(1, 1, base=True), self.sessao(2, 2), self.sessao(3, 3)])
        self.assertEqual([x["rotulo"] for x in s], ["LB", "Dia 1", "Dia 2"])
        s = hab.rotular_sessoes([self.sessao(1, 1, base=True), self.sessao(2, 1, base=True), self.sessao(3, 3)])
        self.assertEqual([x["rotulo"] for x in s], ["LB 1", "LB 2", "Dia 1"])

    def test_grafico_separa_fases_e_nao_liga_pontos_entre_elas(self):
        s = hab.rotular_sessoes([self.sessao(1, 1, base=True), self.sessao(2, 0, base=True),
                                 self.sessao(3, 3, passo=1), self.sessao(4, 5, passo=1), self.sessao(5, 4, passo=2)])
        g = hab.montar_grafico(s, 5, 5)
        self.assertEqual([f["nome"] for f in g["fases"]], ["Linha de base", "Passo 1", "Passo 2"])
        self.assertEqual(len(g["divisoes"]), 2)
        self.assertEqual(len(g["fases"][0]["linha"].split()), 2)
        self.assertEqual(len(g["pontos"]), 5)
        self.assertEqual(g["meta_y"], g["topo"])                         # 5 de 5 = no alto do gráfico
        self.assertEqual(g["pontos"][1]["y"], g["chao"])                 # 0 acertos = no chão
        self.assertTrue(g["pontos"][3]["atingiu"])
        self.assertFalse(g["pontos"][0]["atingiu"])                      # linha de base nunca "atinge"
        self.assertIsNone(hab.montar_grafico([], 5, 5))

    def test_leitura_da_habilidade(self):
        self.assertEqual(hab.ler_habilidade({"nome": "  Sentar  ", "criterio": "duracao", "tentativas": "5"}),
                         ({"nome": "Sentar", "criterio": "duracao", "tentativas": 5}, None))
        for ruim in ({"nome": "S", "criterio": "duracao", "tentativas": "5"},
                     {"nome": "Sentar", "criterio": "tempo", "tentativas": "5"},
                     {"nome": "Sentar", "criterio": "duracao", "tentativas": "6"},
                     {"nome": "Sentar", "criterio": "duracao", "tentativas": "0"},
                     {"nome": "Sentar", "criterio": "duracao", "tentativas": "x"}):
            self.assertIsNotNone(hab.ler_habilidade(ruim)[1], ruim)

    def test_leitura_da_sessao(self):
        hoje = date.today()
        f, erros = hab.ler_sessao({"data": HOJE, "acertos": "3", "passo": "2", "linha_de_base": "1"}, 5, hoje)
        self.assertEqual(erros, [])
        self.assertEqual((f["acertos"], f["passo"], f["linha_de_base"]), (3, 2, True))
        self.assertTrue(hab.ler_sessao({"data": AMANHA, "acertos": "3"}, 5, hoje)[1])
        self.assertTrue(hab.ler_sessao({"data": HOJE, "acertos": "6"}, 5, hoje)[1])
        self.assertTrue(hab.ler_sessao({"data": HOJE, "acertos": "4"}, 3, hoje)[1])
        self.assertTrue(hab.ler_sessao({"data": HOJE, "acertos": "-1"}, 5, hoje)[1])
        self.assertTrue(hab.ler_sessao({"data": HOJE}, 5, hoje)[1])
        self.assertTrue(hab.ler_sessao({"data": HOJE, "acertos": "1", "passo": "9"}, 5, hoje)[1])

    def test_passos_herdam_o_criterio_do_registro(self):
        r = {"criterio": "frequencia", "passo1_criterio": None, "passo1_descricao": "Apontar até 5 vezes",
             "passo2_criterio": "duracao", "passo2_descricao": None}
        for n in range(3, 6):
            r["passo%d_criterio" % n] = r["passo%d_descricao" % n] = None
        passos = hab.passos_do_registro(r)
        self.assertEqual([(p["numero"], p["criterio"]) for p in passos], [(1, "frequencia"), (2, "duracao")])


# ======================================================================
class TesteMigracaoParaAVersao13(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.mkdtemp()
        self.caminho = str(Path(self.pasta) / "espacoluz.db")
        with mock.patch.object(db, "VERSAO_ESQUEMA", 12):
            db.preparar_banco(self.caminho)
        conn = sqlite3.connect(self.caminho)
        conn.execute("INSERT INTO pacientes (nome, servico, nome_chave) VALUES ('Ana Ficticia', 'ABA', 'ana ficticia')")
        conn.execute("INSERT INTO relatorios (paciente_id, data, tipo, objetivos, desempenho) "
                     "VALUES (1, '2026-10-01', 'ABA', 'Evolucao ficticia', 'Independente')")
        conn.commit()
        conn.close()

    def tearDown(self):
        shutil.rmtree(self.pasta, ignore_errors=True)

    def test_migra_sem_perder_nada_e_com_copia_antes(self):
        self.assertEqual(consultar(self.caminho, "PRAGMA user_version")[0][0], 12)
        db.preparar_banco(self.caminho)
        self.assertGreaterEqual(db.VERSAO_ESQUEMA, 13)
        self.assertEqual(consultar(self.caminho, "PRAGMA user_version")[0][0], db.VERSAO_ESQUEMA)
        self.assertEqual(consultar(self.caminho, "SELECT nome FROM pacientes"), [("Ana Ficticia",)])
        self.assertEqual(consultar(self.caminho, "SELECT objetivos FROM relatorios"), [("Evolucao ficticia",)])
        tabelas = {r[0] for r in consultar(self.caminho, "SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertTrue({"habilidades", "registros_habilidade", "registros_habilidade_versoes", "registros_sessoes",
                         "registros_sessoes_versoes"} <= tabelas)
        copias = list((Path(self.pasta) / "backups").glob("antes-da-migracao-v12-para-v%d-*.db" % db.VERSAO_ESQUEMA))
        self.assertEqual(len(copias), 1)
        self.assertEqual(consultar(str(copias[0]), "PRAGMA user_version")[0][0], 12)


# ======================================================================
class BaseRegistro(BaseTeste):
    def setUp(self):
        super().setUp()
        self.admin = self.logar("admin")
        r = self.post("/admin/habilidades/nova", {"nome": "Apontar o SIM", "criterio": "frequencia",
                                                  "tentativas": "5"}, cliente=self.admin)
        self.assertEqual(r.status_code, 302)
        self.hid = self.linhas("SELECT MAX(id) AS i FROM habilidades")[0]["i"]

    def linhas(self, sql, params=()):
        with self.app.app_context():
            return [dict(r) for r in db.conexao().execute(sql, params)]

    def criar_registro(self, cliente, pid=1, **extra):
        d = {"habilidade_id": str(self.hid), "tentativas": "", "objetivo": OBJETIVO, "criterio": "",
             "dominio_pct": "90", "dominio_sessoes": "3", "passo1_descricao": "Apontar até 5 vezes",
             "passo1_criterio": "", "observacoes": "Obs ficticia OBS-SECRETA"}
        d.update(extra)
        return self.post("/paciente/%d/registros/novo" % pid, d, cliente=cliente)

    def registro_criado(self, login="fono", **extra):
        r = self.criar_registro(self.logar(login), **extra)
        self.assertEqual(r.status_code, 302, r.get_data(as_text=True)[:400])
        return self.linhas("SELECT MAX(id) AS i FROM registros_habilidade")[0]["i"]

    def lancar(self, cliente, rid, acertos="4", data=HOJE, **extra):
        d = {"data": data, "acertos": acertos, "passo": "1"}
        d.update(extra)
        return self.post("/registro-habilidade/%d/sessao" % rid, d, cliente=cliente)

    def agendamento(self, login, data=HOJE):
        with self.app.app_context():
            aid = db.criar_agendamento(1, data, "09:00", "ABA", db.obter_usuario(login)["id"], 60)
        return aid

    def eventos(self, evento):
        return self.linhas("SELECT * FROM registro_acessos WHERE evento = ? ORDER BY id", (evento,))


class TesteHabilidades(BaseRegistro):
    def test_so_o_administrador_gerencia_habilidades(self):
        self.assertEqual(self.admin.get("/admin/habilidades").status_code, 200)
        self.assertIn("Apontar o SIM", self.html(self.admin, "/admin/habilidades"))
        self.assertIn('href="/admin/habilidades"', self.html(self.admin, "/"))
        for login in ("psi", "fono", "recep"):
            c = self.logar(login)
            self.assertEqual(c.get("/admin/habilidades").status_code, 403, login)
            self.assertEqual(self.post("/admin/habilidades/nova", {"nome": "Outra", "criterio": "duracao",
                                                                  "tentativas": "3"}, cliente=c).status_code, 403)
            self.assertNotIn('href="/admin/habilidades"', self.html(c, "/"))
        self.assertEqual(self.contar("habilidades"), 1)

    def test_nome_repetido_e_dados_invalidos_sao_recusados(self):
        r = self.post("/admin/habilidades/nova", {"nome": "apontar o sim", "criterio": "duracao", "tentativas": "3"},
                      cliente=self.admin)
        self.assertIn("hab_duplicada", r.headers["Location"])
        r = self.post("/admin/habilidades/nova", {"nome": "Sentar", "criterio": "duracao", "tentativas": "9"},
                      cliente=self.admin)
        self.assertIn("hab_invalida", r.headers["Location"])
        self.assertEqual(self.contar("habilidades"), 1)

    def test_desativar_tira_da_escolha_mas_nao_apaga(self):
        self.post("/admin/habilidades/%d" % self.hid, {"nome": "Apontar o SIM", "criterio": "frequencia",
                                                       "tentativas": "5"}, cliente=self.admin)   # sem "ativo"
        self.assertEqual(self.linhas("SELECT ativo FROM habilidades")[0]["ativo"], 0)
        r = self.criar_registro(self.logar("fono"))
        self.assertEqual(r.status_code, 400)
        with self.app.app_context(), self.assertRaises(sqlite3.DatabaseError):
            with db.conexao() as conn:
                conn.execute("DELETE FROM habilidades")

    def test_mudar_a_habilidade_nao_muda_registro_existente(self):
        rid = self.registro_criado()
        self.post("/admin/habilidades/%d" % self.hid, {"nome": "Apontar o SIM", "criterio": "duracao",
                                                       "tentativas": "3", "ativo": "1"}, cliente=self.admin)
        r = self.linhas("SELECT tentativas, criterio FROM registros_habilidade WHERE id = ?", (rid,))[0]
        self.assertEqual((r["tentativas"], r["criterio"]), (5, "frequencia"))


class TesteRegistros(BaseRegistro):
    def test_profissional_cria_registro_com_os_padroes_da_habilidade(self):
        rid = self.registro_criado()
        r = self.linhas("SELECT * FROM registros_habilidade WHERE id = ?", (rid,))[0]
        self.assertEqual((r["tentativas"], r["criterio"], r["dominio_pct"], r["dominio_sessoes"]),
                         (5, "frequencia", 90, 3))
        self.assertEqual(r["passo1_descricao"], "Apontar até 5 vezes")
        self.assertIsNone(r["passo1_criterio"])
        self.assertEqual(r["autor_id"], self.uid("fono"))

    def test_administrador_tambem_cria_e_lanca(self):
        rid = self.registro_criado("admin")
        self.assertEqual(self.lancar(self.admin, rid).status_code, 302)
        self.assertEqual(self.contar("registros_sessoes"), 1)

    def test_recepcao_nunca_ve_nem_cria(self):
        rid = self.registro_criado()
        recep = self.logar("recep")
        self.assertEqual(recep.get("/paciente/1/registros/novo").status_code, 403)
        self.assertEqual(self.criar_registro(recep).status_code, 403)
        self.assertEqual(recep.get("/registro-habilidade/%d" % rid).status_code, 403)
        self.assertEqual(self.lancar(recep, rid).status_code, 403)
        html = self.html(recep, "/paciente/1?aba=registros")
        self.assertNotIn("Registros de treino", html)
        self.assertNotIn(OBJETIVO, html)
        self.assertNotIn("aba=registros", html)

    def test_aba_registros_mostra_o_grafico(self):
        rid = self.registro_criado()
        fono = self.logar("fono")
        self.lancar(fono, rid, acertos="1", linha_de_base="1", data=ONTEM)
        self.lancar(fono, rid, acertos="5")
        html = self.html(fono, "/paciente/1?aba=registros")
        self.assertIn("Registros de treino de habilidade", html)
        self.assertIn("<svg", html)
        self.assertIn("<polyline", html)
        self.assertIn("Linha de base", html)
        self.assertIn(OBJETIVO, html)
        self.assertNotIn('style="', html.split("<svg", 1)[1].split("</svg>", 1)[0])   # nada barrado pela CSP
        detalhe = self.html(fono, "/registro-habilidade/%d" % rid)
        self.assertIn("Dia 1", detalhe)
        self.assertIn("5 de 5", detalhe)

    def test_trava_de_especialidade_vale_para_os_registros(self):
        rid = self.registro_criado("psi")                    # Psicólogo: restrito por padrão
        fono = self.logar("fono")
        self.assertEqual(fono.get("/registro-habilidade/%d" % rid).status_code, 403)
        self.assertEqual(self.lancar(fono, rid).status_code, 403)
        html = self.html(fono, "/paciente/1?aba=registros")
        self.assertIn("Restrito", html)
        self.assertNotIn(OBJETIVO, html)
        self.assertNotIn("Apontar o SIM", html)
        self.assertEqual(self.admin.get("/registro-habilidade/%d" % rid).status_code, 403)   # sem "admin lê"
        self.assertEqual(self.logar("psi").get("/registro-habilidade/%d" % rid).status_code, 200)

    def test_outro_profissional_lanca_mas_so_o_autor_ou_admin_edita(self):
        rid = self.registro_criado("fono")
        neuro = self.logar("neuro")
        self.assertEqual(self.lancar(neuro, rid).status_code, 302)
        self.assertEqual(neuro.get("/registro-habilidade/%d/editar" % rid).status_code, 403)
        self.assertEqual(self.post("/registro-habilidade/%d/encerrar" % rid, cliente=neuro).status_code, 403)
        self.assertEqual(self.admin.get("/registro-habilidade/%d/editar" % rid).status_code, 200)

    def test_editar_guarda_a_versao_anterior(self):
        rid = self.registro_criado()
        fono = self.logar("fono")
        r = self.post("/registro-habilidade/%d/editar" % rid,
                      {"objetivo": "Objetivo novo ficticio", "criterio": "frequencia", "dominio_pct": "80",
                       "dominio_sessoes": "2"}, cliente=fono)
        self.assertIn("registro_editado", r.headers["Location"])
        versoes = self.linhas("SELECT * FROM registros_habilidade_versoes WHERE registro_id = ?", (rid,))
        self.assertEqual(len(versoes), 1)
        self.assertEqual((versoes[0]["objetivo"], versoes[0]["dominio_pct"]), (OBJETIVO, 90))
        html = self.html(fono, "/registro-habilidade/%d/historico" % rid)
        self.assertIn(OBJETIVO, html)
        self.assertIn("Objetivo novo ficticio", html)
        # salvar igual não cria versão
        self.post("/registro-habilidade/%d/editar" % rid,
                  {"objetivo": "Objetivo novo ficticio", "criterio": "frequencia", "dominio_pct": "80",
                   "dominio_sessoes": "2"}, cliente=fono)
        self.assertEqual(self.contar("registros_habilidade_versoes"), 1)

    def test_encerrar_impede_novas_sessoes_e_reabrir_volta(self):
        rid = self.registro_criado()
        fono = self.logar("fono")
        self.post("/registro-habilidade/%d/encerrar" % rid, cliente=fono)
        self.assertIn("registro_fechado", self.lancar(fono, rid).headers["Location"])
        self.assertEqual(self.contar("registros_sessoes"), 0)
        self.post("/registro-habilidade/%d/reabrir" % rid, cliente=fono)
        self.assertEqual(self.lancar(fono, rid).status_code, 302)
        self.assertEqual(self.contar("registros_sessoes"), 1)

    def test_paciente_arquivado_nao_recebe_registro(self):
        with self.app.app_context():
            db.definir_paciente_ativo(1, False)
        r = self.criar_registro(self.logar("fono"))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.contar("registros_habilidade"), 0)

    def test_banco_recusa_apagar_e_trocar_dono(self):
        rid = self.registro_criado()
        self.lancar(self.logar("fono"), rid)
        with self.app.app_context():
            conn = db.conexao()
            for sql in ("DELETE FROM registros_habilidade", "DELETE FROM registros_sessoes",
                        "UPDATE registros_habilidade SET paciente_id = 2", "UPDATE registros_habilidade SET tentativas = 3",
                        "UPDATE registros_sessoes SET autor_id = 1", "UPDATE registros_sessoes SET acertos = 6"):
                with self.assertRaises(sqlite3.DatabaseError, msg=sql):
                    conn.execute(sql)
                conn.rollback()
            with self.assertRaises(sqlite3.DatabaseError):
                conn.execute("INSERT INTO registros_sessoes (registro_id, data, acertos, criado_em) "
                             "VALUES (?, ?, 6, ?)", (rid, HOJE, HOJE))
            conn.rollback()

    def test_auditoria_so_guarda_numeros(self):
        rid = self.registro_criado()
        fono = self.logar("fono")
        self.lancar(fono, rid, observacao="Observacao SESSAO-SECRETA")
        fono.get("/registro-habilidade/%d" % rid)
        fono.get("/paciente/1?aba=registros")
        for evento in ("registro_habilidade_criado", "sessao_habilidade_registrada", "registro_habilidade_aberto",
                       "registros_habilidade_abertos"):
            self.assertEqual(len(self.eventos(evento)), 1, evento)
        tudo = " ".join((e["detalhe"] or "") for e in self.linhas("SELECT detalhe FROM registro_acessos"))
        for segredo in ("OBJ-SECRETO", "OBS-SECRETA", "SESSAO-SECRETA", "Apontar"):
            self.assertNotIn(segredo, tudo)
        self.assertEqual(self.eventos("sessao_habilidade_registrada")[0]["paciente_id"], 1)


class TesteSessoes(BaseRegistro):
    def setUp(self):
        super().setUp()
        self.rid = self.registro_criado()
        self.fono = self.logar("fono")

    def test_acertos_de_0_ate_as_tentativas(self):
        for valor in ("0", "5"):
            self.assertEqual(self.lancar(self.fono, self.rid, acertos=valor).status_code, 302, valor)
        for valor in ("6", "-1", "", "x"):
            self.assertEqual(self.lancar(self.fono, self.rid, acertos=valor).status_code, 400, valor)
        self.assertEqual(self.lancar(self.fono, self.rid, data=AMANHA).status_code, 400)
        self.assertEqual(self.contar("registros_sessoes"), 2)

    def test_formulario_mostra_os_botoes_de_acerto(self):
        html = self.html(self.fono, "/registro-habilidade/%d/sessao" % self.rid)
        for n in range(6):
            self.assertIn('name="acertos" value="%d"' % n, html)
        self.assertNotIn('name="acertos" value="6"', html)
        self.assertIn('name="linha_de_base" value="1" checked', html)     # a primeira sessão sugere linha de base

    def test_sessao_pelo_atendimento(self):
        aid = self.agendamento("fono")
        html = self.html(self.fono, "/agenda/%d" % aid)
        self.assertIn("Registro de habilidades", html)
        self.assertIn("/registro-habilidade/%d/sessao?aid=%d" % (self.rid, aid), html)
        r = self.lancar(self.fono, self.rid, aid=str(aid))
        self.assertIn("/agenda/%d" % aid, r.headers["Location"])
        self.assertEqual(self.linhas("SELECT agendamento_id FROM registros_sessoes")[0]["agendamento_id"], aid)
        self.assertIn("Lançada: 4 de 5", self.html(self.fono, "/agenda/%d" % aid))
        # o mesmo atendimento não recebe duas sessões do mesmo registro
        r = self.lancar(self.fono, self.rid, aid=str(aid))
        self.assertIn("sessao_ja_existe", r.headers["Location"])
        self.assertEqual(self.contar("registros_sessoes"), 1)
        # o atendimento não muda de situação por causa do registro
        self.assertEqual(self.status_agendamento(aid), "agendado")

    def test_atendimento_de_outro_profissional_ou_futuro_ou_cancelado(self):
        aid_psi = self.agendamento("psi")
        self.assertEqual(self.lancar(self.fono, self.rid, aid=str(aid_psi)).status_code, 403)
        aid_futuro = self.agendamento("fono", AMANHA)
        self.assertIn("sessao_sem_atendimento", self.lancar(self.fono, self.rid, aid=str(aid_futuro)).headers["Location"])
        aid = self.agendamento("fono", ONTEM)
        with self.app.app_context():
            db.mudar_status(aid, "cancelado")
        self.assertIn("sessao_sem_atendimento", self.lancar(self.fono, self.rid, aid=str(aid)).headers["Location"])
        self.assertEqual(self.contar("registros_sessoes"), 0)

    def test_evolucao_do_mesmo_atendimento_mostra_os_acertos(self):
        aid = self.agendamento("fono")
        self.lancar(self.fono, self.rid, aid=str(aid), acertos="3")
        self.relatorio(self.fono, aid=str(aid))
        html = self.html(self.fono, "/paciente/1?aba=evolucoes")
        self.assertIn("Registro de habilidades neste atendimento", html)
        self.assertIn("Apontar o SIM: 3 de 5", html)
        self.assertNotIn("Apontar o SIM: 3 de 5", self.html(self.logar("recep"), "/paciente/1?aba=evolucoes"))

    def test_so_quem_lancou_corrige_e_a_versao_fica_guardada(self):
        self.lancar(self.fono, self.rid, acertos="2")
        sid = self.linhas("SELECT MAX(id) AS i FROM registros_sessoes")[0]["i"]
        neuro = self.logar("neuro")
        self.assertEqual(neuro.get("/sessao-habilidade/%d/editar" % sid).status_code, 403)
        r = self.post("/sessao-habilidade/%d/editar" % sid, {"data": HOJE, "acertos": "4", "passo": "1"},
                      cliente=self.fono)
        self.assertIn("sessao_editada", r.headers["Location"])
        self.assertEqual(self.linhas("SELECT acertos FROM registros_sessoes")[0]["acertos"], 4)
        versoes = self.linhas("SELECT acertos, versao FROM registros_sessoes_versoes")
        self.assertEqual(versoes, [{"acertos": 2, "versao": 1}])
        self.assertEqual(len(self.eventos("sessao_habilidade_editada")), 1)
        self.assertIn("Sessões corrigidas", self.html(self.fono, "/registro-habilidade/%d/historico" % self.rid))

    def test_criterio_atingido_aparece(self):
        for dia in (3, 2, 1):
            self.lancar(self.fono, self.rid, acertos="5",
                        data=(date.today() - timedelta(days=dia)).isoformat())
        html = self.html(self.fono, "/registro-habilidade/%d" % self.rid)
        self.assertIn("Critério atingido", html)


# ======================================================================
class TesteDemonstracao(unittest.TestCase):
    def test_demo_tem_habilidades_e_um_grafico_ficticio(self):
        pasta = tempfile.mkdtemp()
        try:
            app = create_app(pasta_dados=pasta, demo=True)
            with app.app_context():
                self.assertEqual(len(db.listar_habilidades()), 3)
                registros = db.conexao().execute("SELECT id FROM registros_habilidade").fetchall()
                self.assertEqual(len(registros), 2)
                self.assertGreater(len(db.listar_sessoes_registro(registros[0]["id"])), 5)
            create_app(pasta_dados=pasta, demo=True)                    # abrir de novo não duplica
            self.assertEqual(consultar(str(Path(pasta) / "espacoluz.db"), "SELECT COUNT(*) FROM habilidades"), [(3,)])
        finally:
            shutil.rmtree(pasta, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
