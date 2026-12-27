"""Passo 9: contatos da família, confirmação de presença e reagendamento com histórico (dados fictícios)."""
import re
import shutil
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from app import auditoria, contatos, db, permissoes
from tests.test_agenda_grade import BaseGrade, REF
from tests.test_app import HASH_TESTE
from tests.test_visual import AMANHA, HOJE, ONTEM

# Datas fixas no futuro: 2030-07-16 é terça-feira, 2030-07-17 quarta-feira, 2030-07-18 quinta-feira.
TERCA, QUARTA, QUINTA = "2030-07-16", "2030-07-17", "2030-07-18"
CPF_SECRETO = "529.982.247-25"
EMAIL_SECRETO = "mae.secreta@exemplo.com"


class BasePasso9(BaseGrade):
    """Paciente 1 com dois responsáveis (um com CPF e e-mail), telefone próprio e contato de emergência."""

    def setUp(self):
        super().setUp()
        with self.app.app_context():
            conn = db.conexao()
            with conn:
                conn.execute("UPDATE pacientes SET telefone = '12988887777', emerg_nome = 'Tia Rita', "
                             "emerg_telefone = '1233334444' WHERE id = 1")
                conn.execute("INSERT INTO responsaveis (paciente_id, nome, cpf, parentesco, telefone, email) "
                             "VALUES (1, 'Maria Mãe', '52998224725', 'Mãe', '12991234567', ?)", (EMAIL_SECRETO,))
                conn.execute("INSERT INTO responsaveis (paciente_id, nome, parentesco, telefone) "
                             "VALUES (1, 'João Pai', 'Pai', '12997654321')")
                conn.execute("INSERT INTO responsaveis (paciente_id, nome, parentesco, telefone) "
                             "VALUES (1, 'Sem Telefone', 'Avó', NULL)")
                conn.execute("INSERT INTO responsaveis (paciente_id, nome, parentesco, telefone) "
                             "VALUES (2, 'Responsável do Outro', 'Mãe', '12990000000')")

    def responsavel(self, nome):
        with self.app.app_context():
            return db.conexao().execute("SELECT id FROM responsaveis WHERE nome = ?", (nome,)).fetchone()["id"]

    def linha(self, aid):
        with self.app.app_context():
            return dict(db.conexao().execute("SELECT * FROM agendamentos WHERE id = ?", (aid,)).fetchone())

    def eventos_db(self, evento=None):
        with self.app.app_context():
            sql, params = "SELECT usuario, evento, detalhe, paciente_id FROM registro_acessos", ()
            if evento:
                sql, params = sql + " WHERE evento = ?", (evento,)
            return [dict(r) for r in db.conexao().execute(sql + " ORDER BY id", params)]

    def historico(self, aid):
        with self.app.app_context():
            return [dict(r) for r in db.conexao().execute(
                "SELECT * FROM reagendamentos WHERE agendamento_id = ? ORDER BY id", (aid,))]

    def confirmar(self, cliente, aid, quem="r", meio="telefone"):
        if quem == "r":
            quem = "r%d" % self.responsavel("Maria Mãe")
        return self.post("/agenda/%d/confirmar" % aid, {"quem": quem, "meio": meio}, cliente=cliente)

    def reagendar(self, cliente, aid, **extra):
        dados = {"data": QUINTA, "hora": "10:00", "duracao": "60", "prof": "", "motivo": "familia"}
        dados.update(extra)
        return self.post("/agenda/%d/reagendar" % aid, dados, cliente=cliente)

    def msg_do_redirect(self, resposta):
        self.assertEqual(resposta.status_code, 302)
        return re.search(r"msg=([a-z_]+)", resposta.headers["Location"]).group(1)


# ======================================================================
class TesteContatos(unittest.TestCase):
    paciente = {"nome": "Ana Clara", "telefone": "12988887777", "emerg_nome": "Tia Rita", "emerg_telefone": "1233334444"}
    responsaveis = [{"id": 4, "nome": "Maria Mãe", "parentesco": "Mãe", "telefone": "12991234567"},
                    {"id": 5, "nome": "Sem Telefone", "parentesco": "Avó", "telefone": None},
                    {"id": 6, "nome": "João Pai", "parentesco": None, "telefone": "12997654321"}]

    def test_ordem_e_so_quem_tem_telefone(self):
        lista = contatos.contatos_do_paciente(self.paciente, self.responsaveis)
        self.assertEqual([c["chave"] for c in lista], ["r4", "r6", "paciente", "emergencia"])
        self.assertEqual(lista[0]["telefone_fmt"], "(12) 99123-4567")
        self.assertEqual(lista[1]["papel"], "Responsável")        # sem parentesco cadastrado
        self.assertEqual(lista[3]["telefone_fmt"], "(12) 3333-4444")

    def test_paciente_sem_nenhum_telefone_nao_tem_contatos(self):
        self.assertEqual(contatos.contatos_do_paciente({"nome": "X"}, []), [])

    def test_quem_confirmou_so_aceita_contato_da_lista_ou_outra_pessoa(self):
        lista = contatos.contatos_do_paciente(self.paciente, self.responsaveis)
        self.assertEqual(contatos.quem_confirmou("r4", lista), "Maria Mãe (mãe)")
        self.assertEqual(contatos.quem_confirmou("paciente", lista), "Ana Clara (paciente)")
        self.assertEqual(contatos.quem_confirmou("outra", lista), "Outra pessoa")
        for chave in ("r5", "r99", "", "<script>", "r4 ", "R4"):
            self.assertIsNone(contatos.quem_confirmou(chave, lista), chave)

    def test_mensagem_pronta_usa_so_o_primeiro_nome(self):
        texto = contatos.mensagem_de_confirmacao("Ana Clara Souza", "16/07/2030", "09:00")
        self.assertIn("Ana", texto)
        self.assertNotIn("Souza", texto)
        self.assertIn("16/07/2030", texto)
        self.assertIn("09:00", texto)


