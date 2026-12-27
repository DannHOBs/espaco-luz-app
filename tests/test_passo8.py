"""Passo 8: permissões rigorosas por perfil e auditoria das ações sensíveis (somente dados fictícios)."""
import html as html_lib
import re
import shutil
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

from app import auditoria, create_app, db, permissoes, seguranca
from tests.test_agenda_grade import BaseGrade, REF
from tests.test_app import BaseTeste, HASH_TESTE, SENHA, amanha, cadastro
from tests.test_visual import AMANHA, HOJE, ONTEM

RAIZ = Path(__file__).resolve().parent.parent
SEGREDO = "SEGREDO-CLINICO-123"


class AuxiliaresDeAuditoria:
    """Atalhos para olhar o registro de acessos direto no banco."""

    def eventos(self, evento=None):
        with self.app.app_context():
            sql, params = "SELECT id, usuario, evento, detalhe, paciente_id FROM registro_acessos", ()
            if evento:
                sql, params = sql + " WHERE evento = ?", (evento,)
            return [dict(r) for r in db.conexao().execute(sql + " ORDER BY id", params)]

    def adulterar(self, *comandos):
        """Mexe no banco POR FORA do programa (como alguém abrindo o arquivo em outro programa)."""
        conn = sqlite3.connect(Path(self.pasta) / "espacoluz.db")
        try:
            conn.execute("DROP TRIGGER registro_acessos_nao_altera")
            conn.execute("DROP TRIGGER registro_acessos_nao_apaga")
            for c in comandos:
                conn.execute(c)
            conn.commit()
        finally:
            conn.close()

    def cadeia(self):
        with self.app.app_context():
            return db.verificar_cadeia_acessos()


# ======================================================================
class TesteAgendaSoDoProfissional(BaseGrade):
    def setUp(self):
        super().setUp()
        self.a_psi = self.ag(REF, "09:00", prof="psi", pid=1)
        self.a_fono = self.ag(REF, "11:00", prof="fono", pid=2)
        self.a_sem = self.ag(REF, "14:00", prof=None, pid=1)

    def test_na_grade_o_profissional_ve_so_os_proprios_atendimentos(self):
        self.assertEqual(self.ids(self.pagina(self.logar("psi"))), [self.a_psi])
        self.assertEqual(self.ids(self.pagina(self.logar("fono"))), [self.a_fono])

    def test_administrador_e_recepcao_continuam_vendo_tudo(self):
        todos = sorted([self.a_psi, self.a_fono, self.a_sem])
        for login in ("admin", "recep"):
            self.assertEqual(self.ids(self.pagina(self.logar(login))), todos, login)

    def test_filtro_na_barra_de_endereco_nao_amplia_a_agenda_do_profissional(self):
        psi = self.logar("psi")
        for consulta in ("filtrado=1&profs=%d" % self.uid("fono"), "filtrado=1&profs=0", "profs=%d&profs=%d" % (self.uid("fono"), self.uid("psi"))):
            self.assertEqual(self.ids(self.pagina(psi, consulta)), [self.a_psi], consulta)

    def test_vista_dia_e_vista_lista_tambem_respeitam(self):
        psi = self.logar("psi")
        self.assertEqual(self.ids(self.pagina(psi, vista="dia")), [self.a_psi])
        # só a lista de atendimentos conta: o menu de pacientes do diálogo "Novo agendamento" fica depois dela
        lista = self.html(psi, "/agenda?vista=lista").split("<dialog")[0]
        self.assertIn("Paciente Teste", lista)
        self.assertNotIn("Segundo Paciente", lista)              # o atendimento do outro profissional não aparece
        lista_fono = self.html(self.logar("fono"), "/agenda?vista=lista&prof=%d" % self.uid("psi")).split("<dialog")[0]   # tentar espiar a agenda do outro
        self.assertIn("Segundo Paciente", lista_fono)
        self.assertNotIn("Paciente Teste", lista_fono)

    def test_o_filtro_de_profissionais_some_para_o_profissional(self):
        psi = self.html(self.logar("psi"), "/agenda")
        self.assertNotIn('name="profs"', psi)
        self.assertIn("Você vê apenas a sua própria agenda", psi)
        self.assertIn('name="profs"', self.html(self.logar("recep"), "/agenda"))
        self.assertNotIn("apenas a sua própria agenda", self.html(self.logar("recep"), "/agenda"))
        lista = self.html(self.logar("psi"), "/agenda?vista=lista")
        self.assertNotIn('name="prof"', lista.split('<dialog')[0])      # sem a caixa "Profissional" da barra de filtros
        self.assertIn("apenas a sua própria agenda", lista)

    def test_dialogo_de_agendar_so_oferece_o_proprio_profissional(self):
        psi = self.html(self.logar("psi"), "/agenda")
        self.assertIn("Psi Teste", psi.split('id="dlg-agendar"')[1])
        self.assertNotIn("Fono Teste", psi)
        self.assertNotIn("A definir", psi.split('id="dlg-agendar"')[1])
        recep = self.html(self.logar("recep"), "/agenda").split('id="dlg-agendar"')[1]
        self.assertIn("A definir", recep)
        self.assertIn("Fono Teste", recep)

    def test_aviso_de_atendimentos_sem_baixa_conta_so_os_do_profissional(self):
        self.ag(ONTEM, "09:00", prof="fono", pid=2)
        self.assertNotIn("dias anteriores sem baixa", self.html(self.logar("psi"), "/agenda"))
        self.assertIn("dias anteriores sem baixa", self.html(self.logar("fono"), "/agenda"))
        self.assertIn("dias anteriores sem baixa", self.html(self.logar("recep"), "/agenda"))

    def test_pontinhos_do_mini_calendario_so_dos_dias_do_profissional(self):
        outro_dia = (date.fromisoformat(REF) + timedelta(days=3)).isoformat()
        self.ag(outro_dia, "10:00", prof="fono", pid=2)
        with self.app.app_context():
            self.assertEqual(db.datas_com_atendimento("2030-07-01", "2030-07-31", self.uid("psi")), {REF})
            self.assertEqual(db.datas_com_atendimento("2030-07-01", "2030-07-31"), {REF, outro_dia})

    def test_ficha_do_paciente_mostra_ao_profissional_so_os_atendimentos_dele(self):
        self.ag(REF, "16:00", prof="fono", pid=1)
        psi = self.html(self.logar("psi"), "/paciente/1?aba=atendimentos")
        self.assertIn("Psi Teste", psi)
        self.assertNotIn("Fono Teste", psi)
        recep = self.html(self.logar("recep"), "/paciente/1?aba=atendimentos")
        self.assertIn("Psi Teste", recep)
        self.assertIn("Fono Teste", recep)


