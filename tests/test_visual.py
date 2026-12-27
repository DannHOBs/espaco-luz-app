"""Testes do novo visual: painel, agenda, pacientes, ficha com abas e segurança da marcação."""
import re
import shutil
import subprocess
import unittest
from datetime import date, timedelta
from pathlib import Path

from app import db
from tests.test_app import BaseTeste, SENHA, cadastro  # noqa: F401  (BaseTeste já cria os usuários de teste)

RAIZ = Path(__file__).resolve().parent.parent
HOJE = date.today().isoformat()
AMANHA = (date.today() + timedelta(days=1)).isoformat()
ONTEM = (date.today() - timedelta(days=1)).isoformat()
EM_10_DIAS = (date.today() + timedelta(days=10)).isoformat()


class BaseVisual(BaseTeste):
    def setUp(self):
        super().setUp()
        with self.app.app_context():
            db.inserir_paciente("Segundo Paciente", 5, "Avaliação")

    def agendamento(self, data, hora, status="agendado", prof=None, pid=1, tipo="ABA"):
        prof_id = self.uid(prof) if prof else None
        with self.app.app_context():
            db.criar_agendamento(pid, data, hora, tipo, prof_id)
            aid = db.conexao().execute("SELECT MAX(id) FROM agendamentos").fetchone()[0]
            if status != "agendado":
                conn = db.conexao()
                with conn:
                    conn.execute("UPDATE agendamentos SET status = ? WHERE id = ?", (status, aid))
        return aid

    def indicadores(self, html):
        """[atendimentos hoje, realizados, pendentes hoje, pacientes]"""
        return [int(v) for v in re.findall(r'<span class="valor">(\d+)</span>', html)]


# ======================================================================
class TestePainelInicial(BaseVisual):
    def cenario(self):
        self.agendamento(HOJE, "09:00", prof="psi", pid=1)
        self.agendamento(HOJE, "10:00", prof="fono", pid=2)
        self.agendamento(HOJE, "11:00", status="realizado", prof="psi", pid=2)
        self.agendamento(HOJE, "12:00", status="cancelado", prof="psi", pid=1)
        self.agendamento(AMANHA, "09:00", prof="psi", pid=1)
        self.agendamento(ONTEM, "08:00", prof="psi", pid=2)   # passou e ficou sem baixa

    def test_indicadores_da_clinica_para_administrador_e_recepcao(self):
        self.cenario()
        for login in ("admin", "recep"):
            html = self.html(self.logar(login), "/")
            # hoje = 2 agendados + 1 realizado (cancelado não conta); pacientes = 2
            self.assertEqual(self.indicadores(html), [3, 1, 2, 2], login)

    def test_profissional_ve_so_os_proprios_atendimentos(self):
        self.cenario()
        html = self.html(self.logar("psi"), "/")
        self.assertEqual(self.indicadores(html), [2, 1, 1, 2])   # pacientes cadastrados continua da clínica
        self.assertIn("mostrando só os seus atendimentos", html)
        html_fono = self.html(self.logar("fono"), "/")
        self.assertEqual(self.indicadores(html_fono), [1, 0, 1, 2])

    def test_atendimento_cancelado_nao_aparece_na_lista_de_hoje(self):
        self.cenario()
        html = self.html(self.logar("admin"), "/")
        self.assertNotIn("12:00", html)
        self.assertIn("09:00", html)
        self.assertIn("10:00", html)

    def test_aviso_de_atendimentos_sem_baixa(self):
        self.cenario()
        html = self.html(self.logar("admin"), "/")
        self.assertIn("1 atendimento de dias anteriores sem baixa", html)
        self.agendamento(ONTEM, "09:00", pid=1)
        self.assertIn("2 atendimentos de dias anteriores sem baixa", self.html(self.logar("admin"), "/"))

    def test_sem_pendencias_nao_mostra_o_aviso(self):
        self.agendamento(HOJE, "09:00", pid=1)
        self.assertNotIn("sem baixa", self.html(self.logar("admin"), "/"))

    def test_proximos_dias(self):
        self.agendamento(AMANHA, "14:00", pid=1)
        html = self.html(self.logar("admin"), "/")
        self.assertIn("14:00", html)
        self.assertNotIn("Nada agendado para os próximos dias", html)
        self.assertIn("Nada agendado para os próximos dias", self.html(self.logar("recep"), "/").replace("14:00", "") if False else
                      self.html(self._app_vazio(), "/"))

    def _app_vazio(self):
        # novo cliente na mesma instalação, depois de remover os atendimentos
        with self.app.app_context():
            conn = db.conexao()
            with conn:
                conn.execute("DELETE FROM agendamentos")
        return self.logar("admin")

    def test_painel_sem_nenhum_atendimento(self):
        html = self.html(self.logar("admin"), "/")
        self.assertEqual(self.indicadores(html), [0, 0, 0, 2])
        self.assertIn("Nenhum atendimento para hoje", html)

    def test_painel_nao_mostra_conteudo_clinico_para_ninguem(self):
        self.agendamento(HOJE, "09:00", prof="fono", pid=1)
        self.relatorio(self.logar("fono"), objetivos="CONTEUDO-CLINICO-SECRETO")
        for login in ("admin", "psi", "fono", "neuro", "recep"):
            self.assertNotIn("CONTEUDO-CLINICO-SECRETO", self.html(self.logar(login), "/"), login)

    def test_atalhos_por_perfil(self):
        self.assertIn("Registrar evolução", self.html(self.logar("fono"), "/"))
        for login in ("admin", "recep"):
            html = self.html(self.logar(login), "/")
            self.assertNotIn("Registrar evolução", html)
            self.assertIn("Cadastrar paciente", html)
            self.assertIn("Agendar atendimento", html)

    def test_saudacao_usa_o_primeiro_nome(self):
        self.assertIn("Olá, Fono", self.html(self.logar("fono"), "/"))

    def test_painel_com_atendimentos_abre_para_todos_os_perfis(self):
        """Regressão: a linha de atendimento usa o usuário logado e já quebrou a tela por isso."""
        self.cenario()
        for login in ("admin", "psi", "fono", "neuro", "recep"):
            self.assertEqual(self.logar(login).get("/").status_code, 200, login)

    def test_botoes_de_acao_do_painel_por_perfil(self):
        self.agendamento(HOJE, "09:00", prof="fono", pid=1)
        html = self.html(self.logar("fono"), "/")
        self.assertIn("Registrar evolução", html)
        self.assertIn('data-confirmar="Cancelar o atendimento de Paciente Teste', html)
        self.assertNotIn('class="botao pequeno" href="/relatorio/novo', self.html(self.logar("recep"), "/"))

    def test_data_por_extenso_em_portugues(self):
        html = self.html(self.logar("admin"), "/")
        hoje = date.today()
        meses = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
                 "setembro", "outubro", "novembro", "dezembro")
        self.assertIn("%d de %s de %d" % (hoje.day, meses[hoje.month - 1], hoje.year), html)


