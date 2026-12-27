"""Versão 5: duração e sobreposição, "Faltou", editar e arquivar paciente, editar relatório,
migração para o banco versão 3, logo e paleta."""
import re
import shutil
import sqlite3
import struct
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from app import create_app, db
from tests.test_app import HASH_TESTE, SENHA, cadastro
from tests.test_agenda_grade import BaseGrade, CSS
from tests.test_visual import AMANHA, BaseVisual, HOJE, ONTEM

RAIZ = Path(__file__).resolve().parent.parent


# ======================================================================
class TesteAgendarComDuracao(BaseGrade):
    def setUp(self):
        super().setUp()
        self.c = self.logar("recep")

    def agendar(self, **extra):
        d = {"pid": "1", "data": AMANHA, "hora": "09:00", "tipo": "ABA", "duracao": "60"}
        d.update(extra)
        return self.post("/agenda/novo", d, cliente=self.c)

    def duracoes_gravadas(self):
        with self.app.app_context():
            return [r["duracao_min"] for r in db.conexao().execute("SELECT duracao_min FROM agendamentos ORDER BY id")]

    def test_duracoes_oferecidas_ficam_gravadas(self):
        # horários bem separados, para que um atendimento não se sobreponha ao outro
        for hora, dur in (("06:00", 30), ("08:00", 45), ("10:00", 60), ("13:00", 90), ("16:00", 120)):
            self.assertIn("msg=ok", self.agendar(hora=hora, duracao=str(dur)).headers["Location"], hora)
        self.assertEqual(self.duracoes_gravadas(), [30, 45, 60, 90, 120])

    def test_sem_duracao_vale_60_minutos(self):
        self.agendar(duracao="")
        self.assertEqual(self.duracoes_gravadas(), [60])

    def test_duracao_invalida_e_recusada(self):
        for dur in ("0", "7", "10", "250", "500", "-30", "abc", "30.5"):
            self.assertIn("msg=invalido", self.agendar(duracao=dur).headers["Location"], dur)
        self.assertEqual(self.duracoes_gravadas(), [])

    def test_horario_fora_da_grade_ou_quebrado_e_recusado(self):
        casos = [("05:55", "30"), ("21:30", "60"), ("22:00", "15"), ("09:07", "30"), ("25:00", "30"), ("", "30"), ("9h", "30")]
        for hora, dur in casos:
            self.assertIn("msg=invalido", self.agendar(hora=hora, duracao=dur).headers["Location"], (hora, dur))
        self.assertEqual(self.duracoes_gravadas(), [])

    def test_primeiro_e_ultimo_horario_possiveis(self):
        self.assertIn("msg=ok", self.agendar(hora="06:00", duracao="30").headers["Location"])
        self.assertIn("msg=ok", self.agendar(hora="21:00", duracao="60", pid="2").headers["Location"])

    def test_sobreposicao_do_mesmo_paciente(self):
        self.agendar(hora="09:00", duracao="60")
        self.assertIn("msg=conflito", self.agendar(hora="09:30", duracao="30").headers["Location"])   # no meio
        self.assertIn("msg=conflito", self.agendar(hora="08:30", duracao="60").headers["Location"])   # entra por baixo
        self.assertIn("msg=conflito", self.agendar(hora="08:00", duracao="120").headers["Location"])  # engole o outro
        self.assertEqual(self.duracoes_gravadas(), [60])

    def test_um_atendimento_pode_comecar_quando_o_outro_termina(self):
        self.agendar(hora="09:00", duracao="60")
        self.assertIn("msg=ok", self.agendar(hora="10:00", duracao="60").headers["Location"])
        self.assertIn("msg=ok", self.agendar(hora="08:00", duracao="60").headers["Location"])

    def test_sobreposicao_do_profissional_com_outro_paciente(self):
        fono = str(self.uid("fono"))
        self.agendar(hora="09:00", duracao="90", prof=fono)
        r = self.agendar(pid="2", hora="10:00", duracao="30", prof=fono)
        self.assertIn("msg=conflito_prof", r.headers["Location"])
        self.assertIn("msg=ok", self.agendar(pid="2", hora="10:30", duracao="30", prof=fono).headers["Location"])
        self.assertIn("msg=ok", self.agendar(pid="2", hora="10:00", duracao="30", prof=str(self.uid("psi"))).headers["Location"])

    def test_cancelado_e_faltou_liberam_o_horario_mas_realizado_ocupa(self):
        for status, libera in (("cancelado", True), ("faltou", True), ("realizado", False)):
            dia = (date.today() + timedelta(days=5 + len(status))).isoformat()
            self.ag(dia, "09:00", 60, status=status)
            r = self.agendar(data=dia, hora="09:30", duracao="30")
            self.assertEqual("msg=ok" in r.headers["Location"], libera, status)

    def test_mesmo_horario_em_dias_diferentes_nao_conflita(self):
        self.agendar()
        outro = (date.today() + timedelta(days=2)).isoformat()
        self.assertIn("msg=ok", self.agendar(data=outro).headers["Location"])

    def test_paciente_arquivado_nao_pode_ser_agendado(self):
        with self.app.app_context():
            db.definir_paciente_ativo(2, False)
        self.assertIn("msg=invalido", self.agendar(pid="2").headers["Location"])
        self.assertIn("msg=ok", self.agendar(pid="1").headers["Location"])

    def test_depois_de_agendar_a_agenda_abre_na_semana_do_atendimento(self):
        longe = (date.today() + timedelta(days=40)).isoformat()
        r = self.agendar(data=longe)
        self.assertIn("ref=" + longe, r.headers["Location"])
        html = self.html(self.c, r.headers["Location"])
        self.assertIn("Paciente Teste", re.search(r'class="evento [^"]*"\s+data-abrir-dialogo="dlg-ev-\d+"\s+title="([^"]*)"', html).group(1))