# ======================================================================
class TesteSituacaoDoAtendimento(AuxiliaresDeAuditoria, BaseGrade):
    def setUp(self):
        super().setUp()
        self.a_psi = self.ag(AMANHA, "09:00", prof="psi", pid=1)
        self.a_fono = self.ag(AMANHA, "11:00", prof="fono", pid=2)
        self.a_sem = self.ag(AMANHA, "14:00", prof=None, pid=1)

    def mudar(self, login, aid, status="faltou"):
        return self.post("/agenda/%d/status" % aid, {"status": status}, cliente=self.logar(login))

    def test_profissional_muda_o_proprio_atendimento(self):
        self.assertEqual(self.mudar("psi", self.a_psi).status_code, 302)
        self.assertEqual(self.status_agendamento(self.a_psi), "faltou")

    def test_profissional_nao_mexe_no_atendimento_de_outro_nem_no_sem_profissional(self):
        for aid in (self.a_fono, self.a_sem):
            for status in ("realizado", "faltou", "cancelado"):
                self.assertEqual(self.mudar("psi", aid, status).status_code, 403)
            self.assertEqual(self.status_agendamento(aid), "agendado")
        negados = self.eventos("acesso_negado")
        self.assertEqual(len(negados), 6)
        self.assertEqual({n["usuario"] for n in negados}, {"psi"})
        self.assertIn("POST /agenda/%d/status" % self.a_fono, negados[0]["detalhe"])

    def test_administrador_e_recepcao_mudam_qualquer_atendimento(self):
        self.assertEqual(self.mudar("recep", self.a_fono, "cancelado").status_code, 302)
        self.assertEqual(self.mudar("admin", self.a_psi, "faltou").status_code, 302)
        self.assertEqual(self.mudar("recep", self.a_sem, "realizado").status_code, 302)
        self.assertEqual([self.status_agendamento(a) for a in (self.a_fono, self.a_psi, self.a_sem)],
                         ["cancelado", "faltou", "realizado"])

    def test_mudanca_fica_no_registro_com_o_paciente(self):
        self.mudar("recep", self.a_fono, "cancelado")
        [e] = self.eventos("agendamento_situacao")
        self.assertEqual((e["usuario"], e["paciente_id"]), ("recep", 2))
        self.assertEqual(e["detalhe"], "agendamento %d: agendado -> cancelado" % self.a_fono)

    def test_so_registra_quando_algo_realmente_mudou(self):
        self.mudar("recep", self.a_psi, "faltou")
        self.mudar("recep", self.a_psi, "cancelado")              # já tinha baixa: nada muda
        self.mudar("recep", self.a_psi, "apagado")                # situação inválida
        self.assertEqual(len(self.eventos("agendamento_situacao")), 1)

    def test_atendimento_inexistente_continua_so_redirecionando(self):
        r = self.mudar("psi", 99999)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.eventos("acesso_negado"), [])


# ======================================================================
class TesteAgendarSoParaSi(AuxiliaresDeAuditoria, BaseGrade):
    def agendar(self, login, **extra):
        d = {"pid": "1", "data": AMANHA, "hora": "09:00", "tipo": "ABA", "duracao": "60"}
        d.update(extra)
        return self.post("/agenda/novo", d, cliente=self.logar(login))

    def profissionais_gravados(self):
        with self.app.app_context():
            return [r[0] for r in db.conexao().execute("SELECT profissional_id FROM agendamentos ORDER BY id")]

    def test_profissional_nao_agenda_para_outro_profissional(self):
        r = self.agendar("psi", prof=str(self.uid("fono")))
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.profissionais_gravados(), [])
        self.assertEqual(len(self.eventos("acesso_negado")), 1)

    def test_profissional_sem_escolher_agenda_para_si(self):
        self.assertIn("msg=ok", self.agendar("psi", prof="").headers["Location"])
        self.assertEqual(self.profissionais_gravados(), [self.uid("psi")])

    def test_profissional_agenda_para_si_escolhendo_o_proprio_nome(self):
        self.assertIn("msg=ok", self.agendar("fono", prof=str(self.uid("fono"))).headers["Location"])
        self.assertEqual(self.profissionais_gravados(), [self.uid("fono")])

    def test_recepcao_e_administrador_agendam_para_qualquer_um_ou_a_definir(self):
        self.assertIn("msg=ok", self.agendar("recep", prof=str(self.uid("fono")), hora="09:00").headers["Location"])
        self.assertIn("msg=ok", self.agendar("admin", prof=str(self.uid("psi")), hora="11:00").headers["Location"])
        self.assertIn("msg=ok", self.agendar("recep", prof="", hora="13:00").headers["Location"])
        self.assertEqual(self.profissionais_gravados(), [self.uid("fono"), self.uid("psi"), None])

    def test_agendamento_fica_no_registro_com_o_paciente(self):
        self.agendar("recep", prof=str(self.uid("fono")), pid="2")
        [e] = self.eventos("agendamento_criado")
        self.assertEqual((e["usuario"], e["paciente_id"]), ("recep", 2))
        self.assertIn("profissional %d" % self.uid("fono"), e["detalhe"])
        self.assertIn(AMANHA, e["detalhe"])

    def test_agendamento_recusado_nao_gera_evento(self):
        self.agendar("recep", hora="05:00")
        self.assertEqual(self.eventos("agendamento_criado"), [])