# ======================================================================
class TesteTelaDoAtendimento(BasePasso9):
    def setUp(self):
        super().setUp()
        self.a = self.ag(TERCA, "09:00", prof="psi", pid=1)
        self.sem_prof = self.ag(TERCA, "14:00", prof=None, pid=1)
        self.do_fono = self.ag(TERCA, "11:00", prof="fono", pid=2)

    def test_recepcao_e_administrador_abrem_qualquer_atendimento(self):
        for login in ("recep", "admin"):
            c = self.logar(login)
            for aid in (self.a, self.sem_prof, self.do_fono):
                self.assertEqual(c.get("/agenda/%d" % aid).status_code, 200, (login, aid))

    def test_profissional_abre_so_o_proprio(self):
        psi = self.logar("psi")
        self.assertEqual(psi.get("/agenda/%d" % self.a).status_code, 200)
        self.assertEqual(psi.get("/agenda/%d" % self.do_fono).status_code, 403)
        self.assertEqual(psi.get("/agenda/%d" % self.sem_prof).status_code, 403)
        self.assertEqual(len(self.eventos_db("acesso_negado")), 2)

    def test_sem_login_vai_para_a_entrada(self):
        r = self.c.get("/agenda/%d" % self.a)
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login", r.headers["Location"])

    def test_atendimento_inexistente_volta_para_a_agenda(self):
        r = self.logar("recep").get("/agenda/9999")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/agenda", r.headers["Location"])

    def test_mostra_contatos_com_telefone_formatado_e_a_mensagem_pronta(self):
        html = self.html(self.logar("recep"), "/agenda/%d" % self.a)
        for esperado in ("Maria Mãe", "(12) 99123-4567", "João Pai", "(12) 99765-4321", "Tia Rita", "(12) 3333-4444",
                         "contato principal", "Pode confirmar a presença?", "16/07/2030"):
            self.assertIn(esperado, html)
        self.assertNotIn("Sem Telefone", html.split("Falei com")[0])          # sem telefone, não é contato
        self.assertNotIn("Responsável do Outro", html)                       # contato de outro paciente nunca

    def test_profissional_nao_ve_cpf_nem_email_do_responsavel(self):
        html = self.html(self.logar("psi"), "/agenda/%d" % self.a)
        self.assertIn("Maria Mãe", html)
        for segredo in (CPF_SECRETO, "52998224725", EMAIL_SECRETO):
            self.assertNotIn(segredo, html)
        # a recepção também não precisa deles aqui: a tela só mostra nome, parentesco e telefone
        html_recep = self.html(self.logar("recep"), "/agenda/%d" % self.a)
        for segredo in (CPF_SECRETO, "52998224725", EMAIL_SECRETO):
            self.assertNotIn(segredo, html_recep)

    def test_atendimento_que_nao_esta_agendado_nao_oferece_confirmar_nem_reagendar(self):
        feito = self.ag(TERCA, "16:00", prof="psi", status="realizado")
        html = self.html(self.logar("recep"), "/agenda/%d" % feito)
        self.assertNotIn("Registrar confirmação", html)
        self.assertNotIn(">Reagendar<", html)
        self.assertIn("Este atendimento nunca foi reagendado", html)

    def test_atendimento_passado_oferece_reagendar_mas_nao_confirmar(self):
        passado = self.ag(ONTEM, "08:00", prof="psi")
        html = self.html(self.logar("recep"), "/agenda/%d" % passado)
        self.assertNotIn("Registrar confirmação", html)
        self.assertIn('action="/agenda/%d/reagendar"' % passado, html)

    def test_links_na_lista_no_dialogo_e_na_ficha(self):
        recep = self.logar("recep")
        alvo = 'href="/agenda/%d"' % self.a
        self.assertIn(alvo, self.html(recep, "/agenda?vista=lista"))
        self.assertIn(alvo, self.pagina(recep))                               # diálogo do evento na grade
        self.assertIn(alvo, self.html(recep, "/paciente/1?aba=atendimentos"))

    def test_profissional_so_recebe_links_dos_proprios_atendimentos(self):
        html = self.pagina(self.logar("psi"))
        self.assertIn('href="/agenda/%d"' % self.a, html)
        self.assertNotIn('href="/agenda/%d"' % self.do_fono, html)