# ======================================================================
class TesteSituacaoFaltou(BaseGrade):
    def setUp(self):
        super().setUp()
        self.c = self.logar("recep")

    def test_marcar_falta(self):
        aid = self.ag(HOJE, "09:00")
        r = self.post("/agenda/%d/status" % aid, {"status": "faltou"}, cliente=self.c)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.status_agendamento(aid), "faltou")

    def test_so_agendado_pode_mudar_de_situacao(self):
        for inicial in ("realizado", "faltou", "cancelado"):
            aid = self.ag(HOJE, "09:00", status=inicial, pid=2)
            for novo in ("realizado", "faltou", "cancelado"):
                self.post("/agenda/%d/status" % aid, {"status": novo}, cliente=self.c)
            self.assertEqual(self.status_agendamento(aid), inicial)

    def test_situacao_inexistente_e_ignorada(self):
        aid = self.ag(HOJE, "09:00")
        self.post("/agenda/%d/status" % aid, {"status": "confirmado"}, cliente=self.c)
        self.assertEqual(self.status_agendamento(aid), "agendado")

    def test_falta_conta_no_total_do_dia_mas_nao_como_pendente(self):
        self.ag(HOJE, "09:00", status="faltou")
        self.ag(HOJE, "10:00", status="agendado", pid=2)
        self.assertEqual(self.indicadores(self.html(self.logar("admin"), "/")), [2, 0, 1, 2])

    def test_falta_nao_gera_aviso_de_sem_baixa(self):
        self.ag(ONTEM, "09:00", status="faltou")
        self.assertNotIn("sem baixa", self.html(self.logar("admin"), "/"))
        with self.app.app_context():
            self.assertEqual(db.contar_atrasados(HOJE), 0)

    def test_falta_aparece_na_lista_e_na_ficha(self):
        self.ag(AMANHA, "09:00", status="faltou")
        self.assertIn("Faltou", self.html(self.c, "/agenda?vista=lista"))
        self.assertIn("Faltou", self.html(self.c, "/paciente/1?aba=atendimentos"))


class TesteVoltarDepoisDeAcao(BaseGrade):
    def setUp(self):
        super().setUp()
        self.c = self.logar("recep")
        self.aid = self.ag(HOJE, "09:00")

    def acao(self, voltar):
        aid = self.ag(HOJE, "11:00", pid=2)
        return self.post("/agenda/%d/status" % aid, {"status": "faltou", "voltar": voltar}, cliente=self.c)

    def test_volta_para_a_mesma_tela_da_agenda(self):
        for destino in ("/agenda?vista=dia&ref=2030-07-16", "/agenda?vista=lista&periodo=hoje",
                        "/agenda?vista=semana&ref=2030-07-17&filtrado=1&status=agendado"):
            self.assertEqual(self.acao(destino).headers["Location"], destino)

    def test_destinos_que_nao_sao_da_agenda_sao_ignorados(self):
        padrao = "/agenda"
        for ruim in ("https://site-malicioso.example/", "//site-malicioso.example", "/pacientes", "/admin/usuarios",
                     "javascript:alert(1)", "\\\\site-malicioso.example", "/agenda//site-malicioso.example",
                     "/agenda\r\nSet-Cookie: x=1", "", "agenda", "http://127.0.0.1/agenda"):
            self.assertEqual(urlpath(self.acao(ruim).headers["Location"]), padrao, repr(ruim))

    def test_a_mudanca_acontece_mesmo_com_destino_ruim(self):
        aid = self.ag(HOJE, "13:00", pid=2)
        self.post("/agenda/%d/status" % aid, {"status": "cancelado", "voltar": "https://x.example"}, cliente=self.c)
        self.assertEqual(self.status_agendamento(aid), "cancelado")


def urlpath(location):
    return location.split("?")[0] if location.startswith("/") else location


