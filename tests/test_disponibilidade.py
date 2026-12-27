"""Dias e horários de atendimento dos profissionais."""
import html as htmllib
import re
import shutil
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from app import calendario as cal
from app import create_app, db
from tests.test_agenda_grade import BaseGrade, CSS
from tests.test_app import HASH_TESTE, SENHA
from tests.test_visual import BaseVisual

# O exemplo do pedido: segunda e quarta 8h às 12h e 13h às 17h; sexta 8h às 12h.
EXEMPLO = {
    "dia_0": "1", "ini_0_0": "08:00", "fim_0_0": "12:00", "ini_0_1": "13:00", "fim_0_1": "17:00",
    "dia_2": "1", "ini_2_0": "08:00", "fim_2_0": "12:00", "ini_2_1": "13:00", "fim_2_1": "17:00",
    "dia_4": "1", "ini_4_0": "08:00", "fim_4_0": "12:00",
}
EXEMPLO_FAIXAS = [(0, "08:00", "12:00"), (0, "13:00", "17:00"), (2, "08:00", "12:00"),
                  (2, "13:00", "17:00"), (4, "08:00", "12:00")]
RESUMO_EXEMPLO = "Seg e Qua: 8h às 12h e 13h às 17h · Sex: 8h às 12h"


def proximo_dia(dia_semana, a_partir_de=1):
    d = date.today() + timedelta(days=a_partir_de)
    while d.weekday() != dia_semana:
        d += timedelta(days=1)
    return d


def linhas(*tuplas):
    return [{"dia_semana": d, "inicio": i, "fim": f} for d, i, f in tuplas]


# ======================================================================
class TesteCalculosDeHorarios(unittest.TestCase):
    def test_resumo_do_exemplo_do_pedido(self):
        self.assertEqual(cal.resumo_disponibilidade(linhas(*EXEMPLO_FAIXAS)), RESUMO_EXEMPLO)

    def test_resumo_sem_horarios(self):
        self.assertEqual(cal.resumo_disponibilidade([]), "horários não definidos")

    def test_resumo_agrupa_dias_iguais_e_mantem_a_ordem_dos_dias(self):
        f = linhas((4, "08:00", "12:00"), (0, "08:00", "12:00"), (1, "14:00", "18:00"), (3, "14:00", "18:00"))
        self.assertEqual(cal.resumo_disponibilidade(f), "Seg e Sex: 8h às 12h · Ter e Qui: 14h às 18h")

    def test_resumo_com_tres_dias_e_tres_faixas_e_minutos(self):
        f = linhas((0, "08:30", "12:00"), (0, "13:00", "15:00"), (0, "16:00", "18:30"),
                   (2, "08:30", "12:00"), (2, "13:00", "15:00"), (2, "16:00", "18:30"),
                   (4, "08:30", "12:00"), (4, "13:00", "15:00"), (4, "16:00", "18:30"))
        self.assertEqual(cal.resumo_disponibilidade(f), "Seg, Qua e Sex: 8h30 às 12h, 13h às 15h e 16h às 18h30")

    def test_resumo_um_dia_so(self):
        self.assertEqual(cal.resumo_disponibilidade(linhas((5, "09:00", "13:00"))), "Sáb: 9h às 13h")

    def test_faixas_por_dia_ficam_em_ordem(self):
        f = linhas((0, "13:00", "17:00"), (0, "08:00", "12:00"))
        self.assertEqual(cal.faixas_por_dia(f), {0: [(480, 720), (780, 1020)]})

    def test_hora_curta(self):
        self.assertEqual([cal.hora_curta(m) for m in (480, 510, 725, 1320)], ["8h", "8h30", "12h05", "22h"])

    def test_atendimento_dentro_da_faixa(self):
        f = linhas(*EXEMPLO_FAIXAS)
        m = cal.minutos
        self.assertTrue(cal.dentro_da_disponibilidade(f, 0, m("09:00"), m("10:00")))
        self.assertTrue(cal.dentro_da_disponibilidade(f, 0, m("08:00"), m("12:00")))     # ocupa a faixa toda
        self.assertTrue(cal.dentro_da_disponibilidade(f, 0, m("16:00"), m("17:00")))
        self.assertTrue(cal.dentro_da_disponibilidade(f, 4, m("08:00"), m("09:00")))

    def test_atendimento_fora_da_faixa(self):
        f = linhas(*EXEMPLO_FAIXAS)
        m = cal.minutos
        casos = [(0, "07:30", "08:30"), (0, "11:30", "12:30"), (0, "12:00", "13:00"), (0, "12:30", "13:30"),
                 (0, "16:30", "17:30"), (0, "17:00", "18:00"), (1, "09:00", "10:00"), (4, "13:00", "14:00"),
                 (5, "09:00", "10:00"), (6, "09:00", "10:00")]
        for dia, a, b in casos:
            self.assertFalse(cal.dentro_da_disponibilidade(f, dia, m(a), m(b)), (dia, a, b))

    def test_sem_horario_cadastrado_nada_cabe(self):
        self.assertFalse(cal.dentro_da_disponibilidade([], 0, 540, 600))     # quem decide ignorar é a agenda

    def test_areas_fora_do_atendimento(self):
        d = cal.faixas_por_dia(linhas(*EXEMPLO_FAIXAS))
        fora = lambda dia: [(cal.hora_texto(a), cal.hora_texto(b)) for a, b in cal.intervalos_indisponiveis(d.get(dia, []))]
        self.assertEqual(fora(0), [("06:00", "08:00"), ("12:00", "13:00"), ("17:00", "22:00")])
        self.assertEqual(fora(4), [("06:00", "08:00"), ("12:00", "22:00")])
        self.assertEqual(fora(1), [("06:00", "22:00")])

    def test_areas_fora_nos_extremos_da_grade(self):
        self.assertEqual(cal.intervalos_indisponiveis([(360, 1320)]), [])                       # o dia todo
        self.assertEqual(cal.intervalos_indisponiveis([(300, 600)]), [(600, 1320)])             # começa antes das 6h
        self.assertEqual(cal.intervalos_indisponiveis([(480, 1400)]), [(360, 480)])             # termina depois das 22h
        self.assertEqual(cal.intervalos_indisponiveis([(480, 720), (720, 780)]), [(360, 480), (780, 1320)])