# ======================================================================
class TesteRelatorioDeAtendimentoDeOutro(AuxiliaresDeAuditoria, BaseGrade):
    def setUp(self):
        super().setUp()
        self.a_psi = self.ag(AMANHA, "09:00", prof="psi", pid=1)
        self.a_fono = self.ag(AMANHA, "11:00", prof="fono", pid=1)
        self.a_sem = self.ag(AMANHA, "14:00", prof=None, pid=1)

    def test_nao_abre_o_formulario_de_atendimento_alheio(self):
        psi = self.logar("psi")
        for aid in (self.a_fono, self.a_sem):
            self.assertEqual(psi.get("/relatorio/novo?aid=%d" % aid).status_code, 403)
        self.assertEqual(psi.get("/relatorio/novo?aid=%d" % self.a_psi).status_code, 200)

    def test_nao_grava_relatorio_ligado_a_atendimento_alheio(self):
        psi = self.logar("psi")
        for aid in (self.a_fono, self.a_sem):
            self.assertEqual(self.relatorio(psi, aid=str(aid)).status_code, 403)
        self.assertEqual(self.contar("relatorios"), 0)
        self.assertEqual(self.status_agendamento(self.a_fono), "agendado")
        self.assertEqual(self.status_agendamento(self.a_sem), "agendado")

    def test_relatorio_do_proprio_atendimento_funciona_e_e_registrado_sem_o_conteudo(self):
        r = self.relatorio(self.logar("psi"), aid=str(self.a_psi), objetivos=SEGREDO)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.status_agendamento(self.a_psi), "realizado")
        [e] = self.eventos("relatorio_criado")
        self.assertEqual((e["usuario"], e["paciente_id"]), ("psi", 1))
        self.assertEqual(e["detalhe"], "paciente 1, atendimento %d marcado como realizado" % self.a_psi)
        self.assertNotIn(SEGREDO, str(self.eventos()))             # o conteúdo clínico nunca vai para o registro

    def test_relatorio_avulso_tambem_e_registrado(self):
        self.relatorio(self.logar("fono"))
        [e] = self.eventos("relatorio_criado")
        self.assertEqual((e["usuario"], e["detalhe"], e["paciente_id"]), ("fono", "paciente 1", 1))

    def test_relatorio_recusado_nao_gera_evento(self):
        self.relatorio(self.logar("psi"), objetivos="")
        self.assertEqual(self.eventos("relatorio_criado"), [])


# ======================================================================
class TesteRecepcaoSemAcessoClinico(BaseTeste):
    def setUp(self):
        super().setUp()
        self.relatorio(self.logar("psi"), objetivos=SEGREDO)
        self.recep = self.logar("recep")

    def test_recepcao_nunca_ve_o_conteudo_dos_relatorios(self):
        for url in ("/paciente/1?aba=evolucoes", "/paciente/1", "/paciente/1?aba=atendimentos"):
            html = self.html(self.recep, url)
            self.assertNotIn(SEGREDO, html, url)
            self.assertNotIn("Relatórios de sessão", html, url)

    def test_recepcao_nao_edita_nem_escreve_relatorio(self):
        self.assertEqual(self.recep.get("/relatorio/1/editar").status_code, 403)
        self.assertEqual(self.recep.get("/relatorio/novo?pid=1").status_code, 403)
        self.assertEqual(self.relatorio(self.recep).status_code, 403)
        self.assertEqual(self.contar("relatorios"), 1)

    def test_administrador_tambem_nao_escreve_nem_edita_relatorio(self):
        admin = self.logar("admin")
        self.assertEqual(admin.get("/relatorio/1/editar").status_code, 403)
        self.assertEqual(self.relatorio(admin).status_code, 403)