# ======================================================================
class TesteConfirmarPresenca(BasePasso9):
    def setUp(self):
        super().setUp()
        self.futuro = self.ag(AMANHA, "09:00", prof="psi", pid=1)
        self.recep = self.logar("recep")

    def test_confirma_e_grava_quem_quando_com_quem_e_meio(self):
        r = self.confirmar(self.recep, self.futuro, meio="whatsapp")
        self.assertEqual(self.msg_do_redirect(r), "confirmado")
        linha = self.linha(self.futuro)
        self.assertEqual(linha["confirmado_por"], "recep")
        self.assertEqual(linha["confirmado_com"], "Maria Mãe (mãe)")
        self.assertEqual(linha["confirmado_meio"], "whatsapp")
        self.assertRegex(linha["confirmado_em"], r"^\d{4}-\d\d-\d\d \d\d:\d\d$")
        self.assertEqual(linha["status"], "agendado")                          # confirmar não muda a situação

    def test_fica_no_registro_de_acessos_sem_dados_pessoais(self):
        self.confirmar(self.recep, self.futuro, meio="telefone")
        [ev] = self.eventos_db("agendamento_confirmado")
        self.assertEqual((ev["usuario"], ev["paciente_id"]), ("recep", 1))
        self.assertIn("agendamento %d" % self.futuro, ev["detalhe"])
        for pessoal in ("Maria", "12991234567", "99123"):
            self.assertNotIn(pessoal, ev["detalhe"])

    def test_pode_confirmar_com_o_proprio_paciente_o_contato_de_emergencia_ou_outra_pessoa(self):
        for chave, texto in (("paciente", "Paciente Teste (paciente)"), ("emergencia", "Tia Rita (contato de emergência)"),
                             ("outra", "Outra pessoa")):
            self.confirmar(self.recep, self.futuro, quem=chave)
            self.assertEqual(self.linha(self.futuro)["confirmado_com"], texto)

    def test_aparece_como_confirmado_na_lista_no_dialogo_na_grade_e_na_ficha(self):
        self.assertNotIn("Confirmado", self.html(self.recep, "/agenda?vista=lista"))
        self.confirmar(self.recep, self.futuro)
        self.assertIn('<span class="chip confirmado">Confirmado</span>', self.html(self.recep, "/agenda?vista=lista"))
        self.assertIn('<span class="chip confirmado">Confirmado</span>', self.html(self.recep, "/paciente/1?aba=atendimentos"))
        grade = self.html(self.recep, "/agenda?vista=dia&ref=%s" % AMANHA)
        self.assertIn("selo-confirmado", grade)
        self.assertIn('<span class="chip confirmado">Confirmado</span>', grade)
        detalhe = self.html(self.recep, "/agenda/%d" % self.futuro)
        self.assertIn("com Maria Mãe (mãe)", detalhe)
        self.assertIn("registrado por recep", detalhe)

    def test_escolhas_invalidas_nao_gravam_nada(self):
        quem_valido = "r%d" % self.responsavel("Maria Mãe")
        outro_paciente = "r%d" % self.responsavel("Responsável do Outro")
        sem_telefone = "r%d" % self.responsavel("Sem Telefone")
        casos = [(outro_paciente, "telefone"), (sem_telefone, "telefone"), ("r9999", "telefone"), ("", "telefone"),
                 ("<b>x</b>", "telefone"), (quem_valido, ""), (quem_valido, "pombo-correio"), (quem_valido, "WHATSAPP")]
        for quem, meio in casos:
            r = self.post("/agenda/%d/confirmar" % self.futuro, {"quem": quem, "meio": meio}, cliente=self.recep)
            self.assertEqual(self.msg_do_redirect(r), "confirmacao_invalida", (quem, meio))
        self.assertIsNone(self.linha(self.futuro)["confirmado_em"])
        self.assertEqual(self.eventos_db("agendamento_confirmado"), [])

    def test_sem_token_de_seguranca_e_recusado(self):
        r = self.recep.post("/agenda/%d/confirmar" % self.futuro, data={"quem": "outra", "meio": "telefone"})
        self.assertEqual(r.status_code, 400)
        self.assertIsNone(self.linha(self.futuro)["confirmado_em"])

    def test_nao_confirma_atendimento_que_nao_esta_agendado_ou_ja_passou(self):
        passado = self.ag(ONTEM, "08:00", prof="psi")
        for status in ("realizado", "faltou", "cancelado"):
            aid = self.ag(AMANHA, "15:00", prof="psi", status=status, pid=2)
            self.assertEqual(self.msg_do_redirect(self.confirmar(self.recep, aid, quem="outra")), "nao_confirma", status)
            self.assertIsNone(self.linha(aid)["confirmado_em"])
        self.assertEqual(self.msg_do_redirect(self.confirmar(self.recep, passado, quem="outra")), "nao_confirma")
        self.assertIsNone(self.linha(passado)["confirmado_em"])

    def test_confirmar_de_novo_substitui_o_registro(self):
        self.confirmar(self.recep, self.futuro, meio="telefone")
        self.confirmar(self.logar("admin"), self.futuro, quem="outra", meio="pessoalmente")
        linha = self.linha(self.futuro)
        self.assertEqual((linha["confirmado_por"], linha["confirmado_com"], linha["confirmado_meio"]),
                         ("admin", "Outra pessoa", "pessoalmente"))
        self.assertEqual(len(self.eventos_db("agendamento_confirmado")), 2)

    def test_desfazer_limpa_tudo_e_registra(self):
        self.confirmar(self.recep, self.futuro)
        r = self.post("/agenda/%d/desfazer-confirmacao" % self.futuro, cliente=self.recep)
        self.assertEqual(self.msg_do_redirect(r), "confirmacao_desfeita")
        linha = self.linha(self.futuro)
        self.assertEqual([linha[c] for c in ("confirmado_em", "confirmado_por", "confirmado_com", "confirmado_meio")],
                         [None] * 4)
        self.assertEqual(len(self.eventos_db("confirmacao_desfeita")), 1)

    def test_desfazer_sem_ter_confirmado_nao_gera_evento(self):
        self.post("/agenda/%d/desfazer-confirmacao" % self.futuro, cliente=self.recep)
        self.assertEqual(self.eventos_db("confirmacao_desfeita"), [])

    def test_confirmacao_de_atendimento_ja_realizado_fica_como_registro_e_nao_se_desfaz(self):
        self.confirmar(self.recep, self.futuro)
        self.post("/agenda/%d/status" % self.futuro, {"status": "realizado"}, cliente=self.recep)
        self.post("/agenda/%d/desfazer-confirmacao" % self.futuro, cliente=self.recep)
        self.assertEqual(self.linha(self.futuro)["confirmado_por"], "recep")
        self.assertEqual(self.eventos_db("confirmacao_desfeita"), [])
        self.assertNotIn("Confirmado</span>", self.html(self.recep, "/agenda?vista=lista"))   # só vale enquanto agendado

    def test_botao_de_desfazer_so_aparece_quando_ha_confirmacao(self):
        self.assertNotIn("Desfazer confirmação", self.html(self.recep, "/agenda/%d" % self.futuro))
        self.confirmar(self.recep, self.futuro)
        self.assertIn("Desfazer confirmação", self.html(self.recep, "/agenda/%d" % self.futuro))

    def test_profissional_confirma_so_os_proprios(self):
        psi, fono = self.logar("psi"), self.logar("fono")
        self.assertEqual(self.confirmar(fono, self.futuro, quem="outra").status_code, 403)
        self.assertIsNone(self.linha(self.futuro)["confirmado_em"])
        self.assertEqual(self.msg_do_redirect(self.confirmar(psi, self.futuro)), "confirmado")
        self.assertEqual(self.linha(self.futuro)["confirmado_por"], "psi")
        self.assertEqual(self.post("/agenda/%d/desfazer-confirmacao" % self.futuro, cliente=fono).status_code, 403)
        self.assertIsNotNone(self.linha(self.futuro)["confirmado_em"])

    def test_profissional_nao_confirma_atendimento_sem_profissional(self):
        sem = self.ag(AMANHA, "13:00", prof=None, pid=2)
        self.assertEqual(self.confirmar(self.logar("psi"), sem, quem="outra").status_code, 403)
        self.assertEqual(self.msg_do_redirect(self.confirmar(self.recep, sem, quem="outra")), "confirmado")

    def test_cada_atendimento_tem_a_propria_confirmacao(self):
        outro = self.ag(AMANHA, "11:00", prof="psi", pid=2)
        self.confirmar(self.recep, self.futuro)
        self.assertIsNone(self.linha(outro)["confirmado_em"])