# ======================================================================
class BaseHorarios(BaseVisual):
    def setUp(self):
        super().setUp()
        self.admin = self.logar("admin")

    def dados_usuario(self, **extra):
        d = {"login": "danilo", "nome": "Danilo Pereira", "perfil": "profissional",
             "especialidade": str(self.esp["Psicólogo"]), "senha": "senha-bem-longa"}
        d.update(extra)
        return d

    def criar(self, horarios=None, **extra):
        d = self.dados_usuario(**extra)
        d.update(EXEMPLO if horarios is None else horarios)
        return self.post("/admin/usuarios/novo", d, cliente=self.admin)

    def gravados(self, login="danilo"):
        with self.app.app_context():
            u = db.obter_usuario(login)
            if not u:
                return None
            return [(f["dia_semana"], f["inicio"], f["fim"]) for f in db.obter_disponibilidade(u["id"])]

    def editar(self, login="danilo", horarios=None, cliente=None, **extra):
        u = self.uid(login)
        d = {"nome": "Danilo Pereira", "perfil": "profissional", "ativo": "1",
             "especialidade": str(self.esp["Psicólogo"])}
        d.update(extra)
        d.update(horarios or {})
        return self.post("/admin/usuarios/%d" % u, d, cliente=cliente or self.admin)