# ======================================================================
class TesteAcessoAoFinanceiro(AuxiliaresDeAuditoria, BaseTeste):
    def dados_do_usuario(self, **extra):
        d = {"nome": "Psi Teste", "perfil": "profissional", "especialidade": str(self.esp["Psicólogo"]), "ativo": "1"}
        d.update(extra)
        return d

    def flag(self, login):
        with self.app.app_context():
            return db.obter_usuario(login)["acesso_financeiro"]

    def test_quem_tem_acesso_por_padrao(self):
        base = {"id": 1, "especialidade_id": None, "acesso_financeiro": 0}
        self.assertTrue(permissoes.pode_ver_financeiro(dict(base, perfil="administrador")))
        self.assertTrue(permissoes.pode_ver_financeiro(dict(base, perfil="recepcao")))
        self.assertFalse(permissoes.pode_ver_financeiro(dict(base, perfil="profissional")))
        self.assertTrue(permissoes.pode_ver_financeiro(dict(base, perfil="profissional", acesso_financeiro=1)))
        self.assertFalse(permissoes.pode_ver_financeiro(dict(base, perfil="outro", acesso_financeiro=1)))
        with self.app.app_context():
            self.assertEqual({u["usuario"]: u["acesso_financeiro"] for u in db.listar_usuarios()},
                             {"admin": 0, "psi": 0, "fono": 0, "neuro": 0, "recep": 0})

    def test_administrador_libera_e_retira(self):
        admin, uid = self.logar("admin"), self.uid("psi")
        self.assertIn("Pode acessar o financeiro", self.html(admin, "/admin/usuarios/%d" % uid))
        self.post("/admin/usuarios/%d" % uid, self.dados_do_usuario(acesso_financeiro="1"), cliente=admin)
        self.assertEqual(self.flag("psi"), 1)
        self.assertIn("financeiro", self.html(admin, "/admin/usuarios"))
        self.assertIn("checked", re.search(r'<input type="checkbox" name="acesso_financeiro"[^>]*>',
                                           self.html(admin, "/admin/usuarios/%d" % uid)).group(0))
        self.post("/admin/usuarios/%d" % uid, self.dados_do_usuario(), cliente=admin)
        self.assertEqual(self.flag("psi"), 0)
        eventos = self.eventos("acesso_financeiro_alterado")
        self.assertEqual([e["detalhe"] for e in eventos], ["psi: concedido", "psi: retirado"])
        detalhes = [e["detalhe"] for e in self.eventos("usuario_alterado")]
        self.assertIn("psi: acesso ao financeiro concedido", detalhes)
        self.assertIn("psi: acesso ao financeiro retirado", detalhes)

    def test_salvar_sem_mudar_a_permissao_nao_gera_evento_de_permissao(self):
        self.post("/admin/usuarios/%d" % self.uid("psi"), self.dados_do_usuario(), cliente=self.logar("admin"))
        self.assertEqual(self.eventos("acesso_financeiro_alterado"), [])
        self.assertEqual(self.eventos("usuario_alterado")[-1]["detalhe"], "psi: sem mudanças")

    def test_mudar_o_perfil_zera_a_permissao(self):
        admin, uid = self.logar("admin"), self.uid("psi")
        self.post("/admin/usuarios/%d" % uid, self.dados_do_usuario(acesso_financeiro="1"), cliente=admin)
        self.post("/admin/usuarios/%d" % uid, {"nome": "Psi Teste", "perfil": "recepcao", "ativo": "1", "acesso_financeiro": "1"}, cliente=admin)
        self.assertEqual(self.flag("psi"), 0)
        self.assertIn("perfil profissional -> recepcao", self.eventos("usuario_alterado")[-1]["detalhe"])
        # voltar a ser profissional não traz a permissão de volta sozinha
        self.post("/admin/usuarios/%d" % uid, self.dados_do_usuario(), cliente=admin)
        self.assertEqual(self.flag("psi"), 0)

    def test_novo_usuario_com_acesso_so_vale_para_profissional(self):
        admin = self.logar("admin")
        base = {"nome": "Novo", "senha": "senha-bem-longa-1", "especialidade": str(self.esp["Psicólogo"])}
        self.post("/admin/usuarios/novo", dict(base, login="novo.prof", perfil="profissional", acesso_financeiro="1"), cliente=admin)
        self.post("/admin/usuarios/novo", dict(base, login="novo.recep", perfil="recepcao", acesso_financeiro="1"), cliente=admin)
        self.post("/admin/usuarios/novo", dict(base, login="novo.sem", perfil="profissional"), cliente=admin)
        self.assertEqual([self.flag(l) for l in ("novo.prof", "novo.recep", "novo.sem")], [1, 0, 0])
        self.assertEqual([e["detalhe"] for e in self.eventos("acesso_financeiro_alterado")], ["novo.prof: concedido"])

    def test_so_o_administrador_mexe_na_permissao(self):
        psi = self.logar("psi")
        r = self.post("/admin/usuarios/%d" % self.uid("psi"), self.dados_do_usuario(acesso_financeiro="1"), cliente=psi)
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.flag("psi"), 0)

    def _paciente_com_convenio(self):
        admin, recep = self.logar("admin"), self.logar("recep")
        self.post("/admin/convenios/novo", {"nome": "Convênio Fictício"}, cliente=admin)
        with self.app.app_context():
            cid = db.listar_convenios()[0]["id"]
        self.post("/novo", cadastro("Com Convenio", forma_pagamento="convenio", convenio_id=str(cid),
                                    carteirinha="CART-777-FICT", cpf="529.982.247-25", obs_adm="OBS-RECEPCAO-XYZ"), cliente=recep)
        with self.app.app_context():
            return db.conexao().execute("SELECT id FROM pacientes WHERE nome = 'Com Convenio'").fetchone()[0]

    def test_profissional_sem_permissao_nao_recebe_dados_de_pagamento(self):
        pid = self._paciente_com_convenio()
        html = self.html(self.logar("psi"), "/paciente/%d" % pid)
        for proibido in ("CART-777-FICT", "Carteirinha", "Convênio Fictício", "529.982.247-25", "52998224725", "OBS-RECEPCAO-XYZ"):
            self.assertNotIn(proibido, html, proibido)

    def test_profissional_liberado_ve_o_pagamento_mas_continua_sem_dados_pessoais(self):
        pid = self._paciente_com_convenio()
        self.post("/admin/usuarios/%d" % self.uid("psi"), self.dados_do_usuario(acesso_financeiro="1"), cliente=self.logar("admin"))
        html = self.html(self.logar("psi"), "/paciente/%d" % pid)
        self.assertIn("CART-777-FICT", html)
        self.assertIn("Convênio Fictício", html)
        for proibido in ("529.982.247-25", "52998224725", "OBS-RECEPCAO-XYZ", "Termo de consentimento"):
            self.assertNotIn(proibido, html, proibido)
        # a permissão é do usuário: o outro profissional continua sem
        self.assertNotIn("CART-777-FICT", self.html(self.logar("fono"), "/paciente/%d" % pid))

    def test_recepcao_e_administrador_continuam_vendo_o_pagamento(self):
        pid = self._paciente_com_convenio()
        for login in ("recep", "admin"):
            html = self.html(self.logar(login), "/paciente/%d" % pid)
            self.assertIn("CART-777-FICT", html, login)

    def test_filtro_do_servidor_nao_entrega_o_campo_ao_profissional(self):
        pid = self._paciente_com_convenio()
        with self.app.app_context():
            completo = db.obter_paciente(pid)
            psi = db.obter_usuario("psi")
            visto = permissoes.filtrar_paciente(psi, completo)
            for campo in permissoes.CAMPOS_FINANCEIROS + permissoes.CAMPOS_PESSOAIS + permissoes.CAMPOS_ADMINISTRATIVOS:
                self.assertNotIn(campo, visto, campo)
            db.atualizar_usuario(psi["id"], psi["nome"], psi["perfil"], psi["especialidade_id"], True, True)
            liberado = permissoes.filtrar_paciente(db.obter_usuario("psi"), completo)
            for campo in permissoes.CAMPOS_FINANCEIROS:
                if campo != "convenio_nome":                       # o nome do convênio é acrescentado pela ficha, não vem do banco
                    self.assertIn(campo, liberado, campo)
            for campo in permissoes.CAMPOS_PESSOAIS + permissoes.CAMPOS_ADMINISTRATIVOS:
                self.assertNotIn(campo, liberado, campo)

    def test_decorador_do_financeiro_para_as_telas_do_passo_12(self):
        self.app.add_url_rule("/_teste_financeiro", "teste_financeiro", seguranca.financeiro_obrigatorio(lambda: "financeiro-ok"))
        self.assertEqual(self.c.get("/_teste_financeiro").status_code, 302)                 # sem login: vai para a entrada
        self.assertEqual(self.logar("psi").get("/_teste_financeiro").status_code, 403)
        self.assertEqual(self.eventos("acesso_negado")[-1]["detalhe"], "GET /_teste_financeiro")
        for login in ("recep", "admin"):
            self.assertEqual(self.logar(login).get("/_teste_financeiro").get_data(as_text=True), "financeiro-ok")
        with self.app.app_context():
            psi = db.obter_usuario("psi")
            db.atualizar_usuario(psi["id"], psi["nome"], psi["perfil"], psi["especialidade_id"], True, True)
        self.assertEqual(self.logar("psi").get("/_teste_financeiro").status_code, 200)