# ======================================================================
class TesteEditarPaciente(BaseVisual):
    def editar(self, cliente, **extra):
        d = cadastro("Nome Novo", 9, servico="Avaliação")
        d.update(extra)
        return self.post("/paciente/1/editar", d, cliente=cliente)

    def paciente(self):
        with self.app.app_context():
            return db.obter_paciente(1)

    def test_recepcao_e_administrador_editam_os_dados(self):
        for login in ("recep", "admin"):
            r = self.editar(self.logar(login), nome="Nome de %s" % login)
            self.assertIn("msg=paciente_ok", r.headers["Location"], login)
            self.assertEqual(self.paciente()["nome"], "Nome de %s" % login)

    def test_profissional_nao_edita_o_cadastro(self):
        for login in ("fono", "psi"):
            self.assertEqual(self.editar(self.logar(login)).status_code, 403, login)
            self.assertEqual(self.logar(login).get("/paciente/1/editar").status_code, 403, login)
        self.assertEqual(self.paciente()["nome"], "Paciente Teste")

    def test_alteracoes_ficam_gravadas_e_aparecem_na_ficha(self):
        c = self.logar("recep")
        self.editar(c, nome="Maria Editada", servico="Reabilitação", data_nascimento="2015-03-10")
        p = self.paciente()
        self.assertEqual((p["nome"], p["data_nascimento"], p["servico"]), ("Maria Editada", "2015-03-10", "Reabilitação"))
        html = self.html(c, "/paciente/1")
        self.assertIn("Maria Editada", html)
        self.assertIn("10/03/2015", html)

    def test_aviso_de_sucesso_na_ficha(self):
        c = self.logar("recep")
        r = self.editar(c)
        self.assertIn("Dados do paciente atualizados", self.html(c, r.headers["Location"]))

    def test_dados_invalidos_nao_alteram_nada(self):
        c = self.logar("recep")
        antes = self.paciente()
        futuro = (date.today() + timedelta(days=3)).isoformat()
        casos = [{"nome": "   "}, {"nome": ""}, {"data_nascimento": "abc"}, {"data_nascimento": ""},
                 {"data_nascimento": "1800-01-01"}, {"data_nascimento": futuro},
                 {"servico": "Inventado"}, {"servico": ""}, {"cpf": "111.111.111-11"}, {"cid": "lixo"}]
        for extra in casos:
            r = self.editar(c, **extra)
            self.assertEqual(r.status_code, 200, extra)        # volta ao formulário com os erros
            self.assertIn("Não foi possível salvar", r.get_data(as_text=True), extra)
        self.assertEqual(self.paciente(), antes)

    def test_formulario_volta_preenchido_com_o_que_foi_digitado(self):
        r = self.editar(self.logar("recep"), nome="Digitei Isto", cpf="111.111.111-11")
        html = r.get_data(as_text=True)
        self.assertIn('value="Digitei Isto"', html)

    def test_nome_muito_longo_e_cortado(self):
        self.editar(self.logar("recep"), nome="A" * 200)
        self.assertEqual(len(self.paciente()["nome"]), 80)

    def test_sem_token_csrf_e_recusado(self):
        d = cadastro("Sem Token", 9)
        r = self.logar("recep").post("/paciente/1/editar", data=d)
        self.assertEqual(r.status_code, 400)
        self.assertNotEqual(self.paciente()["nome"], "Sem Token")

    def test_sem_login_vai_para_a_tela_de_entrada(self):
        r = self.editar(self.c)
        self.assertIn("/login", r.headers["Location"])
        self.assertNotEqual(self.paciente()["nome"], "Nome Novo")

    def test_paciente_inexistente_nao_quebra(self):
        r = self.post("/paciente/999/editar", cadastro("X Y", 9), cliente=self.logar("recep"))
        self.assertTrue(r.headers["Location"].endswith("/pacientes"))
        self.assertTrue(self.logar("recep").get("/paciente/999/editar").headers["Location"].endswith("/pacientes"))

    def test_texto_perigoso_e_escapado(self):
        c = self.logar("recep")
        self.editar(c, nome="<script>alert(1)</script>")
        html = self.html(c, "/paciente/1")
        self.assertNotIn("<script>alert(1)", html)
        self.assertIn("&lt;script&gt;", html)

    def test_edicao_fica_no_registro_de_acessos_sem_os_dados(self):
        self.editar(self.logar("recep"), nome="Segredo Do Nome", rg="12.345.678-9")
        with self.app.app_context():
            registros = str(db.listar_acessos())
        self.assertIn("paciente_editado", registros)
        self.assertIn("nome", registros)                      # só o NOME do campo alterado
        self.assertNotIn("Segredo Do Nome", registros)
        self.assertNotIn("12.345.678-9", registros)

    def test_formulario_de_edicao_vem_preenchido(self):
        html = self.html(self.logar("recep"), "/paciente/1/editar")
        self.assertIn('value="Paciente Teste"', html)
        self.assertIn('action="/paciente/1/editar"', html)
        self.assertRegex(html, r"<option[^>]*selected[^>]*>ABA</option>")

    def test_editar_nao_mexe_nos_atendimentos_nem_nos_relatorios(self):
        self.relatorio(self.logar("fono"), objetivos="MANTIDO")
        self.editar(self.logar("recep"), nome="Outro Nome")
        self.assertIn("MANTIDO", self.html(self.logar("fono"), "/paciente/1?aba=evolucoes"))