class TesteCadastroDeHorarios(BaseHorarios):
    def test_cadastrar_profissional_com_o_exemplo_do_pedido(self):
        self.assertIn("msg=criado", self.criar().headers["Location"])
        self.assertEqual(self.gravados(), EXEMPLO_FAIXAS)

    def test_lista_de_usuarios_mostra_o_resumo(self):
        self.criar()
        html = self.html(self.admin, "/admin/usuarios")
        self.assertIn(RESUMO_EXEMPLO, html)
        self.assertIn("Horários de atendimento", html)

    def test_profissional_sem_horarios_aparece_como_nao_definido_e_os_outros_perfis_com_traco(self):
        html = self.html(self.admin, "/admin/usuarios")
        linhas_html = {m.group(1): m.group(2) for m in re.finditer(r"<tr>\s*<td><a [^>]*><strong>([^<]+)</strong></a></td>(.*?)</tr>", html, re.S)}
        self.assertIn("horários não definidos", linhas_html["Fono Teste"])
        self.assertIn("—", linhas_html["Recep Teste"])
        self.assertIn("—", linhas_html["Admin Teste"])

    def test_tela_de_edicao_vem_preenchida(self):
        self.criar()
        html = self.html(self.admin, "/admin/usuarios/%d" % self.uid("danilo"))
        self.assertIn("Horários atuais: <strong>%s</strong>" % RESUMO_EXEMPLO, html)
        marcados = re.findall(r'name="dia_(\d)" value="1"( checked)?>', html)
        self.assertEqual([d for d, c in marcados if c], ["0", "2", "4"])
        self.assertEqual(len(marcados), 7)
        valor = lambda campo: re.search(r'name="%s" type="time"[^>]*value="([^"]*)"' % campo, html).group(1)
        self.assertEqual((valor("ini_0_0"), valor("fim_0_0"), valor("ini_0_1"), valor("fim_0_1")), ("08:00", "12:00", "13:00", "17:00"))
        self.assertEqual((valor("ini_4_0"), valor("fim_4_0"), valor("ini_4_1")), ("08:00", "12:00", ""))
        self.assertEqual(valor("ini_1_0"), "")

    def test_grade_tem_sete_dias_com_tres_faixas_e_botao_de_copiar(self):
        html = self.html(self.admin, "/admin/usuarios/%d" % self.uid("fono"))
        self.assertEqual(html.count('class="dia-disp"'), 7)
        self.assertEqual(len(re.findall(r'type="time" step="300" min="06:00" max="22:00"', html)), 7 * 3 * 2)
        self.assertEqual(html.count("data-copiar-horarios"), 7)
        for nome in ("Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"):
            self.assertIn(nome, html)

    def test_janela_de_novo_usuario_tem_a_mesma_grade(self):
        html = self.html(self.admin, "/admin/usuarios")
        self.assertEqual(html.count('class="dia-disp"'), 7)
        self.assertIn('class="dialogo largo"', html)

    def test_editar_troca_os_horarios(self):
        self.criar()
        novos = {"dia_1": "1", "ini_1_0": "14:00", "fim_1_0": "18:00", "dia_3": "1", "ini_3_0": "14:00", "fim_3_0": "18:00"}
        self.assertIn("msg=salvo", self.editar(horarios=novos).headers["Location"])
        self.assertEqual(self.gravados(), [(1, "14:00", "18:00"), (3, "14:00", "18:00")])

    def test_salvar_sem_nenhum_dia_marcado_remove_as_restricoes(self):
        self.criar()
        self.editar(horarios={})
        self.assertEqual(self.gravados(), [])

    def test_terceira_faixa_do_dia(self):
        h = {"dia_0": "1", "ini_0_0": "08:00", "fim_0_0": "10:00", "ini_0_1": "11:00", "fim_0_1": "13:00", "ini_0_2": "14:00", "fim_0_2": "16:00"}
        self.criar(horarios=h)
        self.assertEqual(self.gravados(), [(0, "08:00", "10:00"), (0, "11:00", "13:00"), (0, "14:00", "16:00")])

    def test_faixas_fora_de_ordem_sao_ordenadas_e_coladas_sao_aceitas(self):
        h = {"dia_0": "1", "ini_0_0": "13:00", "fim_0_0": "17:00", "ini_0_1": "08:00", "fim_0_1": "13:00"}
        self.assertIn("msg=criado", self.criar(horarios=h).headers["Location"])
        self.assertEqual(self.gravados(), [(0, "08:00", "13:00"), (0, "13:00", "17:00")])

    def test_dia_desmarcado_ignora_o_que_estiver_digitado(self):
        h = dict(EXEMPLO)
        h.update({"ini_1_0": "09:00", "fim_1_0": "10:00"})        # terça preenchida mas sem marcar o dia
        self.criar(horarios=h)
        self.assertEqual(self.gravados(), EXEMPLO_FAIXAS)

    HORARIOS_INVALIDOS = {
        "dia marcado sem nenhuma faixa": {"dia_0": "1"},
        "faixa só com início": {"dia_0": "1", "ini_0_0": "08:00"},
        "faixa só com fim": {"dia_0": "1", "fim_0_0": "12:00"},
        "início depois do fim": {"dia_0": "1", "ini_0_0": "12:00", "fim_0_0": "08:00"},
        "início igual ao fim": {"dia_0": "1", "ini_0_0": "08:00", "fim_0_0": "08:00"},
        "começa antes das 6h": {"dia_0": "1", "ini_0_0": "05:30", "fim_0_0": "08:00"},
        "termina depois das 22h": {"dia_0": "1", "ini_0_0": "20:00", "fim_0_0": "22:05"},
        "minutos que não são de 5 em 5": {"dia_0": "1", "ini_0_0": "08:07", "fim_0_0": "12:00"},
        "formato errado": {"dia_0": "1", "ini_0_0": "8h", "fim_0_0": "12:00"},
        "minutos acima de 59": {"dia_0": "1", "ini_0_0": "08:00", "fim_0_0": "11:60"},
        "texto qualquer": {"dia_0": "1", "ini_0_0": "abc", "fim_0_0": "def"},
        "faixas que se sobrepõem": {"dia_0": "1", "ini_0_0": "08:00", "fim_0_0": "12:00", "ini_0_1": "11:00", "fim_0_1": "13:00"},
        "um dia bom e outro ruim": dict(EXEMPLO, dia_3="1"),
    }

    def test_horarios_invalidos_nao_criam_o_usuario(self):
        for nome, h in self.HORARIOS_INVALIDOS.items():
            r = self.criar(horarios=h)
            self.assertIn("msg=horario_invalido", r.headers["Location"], nome)
            self.assertIsNone(self.gravados(), nome)

    def test_horarios_invalidos_na_edicao_nao_mudam_nada(self):
        self.criar()
        for nome, h in self.HORARIOS_INVALIDOS.items():
            r = self.editar(horarios=h, nome="Nome Que Não Deve Gravar")
            self.assertIn("msg=horario_invalido", r.headers["Location"], nome)
        self.assertEqual(self.gravados(), EXEMPLO_FAIXAS)
        with self.app.app_context():
            self.assertEqual(db.obter_usuario("danilo")["nome"], "Danilo Pereira")

    def test_aviso_de_horario_invalido_na_tela(self):
        r = self.criar(horarios={"dia_0": "1"})
        self.assertIn("Confira os horários de atendimento", self.html(self.admin, r.headers["Location"]))
        self.criar()
        r = self.editar(horarios={"dia_0": "1"})
        self.assertIn("Confira os horários de atendimento", self.html(self.admin, r.headers["Location"]))

    def test_campos_de_horario_sao_ignorados_para_quem_nao_e_profissional(self):
        for perfil in ("recepcao", "administrador"):
            r = self.criar(login="u_" + perfil, perfil=perfil, especialidade="", horarios=dict(EXEMPLO, dia_3="1"))   # até o inválido
            self.assertIn("msg=criado", r.headers["Location"], perfil)
            self.assertEqual(self.gravados("u_" + perfil), [], perfil)

    def test_mudar_o_perfil_nao_apaga_os_horarios_guardados(self):
        self.criar()
        self.editar(perfil="recepcao", especialidade="")
        self.assertEqual(self.gravados(), EXEMPLO_FAIXAS)
        html = self.html(self.admin, "/admin/usuarios")
        linha = re.search(r"Danilo Pereira.*?</tr>", html, re.S).group(0)
        self.assertNotIn("8h às 12h", linha)           # lista só mostra horários de profissional
        self.editar(perfil="profissional", horarios={"dia_0": "1", "ini_0_0": "09:00", "fim_0_0": "10:00"})
        self.assertEqual(self.gravados(), [(0, "09:00", "10:00")])

    def test_so_o_administrador_cadastra_horarios(self):
        c = self.logar("fono")
        r = self.editar(login="fono", cliente=c, horarios=EXEMPLO)
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.gravados("fono"), [])
        r = self.post("/admin/usuarios/novo", dict(self.dados_usuario(login="x1x"), **EXEMPLO), cliente=self.logar("recep"))
        self.assertEqual(r.status_code, 403)

    def test_sem_token_csrf_e_recusado(self):
        r = self.admin.post("/admin/usuarios/%d" % self.uid("fono"), data=dict({"nome": "Fono", "perfil": "profissional", "ativo": "1",
                            "especialidade": str(self.esp["Fonoaudiólogo"])}, **EXEMPLO))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.gravados("fono"), [])

    def test_usuario_duplicado_nao_deixa_horarios_soltos(self):
        self.criar()
        self.criar()                                           # mesmo login
        with self.app.app_context():
            total = db.conexao().execute("SELECT COUNT(*) FROM disponibilidade").fetchone()[0]
        self.assertEqual(total, len(EXEMPLO_FAIXAS))

    def test_alteracao_de_horarios_fica_no_registro_de_acessos(self):
        self.criar()
        self.editar(horarios={"dia_1": "1", "ini_1_0": "09:00", "fim_1_0": "10:00"})
        with self.app.app_context():
            self.assertIn("usuario_alterado", str(db.listar_acessos()))

    def test_banco_recusa_dia_da_semana_inexistente(self):
        with self.app.app_context():
            conn = db.conexao()
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("INSERT INTO disponibilidade (usuario_id, dia_semana, inicio, fim) VALUES (1, 7, '08:00', '09:00')")

    def test_salvar_substitui_tudo_de_uma_vez(self):
        self.criar()
        with self.app.app_context():
            uid = db.obter_usuario("danilo")["id"]
            db.salvar_disponibilidade(uid, [(5, "09:00", "13:00")])
            self.assertEqual([(f["dia_semana"], f["inicio"], f["fim"]) for f in db.obter_disponibilidade(uid)], [(5, "09:00", "13:00")])
            db.salvar_disponibilidade(uid, [])
            self.assertEqual(db.obter_disponibilidade(uid), [])
            self.assertEqual(db.listar_disponibilidades().get(uid), None)


