"""Passo 8A: cadastro completo do paciente, responsáveis, convênios, termo, duplicidade e permissões.
Todos os dados são fictícios. Os CPFs abaixo são números de teste com dígitos verificadores corretos."""
import shutil
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from app import cadastro, create_app, db, termo
from tests.test_app import cadastro as formulario
from tests.test_visual import BaseVisual

CPF_A = "529.982.247-25"
CPF_B = "111.444.777-35"
CPF_RESP = "390.533.447-05"


def com_cadastro_completo(nome="Ana Teste", **extra):
    d = formulario(nome, 8, cpf=CPF_A, rg="12.345.678-9", cid="F84.0", telefone="(12) 3622-1000",
                   cep="12000-000", logradouro="Rua Fictícia", numero="10", bairro="Centro",
                   cidade="Taubaté", uf="SP", escola="Escola Fictícia", serie="3º ano",
                   r1_cpf=CPF_RESP, r1_parentesco="Mãe", r1_email="mae@exemplo.invalid",
                   r1_financeiro="1", obs_adm="Recado Administrativo Fictício")
    d.update(extra)
    return d


# ======================================================================
class TesteFuncoesDeCadastro(unittest.TestCase):
    def test_chave_do_nome_ignora_acento_caixa_pontuacao_e_espacos(self):
        self.assertEqual(cadastro.chave_nome("  João   da SILVA. "), cadastro.chave_nome("joao da silva"))
        self.assertNotEqual(cadastro.chave_nome("Joao Silva"), cadastro.chave_nome("Joana Silva"))

    def test_cpf(self):
        self.assertTrue(cadastro.cpf_valido("52998224725"))
        for ruim in ("52998224724", "11111111111", "123", "", "abcdefghijk"):
            self.assertFalse(cadastro.cpf_valido(ruim), ruim)
        self.assertEqual(cadastro.ler_cpf(CPF_A), ("52998224725", None))
        self.assertEqual(cadastro.ler_cpf("")[0], None)
        self.assertIsNotNone(cadastro.ler_cpf("111.111.111-11")[1])
        self.assertEqual(cadastro.formatar_cpf("52998224725"), CPF_A)

    def test_telefone_e_cep(self):
        self.assertEqual(cadastro.ler_telefone("(12) 91234-5678"), ("12912345678", None))
        self.assertEqual(cadastro.ler_telefone("(12) 3622-1000")[0], "1236221000")
        self.assertIsNotNone(cadastro.ler_telefone("12345")[1])
        self.assertEqual(cadastro.ler_cep("12000-000"), ("12000000", None))
        self.assertIsNotNone(cadastro.ler_cep("123")[1])

    def test_cid(self):
        self.assertEqual(cadastro.ler_cid("f84.0")[0], "F84.0")
        self.assertEqual(cadastro.ler_cid("F84.0, F90.0")[0], "F84.0, F90.0")
        self.assertEqual(cadastro.ler_cid("6A02")[0], "6A02")          # CID-11
        self.assertEqual(cadastro.ler_cid("")[0], None)
        for ruim in ("lixo", "F8", "<b>", "F84.0 xyz"):
            self.assertIsNotNone(cadastro.ler_cid(ruim)[1], ruim)

    def test_idade_calculada_pela_data(self):
        hoje = date(2026, 10, 27)
        self.assertEqual(cadastro.calcular_idade("2018-10-27", hoje), 8)
        self.assertEqual(cadastro.calcular_idade("2018-10-28", hoje), 7)
        self.assertIsNone(cadastro.calcular_idade("lixo", hoje))

    def test_formulario_valido_e_obrigatorios(self):
        hoje = date(2026, 10, 27)
        dados, erros = cadastro.ler_formulario(formulario("Bia Teste", 8), set(), hoje, 1)
        self.assertEqual(erros, [])
        self.assertEqual(dados["nome"], "Bia Teste")
        _, erros = cadastro.ler_formulario(formulario("Bia Teste", 8, r1_nome="", r1_telefone=""), set(), hoje, 1)
        self.assertTrue(erros, "menor de idade exige o responsável 1")

    def test_adulto_nao_precisa_de_responsavel(self):
        hoje = date(2026, 10, 27)
        d = formulario("Adulto Teste", 30, r1_nome="", r1_telefone="")
        _, erros = cadastro.ler_formulario(d, set(), hoje, 1)
        self.assertEqual(erros, [])

    def test_so_um_responsavel_financeiro(self):
        hoje = date(2026, 10, 27)
        d = formulario("Bia Teste", 8, r1_financeiro="1", r2_nome="Outro Resp", r2_telefone="(12) 98888-7777", r2_financeiro="1")
        _, erros = cadastro.ler_formulario(d, set(), hoje, 1)
        self.assertTrue(erros)

    def test_convenio_precisa_ser_um_dos_permitidos(self):
        hoje = date(2026, 10, 27)
        d = formulario("Bia Teste", 8, forma_pagamento="convenio", convenio_id="7")
        self.assertTrue(cadastro.ler_formulario(d, {1, 2}, hoje, 1)[1])
        self.assertEqual(cadastro.ler_formulario(d, {7}, hoje, 1)[1], [])