class TesteArquivarPaciente(BaseGrade):
    def arquivar(self, cliente, pid=1):
        return self.post("/paciente/%d/arquivar" % pid, {}, cliente=cliente)

    def restaurar(self, cliente, pid=1):
        return self.post("/paciente/%d/restaurar" % pid, {}, cliente=cliente)

    def ativo(self, pid=1):
        with self.app.app_context():
            return db.obter_paciente(pid)["ativo"]

    def test_so_administrador_arquiva_e_restaura(self):
        for login in ("recep", "fono", "psi"):
            c = self.logar(login)
            self.assertEqual(self.arquivar(c).status_code, 403, login)
        self.assertEqual(self.ativo(), 1)
        self.assertIn("msg=arquivado", self.arquivar(self.logar("admin")).headers["Location"])
        self.assertEqual(self.ativo(), 0)
        for login in ("recep", "fono"):
            self.assertEqual(self.restaurar(self.logar(login)).status_code, 403, login)
        self.assertEqual(self.ativo(), 0)
        self.assertIn("msg=restaurado", self.restaurar(self.logar("admin")).headers["Location"])
        self.assertEqual(self.ativo(), 1)

    def test_sem_token_csrf_e_recusado(self):
        r = self.logar("admin").post("/paciente/1/arquivar", data={})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.ativo(), 1)

    def test_botao_so_aparece_para_o_administrador_e_pede_confirmacao(self):
        html = self.html(self.logar("admin"), "/paciente/1")
        self.assertIn("Arquivar paciente", html)
        self.assertIn('data-confirmar="Arquivar Paciente Teste?', html)
        for login in ("recep", "fono"):
            self.assertNotIn("Arquivar paciente", self.html(self.logar(login), "/paciente/1"))

    def test_arquivado_some_das_listas_e_da_contagem(self):
        admin, recep = self.logar("admin"), self.logar("recep")
        self.arquivar(admin, 2)
        self.assertNotIn("Segundo Paciente", self.html(recep, "/pacientes"))
        self.assertIn("1 paciente<", self.html(recep, "/pacientes"))
        self.assertEqual(self.indicadores(self.html(recep, "/"))[3], 1)
        select = re.search(r'<select id="p".*?</select>', self.html(recep, "/agenda"), re.S).group(0)
        self.assertNotIn("Segundo Paciente", select)

    def test_administrador_ve_os_arquivados_quando_pede(self):
        admin = self.logar("admin")
        self.arquivar(admin, 2)
        html = self.html(admin, "/pacientes?arquivados=1")
        self.assertIn("Segundo Paciente", html)
        self.assertIn("Arquivado", html)
        self.assertIn("Ocultar arquivados", html)
        self.assertNotIn("Segundo Paciente", self.html(admin, "/pacientes"))
        self.assertIn("Mostrar arquivados", self.html(admin, "/pacientes"))

    def test_outros_perfis_nao_veem_arquivados_nem_forcando_a_URL(self):
        self.arquivar(self.logar("admin"), 2)
        for login in ("recep", "fono"):
            html = self.html(self.logar(login), "/pacientes?arquivados=1")
            self.assertNotIn("Segundo Paciente", html, login)
            self.assertNotIn("Mostrar arquivados", html)

    def test_ficha_do_arquivado_mostra_aviso_e_esconde_acoes(self):
        self.arquivar(self.logar("admin"))
        fono = self.html(self.logar("fono"), "/paciente/1")
        self.assertIn("Paciente arquivado", fono)
        self.assertNotIn("Nova evolução", fono)
        self.assertNotIn("Agendar atendimento", fono)
        self.assertNotIn("Restaurar paciente", fono)
        self.assertIn("Restaurar paciente", self.html(self.logar("admin"), "/paciente/1"))

    def test_arquivado_nao_recebe_relatorio(self):
        self.arquivar(self.logar("admin"))
        fono = self.logar("fono")
        self.assertEqual(self.relatorio(fono).status_code, 302)
        self.assertEqual(self.contar("relatorios"), 0)
        self.assertEqual(fono.get("/relatorio/novo?pid=1").status_code, 302)

    def test_historico_continua_inteiro_depois_de_arquivar_e_restaurar(self):
        self.relatorio(self.logar("fono"), objetivos="HISTORICO-QUE-FICA")
        aid = self.ag(AMANHA, "09:00")
        admin = self.logar("admin")
        self.arquivar(admin)
        self.assertIn("HISTORICO-QUE-FICA", self.html(self.logar("fono"), "/paciente/1?aba=evolucoes"))
        self.assertIn(aid, self.ids(self.html(self.logar("recep"), "/agenda?vista=semana&ref=%s" % AMANHA)))
        self.restaurar(admin)
        self.assertIn("HISTORICO-QUE-FICA", self.html(self.logar("fono"), "/paciente/1?aba=evolucoes"))
        self.assertIn("Nova evolução", self.html(self.logar("fono"), "/paciente/1"))

    def test_arquivar_e_restaurar_ficam_no_registro_de_acessos(self):
        admin = self.logar("admin")
        self.arquivar(admin)
        self.restaurar(admin)
        with self.app.app_context():
            registros = str(db.listar_acessos())
        self.assertIn("paciente_arquivado", registros)
        self.assertIn("paciente_restaurado", registros)

    def test_paciente_inexistente_nao_quebra(self):
        self.assertEqual(self.arquivar(self.logar("admin"), 999).status_code, 302)
        self.assertEqual(self.restaurar(self.logar("admin"), 999).status_code, 302)

    def test_arquivado_ainda_pode_ter_os_dados_editados(self):
        self.arquivar(self.logar("admin"))
        r = self.post("/paciente/1/editar", cadastro("Corrigido", 7), cliente=self.logar("recep"))
        self.assertIn("paciente_ok", r.headers["Location"])