# ======================================================================
class TesteAgendaTela(BaseVisual):
    def setUp(self):
        super().setUp()
        self.agendamento(HOJE, "09:00", prof="psi", pid=1)
        self.agendamento(AMANHA, "10:00", prof="fono", pid=2)
        self.agendamento(EM_10_DIAS, "11:00", prof="psi", pid=1)
        self.c = self.logar("recep")

    def horas(self, html):
        return re.findall(r'<div class="hora">(?:<small>[^<]*</small>)?<strong>(\d\d:\d\d)</strong>', html)

    def test_filtro_de_periodo(self):
        self.assertEqual(self.horas(self.html(self.c, "/agenda?vista=lista")), ["09:00", "10:00", "11:00"])
        self.assertEqual(self.horas(self.html(self.c, "/agenda?vista=lista&periodo=semana")), ["09:00", "10:00"])
        self.assertEqual(self.horas(self.html(self.c, "/agenda?vista=lista&periodo=hoje")), ["09:00"])

    def test_periodo_invalido_vira_todos(self):
        self.assertEqual(self.horas(self.html(self.c, "/agenda?vista=lista&periodo=banana")), ["09:00", "10:00", "11:00"])

    def test_filtro_por_profissional(self):
        fono = self.uid("fono")
        self.assertEqual(self.horas(self.html(self.c, "/agenda?vista=lista&prof=%d" % fono)), ["10:00"])
        self.assertEqual(self.horas(self.html(self.c, "/agenda?vista=lista&prof=%d&periodo=hoje" % fono)), [])
        self.assertIn("Nenhum atendimento hoje", self.html(self.c, "/agenda?vista=lista&prof=%d&periodo=hoje" % fono))

    def test_atendimentos_atrasados_aparecem_e_somem_depois_da_baixa(self):
        aid = self.agendamento(ONTEM, "08:00", prof="psi", pid=2)
        html = self.html(self.c, "/agenda?vista=lista")
        self.assertIn("Sem baixa (dias anteriores)", html)
        self.assertIn("08:00", html)
        self.assertIn("Sem baixa", self.html(self.c, "/agenda?vista=lista&periodo=hoje"))   # aparece em qualquer período
        self.post("/agenda/%d/status" % aid, {"status": "realizado"}, cliente=self.c)
        self.assertNotIn("Sem baixa (dias anteriores)", self.html(self.c, "/agenda?vista=lista"))

    def test_sem_atrasados_nao_mostra_a_secao(self):
        self.assertNotIn("Sem baixa (dias anteriores)", self.html(self.c, "/agenda?vista=lista"))

    def test_novo_agendamento_abre_automaticamente_com_paciente_escolhido(self):
        html = self.html(self.c, "/agenda?pid=2")
        self.assertRegex(html, r'<dialog id="dlg-agendar"[^>]*data-abrir')
        self.assertRegex(html, r'<option value="2" selected>')
        html = self.html(self.c, "/agenda?novo=1")
        self.assertRegex(html, r'<dialog id="dlg-agendar"[^>]*data-abrir')

    def test_janela_nao_abre_sozinha_na_visita_normal_nem_com_paciente_invalido(self):
        self.assertNotRegex(self.html(self.c, "/agenda?vista=lista"), r'<dialog id="dlg-agendar"[^>]*data-abrir')
        self.assertNotRegex(self.html(self.c, "/agenda?pid=999"), r'<dialog id="dlg-agendar"[^>]*data-abrir')

    def test_botao_de_cancelar_pede_confirmacao_com_nome_data_e_hora(self):
        html = self.html(self.c, "/agenda?vista=lista")
        self.assertIn("data-confirmar=\"Cancelar o atendimento de Paciente Teste em", html)
        self.assertIn("às 09:00?", html)

    def test_profissional_vem_marcado_na_janela_de_novo_agendamento(self):
        html = self.html(self.logar("fono"), "/agenda?vista=lista")
        self.assertRegex(html, r'<option value="%d" selected>Fono Teste' % self.uid("fono"))

    def test_agenda_abre_para_todos_os_perfis_com_atendimentos(self):
        for login in ("admin", "psi", "fono", "neuro", "recep"):
            self.assertEqual(self.logar(login).get("/agenda").status_code, 200, login)