# ======================================================================
class BaseCadastro(BaseVisual):
    def setUp(self):
        super().setUp()
        self.recep = self.logar("recep")
        self.admin = self.logar("admin")
        self.fono = self.logar("fono")

    def criar(self, cliente=None, **extra):
        return self.post("/novo", com_cadastro_completo(**extra), cliente=cliente or self.recep)

    def paciente_por_nome(self, nome):
        with self.app.app_context():
            linha = db.conexao().execute("SELECT id FROM pacientes WHERE nome = ?", (nome,)).fetchone()
            return linha["id"] if linha else None

    def pegar(self, pid):
        with self.app.app_context():
            return db.obter_paciente(pid), db.listar_responsaveis(pid)

    def registros(self):
        with self.app.app_context():
            return str(db.listar_acessos())


class TesteCriarPaciente(BaseCadastro):
    def test_recepcao_cria_com_todos_os_campos(self):
        r = self.criar()
        self.assertEqual(r.status_code, 302)
        self.assertIn("msg=paciente_criado", r.headers["Location"])
        pid = self.paciente_por_nome("Ana Teste")
        p, resp = self.pegar(pid)
        self.assertEqual((p["cpf"], p["rg"], p["cid"], p["uf"], p["cep"]), ("52998224725", "12.345.678-9", "F84.0", "SP", "12000000"))
        self.assertEqual(p["nome_chave"], cadastro.chave_nome("Ana Teste"))
        self.assertEqual(len(resp), 1)
        self.assertEqual((resp[0]["nome"], resp[0]["cpf"], resp[0]["financeiro"]), ("Responsável Fictício", "39053344705", 1))

    def test_administrador_tambem_cria(self):
        self.assertIn("paciente_criado", self.criar(self.admin).headers["Location"])

    def test_profissional_nao_cria_nem_ve_o_formulario(self):
        for login in ("fono", "psi"):
            c = self.logar(login)
            self.assertEqual(self.criar(c).status_code, 403, login)
            self.assertEqual(c.get("/paciente/novo").status_code, 403, login)
        self.assertIsNone(self.paciente_por_nome("Ana Teste"))

    def test_sem_login_nao_cria(self):
        r = self.post("/novo", com_cadastro_completo(), cliente=self.app.test_client())
        self.assertIn("/login", r.headers["Location"])

    def test_sem_csrf_e_recusado(self):
        r = self.recep.post("/novo", data=com_cadastro_completo())
        self.assertEqual(r.status_code, 400)
        self.assertIsNone(self.paciente_por_nome("Ana Teste"))

    def test_erro_mostra_o_formulario_de_novo_com_o_que_foi_digitado(self):
        r = self.criar(cpf="111.111.111-11")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn("Não foi possível salvar", html)
        self.assertIn('value="Ana Teste"', html)
        self.assertIsNone(self.paciente_por_nome("Ana Teste"))

    def test_dois_responsaveis_e_o_segundo_e_opcional(self):
        self.criar(nome="Duas Mães", r2_nome="Segundo Resp", r2_telefone="(12) 98888-7777", r2_parentesco="Pai",
                   r1_financeiro="")
        _, resp = self.pegar(self.paciente_por_nome("Duas Mães"))
        self.assertEqual([r["nome"] for r in resp], ["Responsável Fictício", "Segundo Resp"])
        self.criar(nome="Uma Mãe", cpf="")
        self.assertEqual(len(self.pegar(self.paciente_por_nome("Uma Mãe"))[1]), 1)

    def test_nome_so_com_espacos_e_html_sao_tratados(self):
        self.assertEqual(self.criar(nome="   ").status_code, 200)
        self.criar(nome="<b>Negrito</b>")
        html = self.html(self.recep, "/paciente/%d" % self.paciente_por_nome("<b>Negrito</b>"))
        self.assertNotIn("<b>Negrito</b>", html)

    def test_criacao_vai_para_o_registro_de_acessos_sem_dados(self):
        self.criar(nome="Sigilo Total")
        r = self.registros()
        self.assertIn("paciente_criado", r)
        self.assertNotIn("Sigilo Total", r)
        self.assertNotIn("52998224725", r)
        self.assertNotIn("F84.0", r)