# ======================================================================
class TesteEditarRelatorio(BaseVisual):
    def setUp(self):
        super().setUp()
        self.fono = self.logar("fono")
        self.relatorio(self.fono, objetivos="ORIGINAL-FONO", observacoes="obs original")
        self.rid = self.ultimo_relatorio()

    def ultimo_relatorio(self):
        with self.app.app_context():
            return db.conexao().execute("SELECT MAX(id) FROM relatorios").fetchone()[0]

    def dados(self, **extra):
        d = {"data": date.today().isoformat(), "tipo": "Reabilitação", "objetivos": "EDITADO-FONO",
             "desempenho": "Com independência", "observacoes": "obs nova"}
        d.update(extra)
        return d

    def editar(self, cliente, rid=None, **extra):
        return self.post("/relatorio/%d/editar" % (rid or self.rid), self.dados(**extra), cliente=cliente)

    def relatorio_gravado(self, rid=None):
        with self.app.app_context():
            return db.obter_relatorio(rid or self.rid)

    def test_o_autor_edita_e_volta_para_a_aba_de_relatorios(self):
        r = self.editar(self.fono)
        self.assertIn("aba=evolucoes", r.headers["Location"])
        self.assertIn("msg=editado", r.headers["Location"])
        rel = self.relatorio_gravado()
        self.assertEqual((rel["objetivos"], rel["tipo"], rel["desempenho"], rel["observacoes"]),
                         ("EDITADO-FONO", "Reabilitação", "Com independência", "obs nova"))
        html = self.html(self.fono, r.headers["Location"])
        self.assertIn("EDITADO-FONO", html)
        self.assertNotIn("ORIGINAL-FONO", html)
        self.assertIn("Evolução atualizada", html)

    def test_autoria_e_especialidade_originais_nao_mudam(self):
        antes = self.relatorio_gravado()
        self.editar(self.fono)
        depois = self.relatorio_gravado()
        self.assertEqual((depois["autor_id"], depois["autor_especialidade_id"], depois["paciente_id"]),
                         (antes["autor_id"], antes["autor_especialidade_id"], antes["paciente_id"]))

    def test_data_da_edicao_fica_gravada_e_aparece_na_ficha(self):
        self.assertIsNone(self.relatorio_gravado()["editado_em"])
        self.assertNotIn("editado em", self.html(self.fono, "/paciente/1?aba=evolucoes"))
        self.editar(self.fono)
        self.assertRegex(self.relatorio_gravado()["editado_em"], r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$")
        self.assertIn("editado em " + date.today().strftime("%d/%m/%Y"), self.html(self.fono, "/paciente/1?aba=evolucoes"))

    def test_so_o_proprio_autor_edita(self):
        for login in ("psi", "neuro", "admin", "recep"):
            c = self.logar(login)
            self.assertEqual(c.get("/relatorio/%d/editar" % self.rid).status_code, 403, login)
            self.assertEqual(self.editar(c).status_code, 403, login)
        self.assertEqual(self.relatorio_gravado()["objetivos"], "ORIGINAL-FONO")

    def test_profissional_da_mesma_especialidade_tambem_nao_edita_o_dos_outros(self):
        with self.app.app_context():
            db.criar_usuario("fono2", "Outro Fono", HASH_TESTE, "profissional", self.esp["Fonoaudiólogo"])
        c = self.logar("fono2")
        self.assertIn("ORIGINAL-FONO", self.html(c, "/paciente/1?aba=evolucoes"))     # lê...
        self.assertEqual(self.editar(c).status_code, 403)                            # ...mas não edita

    def test_link_de_editar_so_para_o_autor(self):
        self.assertIn("/relatorio/%d/editar" % self.rid, self.html(self.fono, "/paciente/1?aba=evolucoes"))
        for login in ("psi", "admin"):
            self.assertNotIn("/relatorio/%d/editar" % self.rid, self.html(self.logar(login), "/paciente/1?aba=evolucoes"), login)

    def test_formulario_de_edicao_vem_preenchido(self):
        html = self.html(self.fono, "/relatorio/%d/editar" % self.rid)
        self.assertIn("Editar evolução", html)
        self.assertIn("ORIGINAL-FONO", html)
        self.assertIn("obs original", html)
        self.assertIn('action="/relatorio/%d/editar"' % self.rid, html)
        self.assertIn("Salvar alterações", html)
        self.assertNotIn('name="pid"', html)

    def test_dados_invalidos_voltam_ao_formulario_sem_gravar(self):
        casos = [{"objetivos": "  "}, {"data": (date.today() + timedelta(days=1)).isoformat()}, {"data": "abc"},
                 {"tipo": "x"}, {"desempenho": "x"}]
        for extra in casos:
            r = self.editar(self.fono, **extra)
            self.assertEqual(r.status_code, 400, extra)
            self.assertIn("Confira os campos", r.get_data(as_text=True))
        self.assertEqual(self.relatorio_gravado()["objetivos"], "ORIGINAL-FONO")
        self.assertIsNone(self.relatorio_gravado()["editado_em"])

    def test_sem_token_csrf_e_recusado(self):
        r = self.fono.post("/relatorio/%d/editar" % self.rid, data=self.dados())
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.relatorio_gravado()["objetivos"], "ORIGINAL-FONO")

    def test_relatorio_inexistente_nao_quebra(self):
        self.assertEqual(self.fono.get("/relatorio/9999/editar").status_code, 302)
        self.assertEqual(self.editar(self.fono, rid=9999).status_code, 302)

    def test_paciente_arquivado_bloqueia_a_edicao(self):
        with self.app.app_context():
            db.definir_paciente_ativo(1, False)
        self.assertEqual(self.fono.get("/relatorio/%d/editar" % self.rid).status_code, 302)
        self.editar(self.fono)
        self.assertEqual(self.relatorio_gravado()["objetivos"], "ORIGINAL-FONO")
        self.assertNotIn("/relatorio/%d/editar" % self.rid, self.html(self.fono, "/paciente/1?aba=evolucoes"))

    def test_relatorio_restrito_continua_restrito_depois_de_editado(self):
        psi = self.logar("psi")
        self.relatorio(psi, objetivos="SEGREDO-PSI")
        rid = self.ultimo_relatorio()
        self.editar(psi, rid=rid, objetivos="SEGREDO-PSI-EDITADO")
        self.assertNotIn("SEGREDO-PSI", self.html(self.fono, "/paciente/1?aba=evolucoes"))
        self.assertIn("SEGREDO-PSI-EDITADO", self.html(psi, "/paciente/1?aba=evolucoes"))
        self.assertEqual(self.editar(self.fono, rid=rid).status_code, 403)        # e o Fono não edita o do Psi

    def test_edicao_no_registro_de_acessos_sem_o_conteudo(self):
        self.editar(self.fono, objetivos="TEXTO-CLINICO-RESERVADO")
        with self.app.app_context():
            registros = str(db.listar_acessos())
        self.assertIn("relatorio_editado", registros)
        self.assertNotIn("TEXTO-CLINICO-RESERVADO", registros)

    def test_editar_nao_cria_relatorio_novo_nem_muda_o_agendamento(self):
        antes = self.contar("relatorios")
        self.editar(self.fono)
        self.assertEqual(self.contar("relatorios"), antes)

    def test_novo_relatorio_continua_funcionando(self):
        self.relatorio(self.fono, objetivos="OUTRO-NOVO")
        self.assertEqual(self.contar("relatorios"), 2)
        self.assertIn("OUTRO-NOVO", self.html(self.fono, "/paciente/1?aba=evolucoes"))