# ======================================================================
class TesteMigracaoParaAVersao6(unittest.TestCase):
    """Um banco da versão 5 (passo 8A) é migrado sem perder nada e com cópia de segurança."""

    def setUp(self):
        self.pasta = tempfile.mkdtemp()
        self.caminho = Path(self.pasta) / "espacoluz.db"
        with mock.patch.object(db, "VERSAO_ESQUEMA", 5):
            db.preparar_banco(str(self.caminho))
        conn = sqlite3.connect(self.caminho)
        conn.execute("INSERT INTO usuarios (usuario, nome, senha_hash, perfil) VALUES ('antigo', 'Antigo', ?, 'administrador')", (HASH_TESTE,))
        for quando, usuario, evento, detalhe in (
                ("2026-10-01 08:00:00", "antigo", "ficha_aberta", "paciente 12"),
                ("2026-10-01 08:05:00", "antigo", "paciente_editado", "paciente 7: campos alterados: cid; cid: (vazio) -> F84.0"),
                ("2026-10-01 08:06:00", "antigo", "paciente_criado", "paciente 30 (nome igual a outro cadastro, confirmado)"),
                ("2026-10-01 08:10:00", "antigo", "login_ok", None),
                ("2026-10-01 08:11:00", "antigo", "backup_criado", "paciente-nao-e-numero.eluzbak")):
            conn.execute("INSERT INTO registro_acessos (quando, usuario, evento, detalhe) VALUES (?, ?, ?, ?)",
                         (quando, usuario, evento, detalhe))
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

    def test_o_banco_de_antes_e_realmente_da_versao_5(self):
        self.assertEqual(self.consultar("PRAGMA user_version")[0][0], 5)
        colunas = [c[1] for c in self.consultar("PRAGMA table_info(registro_acessos)")]
        self.assertNotIn("hash", colunas)

    def test_migra_preserva_os_eventos_e_descobre_o_paciente_dos_antigos(self):
        db.preparar_banco(str(self.caminho))
        self.assertEqual(self.consultar("PRAGMA user_version")[0][0], db.VERSAO_ESQUEMA)
        self.assertEqual(self.consultar("SELECT evento, paciente_id FROM registro_acessos ORDER BY id"),
                         [("ficha_aberta", 12), ("paciente_editado", 7), ("paciente_criado", 30),
                          ("login_ok", None), ("backup_criado", None)])
        self.assertEqual(self.consultar("SELECT detalhe FROM registro_acessos WHERE id = 2"),
                         [("paciente 7: campos alterados: cid; cid: (vazio) -> F84.0",)])
        self.assertEqual(self.consultar("SELECT COUNT(*) FROM registro_acessos WHERE hash IS NOT NULL")[0][0], 0)
        self.assertEqual(self.consultar("SELECT usuario, acesso_financeiro FROM usuarios"), [("antigo", 0)])

    def test_faz_copia_antes_de_migrar_e_a_copia_continua_na_versao_5(self):
        db.preparar_banco(str(self.caminho))
        copias = list((Path(self.pasta) / "backups").glob("antes-da-migracao-v5-para-v%d-*.db" % db.VERSAO_ESQUEMA))
        self.assertEqual(len(copias), 1)
        self.assertEqual(self.consultar("PRAGMA user_version", copias[0])[0][0], 5)
        self.assertEqual(self.consultar("SELECT COUNT(*) FROM registro_acessos", copias[0])[0][0], 5)

    def test_depois_de_migrar_o_banco_recusa_alterar_ou_apagar_eventos(self):
        db.preparar_banco(str(self.caminho))
        conn = sqlite3.connect(self.caminho)
        try:
            with self.assertRaisesRegex(sqlite3.DatabaseError, "não pode ser alterado"):
                conn.execute("UPDATE registro_acessos SET usuario = 'outro' WHERE id = 1")
            with self.assertRaisesRegex(sqlite3.DatabaseError, "não pode ser apagado"):
                conn.execute("DELETE FROM registro_acessos WHERE id = 1")
            with self.assertRaisesRegex(sqlite3.DatabaseError, "não pode ser apagado"):
                conn.execute("DELETE FROM registro_acessos")
        finally:
            conn.close()
        self.assertEqual(self.consultar("SELECT COUNT(*) FROM registro_acessos")[0][0], 5)

    def test_eventos_novos_se_encadeiam_depois_dos_antigos(self):
        app = create_app(pasta_dados=self.pasta)
        with app.app_context():
            for evento in ("login_ok", "sair", "login_ok"):
                db.registrar_acesso("antigo", evento)
            r = db.verificar_cadeia_acessos()
        self.assertEqual((r["ok"], r["protegidos"], r["sem_selo"]), (True, 3, 5))
        selos = self.consultar("SELECT hash_anterior, hash FROM registro_acessos WHERE hash IS NOT NULL ORDER BY id")
        self.assertIsNone(selos[0][0])
        self.assertEqual(selos[1][0], selos[0][1])
        self.assertEqual(selos[2][0], selos[1][1])

    def test_migrar_duas_vezes_e_inofensivo(self):
        db.preparar_banco(str(self.caminho))
        db.preparar_banco(str(self.caminho))
        self.assertEqual(self.consultar("SELECT COUNT(*) FROM registro_acessos")[0][0], 5)
        self.assertEqual(len(list((Path(self.pasta) / "backups").glob("antes-da-migracao-v5-*.db"))), 1)

    def test_erro_na_migracao_desfaz_tudo_e_mantem_a_versao_5(self):
        ruim = "ALTER TABLE usuarios ADD COLUMN acesso_financeiro INTEGER NOT NULL DEFAULT 0; INSERT INTO nao_existe VALUES (1);"
        with mock.patch.dict(db.MIGRACOES, {5: ruim}):
            with self.assertRaises(sqlite3.Error):
                db.preparar_banco(str(self.caminho))
        self.assertEqual(self.consultar("PRAGMA user_version")[0][0], 5)
        self.assertNotIn("acesso_financeiro", [c[1] for c in self.consultar("PRAGMA table_info(usuarios)")])
        self.assertEqual(self.consultar("SELECT COUNT(*) FROM registro_acessos")[0][0], 5)

    def test_programa_abre_e_o_login_continua_funcionando(self):
        app = create_app(pasta_dados=self.pasta)
        c = app.test_client()
        with c.session_transaction() as s:
            s["csrf"] = "t"
        self.assertEqual(c.post("/login", data={"csrf": "t", "u": "antigo", "s": SENHA}).status_code, 302)