# ======================================================================
class TesteDuplicidade(BaseCadastro):
    def setUp(self):
        super().setUp()
        self.criar(nome="João da Silva", data_nascimento="2018-05-10", cpf="")

    def total(self):
        return self.contar("pacientes")

    def test_mesmo_nome_e_nascimento_e_barrado_mesmo_com_acento_e_caixa(self):
        antes = self.total()
        for variante in ("João da Silva", "joao da silva", "  JOÃO   DA  SILVA ", "Joao da Silva."):
            r = self.criar(nome=variante, data_nascimento="2018-05-10", cpf="")
            self.assertEqual(r.status_code, 200, variante)
            self.assertIn("Já existe um paciente com este nome e esta data de nascimento",
                          r.get_data(as_text=True), variante)
        self.assertEqual(self.total(), antes)

    def test_confirmar_homonimo_nao_libera_o_duplicado_exato(self):
        antes = self.total()
        r = self.criar(nome="joao da silva", data_nascimento="2018-05-10", cpf="", confirmar_homonimo="1")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.total(), antes)

    def test_mesmo_cpf_e_barrado(self):
        self.criar(nome="Pessoa Com Cpf", cpf=CPF_A)
        antes = self.total()
        r = self.criar(nome="Outra Pessoa Totalmente Diferente", cpf=CPF_A)
        self.assertEqual(r.status_code, 200)
        self.assertIn("CPF já está cadastrado", r.get_data(as_text=True))
        self.assertEqual(self.total(), antes)

    def test_mesmo_nome_com_nascimento_diferente_pede_confirmacao(self):
        antes = self.total()
        r = self.criar(nome="João da Silva", data_nascimento="2016-01-02", cpf="")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Já existe paciente com este nome", r.get_data(as_text=True))
        self.assertEqual(self.total(), antes)
        r = self.criar(nome="João da Silva", data_nascimento="2016-01-02", cpf="", confirmar_homonimo="1")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.total(), antes + 1)

    def test_editar_sem_mudar_nada_nao_acusa_duplicidade_consigo_mesmo(self):
        pid = self.paciente_por_nome("João da Silva")
        r = self.post("/paciente/%d/editar" % pid, com_cadastro_completo(nome="João da Silva", data_nascimento="2018-05-10", cpf=""),
                      cliente=self.recep)
        self.assertEqual(r.status_code, 302)
        self.assertIn("paciente_ok", r.headers["Location"])

    def test_editar_para_virar_duplicado_e_barrado(self):
        self.criar(nome="Maria Souza", data_nascimento="2017-03-03", cpf="")
        pid = self.paciente_por_nome("Maria Souza")
        r = self.post("/paciente/%d/editar" % pid,
                      com_cadastro_completo(nome="João da Silva", data_nascimento="2018-05-10", cpf=""), cliente=self.recep)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.pegar(pid)[0]["nome"], "Maria Souza")

    def test_o_proprio_banco_recusa_o_duplicado(self):
        with self.app.app_context():
            conn = db.conexao()
            with self.assertRaises(sqlite3.IntegrityError):
                with conn:
                    conn.execute("INSERT INTO pacientes (nome, nome_chave, data_nascimento, idade, servico) "
                                 "VALUES ('JOAO DA SILVA', ?, '2018-05-10', 8, 'ABA')", (cadastro.chave_nome("joao da silva"),))
            self.criar(nome="Com Cpf Unico", cpf=CPF_B)
            with self.assertRaises(sqlite3.IntegrityError):
                with conn:
                    conn.execute("INSERT INTO pacientes (nome, nome_chave, cpf, idade, servico) "
                                 "VALUES ('Outro', 'outro', '11144477735', 8, 'ABA')")

    def test_sem_cpf_varios_pacientes_podem_coexistir(self):
        self.criar(nome="Sem Cpf Um", cpf="")
        self.criar(nome="Sem Cpf Dois", cpf="")
        self.assertIsNotNone(self.paciente_por_nome("Sem Cpf Um"))
        self.assertIsNotNone(self.paciente_por_nome("Sem Cpf Dois"))

    def test_lista_de_duplicados_so_para_o_administrador_e_nao_mexe_em_nada(self):
        self.criar(nome="joao da silva", data_nascimento="2016-01-02", cpf="", confirmar_homonimo="1")
        antes = self.total()
        self.assertEqual(self.recep.get("/admin/duplicados").status_code, 403)
        self.assertEqual(self.fono.get("/admin/duplicados").status_code, 403)
        html = self.html(self.admin, "/admin/duplicados")
        self.assertIn("João da Silva", html)
        self.assertIn("10/05/2018", html)
        self.assertIn("02/01/2016", html)                       # os dois cadastros do mesmo nome aparecem
        self.assertEqual(self.total(), antes)                   # só lista: nada é apagado nem unido

    def test_aviso_na_lista_de_pacientes_so_para_o_administrador(self):
        self.criar(nome="joao da silva", data_nascimento="2016-01-02", cpf="", confirmar_homonimo="1")
        self.assertIn("/admin/duplicados", self.html(self.admin, "/pacientes"))
        self.assertNotIn("/admin/duplicados", self.html(self.recep, "/pacientes"))