def corpo_png(caminho):
    dados = caminho.read_bytes()
    assert dados[:8] == b"\x89PNG\r\n\x1a\n", "não é PNG"
    largura, altura = struct.unpack(">II", dados[16:24])
    return largura, altura, dados[25]            # 6 = cor com transparência (RGBA)


class TesteIdentidadeVisual(BaseVisual):
    PALETA = {"verde-sálvia": "#A8B49A", "azul-petróleo": "#3D7180", "azul-claro": "#A9D6E5", "amarelo suave": "#F2C66D",
              "coral rosado": "#E9A0A9", "verde-claro": "#D5E2CC", "bege-creme": "#F8F4EC", "branco": "#FFFFFF",
              "texto principal": "#34434A"}

    def test_o_css_usa_toda_a_paleta_da_marca(self):
        raiz = CSS.split("}")[0].lower()
        for nome, cor in self.PALETA.items():
            self.assertIn(cor.lower(), raiz, nome)

    def test_fundo_creme_e_cartoes_brancos(self):
        self.assertRegex(CSS, r"body\{[^}]*background:var\(--creme\)")
        self.assertRegex(CSS, r"\.cartao\{background:#fff")
        self.assertRegex(CSS, r"\.botao\{[^}]*background:var\(--petroleo\)")
        self.assertRegex(CSS, r"h1\{[^}]*color:var\(--petroleo\)")

    def test_logo_existe_nos_tres_tamanhos_com_fundo_transparente(self):
        pasta = RAIZ / "app" / "static"
        for nome, lado in (("logo.png", 1178), ("logo-pequeno.png", 96), ("favicon.png", 64)):
            largura, altura, tipo = corpo_png(pasta / nome)
            self.assertEqual(largura, altura, nome)
            self.assertEqual(tipo, 6, nome + " precisa de transparência")
        self.assertEqual(corpo_png(pasta / "logo-pequeno.png")[:2], (96, 96))
        self.assertEqual(corpo_png(pasta / "favicon.png")[:2], (64, 64))
        self.assertGreaterEqual(corpo_png(pasta / "logo.png")[0], 400)

    def test_cantos_do_logo_sao_transparentes(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow não instalado")
        img = Image.open(RAIZ / "app" / "static" / "logo.png").convert("RGBA")
        for canto in ((0, 0), (img.width - 1, 0), (0, img.height - 1), (img.width - 1, img.height - 1)):
            self.assertEqual(img.getpixel(canto)[3], 0, canto)
        self.assertEqual(img.getpixel((img.width // 2, img.height // 2))[3], 255)

    def test_logo_aparece_no_menu_na_entrada_e_como_icone_da_janela(self):
        menu = self.html(self.logar("admin"), "/")
        self.assertIn('src="/static/logo-pequeno.png"', menu)
        self.assertIn('rel="icon" type="image/png" href="/static/favicon.png"', menu)
        entrada = self.c.get("/login").get_data(as_text=True)
        self.assertIn('src="/static/logo.png"', entrada)
        self.assertIn('alt="Logo do Espaço Luz', entrada)
        self.assertIn('rel="icon"', entrada)
        self.assertIn("faixa-marca", entrada)

    def test_arquivos_do_logo_sao_servidos(self):
        for nome in ("logo.png", "logo-pequeno.png", "favicon.png"):
            r = self.c.get("/static/" + nome)
            self.assertEqual((r.status_code, r.mimetype), (200, "image/png"), nome)
            r.close()

    def test_menu_lateral_e_claro(self):
        self.assertRegex(CSS, r"\.lateral\{background:var\(--branco\)")


def luminancia(hexa):
    h = hexa.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contraste(a, b):
    la, lb = sorted((luminancia(a), luminancia(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


class TesteContrasteDasCores(unittest.TestCase):
    """Texto precisa de pelo menos 4,5:1 contra o fundo (recomendação de acessibilidade)."""

    @classmethod
    def setUpClass(cls):
        raiz = CSS.split("}")[0]
        cls.v = {n: c for n, c in re.findall(r"--([\w-]+):(#[0-9A-Fa-f]{6})", raiz)}

    def _conferir_pares(self, pares):
        for fg, bg in pares:
            fg_c, bg_c = self.v.get(fg, fg), self.v.get(bg, bg)
            self.assertGreaterEqual(contraste(fg_c, bg_c), 4.5, "%s sobre %s = %.2f" % (fg, bg, contraste(fg_c, bg_c)))

    def test_texto_comum_e_titulos(self):
        self._conferir_pares([("texto", "branco"), ("texto", "creme"), ("petroleo", "branco"), ("petroleo", "creme"),
                          ("cinza", "branco"), ("cinza", "creme"), ("petroleo", "salvia-fundo"), ("texto", "salvia-fundo")])

    def test_botoes_e_selos(self):
        self._conferir_pares([("branco", "petroleo"), ("branco", "petroleo-escuro"), ("texto", "amarelo"),
                          ("branco", "erro"), ("erro", "branco")])

    def test_chips_e_alertas(self):
        self._conferir_pares([("petroleo-escuro", "azul-fundo"), ("ok", "verde-fundo"), ("erro", "coral-fundo"),
                          ("texto", "amarelo-fundo"), ("#5A4310", "amarelo-fundo"), ("ok", "verde-fundo"),
                          ("texto", "azul-fundo"), ("petroleo", "verde-fundo")])

    def test_blocos_da_agenda(self):
        regras = re.findall(r"\.evento\.(\w+)\{background:([^;]+);color:([^;]+);", CSS)
        self.assertEqual(sorted(n for n, _, _ in regras), ["agendado", "cancelado", "faltou", "realizado"])
        resolver = lambda valor: self.v[re.match(r"var\(--([\w-]+)\)", valor).group(1)] if valor.startswith("var(") else valor
        for nome, fundo, texto in regras:
            self.assertGreaterEqual(contraste(resolver(texto), resolver(fundo)), 4.5, nome)

    def test_cores_de_borda_dos_blocos_sao_da_paleta(self):
        self.assertRegex(CSS, r"\.evento\.agendado\{[^}]*border-left-color:var\(--azul-claro\)")
        self.assertRegex(CSS, r"\.evento\.realizado\{[^}]*border-left-color:var\(--salvia\)")
        self.assertRegex(CSS, r"\.evento\.faltou\{[^}]*border-left-color:var\(--amarelo\)")
        self.assertRegex(CSS, r"\.evento\.cancelado\{[^}]*border-left-color:var\(--coral\)")


# ======================================================================
class TesteAgendaDeDemonstracao(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.mkdtemp()
        self.app = create_app(pasta_dados=self.pasta, demo=True)

    def tearDown(self):
        shutil.rmtree(self.pasta, ignore_errors=True)

    def entrar(self, login):
        c = self.app.test_client()
        with c.session_transaction() as s:
            s["csrf"] = "t"
        self.assertEqual(c.post("/login", data={"csrf": "t", "u": login, "s": "luz2026-demo"}).status_code, 302)
        return c

    def test_demo_traz_atendimentos_em_todas_as_situacoes(self):
        with self.app.app_context():
            linhas = db.conexao().execute("SELECT status, COUNT(*) n, MIN(duracao_min) menor, MAX(duracao_min) maior FROM agendamentos GROUP BY status").fetchall()
            resumo = {r["status"]: r["n"] for r in linhas}
            self.assertEqual(sum(resumo.values()), 19)
            self.assertGreaterEqual(resumo.get("agendado", 0), 1)
            for situacao in ("realizado", "faltou", "cancelado"):
                self.assertGreaterEqual(resumo.get(situacao, 0), 1, situacao)
            self.assertEqual(db.contar_atrasados(HOJE), 1)

    def test_dois_atendimentos_no_mesmo_horario_aparecem_lado_a_lado(self):
        html = self.entrar("recep").get("/agenda").get_data(as_text=True)
        classes = re.findall(r'class="evento ([^"]*)"', html)
        self.assertTrue(any("l0n2" in c for c in classes))
        self.assertTrue(any("l1n2" in c for c in classes))

    def test_painel_mostra_o_aviso_de_sem_baixa_na_demo(self):
        html = self.entrar("teste").get("/").get_data(as_text=True)
        self.assertIn("1 atendimento de dias anteriores sem baixa", html)

    def test_todos_os_perfis_da_demo_abrem_a_agenda_cheia(self):
        for login in ("teste", "psi", "fono", "recep"):
            c = self.entrar(login)
            for url in ("/agenda", "/agenda?vista=dia", "/agenda?vista=lista", "/"):
                self.assertEqual(c.get(url).status_code, 200, (login, url))

    def test_reabrir_a_demo_nao_duplica_atendimentos(self):
        create_app(pasta_dados=self.pasta, demo=True)
        with self.app.app_context():
            self.assertEqual(db.contar_agendamentos(), 19)

    def test_demo_antigo_sem_atendimentos_recebe_a_agenda_ao_abrir(self):
        conn = sqlite3.connect(Path(self.pasta) / "espacoluz.db")
        conn.execute("DELETE FROM agendamentos")
        conn.commit()
        conn.close()
        app = create_app(pasta_dados=self.pasta, demo=True)
        with app.app_context():
            self.assertEqual(db.contar_agendamentos(), 11)

    def test_dados_reais_nunca_recebem_atendimentos_de_demonstracao(self):
        pasta = tempfile.mkdtemp()
        try:
            app = create_app(pasta_dados=pasta)            # sem demo
            with app.app_context():
                self.assertEqual(db.contar_agendamentos(), 0)
                self.assertEqual(db.contar_pacientes(apenas_ativos=False), 0)
        finally:
            shutil.rmtree(pasta, ignore_errors=True)


# ======================================================================
class TesteMigracaoParaVersao3(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.mkdtemp()
        self.caminho = Path(self.pasta) / "espacoluz.db"
        conn = sqlite3.connect(self.caminho)
        conn.executescript(db.ESQUEMA_V1)
        conn.executescript(db.MIGRACAO_1_PARA_2)
        conn.execute("INSERT INTO usuarios (usuario, nome, senha_hash, perfil) VALUES ('antigo', 'Antigo', ?, 'administrador')", (HASH_TESTE,))
        conn.execute("INSERT INTO pacientes (nome, idade, servico) VALUES ('Paciente V2', 8, 'ABA')")
        conn.execute("INSERT INTO agendamentos (paciente_id, data, hora, tipo) VALUES (1, '2030-07-16', '09:00', 'ABA')")
        conn.execute("INSERT INTO relatorios (paciente_id, data, tipo, objetivos, desempenho) VALUES (1, '2026-10-01', 'ABA', 'RELATORIO-V2', 'Com ajuda total')")
        conn.execute("PRAGMA user_version = 2")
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

    def test_dados_ficam_e_os_campos_novos_recebem_valores_padrao(self):
        create_app(pasta_dados=self.pasta)
        self.assertEqual(self.consultar("PRAGMA user_version")[0][0], db.VERSAO_ESQUEMA)
        self.assertEqual(self.consultar("SELECT hora, duracao_min FROM agendamentos"), [("09:00", 60)])
        self.assertEqual(self.consultar("SELECT nome, ativo FROM pacientes"), [("Paciente V2", 1)])
        self.assertEqual(self.consultar("SELECT objetivos, editado_em FROM relatorios"), [("RELATORIO-V2", None)])
        self.assertEqual(self.consultar("SELECT usuario, perfil FROM usuarios"), [("antigo", "administrador")])

    def test_copia_de_seguranca_antes_de_migrar(self):
        create_app(pasta_dados=self.pasta)
        copias = list((Path(self.pasta) / "backups").glob("antes-da-migracao-v2-para-v%d-*.db" % db.VERSAO_ESQUEMA))
        self.assertEqual(len(copias), 1)
        self.assertEqual(self.consultar("PRAGMA user_version", copias[0])[0][0], 2)
        colunas = [c[1] for c in self.consultar("PRAGMA table_info(agendamentos)", copias[0])]
        self.assertNotIn("duracao_min", colunas)                                  # a cópia é do banco antigo, intacto
        self.assertEqual(self.consultar("SELECT objetivos FROM relatorios", copias[0]), [("RELATORIO-V2",)])

    def test_erro_na_migracao_desfaz_tudo_e_mantem_a_versao_2(self):
        ruim = "ALTER TABLE agendamentos ADD COLUMN duracao_min INTEGER NOT NULL DEFAULT 60; INSERT INTO nao_existe VALUES (1);"
        with mock.patch.dict(db.MIGRACOES, {2: ruim}):
            with self.assertRaises(sqlite3.Error):
                create_app(pasta_dados=self.pasta)
        self.assertEqual(self.consultar("PRAGMA user_version")[0][0], 2)
        colunas = [c[1] for c in self.consultar("PRAGMA table_info(agendamentos)")]
        self.assertNotIn("duracao_min", colunas)
        self.assertEqual(self.consultar("SELECT nome FROM pacientes"), [("Paciente V2",)])
        self.assertEqual(len(list((Path(self.pasta) / "backups").glob("*.db"))), 1)

    def test_programa_abre_e_usa_o_banco_migrado(self):
        app = create_app(pasta_dados=self.pasta)
        c = app.test_client()
        with c.session_transaction() as s:
            s["csrf"] = "t"
        self.assertEqual(c.post("/login", data={"csrf": "t", "u": "antigo", "s": SENHA}).status_code, 302)
        html = c.get("/agenda?vista=semana&ref=2030-07-17").get_data(as_text=True)
        self.assertIn("Paciente V2 · 09h00-10h00", html)
        self.assertIn("Paciente V2", c.get("/pacientes").get_data(as_text=True))

    def test_banco_novo_ja_nasce_na_versao_atual(self):
        pasta = tempfile.mkdtemp()
        try:
            create_app(pasta_dados=pasta)
            conn = sqlite3.connect(Path(pasta) / "espacoluz.db")
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], db.VERSAO_ESQUEMA)
            self.assertGreaterEqual(db.VERSAO_ESQUEMA, 9)
            conn.close()
            self.assertFalse((Path(pasta) / "backups").exists())
        finally:
            shutil.rmtree(pasta, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