# ======================================================================
class TesteAgendarDentroDoHorario(BaseHorarios):
    def setUp(self):
        super().setUp()
        self.criar()
        self.danilo = str(self.uid("danilo"))
        self.seg, self.ter, self.qua = proximo_dia(0), proximo_dia(1), proximo_dia(2)
        self.sex, self.sab, self.dom = proximo_dia(4), proximo_dia(5), proximo_dia(6)
        self.recep = self.logar("recep")

    def agendar(self, dia, hora, dur="60", prof=None, cliente=None, **extra):
        d = {"pid": "1", "data": dia.isoformat(), "hora": hora, "tipo": "ABA", "duracao": dur,
             "prof": self.danilo if prof is None else prof}
        d.update(extra)
        return self.post("/agenda/novo", d, cliente=cliente or self.recep)

    def ok(self, r):
        return "msg=ok" in r.headers["Location"]

    def test_horarios_dentro_do_atendimento_sao_aceitos(self):
        casos = [(self.seg, "08:00"), (self.seg, "09:00"), (self.seg, "13:00"), (self.seg, "16:00"),
                 (self.qua, "11:00"), (self.sex, "08:00")]
        with self.app.app_context():
            for i in range(len(casos)):
                db.inserir_paciente("Extra %d" % i, 5, "ABA")          # um paciente por tentativa: sem conflito entre elas
        for i, (dia, hora) in enumerate(casos):
            self.assertTrue(self.ok(self.agendar(dia, hora, pid=str(3 + i))), (dia, hora))
        self.assertEqual(self.contar("agendamentos"), len(casos))

    def tentar(self, dia, hora, dur="60", **extra):
        with self.app.app_context():
            n = db.conexao().execute("SELECT COUNT(*) FROM agendamentos").fetchone()[0]
        r = self.agendar(dia, hora, dur, **extra)
        return r, self.contar("agendamentos") - n

    def test_horarios_fora_do_atendimento_sao_recusados(self):
        casos = [
            (self.seg, "07:00", "60"),     # antes de começar
            (self.seg, "07:30", "60"),     # começa antes das 8h
            (self.seg, "11:30", "60"),     # atravessa a pausa do almoço
            (self.seg, "12:00", "60"),     # dentro do almoço
            (self.seg, "16:30", "60"),     # termina depois das 17h
            (self.seg, "17:00", "30"),     # depois do expediente
            (self.sex, "13:00", "60"),     # sexta à tarde não atende
            (self.ter, "09:00", "60"),     # terça não atende
            (self.sab, "09:00", "60"),
            (self.dom, "09:00", "60"),
            (self.seg, "11:00", "120"),    # duas horas a partir das 11h passa do meio-dia
        ]
        for dia, hora, dur in casos:
            r, criados = self.tentar(dia, hora, dur)
            self.assertIn("msg=fora_horario", r.headers["Location"], (dia, hora, dur))
            self.assertIn("pm=" + self.danilo, r.headers["Location"])
            self.assertEqual(criados, 0, (dia, hora, dur))

    def test_duas_horas_dentro_da_faixa_cabem(self):
        self.assertTrue(self.ok(self.agendar(self.seg, "08:00", "120")))
        self.assertTrue(self.ok(self.agendar(self.seg, "13:00", "120", pid="2")))

    def test_aviso_mostra_os_horarios_do_profissional(self):
        r = self.agendar(self.ter, "09:00")
        for url in (r.headers["Location"], r.headers["Location"] + "&vista=lista", r.headers["Location"] + "&vista=dia"):
            html = htmllib.unescape(self.html(self.recep, url))
            self.assertIn("Danilo Pereira atende apenas em: %s." % RESUMO_EXEMPLO, html)
            self.assertIn("encaixe", html)

    def test_aviso_com_profissional_invalido_na_url_vira_aviso_generico(self):
        for pm in ("999", "abc", str(self.uid("recep"))):
            html = self.html(self.recep, "/agenda?msg=fora_horario&pm=" + pm)
            self.assertIn("Horário fora do atendimento do profissional.", html)
        self.assertIn("Horário fora do atendimento", self.html(self.recep, "/agenda?msg=fora_horario"))

    def test_nome_do_profissional_no_aviso_e_escapado(self):
        with self.app.app_context():
            conn = db.conexao()
            with conn:
                conn.execute("UPDATE usuarios SET nome = '<b>Dr</b> Danilo' WHERE usuario = 'danilo'")
        html = self.html(self.recep, self.agendar(self.ter, "09:00").headers["Location"])
        self.assertNotIn("<b>Dr</b>", html)
        self.assertIn("&lt;b&gt;Dr&lt;/b&gt; Danilo atende apenas em", html)

    def test_profissional_sem_horarios_cadastrados_atende_a_qualquer_hora(self):
        r = self.agendar(self.dom, "21:00", prof=str(self.uid("fono")))
        self.assertTrue(self.ok(r))

    def test_atendimento_sem_profissional_definido_nao_tem_restricao(self):
        self.assertTrue(self.ok(self.agendar(self.dom, "21:00", prof="")))

    def test_outro_profissional_nao_e_afetado(self):
        self.assertTrue(self.ok(self.agendar(self.ter, "09:00", prof=str(self.uid("psi")))))

    def test_conflito_dentro_do_horario_continua_valendo(self):
        self.assertTrue(self.ok(self.agendar(self.seg, "09:00")))
        r = self.agendar(self.seg, "09:30", "30", pid="2")
        self.assertIn("msg=conflito_prof", r.headers["Location"])

    # --- encaixe (só o administrador) ---
    def test_administrador_faz_encaixe_fora_do_horario(self):
        r = self.agendar(self.ter, "20:00", cliente=self.admin, encaixe="1")
        self.assertTrue(self.ok(r))
        self.assertEqual(self.contar("agendamentos"), 1)

    def test_encaixe_fica_no_registro_de_acessos_sem_dados_do_paciente(self):
        self.agendar(self.ter, "20:00", cliente=self.admin, encaixe="1")
        with self.app.app_context():
            registros = str(db.listar_acessos())
        self.assertIn("encaixe_fora_do_horario", registros)
        self.assertNotIn("Paciente Teste", registros)

    def test_administrador_sem_marcar_encaixe_tambem_e_barrado(self):
        r = self.agendar(self.ter, "20:00", cliente=self.admin)
        self.assertIn("msg=fora_horario", r.headers["Location"])

    def test_outros_perfis_nao_conseguem_encaixe_nem_forcando_o_campo(self):
        # Recepção e o próprio profissional (na sua agenda) não forçam encaixe fora do horário cadastrado.
        danilo = self.app.test_client()                      # o Danilo foi criado com senha própria
        self.post("/login", {"u": "danilo", "s": "senha-bem-longa"}, cliente=danilo)
        for nome, cliente in (("recep", self.logar("recep")), ("danilo", danilo)):
            r = self.agendar(self.ter, "20:00", cliente=cliente, encaixe="1")
            self.assertIn("msg=fora_horario", r.headers["Location"], nome)
        # Passo 8: profissional não agenda na agenda de outro profissional (nem com encaixe).
        for login in ("fono", "psi"):
            self.assertEqual(self.agendar(self.ter, "20:00", cliente=self.logar(login), encaixe="1").status_code, 403, login)
        self.assertEqual(self.contar("agendamentos"), 0)

    def test_encaixe_dentro_do_horario_nao_gera_registro(self):
        self.agendar(self.seg, "09:00", cliente=self.admin, encaixe="1")
        with self.app.app_context():
            self.assertNotIn("encaixe_fora_do_horario", str(db.listar_acessos()))

    def test_encaixe_nao_ignora_conflito_de_horario(self):
        self.agendar(self.ter, "20:00", cliente=self.admin, encaixe="1")
        r = self.agendar(self.ter, "20:30", "30", cliente=self.admin, encaixe="1", pid="2")
        self.assertIn("msg=conflito_prof", r.headers["Location"])

    def test_caixa_de_encaixe_so_aparece_para_o_administrador(self):
        self.assertIn('name="encaixe"', self.html(self.admin, "/agenda"))
        for login in ("recep", "fono"):
            self.assertNotIn('name="encaixe"', self.html(self.logar(login), "/agenda"), login)

    def test_mudar_os_horarios_nao_mexe_nos_atendimentos_ja_marcados(self):
        self.agendar(self.seg, "09:00")
        self.editar(horarios={"dia_1": "1", "ini_1_0": "09:00", "fim_1_0": "10:00"})
        self.assertEqual(self.contar("agendamentos"), 1)