# ======================================================================
class TesteFiltroPorPerfil(BaseCadastro):
    SEGREDOS = ["52998224725", "529.982.247-25", "12.345.678-9", "Rua Fictícia", "12000-000", "12000000",
                "39053344705", "390.533.447-05", "mae@exemplo.invalid", "Recado Administrativo Fictício"]

    def setUp(self):
        super().setUp()
        self.criar(nome="Paciente Sigiloso")
        self.pid = self.paciente_por_nome("Paciente Sigiloso")

    def test_recepcao_e_administrador_veem_tudo_inclusive_o_cid(self):
        for c in (self.recep, self.admin):
            html = self.html(c, "/paciente/%d" % self.pid)
            for esperado in ("529.982.247-25", "12.345.678-9", "Rua Fictícia", "F84.0", "mae@exemplo.invalid",
                             "390.533.447-05", "Recado Administrativo Fictício"):
                self.assertIn(esperado, html, esperado)

    def test_profissional_ve_so_dados_clinicos_na_ficha(self):
        html = self.html(self.fono, "/paciente/%d" % self.pid)
        self.assertIn("Paciente Sigiloso", html)
        self.assertIn("F84.0", html)                         # o CID é clínico: o profissional vê
        self.assertIn("Responsável Fictício", html)          # e sabe quem é o responsável
        for segredo in self.SEGREDOS:
            self.assertNotIn(segredo, html, segredo)

    def test_profissional_nao_ve_nenhum_dado_pessoal_em_outras_abas(self):
        for aba in ("atendimentos", "relatorios"):
            html = self.html(self.fono, "/paciente/%d?aba=%s" % (self.pid, aba))
            for segredo in self.SEGREDOS:
                self.assertNotIn(segredo, html, (aba, segredo))

    def test_profissional_nao_alcanca_as_telas_de_cadastro_nem_mudando_a_url(self):
        for url in ("/paciente/%d/editar" % self.pid, "/paciente/%d/termo" % self.pid, "/paciente/novo"):
            for login in ("fono", "psi"):
                self.assertEqual(self.logar(login).get(url).status_code, 403, (login, url))
        r = self.post("/paciente/%d/editar" % self.pid, com_cadastro_completo(nome="Invasor"), cliente=self.fono)
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.pegar(self.pid)[0]["nome"], "Paciente Sigiloso")

    def test_cid_nunca_aparece_na_lista_agenda_nem_painel(self):
        self.agendamento(date.today().isoformat(), "09:00", prof="fono", pid=self.pid)
        for login in ("admin", "recep", "fono"):
            c = self.logar(login)
            for url in ("/pacientes", "/agenda", "/agenda?vista=lista", "/", "/agenda?vista=dia"):
                self.assertNotIn("F84", self.html(c, url), (login, url))

    def test_filtro_do_servidor_remove_os_campos(self):
        from app import permissoes
        with self.app.app_context():
            p, resp = db.obter_paciente(self.pid), db.listar_responsaveis(self.pid)
            fono = db.obter_usuario("fono")
            visto = permissoes.filtrar_paciente(fono, p)
            for campo in permissoes.CAMPOS_PESSOAIS + permissoes.CAMPOS_ADMINISTRATIVOS:
                self.assertNotIn(campo, visto, campo)
            self.assertEqual(set(permissoes.filtrar_responsaveis(fono, resp)[0]),
                             set(permissoes.CAMPOS_DO_RESPONSAVEL_PARA_PROFISSIONAL))


# ======================================================================
class TesteAuditoriaDoCid(BaseCadastro):
    def setUp(self):
        super().setUp()
        self.criar(nome="Paciente Cid")
        self.pid = self.paciente_por_nome("Paciente Cid")

    def editar(self, **extra):
        return self.post("/paciente/%d/editar" % self.pid, com_cadastro_completo(nome="Paciente Cid", **extra), cliente=self.recep)

    def test_mudanca_de_cid_guarda_valor_antigo_e_novo(self):
        self.editar(cid="F90.0")
        r = self.registros()
        self.assertIn("cid: F84.0 -> F90.0", r)
        self.assertEqual(self.pegar(self.pid)[0]["cid"], "F90.0")

    def test_apagar_o_cid_tambem_fica_registrado(self):
        self.editar(cid="")
        self.assertIn("cid: F84.0 -> (vazio)", self.registros())

    def test_mudar_outro_campo_nao_registra_cid_nem_dados(self):
        self.editar(escola="Escola Nova Fictícia")
        r = self.registros()
        self.assertIn("escola", r)
        self.assertNotIn("cid:", r)
        self.assertNotIn("Escola Nova Fictícia", r)

    def test_salvar_sem_mudar_nada_nao_lista_campos(self):
        self.editar()
        self.assertNotIn("campos alterados", self.registros())

    def test_cid_invalido_e_recusado(self):
        r = self.editar(cid="isto nao e cid")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.pegar(self.pid)[0]["cid"], "F84.0")