# ======================================================================
class TestePacientesTela(BaseVisual):
    def test_busca_filtro_e_contagem_estao_na_pagina(self):
        html = self.html(self.logar("recep"), "/pacientes")
        self.assertIn('id="busca-pacientes"', html)
        self.assertIn('data-filtro-busca="tabela-pacientes"', html)
        self.assertIn('data-filtro-servico="tabela-pacientes"', html)
        self.assertIn("2 pacientes", html)
        self.assertIn('data-nome="Paciente Teste"', html)
        self.assertIn('data-servico="ABA"', html)

    def test_contagem_no_singular(self):
        with self.app.app_context():
            conn = db.conexao()
            with conn:
                conn.execute("DELETE FROM pacientes WHERE id = 2")
        self.assertIn("1 paciente<", self.html(self.logar("recep"), "/pacientes"))

    def test_estado_vazio(self):
        with self.app.app_context():
            conn = db.conexao()
            with conn:
                conn.execute("DELETE FROM pacientes")
        html = self.html(self.logar("recep"), "/pacientes")
        self.assertIn("Nenhum paciente cadastrado ainda", html)

    def test_novo_paciente_e_uma_pagina_propria(self):
        c = self.logar("recep")
        self.assertIn('href="/paciente/novo"', self.html(c, "/pacientes"))
        html = self.html(c, "/paciente/novo")
        self.assertIn('action="/novo"', html)
        self.assertIn('name="data_nascimento"', html)
        self.assertNotIn('<dialog id="dlg-paciente"', self.html(c, "/pacientes"))

    def test_cadastro_leva_para_a_ficha_do_novo_paciente(self):
        r = self.post("/novo", cadastro("Nova Pessoa", 7), cliente=self.logar("recep"))
        self.assertRegex(r.headers["Location"], r"^/paciente/\d+\?.*msg=paciente_criado")

    def test_nomes_com_acento_ficam_inteiros_no_atributo_de_busca(self):
        self.post("/novo", cadastro("João D'Ávila", 7), cliente=self.logar("recep"))
        html = self.html(self.logar("recep"), "/pacientes")
        self.assertIn('data-nome="João D&#39;Ávila"', html)