# ======================================================================
class TesteSombreadoNaAgenda(BaseGrade):
    REF = "2030-07-17"                  # quarta; a semana vai de domingo 14 a sábado 20/07/2030

    def setUp(self):
        super().setUp()
        with self.app.app_context():
            self.danilo = db.criar_usuario("danilo", "Danilo Pereira", HASH_TESTE, "profissional", self.esp["Psicólogo"])
            db.salvar_disponibilidade(self.danilo, EXEMPLO_FAIXAS)
        self.c = self.logar("recep")

    def sombras(self, html):
        """[[classes de cada sombra]] por coluna de dia"""
        colunas = re.split(r'<div class="coluna-dia', html)[1:]
        return [re.findall(r'class="indisponivel ([^"]*)"', c.split('<div class="coluna-dia')[0]) for c in colunas]

    def pagina(self, consulta="", vista="semana", ref=None):
        return self.html(self.c, "/agenda?vista=%s&ref=%s&%s" % (vista, ref or self.REF, consulta))

    def test_com_um_profissional_filtrado_as_horas_fora_do_atendimento_ficam_sombreadas(self):
        s = self.sombras(self.pagina("profs=%d" % self.danilo))
        total = ["i0 d192"]
        self.assertEqual(s[0], total)                                  # domingo
        self.assertEqual(s[1], ["i0 d24", "i72 d12", "i132 d60"])      # segunda: 06-08, 12-13, 17-22
        self.assertEqual(s[2], total)                                  # terça
        self.assertEqual(s[3], ["i0 d24", "i72 d12", "i132 d60"])      # quarta
        self.assertEqual(s[4], total)                                  # quinta
        self.assertEqual(s[5], ["i0 d24", "i72 d120"])                 # sexta: 06-08 e 12-22
        self.assertEqual(s[6], total)                                  # sábado

    def test_legenda_explica_o_sombreado(self):
        html = self.pagina("profs=%d" % self.danilo)
        self.assertIn("fora do horário de atendimento de <strong>Danilo Pereira</strong>", html)
        self.assertIn(RESUMO_EXEMPLO, html)

    def test_vista_do_dia_tambem_sombreia(self):
        segunda = "2030-07-15"
        s = self.sombras(self.pagina("profs=%d" % self.danilo, vista="dia", ref=segunda))
        self.assertEqual(s, [["i0 d24", "i72 d12", "i132 d60"]])
        terca = self.sombras(self.pagina("profs=%d" % self.danilo, vista="dia", ref="2030-07-16"))
        self.assertEqual(terca, [["i0 d192"]])

    def test_sem_filtro_ou_com_varios_nao_sombreia(self):
        self.assertEqual(sum(len(x) for x in self.sombras(self.pagina())), 0)
        fono = self.uid("fono")
        self.assertEqual(sum(len(x) for x in self.sombras(self.pagina("profs=%d&profs=%d" % (self.danilo, fono)))), 0)
        self.assertNotIn("legenda-horario", self.pagina())

    def test_profissional_sem_horarios_ou_sem_profissional_nao_sombreia(self):
        for consulta in ("profs=%d" % self.uid("fono"), "profs=0", "profs=%d" % self.uid("recep"), "profs=9999", "profs=abc"):
            html = self.pagina(consulta)
            self.assertEqual(sum(len(x) for x in self.sombras(html)), 0, consulta)
            self.assertNotIn("legenda-horario", html, consulta)

    def test_atendimentos_continuam_visiveis_em_cima_do_sombreado(self):
        aid = self.ag("2030-07-16", "09:00", 60, prof="psi")           # terça, fora do horário do Danilo; é de outro profissional
        with self.app.app_context():
            db.criar_agendamento(1, "2030-07-15", "09:00", "ABA", self.danilo, 60)
        html = self.pagina("profs=%d" % self.danilo)
        self.assertEqual(len(self.eventos(html)), 1)                   # só o do Danilo passa pelo filtro
        self.assertIn("evento agendado i%d" % ((9 * 60 - 360) // 5), html)

    def test_classes_das_sombras_existem_no_css(self):
        definidas = set(re.findall(r"\.([A-Za-z][\w-]*)\s*\{", CSS))
        usadas = {c for colunas in self.sombras(self.pagina("profs=%d" % self.danilo)) for s in colunas for c in s.split()}
        self.assertEqual(usadas - definidas, set())
        self.assertIn("indisponivel", definidas)

    def test_horarios_alterados_mudam_o_sombreado(self):
        with self.app.app_context():
            db.salvar_disponibilidade(self.danilo, [(0, "06:00", "22:00")])
        s = self.sombras(self.pagina("profs=%d" % self.danilo))
        self.assertEqual(s[1], [])                                     # segunda: o dia todo livre
        self.assertEqual(s[3], ["i0 d192"])

    def test_sombreado_funciona_para_todos_os_perfis(self):
        for login in ("admin", "psi", "fono", "recep"):
            html = self.html(self.logar(login), "/agenda?vista=semana&ref=%s&profs=%d" % (self.REF, self.danilo))
            self.assertEqual(len(self.sombras(html)), 7, login)


# ======================================================================
class TesteHorariosNaDemonstracao(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.mkdtemp()
        self.app = create_app(pasta_dados=self.pasta, demo=True)

    def tearDown(self):
        shutil.rmtree(self.pasta, ignore_errors=True)

    def test_psi_tem_o_exemplo_e_fono_fica_sem_restricao(self):
        with self.app.app_context():
            faixas = lambda login: [(f["dia_semana"], f["inicio"], f["fim"]) for f in db.obter_disponibilidade(db.obter_usuario(login)["id"])]
            self.assertEqual(faixas("psi"), EXEMPLO_FAIXAS)
            self.assertEqual(faixas("fono"), [])

    def test_reabrir_nao_duplica(self):
        create_app(pasta_dados=self.pasta, demo=True)
        with self.app.app_context():
            self.assertEqual(db.contar_disponibilidades(), len(EXEMPLO_FAIXAS))

    def test_demo_antigo_sem_horarios_recebe_o_exemplo(self):
        conn = sqlite3.connect(Path(self.pasta) / "espacoluz.db")
        conn.execute("DELETE FROM disponibilidade")
        conn.commit()
        conn.close()
        app = create_app(pasta_dados=self.pasta, demo=True)
        with app.app_context():
            self.assertEqual(db.contar_disponibilidades(), len(EXEMPLO_FAIXAS))

    def test_dados_reais_nao_recebem_horarios_de_exemplo(self):
        pasta = tempfile.mkdtemp()
        try:
            app = create_app(pasta_dados=pasta)
            with app.app_context():
                self.assertEqual(db.contar_disponibilidades(), 0)
        finally:
            shutil.rmtree(pasta, ignore_errors=True)


# ======================================================================
class TesteMigracaoParaVersao4(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.mkdtemp()
        self.caminho = Path(self.pasta) / "espacoluz.db"
        conn = sqlite3.connect(self.caminho)
        conn.executescript(db.ESQUEMA_V1)
        conn.executescript(db.MIGRACAO_1_PARA_2)
        conn.executescript(db.MIGRACAO_2_PARA_3)
        conn.execute("INSERT INTO usuarios (usuario, nome, senha_hash, perfil) VALUES ('antigo', 'Antigo', ?, 'administrador')", (HASH_TESTE,))
        conn.execute("INSERT INTO pacientes (nome, idade, servico) VALUES ('Paciente V3', 8, 'ABA')")
        conn.execute("INSERT INTO agendamentos (paciente_id, data, hora, tipo, duracao_min) VALUES (1, '2030-07-16', '09:00', 'ABA', 90)")
        conn.execute("PRAGMA user_version = 3")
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

    def test_dados_ficam_e_a_tabela_nova_nasce_vazia(self):
        create_app(pasta_dados=self.pasta)
        self.assertEqual(self.consultar("PRAGMA user_version")[0][0], db.VERSAO_ESQUEMA)
        self.assertEqual(self.consultar("SELECT nome FROM pacientes"), [("Paciente V3",)])
        self.assertEqual(self.consultar("SELECT hora, duracao_min FROM agendamentos"), [("09:00", 90)])
        self.assertEqual(self.consultar("SELECT COUNT(*) FROM disponibilidade"), [(0,)])
        self.assertTrue(self.consultar("SELECT name FROM sqlite_master WHERE name = 'idx_disponibilidade_usuario'"))

    def test_copia_de_seguranca_antes_de_migrar(self):
        create_app(pasta_dados=self.pasta)
        copias = list((Path(self.pasta) / "backups").glob("antes-da-migracao-v3-para-v%d-*.db" % db.VERSAO_ESQUEMA))
        self.assertEqual(len(copias), 1)
        self.assertEqual(self.consultar("PRAGMA user_version", copias[0])[0][0], 3)
        self.assertEqual(self.consultar("SELECT name FROM sqlite_master WHERE name = 'disponibilidade'", copias[0]), [])

    def test_erro_na_migracao_desfaz_tudo(self):
        with mock.patch.dict(db.MIGRACOES, {3: "CREATE TABLE disponibilidade (a); INSERT INTO nao_existe VALUES (1);"}):
            with self.assertRaises(sqlite3.Error):
                create_app(pasta_dados=self.pasta)
        self.assertEqual(self.consultar("PRAGMA user_version")[0][0], 3)
        self.assertEqual(self.consultar("SELECT name FROM sqlite_master WHERE name = 'disponibilidade'"), [])
        self.assertEqual(self.consultar("SELECT nome FROM pacientes"), [("Paciente V3",)])

    def test_programa_abre_e_grava_horarios_no_banco_migrado(self):
        app = create_app(pasta_dados=self.pasta)
        with app.app_context():
            db.salvar_disponibilidade(1, [(0, "08:00", "12:00")])
            self.assertEqual(db.obter_disponibilidade(1), [{"dia_semana": 0, "inicio": "08:00", "fim": "12:00"}])


if __name__ == "__main__":
    unittest.main()