# ======================================================================
class TesteResponsaveis(BaseCadastro):
    def test_editar_troca_apaga_e_mantem_os_responsaveis(self):
        self.criar(nome="Familia Teste", r2_nome="Segundo Resp", r2_telefone="(12) 98888-7777", r1_financeiro="")
        pid = self.paciente_por_nome("Familia Teste")
        self.post("/paciente/%d/editar" % pid,
                  com_cadastro_completo(nome="Familia Teste", r2_nome="", r2_telefone="", r1_nome="Nova Mãe Fictícia"),
                  cliente=self.recep)
        _, resp = self.pegar(pid)
        self.assertEqual([r["nome"] for r in resp], ["Nova Mãe Fictícia"])

    def test_menor_sem_responsavel_e_recusado_na_edicao(self):
        self.criar(nome="Menor Teste")
        pid = self.paciente_por_nome("Menor Teste")
        r = self.post("/paciente/%d/editar" % pid,
                      com_cadastro_completo(nome="Menor Teste", r1_nome="", r1_telefone="", r1_cpf=""), cliente=self.recep)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(self.pegar(pid)[1]), 1)

    def test_cpf_do_responsavel_invalido_e_recusado(self):
        r = self.criar(nome="Cpf Resp Ruim", r1_cpf="123.456.789-00")
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(self.paciente_por_nome("Cpf Resp Ruim"))

    def test_o_banco_nao_deixa_apagar_paciente_que_tem_responsaveis(self):
        self.criar(nome="Apagar Teste")
        pid = self.paciente_por_nome("Apagar Teste")
        with self.app.app_context():
            conn = db.conexao()
            with self.assertRaises(sqlite3.IntegrityError):
                with conn:
                    conn.execute("DELETE FROM pacientes WHERE id = ?", (pid,))
            self.assertEqual(len(db.listar_responsaveis(pid)), 1)


# ======================================================================
class TesteConvenios(BaseCadastro):
    def novo(self, nome, cliente=None):
        return self.post("/admin/convenios/novo", {"nome": nome}, cliente=cliente or self.admin)

    def id_do(self, nome):
        with self.app.app_context():
            return [c["id"] for c in db.listar_convenios() if c["nome"] == nome][0]

    def test_so_administrador_gerencia_convenios(self):
        for c in (self.recep, self.fono):
            self.assertEqual(c.get("/admin/convenios").status_code, 403)
            self.assertEqual(self.novo("Convênio Proibido", c).status_code, 403)
        with self.app.app_context():
            self.assertEqual(db.listar_convenios(), [])

    def test_criar_renomear_desativar_e_nome_repetido(self):
        self.assertIn("conv_criado", self.novo("Saúde Fictícia").headers["Location"])
        self.assertIn("conv_duplicado", self.novo("Saúde Fictícia").headers["Location"])
        self.assertIn("conv_invalido", self.novo("x").headers["Location"])
        cid = self.id_do("Saúde Fictícia")
        r = self.post("/admin/convenios/%d" % cid, {"nome": "Saúde Nova", "ativo": "1"}, cliente=self.admin)
        self.assertIn("conv_salvo", r.headers["Location"])
        self.post("/admin/convenios/%d" % cid, {"nome": "Saúde Nova"}, cliente=self.admin)
        with self.app.app_context():
            self.assertEqual(db.obter_convenio(cid)["ativo"], 0)
        self.assertIn("convenio_criado", self.registros())

    def test_paciente_de_convenio_usa_so_convenio_ativo(self):
        self.novo("Convênio Ativo")
        self.novo("Convênio Parado")
        ativo, parado = self.id_do("Convênio Ativo"), self.id_do("Convênio Parado")
        self.post("/admin/convenios/%d" % parado, {"nome": "Convênio Parado"}, cliente=self.admin)   # sem "ativo": desativa
        r = self.criar(nome="Paciente Convênio", forma_pagamento="convenio", convenio_id=str(parado), carteirinha="123456")
        self.assertEqual(r.status_code, 200)
        r = self.criar(nome="Paciente Convênio", forma_pagamento="convenio", convenio_id=str(ativo), carteirinha="123456")
        self.assertEqual(r.status_code, 302)
        p, _ = self.pegar(self.paciente_por_nome("Paciente Convênio"))
        self.assertEqual((p["forma_pagamento"], p["convenio_id"], p["carteirinha"]), ("convenio", ativo, "123456"))
        self.assertIn("Convênio Ativo", self.html(self.recep, "/paciente/%d" % p["id"]))
        self.assertNotIn("Convênio Ativo", self.html(self.fono, "/paciente/%d" % p["id"]))   # financeiro: profissional não vê

    def test_convenio_inexistente_e_recusado(self):
        r = self.criar(nome="Convênio Falso", forma_pagamento="convenio", convenio_id="9999")
        self.assertEqual(r.status_code, 200)

    def test_sem_csrf_e_recusado(self):
        self.assertEqual(self.admin.post("/admin/convenios/novo", data={"nome": "Sem Token"}).status_code, 400)