# ======================================================================
class TesteFichaComAbas(BaseVisual):
    def setUp(self):
        super().setUp()
        self.agendamento(AMANHA, "09:00", prof="fono", pid=1)
        self.agendamento(AMANHA, "10:00", pid=2)
        self.relatorio(self.logar("fono"), objetivos="RELATORIO-ABA-TESTE")

    def test_aba_dados_e_a_padrao(self):
        html = self.html(self.logar("fono"), "/paciente/1")
        self.assertIn("Cadastrado em", html)
        self.assertNotIn("RELATORIO-ABA-TESTE", html)
        self.assertRegex(html, r'class="aba ativa"[^>]*aria-selected="true"[^>]*>Dados<')

    def test_aba_atendimentos_lista_so_os_do_paciente(self):
        html = self.html(self.logar("recep"), "/paciente/1?aba=atendimentos")
        self.assertIn("09:00", html)
        self.assertNotIn("10:00", html)
        self.assertIn("Fono Teste", html)
        self.assertIn("Agendado", html)

    def test_aba_atendimentos_vazia(self):
        html = self.html(self.logar("recep"), "/paciente/2?aba=atendimentos")
        self.assertIn("10:00", html)
        with self.app.app_context():
            conn = db.conexao()
            with conn:
                conn.execute("DELETE FROM agendamentos WHERE paciente_id = 2")
        self.assertIn("Nenhum atendimento agendado para este paciente", self.html(self.logar("recep"), "/paciente/2?aba=atendimentos"))

    def test_aba_relatorios_para_quem_pode_ler(self):
        for login in ("fono", "psi", "admin"):
            self.assertIn("RELATORIO-ABA-TESTE", self.html(self.logar(login), "/paciente/1?aba=evolucoes"), login)

    def test_recepcao_nao_tem_a_aba_nem_acessa_pelo_endereco(self):
        c = self.logar("recep")
        html = self.html(c, "/paciente/1?aba=evolucoes")
        self.assertNotIn("RELATORIO-ABA-TESTE", html)
        self.assertNotIn("Relatórios de sessão", html)
        self.assertRegex(html, r'class="aba ativa"[^>]*aria-selected="true"[^>]*>Dados<')

    def test_aba_invalida_vira_dados(self):
        html = self.html(self.logar("fono"), "/paciente/1?aba=qualquer")
        self.assertRegex(html, r'class="aba ativa"[^>]*aria-selected="true"[^>]*>Dados<')

    def test_botoes_do_cabecalho_da_ficha(self):
        html = self.html(self.logar("fono"), "/paciente/1")
        self.assertIn("/agenda?pid=1", html)
        self.assertIn("Nova evolução", html)
        html = self.html(self.logar("recep"), "/paciente/1")
        self.assertIn("/agenda?pid=1", html)
        self.assertNotIn("Nova evolução", html)

    def test_salvar_relatorio_leva_para_a_aba_de_relatorios(self):
        r = self.relatorio(self.logar("fono"), objetivos="OUTRO-RELATORIO")
        self.assertIn("aba=evolucoes", r.headers["Location"])
        self.assertIn("msg=ok", r.headers["Location"])

    def test_abrir_relatorios_fica_registrado_e_abrir_dados_nao(self):
        c = self.logar("fono")
        c.get("/paciente/1")
        with self.app.app_context():
            antes = str(db.listar_acessos())
        self.assertNotIn("relatorios_abertos", antes)
        c.get("/paciente/1?aba=evolucoes")
        with self.app.app_context():
            depois = str(db.listar_acessos())
        self.assertIn("relatorios_abertos", depois)
        self.assertNotIn("RELATORIO-ABA-TESTE", depois)

    def test_restricao_continua_valendo_dentro_da_aba(self):
        self.relatorio(self.logar("psi"), objetivos="SEGREDO-DA-PSICOLOGIA")
        html = self.html(self.logar("fono"), "/paciente/1?aba=evolucoes")
        self.assertNotIn("SEGREDO-DA-PSICOLOGIA", html)
        self.assertIn("Restrito", html)
        self.assertIn("RELATORIO-ABA-TESTE", html)