# ======================================================================
class TesteCadeiaDoRegistro(AuxiliaresDeAuditoria, BaseTeste):
    def gerar(self, n=4):
        with self.app.app_context():
            for i in range(n):
                db.registrar_acesso("psi", "ficha_aberta", "paciente 1", 1)

    def test_cada_evento_aponta_para_o_selo_do_anterior(self):
        self.gerar(4)
        with self.app.app_context():
            linhas = [dict(r) for r in db.conexao().execute("SELECT hash_anterior, hash FROM registro_acessos ORDER BY id")]
        self.assertIsNone(linhas[0]["hash_anterior"])
        for anterior, atual in zip(linhas, linhas[1:]):
            self.assertEqual(atual["hash_anterior"], anterior["hash"])
        self.assertEqual(len({l["hash"] for l in linhas}), 4)
        self.assertEqual(self.cadeia(), {"ok": True, "protegidos": 4, "sem_selo": 0, "falha_em": None, "motivo": None})

    def test_registro_vazio_esta_integro(self):
        r = self.cadeia()
        self.assertEqual((r["ok"], r["protegidos"]), (True, 0))

    def test_o_banco_recusa_alterar_e_apagar_pelo_proprio_programa(self):
        self.gerar(2)
        with self.app.app_context():
            conn = db.conexao()
            with self.assertRaises(sqlite3.DatabaseError):
                conn.execute("UPDATE registro_acessos SET usuario = 'x'")
            with self.assertRaises(sqlite3.DatabaseError):
                conn.execute("DELETE FROM registro_acessos WHERE id = 1")
            conn.rollback()
        self.assertEqual(len(self.eventos()), 2)
        self.assertTrue(self.cadeia()["ok"])

    def test_edicao_por_fora_e_detectada(self):
        self.gerar(4)
        self.adulterar("UPDATE registro_acessos SET detalhe = 'paciente 99' WHERE id = 2")
        r = self.cadeia()
        self.assertFalse(r["ok"])
        self.assertEqual((r["falha_em"], r["protegidos"]), (2, 1))
        self.assertIn("alterado", r["motivo"])

    def test_troca_de_usuario_por_fora_e_detectada(self):
        self.gerar(3)
        self.adulterar("UPDATE registro_acessos SET usuario = 'outra.pessoa' WHERE id = 3")
        self.assertEqual(self.cadeia()["falha_em"], 3)

    def test_evento_apagado_no_meio_e_detectado(self):
        self.gerar(4)
        self.adulterar("DELETE FROM registro_acessos WHERE id = 2")
        r = self.cadeia()
        self.assertFalse(r["ok"])
        self.assertEqual(r["falha_em"], 3)
        self.assertIn("interrompida", r["motivo"])

    def test_evento_inserido_sem_selo_no_meio_e_detectado(self):
        self.gerar(2)
        self.adulterar("INSERT INTO registro_acessos (quando, usuario, evento) VALUES ('2026-10-01 10:00:00', 'x', 'login_ok')")
        self.gerar(1)
        r = self.cadeia()
        self.assertFalse(r["ok"])
        self.assertEqual(r["falha_em"], 3)
        self.assertIn("sem selo", r["motivo"])

    def test_eventos_de_antes_da_protecao_sao_aceitos_no_comeco(self):
        conn = sqlite3.connect(Path(self.pasta) / "espacoluz.db")
        conn.execute("DROP TRIGGER registro_acessos_nao_altera")
        conn.execute("INSERT INTO registro_acessos (quando, usuario, evento) VALUES ('2026-01-01 10:00:00', 'x', 'login_ok')")
        conn.commit()
        conn.close()
        self.gerar(2)
        r = self.cadeia()
        self.assertEqual((r["ok"], r["protegidos"], r["sem_selo"]), (True, 2, 1))

    def test_o_selo_depende_de_cada_campo(self):
        base = ("anterior", "2026-10-01 10:00:00", "psi", "ficha_aberta", "paciente 1", 1)
        selo = auditoria.calcular_selo(*base)
        self.assertEqual(selo, auditoria.calcular_selo(*base))
        for i, outro in enumerate(("outro", "2026-10-01 10:00:01", "fono", "relatorios_abertos", "paciente 2", 2)):
            variado = list(base)
            variado[i] = outro
            self.assertNotEqual(selo, auditoria.calcular_selo(*variado), "campo %d" % i)
        # campos vazios não se confundem com campos deslocados
        self.assertNotEqual(auditoria.calcular_selo(None, "q", "a", "b", None, None),
                            auditoria.calcular_selo(None, "q", "", "ab", None, None))

    def test_evento_gravado_dentro_de_uma_transacao_aberta_nao_e_comitado_pelo_registro(self):
        with self.app.app_context():
            conn = db.conexao()
            conn.execute("INSERT INTO especialidades (nome) VALUES ('Temporaria')")
            db.registrar_acesso("psi", "login_ok")
            conn.rollback()
            self.assertEqual(len(self.eventos()), 0)

    def test_falha_ao_gravar_nao_deixa_transacao_pendurada(self):
        with self.app.app_context():
            with mock.patch.object(auditoria, "calcular_selo", side_effect=RuntimeError("falhou")):
                with self.assertRaises(RuntimeError):
                    db.registrar_acesso("psi", "login_ok")
            self.assertFalse(db.conexao().in_transaction)
            db.registrar_acesso("psi", "login_ok")           # e o registro continua funcionando depois
        self.assertEqual(len(self.eventos()), 1)


# ======================================================================
class TesteNomesDosEventos(unittest.TestCase):
    def test_todo_evento_registrado_no_codigo_tem_nome_legivel(self):
        achados = set()
        for arquivo in (RAIZ / "app").glob("*.py"):
            achados |= set(re.findall(r'registrar_acesso\(\s*[^,]+,\s*"([a-z_]+)"', arquivo.read_text(encoding="utf-8")))
        self.assertGreaterEqual(len(achados), 30)
        sem_nome = sorted(e for e in achados if e not in auditoria.EVENTOS)
        self.assertEqual(sem_nome, [], "evento sem nome legível em app/auditoria.py")

    def test_rotulos_categorias_e_grupos(self):
        self.assertEqual(auditoria.rotulo("login_ok"), "Entrou no sistema")
        self.assertEqual(auditoria.rotulo("evento_de_versao_futura"), "evento_de_versao_futura")
        self.assertEqual(auditoria.categoria("backup_restaurado"), "backup")
        self.assertIsNone(auditoria.categoria("evento_de_versao_futura"))
        self.assertFalse(auditoria.eh_sensivel("login_ok"))
        self.assertTrue(auditoria.eh_sensivel("acesso_negado"))
        for _, categoria, _ in auditoria.EVENTOS.values():
            self.assertIn(categoria, auditoria.CATEGORIAS)
        for chave in auditoria.CATEGORIAS:
            self.assertTrue(auditoria.eventos_da_categoria(chave), chave)
        sensiveis = auditoria.eventos_da_categoria("sensiveis")
        self.assertIn("acesso_financeiro_alterado", sensiveis)
        self.assertNotIn("login_ok", sensiveis)
        self.assertEqual(auditoria.eventos_da_categoria("nao_existe"), [])