# ======================================================================
class TesteReagendar(BasePasso9):
    def setUp(self):
        super().setUp()
        self.a = self.ag(TERCA, "09:00", dur=60, prof="psi", pid=1)
        self.recep = self.logar("recep")
        self.admin = self.logar("admin")

    def test_muda_o_dia_e_o_horario_mantendo_o_mesmo_atendimento(self):
        r = self.reagendar(self.recep, self.a, prof=str(self.uid("psi")), duracao="45")
        self.assertEqual(self.msg_do_redirect(r), "reagendado")
        linha = self.linha(self.a)
        self.assertEqual((linha["data"], linha["hora"], linha["duracao_min"], linha["status"], linha["tipo"],
                          linha["paciente_id"], linha["profissional_id"]),
                         (QUINTA, "10:00", 45, "agendado", "ABA", 1, self.uid("psi")))
        self.assertEqual(self.contar("agendamentos"), 1)                       # nada foi duplicado

    def test_grava_o_historico_com_de_para_motivo_e_quem(self):
        self.reagendar(self.recep, self.a, prof=str(self.uid("psi")), motivo="clinica")
        [h] = self.historico(self.a)
        self.assertEqual((h["de_data"], h["de_hora"], h["de_duracao"], h["de_profissional_id"]),
                         (TERCA, "09:00", 60, self.uid("psi")))
        self.assertEqual((h["para_data"], h["para_hora"], h["para_duracao"], h["para_profissional_id"]),
                         (QUINTA, "10:00", 60, self.uid("psi")))
        self.assertEqual((h["motivo"], h["por_usuario"]), ("clinica", "recep"))
        self.assertRegex(h["quando"], r"^\d{4}-\d\d-\d\d \d\d:\d\d$")

    def test_varias_remarcacoes_formam_uma_cadeia(self):
        prof = str(self.uid("psi"))
        self.reagendar(self.recep, self.a, prof=prof, data=QUARTA, hora="08:00")
        self.reagendar(self.admin, self.a, prof=prof, data=QUINTA, hora="15:30", motivo="profissional")
        cadeia = [(h["de_data"], h["de_hora"], h["para_data"], h["para_hora"], h["por_usuario"])
                  for h in self.historico(self.a)]
        self.assertEqual(cadeia, [(TERCA, "09:00", QUARTA, "08:00", "recep"), (QUARTA, "08:00", QUINTA, "15:30", "admin")])
        tabela = self.html(self.recep, "/agenda/%d" % self.a).split("Histórico de reagendamentos")[1]
        self.assertLess(tabela.index("08:00"), tabela.index("15:30"))
        self.assertIn("Pedido da família", tabela)
        self.assertIn("Pedido do profissional", tabela)

    def test_a_confirmacao_anterior_deixa_de_valer(self):
        with self.app.app_context():
            conn = db.conexao()
            with conn:
                conn.execute("UPDATE agendamentos SET data = ? WHERE id = ?", (AMANHA, self.a))
        self.confirmar(self.recep, self.a)
        self.assertIsNotNone(self.linha(self.a)["confirmado_em"])
        self.reagendar(self.recep, self.a, prof=str(self.uid("psi")))
        linha = self.linha(self.a)
        self.assertEqual([linha[c] for c in ("confirmado_em", "confirmado_por", "confirmado_com", "confirmado_meio")], [None] * 4)

    def test_fica_no_registro_de_acessos(self):
        self.reagendar(self.recep, self.a, prof=str(self.uid("psi")))
        [ev] = self.eventos_db("agendamento_reagendado")
        self.assertEqual((ev["usuario"], ev["paciente_id"]), ("recep", 1))
        self.assertIn("%s 09:00 -> %s 10:00" % (TERCA, QUINTA), ev["detalhe"])
        self.assertIn("motivo familia", ev["detalhe"])
        self.assertEqual(auditoria.categoria("agendamento_reagendado"), "agenda")

    def test_o_relatorio_ligado_ao_atendimento_continua_ligado(self):
        with self.app.app_context():
            db.criar_relatorio(1, self.a, TERCA, "ABA", "obj", "Com ajuda parcial", None, self.uid("psi"),
                               self.esp["Psicólogo"])
        self.reagendar(self.recep, self.a, prof=str(self.uid("psi")))
        with self.app.app_context():
            self.assertEqual(db.conexao().execute("SELECT agendamento_id FROM relatorios").fetchone()[0], self.a)

    def test_valores_invalidos_nao_mudam_nada(self):
        prof = str(self.uid("psi"))
        casos = [{"data": ONTEM}, {"data": "2030-02-30"}, {"data": ""}, {"hora": "05:55"}, {"hora": "09:07"},
                 {"hora": "21:30", "duracao": "60"}, {"duracao": "7"}, {"duracao": "abc"}, {"motivo": "porque-sim"},
                 {"motivo": ""}, {"prof": "9999"}, {"prof": str(self.uid("recep"))}, {"prof": str(self.uid("admin"))}]
        for extra in casos:
            r = self.reagendar(self.recep, self.a, **dict({"prof": prof}, **extra))
            self.assertEqual(self.msg_do_redirect(r), "invalido", extra)
        linha = self.linha(self.a)
        self.assertEqual((linha["data"], linha["hora"], linha["duracao_min"]), (TERCA, "09:00", 60))
        self.assertEqual(self.historico(self.a), [])
        self.assertEqual(self.eventos_db("agendamento_reagendado"), [])

    def test_profissional_inativo_nao_recebe_atendimento(self):
        with self.app.app_context():
            neuro = db.obter_usuario("neuro")
            db.atualizar_usuario(neuro["id"], neuro["nome"], neuro["perfil"], neuro["especialidade_id"], False)
        r = self.reagendar(self.recep, self.a, prof=str(self.uid("neuro")))
        self.assertEqual(self.msg_do_redirect(r), "invalido")

    def test_igual_ao_atual_diz_que_nada_mudou(self):
        r = self.reagendar(self.recep, self.a, data=TERCA, hora="09:00", prof=str(self.uid("psi")))
        self.assertEqual(self.msg_do_redirect(r), "sem_mudanca")
        self.assertEqual(self.historico(self.a), [])

    def test_so_a_duracao_ou_so_o_profissional_ja_conta_como_mudanca(self):
        self.assertEqual(self.msg_do_redirect(self.reagendar(
            self.recep, self.a, data=TERCA, hora="09:00", duracao="90", prof=str(self.uid("psi")))), "reagendado")
        self.assertEqual(self.msg_do_redirect(self.reagendar(
            self.recep, self.a, data=TERCA, hora="09:00", duracao="90", prof=str(self.uid("fono")))), "reagendado")
        self.assertEqual(len(self.historico(self.a)), 2)

    def test_pode_mover_para_dentro_da_propria_janela_sem_conflitar_consigo_mesmo(self):
        r = self.reagendar(self.recep, self.a, data=TERCA, hora="09:30", prof=str(self.uid("psi")))
        self.assertEqual(self.msg_do_redirect(r), "reagendado")

    def test_conflito_com_outro_atendimento_do_paciente(self):
        self.ag(QUINTA, "10:30", prof="fono", pid=1)
        r = self.reagendar(self.recep, self.a, prof=str(self.uid("psi")))
        self.assertEqual(self.msg_do_redirect(r), "conflito")
        self.assertEqual(self.linha(self.a)["data"], TERCA)
        self.assertIn("Este paciente já tem atendimento", self.html(self.recep, "/agenda/%d?msg=conflito" % self.a))

    def test_conflito_com_outro_atendimento_do_profissional(self):
        self.ag(QUINTA, "10:30", prof="psi", pid=2)
        r = self.reagendar(self.recep, self.a, prof=str(self.uid("psi")))
        self.assertEqual(self.msg_do_redirect(r), "conflito_prof")
        self.assertEqual(self.linha(self.a)["data"], TERCA)

    def test_atendimento_cancelado_de_outro_nao_atrapalha(self):
        self.ag(QUINTA, "10:00", prof="psi", pid=2, status="cancelado")
        r = self.reagendar(self.recep, self.a, prof=str(self.uid("psi")))
        self.assertEqual(self.msg_do_redirect(r), "reagendado")

    def test_respeita_o_horario_de_atendimento_do_profissional(self):
        with self.app.app_context():
            db.salvar_disponibilidade(self.uid("psi"), [(1, "08:00", "12:00")])      # só terças de manhã
        prof = str(self.uid("psi"))
        r = self.reagendar(self.recep, self.a, prof=prof, data=QUINTA, hora="10:00")
        self.assertEqual(self.msg_do_redirect(r), "fora_horario")
        self.assertIn("atende apenas em", self.html(self.recep, "/agenda/%d?msg=fora_horario&pm=%s" % (self.a, prof)))
        self.assertEqual(self.linha(self.a)["data"], TERCA)
        self.assertEqual(self.msg_do_redirect(self.reagendar(
            self.recep, self.a, prof=prof, data="2030-07-23", hora="11:00")), "reagendado")        # outra terça, cabe

    def test_so_o_administrador_faz_encaixe_fora_do_horario(self):
        with self.app.app_context():
            db.salvar_disponibilidade(self.uid("psi"), [(1, "08:00", "12:00")])
        prof = str(self.uid("psi"))
        r = self.reagendar(self.recep, self.a, prof=prof, encaixe="1")                 # recepção: o campo é ignorado
        self.assertEqual(self.msg_do_redirect(r), "fora_horario")
        self.assertEqual(self.eventos_db("encaixe_fora_do_horario"), [])
        r = self.reagendar(self.admin, self.a, prof=prof, encaixe="1")
        self.assertEqual(self.msg_do_redirect(r), "reagendado")
        self.assertEqual(len(self.eventos_db("encaixe_fora_do_horario")), 1)
        self.assertNotIn('name="encaixe"', self.html(self.recep, "/agenda/%d" % self.a))
        self.assertIn('name="encaixe"', self.html(self.admin, "/agenda/%d" % self.a))

    def test_recepcao_define_o_profissional_de_um_atendimento_a_definir(self):
        sem = self.ag(TERCA, "14:00", prof=None, pid=2)
        r = self.reagendar(self.recep, sem, data=TERCA, hora="14:00", prof=str(self.uid("fono")))
        self.assertEqual(self.msg_do_redirect(r), "reagendado")
        self.assertEqual(self.linha(sem)["profissional_id"], self.uid("fono"))
        [h] = self.historico(sem)
        self.assertIsNone(h["de_profissional_id"])
        self.assertIn("a definir -> %d" % self.uid("fono"), self.eventos_db("agendamento_reagendado")[0]["detalhe"])

    def test_atendimento_que_nao_esta_agendado_nao_e_reagendado(self):
        for status in ("realizado", "faltou", "cancelado"):
            aid = self.ag(TERCA, "16:00", prof="psi", pid=2, status=status)
            self.assertEqual(self.msg_do_redirect(self.reagendar(self.recep, aid, prof=str(self.uid("psi")))),
                             "nao_reagenda", status)
            self.assertEqual(self.linha(aid)["data"], TERCA)
        self.assertEqual(self.contar("reagendamentos"), 0)

    def test_paciente_arquivado_nao_e_reagendado(self):
        self.post("/paciente/1/arquivar", cliente=self.admin)
        r = self.reagendar(self.recep, self.a, prof=str(self.uid("psi")))
        self.assertEqual(self.msg_do_redirect(r), "paciente_arquivado")
        self.assertEqual(self.linha(self.a)["data"], TERCA)
        self.assertIn("arquivado", self.html(self.recep, "/agenda/%d" % self.a))

    def test_atendimento_atrasado_pode_ser_remarcado_para_o_futuro(self):
        atrasado = self.ag(ONTEM, "08:00", prof="psi", pid=2)
        r = self.reagendar(self.recep, atrasado, data=AMANHA, hora="08:00", prof=str(self.uid("psi")))
        self.assertEqual(self.msg_do_redirect(r), "reagendado")
        with self.app.app_context():
            self.assertEqual(db.contar_atrasados(HOJE), 0)

    def test_sem_token_de_seguranca_e_recusado(self):
        r = self.recep.post("/agenda/%d/reagendar" % self.a, data={"data": QUINTA, "hora": "10:00", "motivo": "familia"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.linha(self.a)["data"], TERCA)

    def test_profissional_reagenda_so_o_proprio_e_so_para_si(self):
        psi = self.logar("psi")
        outro = self.ag(TERCA, "13:00", prof="fono", pid=2)
        sem = self.ag(TERCA, "15:00", prof=None, pid=2)
        for aid in (outro, sem):
            self.assertEqual(self.reagendar(psi, aid, prof=str(self.uid("psi"))).status_code, 403, aid)
            self.assertEqual(self.linha(aid)["data"], TERCA)
        # tentar passar o próprio atendimento para outro profissional é negado
        self.assertEqual(self.reagendar(psi, self.a, prof=str(self.uid("fono"))).status_code, 403)
        self.assertEqual(self.linha(self.a)["profissional_id"], self.uid("psi"))
        # o campo de profissional vazio vale como "eu mesmo"
        self.assertEqual(self.msg_do_redirect(self.reagendar(psi, self.a, prof="")), "reagendado")
        self.assertEqual(self.linha(self.a)["profissional_id"], self.uid("psi"))
        self.assertEqual(self.historico(self.a)[0]["por_usuario"], "psi")

    def test_formulario_do_profissional_so_lista_ele_mesmo(self):
        html = self.html(self.logar("psi"), "/agenda/%d" % self.a)
        formulario = html.split('id="r-prof"')[1].split("</select>")[0]
        self.assertIn("Psi Teste", formulario)
        self.assertNotIn("Fono Teste", formulario)
        self.assertNotIn("A definir", formulario)
        completo = self.html(self.recep, "/agenda/%d" % self.a).split('id="r-prof"')[1].split("</select>")[0]
        for esperado in ("A definir", "Psi Teste", "Fono Teste"):
            self.assertIn(esperado, completo)


# ======================================================================
class TesteHistoricoNaoSeApaga(BasePasso9):
    def test_o_banco_recusa_alterar_ou_apagar_o_historico(self):
        a = self.ag(TERCA, "09:00", prof="psi")
        self.reagendar(self.logar("recep"), a, prof=str(self.uid("psi")))
        conn = sqlite3.connect(Path(self.pasta) / "espacoluz.db")
        try:
            with self.assertRaisesRegex(sqlite3.DatabaseError, "não pode ser alterado"):
                conn.execute("UPDATE reagendamentos SET motivo = 'outro'")
            with self.assertRaisesRegex(sqlite3.DatabaseError, "não pode ser apagado"):
                conn.execute("DELETE FROM reagendamentos")
        finally:
            conn.close()
        self.assertEqual(self.contar("reagendamentos"), 1)


# ======================================================================
class TesteParaConfirmarNoInicio(BasePasso9):
    def setUp(self):
        super().setUp()
        self.amanha_psi = self.ag(AMANHA, "09:00", prof="psi", pid=1)
        self.amanha_fono = self.ag(AMANHA, "11:00", prof="fono", pid=2)
        self.hoje = self.ag(HOJE, "08:00", prof="psi", pid=2)

    def bloco(self, cliente):
        html = self.html(cliente, "/")
        return html.split("Para confirmar")[1].split("Atendimentos de hoje")[0] if "Para confirmar" in html else ""

    def test_lista_os_dos_proximos_dois_dias_sem_confirmacao(self):
        depois = self.ag((date.today() + timedelta(days=2)).isoformat(),
                         "10:00", prof="psi", pid=2)
        longe = self.ag((date.today() + timedelta(days=3)).isoformat(),
                        "10:00", prof="psi", pid=2)
        bloco = self.bloco(self.logar("recep"))
        for aid in (self.amanha_psi, self.amanha_fono, depois):
            self.assertIn('/agenda/%d"' % aid, bloco)
        for aid in (self.hoje, longe):
            self.assertNotIn('/agenda/%d"' % aid, bloco)

    def test_some_da_lista_quando_confirma(self):
        recep = self.logar("recep")
        self.confirmar(recep, self.amanha_psi)
        bloco = self.bloco(recep)
        self.assertNotIn('/agenda/%d"' % self.amanha_psi, bloco)
        self.assertIn('/agenda/%d"' % self.amanha_fono, bloco)
        self.confirmar(recep, self.amanha_fono, quem="outra")
        self.assertEqual(self.bloco(recep), "")                     # nada a confirmar: o bloco nem aparece

    def test_volta_para_a_lista_se_desfaz_a_confirmacao(self):
        recep = self.logar("recep")
        self.confirmar(recep, self.amanha_psi)
        self.post("/agenda/%d/desfazer-confirmacao" % self.amanha_psi, cliente=recep)
        self.assertIn('/agenda/%d"' % self.amanha_psi, self.bloco(recep))

    def test_cancelado_ou_realizado_nao_entra(self):
        self.ag(AMANHA, "15:00", prof="psi", pid=2, status="cancelado")
        self.assertEqual(self.bloco(self.logar("psi")).count("linha-agenda "), 1)

    def test_profissional_ve_so_os_proprios(self):
        bloco = self.bloco(self.logar("psi"))
        self.assertIn('/agenda/%d"' % self.amanha_psi, bloco)
        self.assertNotIn('/agenda/%d"' % self.amanha_fono, bloco)


# ======================================================================
class TesteMigracaoParaAVersao7(unittest.TestCase):
    """Um banco da versão 6 (passo 8) é migrado sem perder nada e com cópia de segurança."""

    def setUp(self):
        self.pasta = tempfile.mkdtemp()
        self.caminho = Path(self.pasta) / "espacoluz.db"
        with mock.patch.object(db, "VERSAO_ESQUEMA", 6):
            db.preparar_banco(str(self.caminho))
        conn = sqlite3.connect(self.caminho)
        conn.execute("INSERT INTO usuarios (usuario, nome, senha_hash, perfil) VALUES ('antigo', 'Antigo', ?, 'administrador')", (HASH_TESTE,))
        conn.execute("INSERT INTO pacientes (nome, servico, nome_chave) VALUES ('Ana', 'ABA', 'ana')")
        conn.execute("INSERT INTO agendamentos (paciente_id, data, hora, tipo, status) VALUES (1, '2030-07-16', '09:00', 'ABA', 'agendado')")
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

    def test_o_banco_de_antes_e_realmente_da_versao_6(self):
        self.assertEqual(self.consultar("PRAGMA user_version")[0][0], 6)
        self.assertNotIn("confirmado_em", [c[1] for c in self.consultar("PRAGMA table_info(agendamentos)")])

    def test_migra_preservando_o_atendimento_sem_confirmacao(self):
        db.preparar_banco(str(self.caminho))
        self.assertEqual(self.consultar("PRAGMA user_version")[0][0], db.VERSAO_ESQUEMA)
        self.assertEqual(self.consultar("SELECT data, hora, status, confirmado_em, confirmado_com FROM agendamentos"),
                         [("2030-07-16", "09:00", "agendado", None, None)])
        self.assertEqual(self.consultar("SELECT COUNT(*) FROM reagendamentos")[0][0], 0)

    def test_faz_copia_antes_de_migrar_e_a_copia_continua_na_versao_6(self):
        db.preparar_banco(str(self.caminho))
        copias = list((Path(self.pasta) / "backups").glob("antes-da-migracao-v6-para-v%d-*.db" % db.VERSAO_ESQUEMA))
        self.assertEqual(len(copias), 1)
        self.assertEqual(self.consultar("PRAGMA user_version", copias[0])[0][0], 6)

    def test_banco_novo_ja_nasce_com_as_estruturas_do_passo_9(self):
        novo = Path(self.pasta) / "novo.db"
        db.preparar_banco(str(novo))
        self.assertEqual(self.consultar("PRAGMA user_version", novo)[0][0], db.VERSAO_ESQUEMA)
        colunas = [c[1] for c in self.consultar("PRAGMA table_info(agendamentos)", novo)]
        for c in ("confirmado_em", "confirmado_por", "confirmado_com", "confirmado_meio"):
            self.assertIn(c, colunas)
        self.assertEqual(self.consultar("SELECT COUNT(*) FROM reagendamentos", novo)[0][0], 0)


# ======================================================================
class TesteRegrasDePermissao(unittest.TestCase):
    def test_confirmar_e_reagendar_seguem_a_regra_de_alterar_o_atendimento(self):
        adm = {"perfil": "administrador", "id": 1}
        rec = {"perfil": "recepcao", "id": 2}
        psi = {"perfil": "profissional", "id": 3}
        dele, de_outro, sem = {"profissional_id": 3}, {"profissional_id": 4}, {"profissional_id": None}
        for u in (adm, rec):
            for a in (dele, de_outro, sem):
                self.assertTrue(permissoes.pode_confirmar_ou_reagendar(u, a))
        self.assertTrue(permissoes.pode_confirmar_ou_reagendar(psi, dele))
        self.assertFalse(permissoes.pode_confirmar_ou_reagendar(psi, de_outro))
        self.assertFalse(permissoes.pode_confirmar_ou_reagendar(psi, sem))


if __name__ == "__main__":
    unittest.main()