# ======================================================================
class TesteTermoDeConsentimento(BaseCadastro):
    def setUp(self):
        super().setUp()
        self.criar(nome="Paciente Termo")
        self.pid = self.paciente_por_nome("Paciente Termo")

    def test_pagina_de_impressao_traz_os_dados_e_linhas_de_assinatura(self):
        html = self.html(self.recep, "/paciente/%d/termo" % self.pid)
        self.assertIn("TERMO DE CONSENTIMENTO", html)
        self.assertIn("Paciente Termo", html)
        self.assertIn("Responsável Fictício", html)
        self.assertIn("linha-assinatura", html)
        self.assertIn("data-imprimir", html)
        self.assertNotIn("[PACIENTE]", html)                 # nenhuma marcação sobra
        self.assertNotIn("F84.0", html)                      # o CID nunca vai no termo

    def test_folha_impressa_tem_marca_dagua_cabecalho_centralizado_e_sem_versao(self):
        html = self.html(self.recep, "/paciente/%d/termo" % self.pid)
        self.assertRegex(html, r'<img class="marca-dagua" src="/static/logo.png"')
        self.assertIn('<header class="cabecalho-termo"><strong>', html)
        self.assertNotIn("Termo de consentimento ·", html.split("<article")[1])
        self.assertNotIn("versão", html.split("<article")[1])
        css = self.recep.get("/static/estilo.css").get_data(as_text=True)
        self.assertRegex(css, r"@page\{size:A4;margin:0\}")      # sem margem: o navegador não imprime o endereço da página
        self.assertRegex(css, r"\.cabecalho-termo\{text-align:center")

    def test_termo_nao_inclui_cpf_do_paciente_nem_endereco(self):
        html = self.html(self.recep, "/paciente/%d/termo" % self.pid)
        self.assertNotIn("52998224725", html)
        self.assertNotIn("Rua Fictícia", html)

    def test_abrir_o_termo_fica_registrado(self):
        self.html(self.recep, "/paciente/%d/termo" % self.pid)
        self.assertIn("termo_aberto", self.registros())

    def test_paciente_inexistente_nao_quebra(self):
        self.assertTrue(self.recep.get("/paciente/9999/termo").headers["Location"].endswith("/pacientes"))

    def test_so_administrador_edita_o_texto(self):
        for c in (self.recep, self.fono):
            self.assertEqual(c.get("/admin/termo").status_code, 403)
            self.assertEqual(self.post("/admin/termo", {"texto": "Texto invasor"}, cliente=c).status_code, 403)

    def test_texto_alterado_sobe_a_versao_e_aparece_no_termo(self):
        r = self.post("/admin/termo", {"texto": "Eu, [RESPONSAVEL], concordo com o novo texto do termo."}, cliente=self.admin)
        self.assertIn("termo_salvo", r.headers["Location"])
        html = self.html(self.recep, "/paciente/%d/termo" % self.pid)
        self.assertIn("novo texto do termo", html)
        self.assertIn("versão 2", self.html(self.admin, "/admin/termo"))
        self.assertIn("termo_alterado", self.registros())

    def test_texto_igual_ou_vazio_ou_enorme_nao_cria_versao(self):
        for texto, codigo in ((termo.TEXTO_PADRAO, "termo_igual"), ("   ", "termo_invalido"),
                              ("a" * (termo.LIMITE_TEXTO + 1), "termo_invalido")):
            r = self.post("/admin/termo", {"texto": texto}, cliente=self.admin)
            self.assertIn(codigo, r.headers["Location"])
        self.assertIn("versão 1", self.html(self.admin, "/admin/termo"))

    def test_voltar_ao_texto_padrao(self):
        self.post("/admin/termo", {"texto": "Texto temporário do termo."}, cliente=self.admin)
        r = self.post("/admin/termo", {"acao": "padrao"}, cliente=self.admin)
        self.assertIn("termo_restaurado", r.headers["Location"])
        self.assertIn("TERMO DE CONSENTIMENTO", self.html(self.recep, "/paciente/%d/termo" % self.pid))

    def test_texto_com_html_e_escapado_na_impressao(self):
        self.post("/admin/termo", {"texto": "Teste <script>alert(1)</script> fim"}, cliente=self.admin)
        html = self.html(self.recep, "/paciente/%d/termo" % self.pid)
        self.assertNotIn("<script>alert(1)", html)

    def test_data_de_assinatura_guarda_a_versao_assinada(self):
        hoje = date.today().isoformat()
        self.post("/paciente/%d/editar" % self.pid, com_cadastro_completo(nome="Paciente Termo", termo_data=hoje), cliente=self.recep)
        p, _ = self.pegar(self.pid)
        self.assertEqual((p["termo_data"], p["termo_versao"]), (hoje, 1))
        self.post("/admin/termo", {"texto": "Texto novo para a versão dois do termo."}, cliente=self.admin)
        self.post("/paciente/%d/editar" % self.pid, com_cadastro_completo(nome="Paciente Termo", termo_data=hoje, escola="Outra"),
                  cliente=self.recep)
        self.assertEqual(self.pegar(self.pid)[0]["termo_versao"], 1)   # o que foi assinado continua sendo a versão 1