# ======================================================================
class TesteMenuLateral(BaseVisual):
    def test_grupo_de_administracao_so_para_administrador(self):
        self.assertIn("Administração", self.html(self.logar("admin"), "/"))
        for login in ("psi", "recep"):
            html = self.html(self.logar(login), "/")
            self.assertNotIn("Administração", html)
            self.assertNotIn("/admin/", html)

    def test_item_ativo_acompanha_a_pagina(self):
        c = self.logar("admin")
        casos = {"/": "Hoje", "/agenda": "Agenda", "/pacientes": "Pacientes",
                 "/paciente/1": "Pacientes", "/admin/usuarios": "Usuários",
                 "/admin/especialidades": "Especialidades", "/admin/acessos": "Acessos"}
        for url, nome in casos.items():
            html = self.html(c, url)
            ativos = re.findall(r'class="item ativo"[^>]*>.*?<span class="rotulo">([^<]*)</span>', html, re.S)
            self.assertEqual(ativos, [nome], url)

    def test_topo_mostra_nome_perfil_e_especialidade(self):
        html = self.html(self.logar("psi"), "/")
        self.assertIn("Psi Teste", html)
        self.assertIn("Profissional · Psicólogo", html)
        self.assertIn("/minha-senha", html)
        self.assertIn("/sair", html)

    def test_botao_de_recolher_existe_e_comeca_expandido(self):
        html = self.html(self.logar("admin"), "/")
        self.assertRegex(html, r'data-recolher aria-expanded="true"')