# ======================================================================
class TesteHistoricoEPermissoesNoRegistro(AuxiliaresDeAuditoria, BaseTeste):
    def test_mudancas_de_usuario_guardam_so_o_que_mudou_sem_nomes(self):
        admin, uid = self.logar("admin"), self.uid("psi")
        self.post("/admin/usuarios/%d" % uid, {"nome": "Nome Novo Reservado", "perfil": "profissional",
                                               "especialidade": str(self.esp["Fonoaudiólogo"]), "ativo": ""}, cliente=admin)
        [e] = self.eventos("usuario_alterado")
        self.assertEqual(e["detalhe"], "psi: situação ativo -> inativo; especialidade alterada; nome alterado")
        self.assertNotIn("Nome Novo Reservado", str(self.eventos()))

    def test_mudanca_de_horarios_e_registrada(self):
        admin, uid = self.logar("admin"), self.uid("psi")
        dados = {"nome": "Psi Teste", "perfil": "profissional", "especialidade": str(self.esp["Psicólogo"]), "ativo": "1",
                 "dia_0": "1", "ini_0_0": "08:00", "fim_0_0": "12:00"}
        self.post("/admin/usuarios/%d" % uid, dados, cliente=admin)
        self.post("/admin/usuarios/%d" % uid, dados, cliente=admin)       # igual: não é mudança
        detalhes = [e["detalhe"] for e in self.eventos("usuario_alterado")]
        self.assertEqual(detalhes, ["psi: horários de atendimento alterados", "psi: sem mudanças"])

    def test_trava_de_relatorios_registra_o_que_mudou(self):
        admin = self.logar("admin")
        self.regra(admin, "Fonoaudiólogo", restrito=True, leitores=("Psicólogo",), admin_le=True)
        self.regra(admin, "Fonoaudiólogo", restrito=True, leitores=("Psicólogo",), admin_le=True)
        self.regra(admin, "Fonoaudiólogo", restrito=False)
        detalhes = [e["detalhe"] for e in self.eventos("regra_relatorio_alterada")]
        self.assertEqual(detalhes[0], "Fonoaudiólogo: trava ligada; leitura pelo administrador liberada; especialidades leitoras alteradas")
        self.assertEqual(detalhes[1], "Fonoaudiólogo: sem mudanças")
        self.assertEqual(detalhes[2], "Fonoaudiólogo: trava desligada; leitura pelo administrador retirada; especialidades leitoras alteradas")

    def test_eventos_de_paciente_levam_o_numero_do_paciente(self):
        recep, admin, psi = self.logar("recep"), self.logar("admin"), self.logar("psi")
        self.post("/novo", cadastro("Fulano Auditado"), cliente=recep)
        self.post("/paciente/2/editar", cadastro("Fulano Auditado", escola="Escola Nova"), cliente=recep)
        recep.get("/paciente/2/termo")
        psi.get("/paciente/2")
        psi.get("/paciente/2?aba=evolucoes")
        self.post("/paciente/2/arquivar", {}, cliente=admin)
        self.post("/paciente/2/restaurar", {}, cliente=admin)
        for evento in ("paciente_criado", "paciente_editado", "termo_aberto", "ficha_aberta", "relatorios_abertos",
                       "paciente_arquivado", "paciente_restaurado"):
            eventos = self.eventos(evento)
            self.assertTrue(eventos, evento)
            self.assertEqual({e["paciente_id"] for e in eventos}, {2}, evento)

    def test_edicao_de_relatorio_leva_o_numero_do_paciente(self):
        psi = self.logar("psi")
        self.relatorio(psi)
        self.post("/relatorio/1/editar", {"data": date.today().isoformat(), "tipo": "ABA", "objetivos": "Novo texto",
                                          "desempenho": "Com ajuda total", "observacoes": ""}, cliente=psi)
        [e] = self.eventos("relatorio_editado")
        # passo 15: o detalhe ganhou o número da evolução e da versão (nunca o texto)
        self.assertEqual((e["paciente_id"], e["detalhe"]), (1, "paciente 1, evolução 1, versão 2"))