# ======================================================================
class TesteDadosDaClinicaNoTermo(BaseCadastro):
    def setUp(self):
        super().setUp()
        self.criar(nome="Paciente Termo")
        self.pid = self.paciente_por_nome("Paciente Termo")

    def salvar(self, cliente=None, **extra):
        d = {"clinica_nome": "Clínica Fictícia de Teste", "dpo_nome": "Dra. Encarregada Fictícia",
             "dpo_contato": "protecao@exemplo.invalid"}
        d.update(extra)
        return self.post("/admin/termo/clinica", d, cliente=cliente or self.admin)

    def test_botao_termos_na_ficha_so_para_recepcao_e_administrador(self):
        link = "/paciente/%d/termos" % self.pid               # passo 13: escolher um ou vários termos para imprimir
        for c in (self.recep, self.admin):
            self.assertRegex(self.html(c, "/paciente/%d" % self.pid), r'href="%s"[^>]*>[^<]*<svg[^>]*>.*?</svg> Imprimir termos' % link)
        self.assertNotIn("/paciente/%d/termo" % self.pid, self.html(self.fono, "/paciente/%d" % self.pid))

    def test_termo_sai_com_clinica_e_contato_cadastrados(self):
        self.assertIn("clinica_salva", self.salvar().headers["Location"])
        html = self.html(self.recep, "/paciente/%d/termo" % self.pid)
        self.assertIn("Clínica Fictícia de Teste", html)
        self.assertIn("Dra. Encarregada Fictícia", html)
        self.assertIn("protecao@exemplo.invalid", html)
        self.assertNotIn("[ENCARREGADO]", html)
        self.assertNotIn("[CONTATO_ENCARREGADO]", html)
        self.assertNotIn("ainda não foi preenchido", html)
        self.assertIn("Paciente Termo", html)
        self.assertIn("Responsável Fictício", html)

    def test_sem_contato_avisa_na_tela_e_deixa_linhas_em_branco(self):
        html = self.html(self.recep, "/paciente/%d/termo" % self.pid)
        self.assertIn("ainda não foi preenchido", html)
        self.assertIn("Peça ao administrador", html)
        self.assertNotIn("/admin/termo", html)                 # recepção não recebe link para tela que não abre
        self.assertIn("/admin/termo", self.html(self.admin, "/paciente/%d/termo" % self.pid))
        self.assertIn("______", html)

    def test_so_administrador_salva_os_dados_da_clinica(self):
        for c in (self.recep, self.fono):
            self.assertEqual(self.salvar(c).status_code, 403)
        self.assertEqual(self.admin.post("/admin/termo/clinica", data={"dpo_nome": "x"}).status_code, 400)
        self.assertIn("ainda não foi preenchido", self.html(self.recep, "/paciente/%d/termo" % self.pid))

    def test_dados_da_clinica_voltam_preenchidos_e_html_e_escapado(self):
        self.salvar(dpo_nome="<script>alert(1)</script>")
        self.assertNotIn("<script>alert(1)", self.html(self.admin, "/admin/termo"))
        self.assertNotIn("<script>alert(1)", self.html(self.recep, "/paciente/%d/termo" % self.pid))
        self.salvar()
        self.assertIn('value="protecao@exemplo.invalid"', self.html(self.admin, "/admin/termo"))

    def test_mudar_dados_da_clinica_nao_cria_nova_versao_do_texto_e_fica_no_registro(self):
        self.salvar()
        self.assertIn("versão 1", self.html(self.admin, "/admin/termo"))
        self.assertIn("termo_clinica_alterada", self.registros())
        self.assertNotIn("protecao@exemplo.invalid", self.registros())

    def test_nome_da_clinica_em_branco_volta_ao_padrao(self):
        self.salvar(clinica_nome="")
        self.assertIn(termo.NOME_DA_CLINICA, self.html(self.recep, "/paciente/%d/termo" % self.pid))


# ======================================================================
class TesteMontagemDoTermo(unittest.TestCase):
    def test_marcacoes_sao_trocadas_e_sem_responsavel_vira_linha_em_branco(self):
        paciente = {"nome": "Paciente X", "data_nascimento": "2018-05-10"}
        paragrafos, assinantes = termo.montar_termo("Eu, [RESPONSAVEL], pelo(a) [PACIENTE] em [NASCIMENTO].", paciente, [], date(2026, 10, 27))
        texto = " ".join(paragrafos)
        self.assertIn("Paciente X", texto)
        self.assertIn("10/05/2018", texto)
        self.assertNotIn("[RESPONSAVEL]", texto)
        self.assertNotIn("[PACIENTE]", texto)
        self.assertIn("______", texto)                      # sem responsável cadastrado, sobra a linha para escrever à mão