# ======================================================================
class TesteMarcacaoSegura(BaseVisual):
    """A política de segurança (CSP) bloqueia estilos e scripts embutidos em silêncio.
    Se algum aparecer nas telas, a interface quebra sem mensagem: por isso conferimos aqui."""

    PAGINAS = ["/", "/agenda", "/agenda?vista=dia", "/agenda?vista=lista", "/agenda?vista=lista&periodo=hoje",
               "/agenda?pid=1", "/agenda?vista=semana&filtrado=1&status=agendado&status=faltou&profs=0&q=a",
               "/pacientes", "/paciente/novo", "/paciente/1/editar", "/paciente/1/termo", "/pacientes?arquivados=1", "/relatorio/1/editar",
               "/paciente/1", "/paciente/1?aba=atendimentos", "/paciente/1?aba=evolucoes",
               "/minha-senha", "/relatorio/novo?pid=1", "/admin/usuarios", "/admin/usuarios/2",
               "/admin/especialidades", "/admin/acessos", "/admin/convenios", "/admin/termo", "/admin/duplicados"]

    def setUp(self):
        super().setUp()
        self.agendamento(HOJE, "09:00", prof="fono", pid=1)
        self.agendamento(ONTEM, "08:00", prof="fono", pid=2)
        self.agendamento(HOJE, "09:00", prof="psi", pid=2)            # dois no mesmo horário: lado a lado
        self.relatorio(self.logar("fono"), objetivos="Texto <b>com</b> html & aspas \"duplas\"")

    def paginas_renderizadas(self):
        saida = []
        for login in ("admin", "fono", "recep"):
            c = self.logar(login)
            for url in self.PAGINAS:
                r = c.get(url)
                if r.status_code == 200:
                    saida.append((login, url, r.get_data(as_text=True)))
        saida.append(("anonimo", "/login", self.c.get("/login").get_data(as_text=True)))
        return saida

    def test_alguma_pagina_foi_testada(self):
        paginas = self.paginas_renderizadas()
        self.assertGreater(len(paginas), 30)

    def test_sem_estilo_nem_script_embutido(self):
        for login, url, html in self.paginas_renderizadas():
            ctx = "%s %s" % (login, url)
            self.assertNotRegex(html, r'\sstyle\s*=', ctx)
            self.assertNotRegex(html, r'\son[a-z]+\s*=', ctx)
            self.assertNotIn("javascript:", html.lower(), ctx)
            self.assertNotIn("<style", html.lower(), ctx)
            for script in re.findall(r"<script\b[^>]*>", html):
                self.assertIn("src=", script, ctx)

    def test_nada_vem_da_internet(self):
        for login, url, html in self.paginas_renderizadas():
            self.assertNotRegex(html, r'(?:src|href|action)\s*=\s*"https?://', "%s %s" % (login, url))
            self.assertNotIn("fonts.googleapis", html)

    def test_css_e_js_sao_locais_e_sem_importacoes_externas(self):
        css = self.c.get("/static/estilo.css")
        js = self.c.get("/static/app.js")
        self.assertEqual((css.status_code, js.status_code), (200, 200))
        texto_css = css.get_data(as_text=True)
        self.assertNotIn("@import", texto_css)
        self.assertNotRegex(texto_css, r"url\(\s*['\"]?https?:")
        self.assertNotRegex(js.get_data(as_text=True), r"https?://")
        css.close()
        js.close()

    def test_nenhum_link_abre_fora_da_janela_do_programa(self):
        """Link com target=_blank vai para o navegador do Windows, que o programa recusa ("Acesso permitido apenas pela janela")."""
        for login, url, html in self.paginas_renderizadas():
            self.assertNotIn("_blank", html, "%s %s" % (login, url))

    def test_estrutura_basica_de_acessibilidade(self):
        for login, url, html in self.paginas_renderizadas():
            ctx = "%s %s" % (login, url)
            self.assertIn('<html lang="pt-BR">', html, ctx)
            self.assertRegex(html, r"<title>[^<]+</title>", ctx)
            if url.endswith("/termo") and "/paciente/" in url:   # página de impressão: folha avulsa, sem menu
                self.assertIn('<article class="folha-termo">', html, ctx)
            else:
                self.assertRegex(html, r'<main\b[^>]*\sid="principal"', ctx)
            self.assertEqual(len(re.findall(r"<h1\b", html)), 1, ctx)

    def test_campos_de_formulario_tem_rotulo(self):
        for login, url, html in self.paginas_renderizadas():
            rotulos = set(re.findall(r'<label[^>]*\sfor="([^"]+)"', html))
            for tag in re.findall(r"<(?:input|select|textarea)\b[^>]*>", html):
                if re.search(r'type="(hidden|checkbox)"', tag):
                    continue
                m = re.search(r'\sid="([^"]+)"', tag)
                self.assertIsNotNone(m, "campo sem id em %s %s: %s" % (login, url, tag))
                self.assertIn(m.group(1), rotulos, "campo sem rótulo em %s %s: %s" % (login, url, tag))

    def test_todo_icone_usado_existe_no_conjunto_de_icones(self):
        for login, url, html in self.paginas_renderizadas():
            if 'class="sprite"' not in html:
                continue
            definidos = set(re.findall(r'<symbol id="([^"]+)"', html))
            usados = set(re.findall(r'<use href="#([^"]+)"', html))
            self.assertTrue(usados <= definidos, "%s %s: %s" % (login, url, usados - definidos))

    def test_nao_ha_ids_repetidos_na_mesma_pagina(self):
        for login, url, html in self.paginas_renderizadas():
            ids = re.findall(r'\sid="([^"]+)"', html)
            repetidos = {i for i in ids if ids.count(i) > 1}
            self.assertFalse(repetidos, "%s %s: %s" % (login, url, repetidos))

    def test_texto_do_usuario_e_escapado_nas_telas(self):
        with self.app.app_context():
            db.inserir_paciente('<img src=x onerror=alert(1)>', 5, "ABA")
        c = self.logar("recep")
        for url in ("/pacientes", "/agenda", "/"):
            self.assertNotIn("<img src=x", self.html(c, url), url)
        html = self.html(self.logar("fono"), "/paciente/1?aba=evolucoes")
        self.assertNotIn("<b>com</b>", html)
        self.assertIn("&lt;b&gt;com&lt;/b&gt;", html)

    def test_cabecalho_de_seguranca_continua_bloqueando_estilo_embutido(self):
        csp = self.c.get("/login").headers["Content-Security-Policy"]
        self.assertIn("style-src 'self'", csp)
        self.assertNotIn("unsafe-inline", csp)
        self.assertNotIn("unsafe-eval", csp)


# ======================================================================
@unittest.skipUnless(shutil.which("node"), "Node.js não instalado neste computador")
class TesteJavaScript(unittest.TestCase):
    def test_logica_do_javascript(self):
        r = subprocess.run(["node", str(RAIZ / "tests" / "js_test.js")], capture_output=True,
                           text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("testes de JavaScript passaram", r.stdout)


if __name__ == "__main__":
    unittest.main()