# ======================================================================
class TesteTelaDeAcessos(AuxiliaresDeAuditoria, BaseTeste):
    def setUp(self):
        super().setUp()
        self.psi, self.recep, self.admin = self.logar("psi"), self.logar("recep"), self.logar("admin")
        self.post("/novo", cadastro("Fulano Auditado"), cliente=self.recep)         # paciente 2
        self.psi.get("/paciente/1")                                                  # ficha do paciente 1
        self.post("/login", {"u": "psi", "s": "senha-errada"})

    def tela(self, consulta=""):
        return self.html(self.admin, "/admin/acessos" + consulta)

    def linhas(self, html):
        return html.count("<tr>") - 1                       # menos o cabeçalho da tabela

    def test_so_o_administrador_abre(self):
        self.assertEqual(self.c.get("/admin/acessos").status_code, 302)
        for cliente in (self.psi, self.recep):
            self.assertEqual(cliente.get("/admin/acessos").status_code, 403)
        self.assertEqual(self.admin.get("/admin/acessos").status_code, 200)

    def test_mostra_nomes_legiveis_e_o_codigo_do_evento(self):
        html = self.tela()
        for texto in ("Entrou no sistema", "Cadastrou um paciente", "Abriu a ficha de um paciente",
                      "Tentativa de entrada com senha errada", ">ficha_aberta<"):
            self.assertIn(texto, html, texto)
        self.assertIn("Registro íntegro", html)

    def test_filtro_por_usuario(self):
        recep = self.tela("?usuario=recep")
        self.assertIn("Cadastrou um paciente", recep)
        self.assertNotIn("Abriu a ficha de um paciente", recep)
        psi = self.tela("?usuario=psi")
        self.assertIn("Abriu a ficha de um paciente", psi)
        self.assertNotIn("Cadastrou um paciente", psi)

    def test_filtro_por_tipo_de_evento(self):
        pacientes = self.tela("?grupo=paciente")
        self.assertIn("Cadastrou um paciente", pacientes)
        self.assertNotIn("Entrou no sistema", pacientes)
        sensiveis = self.tela("?grupo=sensiveis")
        self.assertIn("Tentativa de entrada com senha errada", sensiveis)
        self.assertNotIn("Entrou no sistema", sensiveis)
        self.assertNotIn("Abriu a ficha de um paciente", sensiveis)
        self.assertIn("Nenhum evento", self.tela("?grupo=backup"))
        self.assertIn("Entrou no sistema", self.tela("?grupo=banana"))            # grupo desconhecido é ignorado

    def test_filtro_por_paciente_mostra_o_nome_e_so_aquele_paciente(self):
        html = self.tela("?paciente=2")
        self.assertIn("Cadastrou um paciente", html)
        self.assertNotIn("Abriu a ficha de um paciente", html)
        self.assertIn("Fulano Auditado", html)
        self.assertIn("Abriu a ficha de um paciente", self.tela("?paciente=1"))
        self.assertIn("Entrou no sistema", self.tela("?paciente=abc"))             # lixo no campo é ignorado

    def test_filtro_por_periodo(self):
        self.assertIn("Entrou no sistema", self.tela("?de=%s&ate=%s" % (HOJE, HOJE)))
        self.assertIn("Nenhum evento com estes filtros", self.tela("?de=%s" % AMANHA))
        self.assertIn("Nenhum evento com estes filtros", self.tela("?ate=%s" % ONTEM))
        self.assertIn("Entrou no sistema", self.tela("?de=abc&ate=2026-13-45"))     # data inválida é ignorada

    def test_filtros_se_combinam(self):
        html = self.tela("?usuario=psi&grupo=paciente&paciente=1&de=%s" % HOJE)
        self.assertIn("Abriu a ficha de um paciente", html)
        self.assertNotIn("Cadastrou um paciente", html)
        self.assertNotIn("Entrou no sistema", html)

    def test_paginacao(self):
        with self.app.app_context():
            for i in range(250):
                db.registrar_acesso("psi", "login_ok", "lote %d" % i)
        primeira = self.tela()
        self.assertEqual(self.linhas(primeira), 100)
        self.assertIn("Mais antigos", primeira)
        self.assertNotIn("Mais recentes", primeira)
        self.assertEqual(self.linhas(self.tela("?pagina=2")), 100)
        ultima = self.tela("?pagina=3")
        self.assertGreater(self.linhas(ultima), 0)
        self.assertIn("Mais recentes", ultima)
        self.assertNotIn("Mais antigos", ultima)
        self.assertIn("Nenhum evento", self.tela("?pagina=99"))
        self.assertEqual(self.linhas(self.tela("?pagina=-4")), 100)                 # página inválida volta à primeira
        # os filtros escolhidos continuam valendo ao trocar de página
        filtrada = self.tela("?grupo=acesso&usuario=psi")
        link = html_lib.unescape(re.search(r'href="([^"]*)">Mais antigos', filtrada).group(1))
        consulta = parse_qs(urlparse(link).query)
        self.assertEqual((consulta["grupo"], consulta["usuario"], consulta["pagina"]), (["acesso"], ["psi"], ["2"]))

    def test_mostra_aviso_quando_o_registro_foi_adulterado_por_fora(self):
        self.assertNotIn("foi alterado fora do programa", self.tela())
        self.adulterar("UPDATE registro_acessos SET usuario = 'outra.pessoa' WHERE id = 1")
        html = self.tela()
        self.assertIn("foi alterado fora do programa", html)
        self.assertNotIn("Registro íntegro", html)

    def test_consulta_ao_registro_tambem_fica_registrada(self):
        self.tela()
        self.tela("?paciente=2&grupo=paciente")
        self.tela("?pagina=2")                                  # só a primeira página conta
        consultas = self.eventos("auditoria_consultada")
        self.assertEqual([c["detalhe"] for c in consultas], ["sem filtros", "grupo=paciente, paciente=2"])
        self.assertEqual([c["paciente_id"] for c in consultas], [None, 2])

    def test_detalhe_com_html_aparece_escapado(self):
        with self.app.app_context():
            db.registrar_acesso("psi", "login_ok", "<script>alert(1)</script>")
        html = self.tela()
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)

    def test_evento_desconhecido_aparece_com_o_proprio_codigo(self):
        with self.app.app_context():
            db.registrar_acesso("psi", "evento_de_outra_versao")
        self.assertIn("evento_de_outra_versao", self.tela())

    def test_link_para_o_historico_do_paciente_so_na_ficha_do_administrador(self):
        self.assertIn("Histórico de acessos", self.html(self.admin, "/paciente/1"))
        self.assertIn("/admin/acessos?paciente=1", self.html(self.admin, "/paciente/1"))
        for cliente in (self.psi, self.recep):
            self.assertNotIn("Histórico de acessos", self.html(cliente, "/paciente/1"))

    def test_conteudo_clinico_nunca_aparece_na_tela_nem_no_banco_de_auditoria(self):
        self.relatorio(self.psi, objetivos=SEGREDO, observacoes=SEGREDO)
        self.psi.get("/paciente/1?aba=evolucoes")
        self.assertNotIn(SEGREDO, self.tela())
        self.assertNotIn(SEGREDO, str(self.eventos()))
        with self.app.app_context():
            todas = db.conexao().execute("SELECT * FROM registro_acessos").fetchall()
        self.assertNotIn(SEGREDO, str([tuple(r) for r in todas]))

    def test_cid_antigo_e_novo_ficam_no_registro_mas_nao_o_texto_do_cadastro(self):
        self.post("/paciente/2/editar", cadastro("Fulano Auditado", cid="F84.0", escola="Escola Reservada"), cliente=self.recep)
        detalhes = " ".join(e["detalhe"] for e in self.eventos("paciente_editado"))
        self.assertIn("cid: (vazio) -> F84.0", detalhes)
        self.assertIn("escola", detalhes)                          # o NOME do campo
        self.assertNotIn("Escola Reservada", detalhes)             # mas não o valor


if __name__ == "__main__":
    unittest.main()