# ======================================================================
class TesteFichaEListas(BaseCadastro):
    def test_cadastro_incompleto_e_sinalizado(self):
        self.assertIn("Cadastro incompleto", self.html(self.recep, "/pacientes"))   # paciente 1 do teste veio do modelo antigo
        self.assertIn("incompleto", self.html(self.recep, "/paciente/1"))

    def test_cadastro_completo_nao_e_sinalizado(self):
        self.criar(nome="Completa Teste")
        pid = self.paciente_por_nome("Completa Teste")
        self.assertNotIn("Cadastro incompleto", self.html(self.recep, "/paciente/%d" % pid))

    def test_ficha_mostra_idade_calculada_pela_data(self):
        self.criar(nome="Idade Calculada", data_nascimento=(date.today() - timedelta(days=int(365.25 * 9) + 40)).isoformat())
        pid = self.paciente_por_nome("Idade Calculada")
        self.assertIn("9 anos", self.html(self.recep, "/paciente/%d" % pid))

    def test_ficha_sem_dados_pessoais_para_paciente_antigo_nao_quebra(self):
        for login in ("admin", "recep", "fono"):
            self.assertEqual(self.logar(login).get("/paciente/1").status_code, 200)
            self.assertEqual(self.logar(login).get("/pacientes").status_code, 200)

    def test_arquivar_e_restaurar_nao_apaga_os_dados_do_cadastro(self):
        self.criar(nome="Arquivar Teste")
        pid = self.paciente_por_nome("Arquivar Teste")
        self.post("/paciente/%d/arquivar" % pid, {}, cliente=self.admin)
        self.post("/paciente/%d/restaurar" % pid, {}, cliente=self.admin)
        p, resp = self.pegar(pid)
        self.assertEqual((p["cpf"], p["cid"], len(resp)), ("52998224725", "F84.0", 1))


# ======================================================================
class TesteMigracaoParaOCadastroCompleto(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.mkdtemp()
        self.caminho = Path(self.pasta) / "espacoluz.db"
        conn = sqlite3.connect(self.caminho)
        conn.create_function("chave_nome", 1, cadastro.chave_nome)
        conn.executescript(db.ESQUEMA_V1)
        conn.execute("PRAGMA user_version = 1")
        for v in (1, 2, 3):
            db._migrar(conn, v)
        conn.execute("INSERT INTO pacientes (nome, idade, servico) VALUES ('Maria  da SILVA', 8, 'ABA')")
        conn.execute("INSERT INTO pacientes (nome, idade, servico) VALUES ('maria da silva', 9, 'Avaliação')")   # nome repetido já existente
        conn.execute("INSERT INTO pacientes (nome, idade, servico) VALUES ('Pedro Antigo', 6, 'ABA')")
        conn.commit()
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 4)
        conn.close()

    def tearDown(self):
        shutil.rmtree(self.pasta, ignore_errors=True)

    def consultar(self, sql, caminho=None):
        conn = sqlite3.connect(caminho or self.caminho)
        try:
            return conn.execute(sql).fetchall()
        finally:
            conn.close()

    def test_migra_sem_perder_nada_e_sem_apagar_duplicados_antigos(self):
        db.preparar_banco(self.caminho)
        self.assertEqual(self.consultar("PRAGMA user_version")[0][0], db.VERSAO_ESQUEMA)
        nomes = [r[0] for r in self.consultar("SELECT nome FROM pacientes ORDER BY id")]
        self.assertEqual(nomes, ["Maria  da SILVA", "maria da silva", "Pedro Antigo"])
        idades = [r[0] for r in self.consultar("SELECT idade FROM pacientes ORDER BY id")]
        self.assertEqual(idades, [8, 9, 6])
        chaves = [r[0] for r in self.consultar("SELECT nome_chave FROM pacientes ORDER BY id")]
        self.assertEqual(chaves[0], chaves[1])
        self.assertEqual(self.consultar("SELECT COUNT(*) FROM convenios")[0][0], 0)

    def test_faz_copia_antes_de_migrar_e_a_copia_continua_na_versao_antiga(self):
        db.preparar_banco(self.caminho)
        copias = list((Path(self.pasta) / "backups").glob("antes-da-migracao-v4-para-v%d-*.db" % db.VERSAO_ESQUEMA))
        self.assertEqual(len(copias), 1)
        self.assertEqual(self.consultar("PRAGMA user_version", copias[0])[0][0], 4)
        self.assertEqual(self.consultar("SELECT COUNT(*) FROM pacientes", copias[0])[0][0], 3)

    def test_o_app_lista_os_duplicados_antigos_para_o_administrador(self):
        db.preparar_banco(self.caminho)
        app = create_app(pasta_dados=self.pasta)
        with app.app_context():
            self.assertEqual(db.contar_grupos_duplicados(), 1)
            self.assertEqual(len(db.listar_grupos_duplicados()[0]), 2)

    def test_migrar_duas_vezes_e_inofensivo(self):
        db.preparar_banco(self.caminho)
        db.preparar_banco(self.caminho)
        self.assertEqual(self.consultar("SELECT COUNT(*) FROM pacientes")[0][0], 3)
        self.assertEqual(len(list((Path(self.pasta) / "backups").glob("antes-da-migracao-v4-*.db"))), 1)


if __name__ == "__main__":
    unittest.main()
