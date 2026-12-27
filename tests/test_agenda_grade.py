"""Testes da agenda em grade (semana e dia), mini calendário, filtros e janelas de atendimento."""
import html as htmllib
import re
from datetime import date, timedelta
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

from app import db
from tests.test_visual import AMANHA, BaseVisual, HOJE, ONTEM

CSS = (Path(__file__).resolve().parent.parent / "app" / "static" / "estilo.css").read_text(encoding="utf-8")
SEMANA = date(2030, 7, 17)          # quarta-feira; a semana vai de domingo 14 a sábado 20/07/2030
REF = SEMANA.isoformat()
REGEX_EVENTO = re.compile(r'<button type="button" class="evento ([^"]*)"\s+data-abrir-dialogo="dlg-ev-(\d+)"\s+title="([^"]*)"')


class BaseGrade(BaseVisual):
    def ag(self, data, hora, dur=60, status="agendado", prof=None, pid=1, tipo="ABA"):
        prof_id = self.uid(prof) if prof else None
        with self.app.app_context():
            db.criar_agendamento(pid, data, hora, tipo, prof_id, dur)
            aid = db.conexao().execute("SELECT MAX(id) FROM agendamentos").fetchone()[0]
            if status != "agendado":
                conn = db.conexao()
                with conn:
                    conn.execute("UPDATE agendamentos SET status = ? WHERE id = ?", (status, aid))
        return aid

    def pagina(self, cliente, consulta="", ref=REF, vista="semana"):
        extra = ("&" + consulta) if consulta else ""
        return self.html(cliente, "/agenda?vista=%s&ref=%s%s" % (vista, ref, extra))

    def eventos(self, html):
        return [{"id": int(i), "classes": c.split(), "titulo": htmllib.unescape(t)}
                for c, i, t in REGEX_EVENTO.findall(html)]

    def ids(self, html):
        return sorted(e["id"] for e in self.eventos(html))

    def consulta_do_link(self, href):
        return parse_qs(urlparse(htmllib.unescape(href)).query)


class TesteGradeDaSemana(BaseGrade):
    def setUp(self):
        super().setUp()
        self.c = self.logar("recep")

    def test_a_semana_em_grade_e_a_tela_padrao(self):
        self.assertIn('class="grade grade-semana"', self.html(self.c, "/agenda"))
        self.assertIn('class="grade grade-semana"', self.html(self.c, "/agenda?vista=banana"))

    def test_colunas_comecam_no_domingo(self):
        html = self.pagina(self.c)
        cabecalho = html.split('<div class="grade-corpo">')[0]
        dias = re.findall(r"<span>(\w+)</span>\s*<strong>(\d+)</strong>", cabecalho)
        self.assertEqual(dias, [("Dom", "14"), ("Seg", "15"), ("Ter", "16"), ("Qua", "17"),
                                ("Qui", "18"), ("Sex", "19"), ("Sáb", "20")])

    def test_titulo_e_setas_de_navegacao(self):
        html = self.pagina(self.c)
        self.assertRegex(html, r"<h1>Julho 2030</h1>")
        setas = {rotulo: self.consulta_do_link(href) for href, rotulo in
                 re.findall(r'<a class="seta" href="([^"]*)" aria-label="([^"]*)"', html)}
        self.assertEqual(setas["Semana anterior"]["ref"], ["2030-07-10"])
        self.assertEqual(setas["Próxima semana"]["ref"], ["2030-07-24"])
        self.assertEqual(setas["Mês anterior"]["ref"], ["2030-06-01"])
        self.assertEqual(setas["Próximo mês"]["ref"], ["2030-08-01"])
        hoje = re.search(r'<a class="botao secundario" href="([^"]*)">Hoje</a>', html).group(1)
        self.assertEqual(self.consulta_do_link(hoje)["ref"], [HOJE])

    def test_seletor_dia_semana_lista(self):
        html = self.pagina(self.c)
        links = re.findall(r'<a class="filtro( ativo)?" aria-current="[a-z]+" href="([^"]*)">(\w+)</a>', html)
        nomes = [n for _, _, n in links]
        self.assertEqual(nomes, ["Dia", "Semana", "Lista"])
        self.assertEqual([a for a, _, _ in links], ["", " ativo", ""])
        consultas = {n: self.consulta_do_link(h) for _, h, n in links}
        self.assertEqual(consultas["Dia"], {"vista": ["dia"], "ref": [REF]})
        self.assertEqual(consultas["Lista"], {"vista": ["lista"]})

    def test_posicao_e_tamanho_dos_blocos(self):
        a = self.ag("2030-07-16", "08:00", 60, prof="psi")
        b = self.ag("2030-07-16", "09:30", 45, status="realizado", prof="fono", pid=2)
        eventos = {e["id"]: e for e in self.eventos(self.pagina(self.c))}
        self.assertEqual(eventos[a]["classes"], ["agendado", "i24", "d12", "l0n1"])
        self.assertEqual(eventos[b]["classes"], ["realizado", "i42", "d9", "l0n1"])
        self.assertIn("Paciente Teste · 08h00-09h00", eventos[a]["titulo"])
        self.assertIn("Segundo Paciente · 09h30-10h15", eventos[b]["titulo"])

    def test_atendimentos_no_mesmo_horario_ficam_lado_a_lado(self):
        a = self.ag("2030-07-16", "09:00", 60, prof="psi")
        b = self.ag("2030-07-16", "09:00", 60, prof="fono", pid=2)
        c = self.ag("2030-07-16", "09:30", 60, prof="neuro")
        e = {x["id"]: x["classes"] for x in self.eventos(self.pagina(self.c))}
        self.assertIn("l0n3", e[a])
        self.assertIn("l1n3", e[b])
        self.assertIn("l2n3", e[c])

    def test_cada_situacao_tem_a_sua_classe(self):
        ids = {s: self.ag("2030-07-1%d" % (5 + i), "10:00", status=s)
               for i, s in enumerate(("agendado", "realizado", "faltou", "cancelado"))}
        eventos = {e["id"]: e["classes"] for e in self.eventos(self.pagina(self.c))}
        for status, aid in ids.items():
            self.assertEqual(eventos[aid][0], status)

    def test_so_aparecem_os_dias_da_semana_mostrada(self):
        fora_antes = self.ag("2030-07-13", "10:00")
        primeiro = self.ag("2030-07-14", "10:00")
        ultimo = self.ag("2030-07-20", "10:00", pid=2)
        fora_depois = self.ag("2030-07-21", "10:00")
        self.assertEqual(self.ids(self.pagina(self.c)), sorted([primeiro, ultimo]))
        self.assertEqual(self.ids(self.pagina(self.c, ref="2030-07-21")), [fora_depois])
        self.assertEqual(self.ids(self.pagina(self.c, ref="2030-07-13")), [fora_antes])

    def test_qualquer_dia_da_mesma_semana_mostra_a_mesma_grade(self):
        aid = self.ag("2030-07-18", "10:00")
        for dia in range(14, 21):
            self.assertEqual(self.ids(self.pagina(self.c, ref="2030-07-%d" % dia)), [aid], dia)

    def test_semana_sem_atendimentos(self):
        self.assertIn("Nenhum atendimento nesta semana", self.pagina(self.c))
        self.assertIn("Nenhum atendimento neste dia", self.pagina(self.c, vista="dia"))

    def test_data_invalida_na_URL_vira_hoje(self):
        html = self.html(self.c, "/agenda?ref=abc")
        from app import calendario            # vale também na semana que cruza dois meses ("Dez 2026 – Jan 2027")
        esperado = calendario.titulo_periodo(calendario.dias_da_semana(date.today()))
        self.assertEqual(re.search(r"<h1>([^<]+)</h1>", html).group(1), esperado)

    def test_semana_que_cruza_o_mes_mostra_os_dois(self):
        self.assertRegex(self.pagina(self.c, ref="2025-10-29"), r"<h1>Out – Nov 2025</h1>")


class TesteGradeDoDia(BaseGrade):
    def setUp(self):
        super().setUp()
        self.c = self.logar("recep")

    def test_mostra_so_o_dia_escolhido(self):
        a = self.ag("2030-07-16", "10:00")
        self.ag("2030-07-17", "10:00", pid=2)
        html = self.pagina(self.c, ref="2030-07-16", vista="dia")
        self.assertIn('class="grade grade-dia"', html)
        self.assertEqual(self.ids(html), [a])
        self.assertRegex(html, r"<h1>Terça-feira, 16 de julho de 2030</h1>")

    def test_setas_andam_um_dia(self):
        html = self.pagina(self.c, ref="2030-07-16", vista="dia")
        setas = {r: self.consulta_do_link(h) for h, r in re.findall(r'<a class="seta" href="([^"]*)" aria-label="([^"]*)"', html)}
        self.assertEqual(setas["Dia anterior"]["ref"], ["2030-07-15"])
        self.assertEqual(setas["Próximo dia"]["ref"], ["2030-07-17"])

    def test_clicar_no_dia_do_cabecalho_abre_a_vista_do_dia(self):
        html = self.pagina(self.c)
        link = re.search(r'<a class="dia-cab"[^>]*href="([^"]*)"[^>]*>\s*<span>Ter</span>', html).group(1)
        self.assertEqual(self.consulta_do_link(link), {"vista": ["dia"], "ref": ["2030-07-16"]})

    def test_um_unico_dia_na_grade(self):
        html = self.pagina(self.c, vista="dia")
        self.assertEqual(html.count('class="coluna-dia'), 1)
        semana = self.pagina(self.c)
        self.assertEqual(semana.count('class="coluna-dia'), 7)


class TesteLinhaDeAgora(BaseGrade):
    def setUp(self):
        super().setUp()
        self.c = self.logar("recep")

    def test_linha_na_coluna_de_hoje_na_posicao_certa(self):
        with mock.patch("app.rotas.agora_em_minutos", return_value=10 * 60):
            html = self.html(self.c, "/agenda?ref=%s" % HOJE)
        self.assertIn('class="linha-agora i48" data-linha-agora', html)      # (600 - 360) / 5 = 48
        self.assertRegex(html, r'class="dia-cab hoje"')

    def test_sem_linha_fora_do_horario_da_grade(self):
        for minutos in (5 * 60, 22 * 60, 23 * 60 + 59):
            with mock.patch("app.rotas.agora_em_minutos", return_value=minutos):
                self.assertNotIn("linha-agora", self.html(self.c, "/agenda?ref=%s" % HOJE), minutos)

    def test_sem_linha_quando_hoje_nao_esta_na_tela(self):
        with mock.patch("app.rotas.agora_em_minutos", return_value=10 * 60):
            self.assertNotIn("linha-agora", self.pagina(self.c))

    def test_vista_do_dia_de_hoje_tambem_mostra(self):
        with mock.patch("app.rotas.agora_em_minutos", return_value=15 * 60 + 5):
            self.assertIn("linha-agora i109", self.html(self.c, "/agenda?vista=dia&ref=%s" % HOJE))


class TesteSemBaixaNaGrade(BaseGrade):
    def setUp(self):
        super().setUp()
        self.c = self.logar("recep")

    def test_atrasado_ganha_borda_e_aviso_com_link_para_a_lista(self):
        aid = self.ag(ONTEM, "09:00")
        html = self.pagina(self.c, ref=ONTEM)
        evento = [e for e in self.eventos(html) if e["id"] == aid][0]
        self.assertIn("atrasado", evento["classes"])
        self.assertIn("1 atendimento de dias anteriores sem baixa", html)
        self.assertIn("vista=lista", html)

    def test_atendimento_de_hoje_ou_do_futuro_nao_e_atrasado(self):
        self.ag(HOJE, "09:00")
        self.ag(AMANHA, "09:00", pid=2)
        for ref in (HOJE, AMANHA):
            self.assertTrue(all("atrasado" not in e["classes"] for e in self.eventos(self.pagina(self.c, ref=ref))))
        self.assertNotIn("sem baixa", self.pagina(self.c, ref=HOJE))

    def test_depois_da_baixa_some_a_marca(self):
        aid = self.ag(ONTEM, "09:00")
        self.post("/agenda/%d/status" % aid, {"status": "faltou"}, cliente=self.c)
        html = self.pagina(self.c, ref=ONTEM)
        self.assertNotIn("sem baixa", html)
        self.assertTrue(all("atrasado" not in e["classes"] for e in self.eventos(html)))

    def test_semanas_passadas_podem_ser_navegadas(self):
        aid = self.ag("2020-03-10", "10:00", status="realizado")
        self.assertEqual(self.ids(self.pagina(self.c, ref="2020-03-12")), [aid])


class TesteFiltrosDaGrade(BaseGrade):
    def setUp(self):
        super().setUp()
        self.c = self.logar("recep")
        with self.app.app_context():
            db.inserir_paciente("João Álvares", 8, "ABA")      # id 3
        self.a = self.ag("2030-07-15", "08:00", status="agendado", prof="psi", pid=1)
        self.r = self.ag("2030-07-15", "10:00", status="realizado", prof="psi", pid=2)
        self.f = self.ag("2030-07-16", "08:00", status="faltou", prof="fono", pid=1)
        self.x = self.ag("2030-07-16", "10:00", status="cancelado", prof=None, pid=3)

    def test_sem_filtro_aparecem_todas_as_situacoes(self):
        self.assertEqual(self.ids(self.pagina(self.c)), sorted([self.a, self.r, self.f, self.x]))

    def test_filtro_por_situacao(self):
        self.assertEqual(self.ids(self.pagina(self.c, "filtrado=1&status=agendado")), [self.a])
        self.assertEqual(self.ids(self.pagina(self.c, "filtrado=1&status=realizado&status=faltou")), sorted([self.r, self.f]))
        self.assertEqual(self.ids(self.pagina(self.c, "filtrado=1&status=cancelado")), [self.x])

    def test_filtro_vazio_ou_invalido_mostra_tudo(self):
        todos = sorted([self.a, self.r, self.f, self.x])
        self.assertEqual(self.ids(self.pagina(self.c, "filtrado=1")), todos)
        self.assertEqual(self.ids(self.pagina(self.c, "filtrado=1&status=banana&status=")), todos)
        self.assertEqual(self.ids(self.pagina(self.c, "status=agendado")), todos)   # sem "filtrado" é ignorado

    def test_filtro_por_profissional(self):
        psi, fono = self.uid("psi"), self.uid("fono")
        self.assertEqual(self.ids(self.pagina(self.c, "profs=%d" % psi)), sorted([self.a, self.r]))
        self.assertEqual(self.ids(self.pagina(self.c, "profs=%d" % fono)), [self.f])
        self.assertEqual(self.ids(self.pagina(self.c, "profs=0")), [self.x])            # sem profissional
        self.assertEqual(self.ids(self.pagina(self.c, "profs=%d&profs=0" % fono)), sorted([self.f, self.x]))
        self.assertEqual(self.ids(self.pagina(self.c, "profs=abc")), sorted([self.a, self.r, self.f, self.x]))

    def test_busca_por_paciente_sem_diferenciar_acento_nem_maiuscula(self):
        for termo in ("joao", "JOÃO", "alvares", "Álvares"):
            self.assertEqual(self.ids(self.pagina(self.c, "q=" + termo)), [self.x], termo)
        self.assertEqual(self.ids(self.pagina(self.c, "q=segundo")), [self.r])
        self.assertEqual(self.ids(self.pagina(self.c, "q=paciente")), sorted([self.a, self.r, self.f]))
        self.assertEqual(self.ids(self.pagina(self.c, "q=zzz")), [])

    def test_filtros_combinados(self):
        psi = self.uid("psi")
        self.assertEqual(self.ids(self.pagina(self.c, "filtrado=1&status=agendado&status=realizado&profs=%d&q=segundo" % psi)), [self.r])
        self.assertEqual(self.ids(self.pagina(self.c, "filtrado=1&status=faltou&profs=%d" % psi)), [])

    def test_filtros_se_mantem_nas_setas_e_nos_dias_do_mini_calendario(self):
        psi = self.uid("psi")
        html = self.pagina(self.c, "filtrado=1&status=agendado&profs=%d&q=Teste" % psi)
        links = [htmllib.unescape(h) for h in re.findall(r'<a class="(?:seta|mini-dia|dia-cab)[^"]*"[^>]*href="([^"]*)"', html)]
        self.assertGreater(len(links), 20)
        for link in links:
            q = parse_qs(urlparse(link).query)
            self.assertEqual(q["status"], ["agendado"], link)
            self.assertEqual(q["profs"], [str(psi)], link)
            self.assertEqual(q["q"], ["Teste"], link)
            self.assertEqual(q["filtrado"], ["1"], link)

    def test_caixas_refletem_o_filtro_escolhido(self):
        psi = self.uid("psi")
        html = self.pagina(self.c, "filtrado=1&status=agendado&status=faltou&profs=%d" % psi)
        marcadas = re.findall(r'<input type="checkbox" name="status" value="(\w+)" checked>', html)
        self.assertEqual(marcadas, ["agendado", "faltou"])
        self.assertRegex(html, r'name="profs" value="%d" checked' % psi)
        self.assertNotRegex(html, r'name="profs" value="%d" checked' % self.uid("fono"))
        self.assertNotRegex(html, r'name="profs" value="0" checked')

    def test_sem_filtro_todas_as_situacoes_vem_marcadas(self):
        html = self.pagina(self.c)
        self.assertEqual(re.findall(r'<input type="checkbox" name="status" value="(\w+)" checked>', html),
                         ["agendado", "realizado", "faltou", "cancelado"])

    def test_lista_de_profissionais_so_tem_ativos_e_a_opcao_sem_profissional(self):
        with self.app.app_context():
            conn = db.conexao()
            with conn:
                conn.execute("UPDATE usuarios SET ativo = 0 WHERE usuario = 'neuro'")
        html = self.pagina(self.c)
        lista = html.split('id="lista-profs"')[1].split("</div>")[0]
        self.assertIn("Psi Teste", lista)
        self.assertIn("Fono Teste", lista)
        self.assertNotIn("Neuro Teste", lista)
        self.assertNotIn("Recep Teste", lista)
        self.assertNotIn("Admin Teste", lista)
        self.assertIn("Sem profissional definido", lista)

    def test_formulario_de_filtros_envia_sozinho_e_tem_alternativa_sem_javascript(self):
        html = self.pagina(self.c)
        self.assertIn("data-auto-enviar", html)
        self.assertIn("<noscript>", html)
        self.assertIn('data-filtrar-lista="lista-profs"', html)

    def test_busca_mostra_botao_para_limpar(self):
        self.assertNotIn("Limpar busca", self.pagina(self.c))
        html = self.pagina(self.c, "q=joao")
        self.assertIn("Limpar busca", html)
        self.assertRegex(html, r'name="q" value="joao"')
        link = re.search(r'<a class="botao pequeno secundario" href="([^"]*)">Limpar busca', html).group(1)
        self.assertNotIn("q", self.consulta_do_link(link))


class TesteMiniCalendarioNaTela(BaseGrade):
    def setUp(self):
        super().setUp()
        self.c = self.logar("recep")

    def dias(self, html):
        """[(numero, classes)] de todos os dias do mini calendário"""
        return [(int(n), c.split()) for c, n in re.findall(r'<a class="(mini-dia[^"]*)" href="[^"]*"[^>]*>(\d+)</a>', html)]

    def test_cabecalho_e_numero_de_semanas(self):
        html = self.pagina(self.c)
        cab = re.findall(r'<th scope="col">(\w+)</th>', html.split('class="mini-calendario"')[1].split("</thead>")[0])
        self.assertEqual(cab, ["Dom", "Seg", "Ter", "Qua", "Qui", "Sex", "Sáb"])
        self.assertEqual(len(self.dias(html)), 35)         # julho de 2030: 5 semanas
        self.assertIn("Julho 2030", html.split("mini-topo")[1])

    def test_a_semana_mostrada_fica_destacada(self):
        html = self.pagina(self.c)
        linha = re.search(r'<tr class="semana-atual">(.*?)</tr>', html, re.S).group(1)
        self.assertEqual([int(n) for n in re.findall(r">(\d+)</a>", linha)], [14, 15, 16, 17, 18, 19, 20])
        self.assertEqual(html.count('class="semana-atual"'), 1)

    def test_vista_dia_destaca_o_dia_e_nao_a_semana(self):
        html = self.pagina(self.c, vista="dia", ref="2030-07-16")
        self.assertNotIn('class="semana-atual"', html)
        self.assertEqual([n for n, c in self.dias(html) if "selecionado" in c], [16])

    def test_pontinho_so_em_dia_com_atendimento_nao_cancelado(self):
        self.ag("2030-07-16", "10:00")
        self.ag("2030-07-18", "10:00", status="realizado", pid=2)
        self.ag("2030-07-19", "10:00", status="cancelado")
        com_ponto = [n for n, c in self.dias(self.pagina(self.c)) if "tem" in c]
        self.assertEqual(com_ponto, [16, 18])

    def test_pontinho_nao_depende_dos_filtros_escolhidos(self):
        self.ag("2030-07-16", "10:00")
        html = self.pagina(self.c, "filtrado=1&status=cancelado")
        self.assertEqual([n for n, c in self.dias(html) if "tem" in c], [16])

    def test_clicar_num_dia_leva_a_semana_dele(self):
        html = self.pagina(self.c)
        link = re.search(r'<a class="mini-dia"[^>]*href="([^"]*)"[^>]*>25</a>', html).group(1)
        self.assertEqual(self.consulta_do_link(link)["ref"], ["2030-07-25"])

    def test_hoje_aparece_so_no_mes_certo(self):
        hoje = date.today()
        html = self.html(self.c, "/agenda?ref=%s" % hoje.isoformat())
        self.assertEqual([n for n, c in self.dias(html) if "hoje" in c], [hoje.day])
        self.assertEqual([n for n, c in self.dias(self.pagina(self.c)) if "hoje" in c], [])

    def test_dias_de_outros_meses_ficam_esmaecidos(self):
        html = self.pagina(self.c)
        self.assertEqual([n for n, c in self.dias(html) if "fora" in c], [30, 1, 2, 3])   # 30/06 e 01-03/08


class TesteJanelaDoAtendimento(BaseGrade):
    def setUp(self):
        super().setUp()
        self.a = self.ag("2030-07-16", "08:00", prof="fono", tipo="Reabilitação")
        self.b = self.ag("2030-07-16", "10:00", status="realizado", pid=2)

    def dialogo(self, html, aid):
        return re.search(r'<dialog id="dlg-ev-%d".*?</dialog>' % aid, html, re.S).group(0)

    def test_cada_atendimento_tem_a_sua_janela_com_os_dados(self):
        html = self.pagina(self.logar("recep"))
        d = self.dialogo(html, self.a)
        for trecho in ("Paciente Teste", "16/07/2030 · 08h00-09h00", "Reabilitação", "Fono Teste", "Fonoaudiólogo",
                       "Agendado", "Abrir ficha", "/paciente/1"):
            self.assertIn(trecho, d)

    def test_atendimento_agendado_tem_as_tres_acoes_e_o_realizado_nao(self):
        html = self.pagina(self.logar("recep"))
        agendado, realizado = self.dialogo(html, self.a), self.dialogo(html, self.b)
        self.assertEqual(len(re.findall(r'name="status" value="(\w+)"', agendado)), 3)
        self.assertEqual(sorted(re.findall(r'name="status" value="(\w+)"', agendado)), ["cancelado", "faltou", "realizado"])
        self.assertNotIn('name="status"', realizado)
        self.assertIn("Abrir ficha", realizado)

    def test_registrar_sessao_so_para_profissional(self):
        self.assertIn("Registrar evolução", self.dialogo(self.pagina(self.logar("fono")), self.a))
        for login in ("recep", "admin"):
            self.assertNotIn("Registrar evolução", self.dialogo(self.pagina(self.logar(login)), self.a))

    def test_cancelar_e_faltar_pedem_confirmacao(self):
        d = self.dialogo(self.pagina(self.logar("recep")), self.a)
        self.assertIn('data-confirmar="Cancelar o atendimento de Paciente Teste em 16/07/2030 às 08:00?"', d)
        self.assertIn('data-confirmar="Registrar que Paciente Teste faltou ao atendimento de 16/07/2030 às 08:00?"', d)

    def test_formularios_voltam_para_a_mesma_tela(self):
        d = self.dialogo(self.pagina(self.logar("recep"), "filtrado=1&status=agendado"), self.a)
        voltar = set(re.findall(r'name="voltar" value="([^"]*)"', d))
        self.assertEqual(len(voltar), 1)
        destino = htmllib.unescape(voltar.pop())
        self.assertTrue(destino.startswith("/agenda?"))
        self.assertIn("ref=" + REF, destino)

    def test_ids_das_janelas_nao_se_repetem(self):
        html = self.pagina(self.logar("recep"))
        ids = re.findall(r'<dialog id="([^"]+)"', html)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(sorted(i for i in ids if i.startswith("dlg-ev-")), sorted("dlg-ev-%d" % x for x in (self.a, self.b)))

    def test_atendimento_fora_da_grade_aparece_numa_lista_com_a_janela(self):
        cedo = self.ag("2030-07-16", "05:00", 60, pid=2, tipo="ABA")       # dados antigos, anteriores à regra do horário
        tarde = self.ag("2030-07-17", "22:30", 30, pid=2)
        html = self.pagina(self.logar("recep"))
        self.assertIn("Fora do horário da grade", html)
        self.assertNotIn(cedo, self.ids(html))
        self.assertNotIn(tarde, self.ids(html))
        self.assertIn('id="dlg-ev-%d"' % cedo, html)
        self.assertIn('id="dlg-ev-%d"' % tarde, html)
        self.assertEqual(self.logar("recep").get("/agenda?vista=dia&ref=2030-07-16").status_code, 200)

    def test_bloco_que_atravessa_o_limite_da_grade_e_recortado(self):
        aid = self.ag("2030-07-16", "21:30", 30, pid=2)
        aid2 = self.ag("2030-07-17", "05:30", 60, pid=2)       # começa antes das 6h
        e = {x["id"]: x["classes"] for x in self.eventos(self.pagina(self.logar("recep")))}
        self.assertIn("i186", e[aid])
        self.assertIn("i0", e[aid2])


class TesteJanelaDeAgendar(BaseGrade):
    def setUp(self):
        super().setUp()
        self.c = self.logar("recep")

    def test_campos_da_janela(self):
        html = self.pagina(self.c)
        d = re.search(r'<dialog id="dlg-agendar".*?</dialog>', html, re.S).group(0)
        self.assertRegex(d, r'<input id="h" name="hora" type="time" value="09:00" min="06:00" max="21:55" step="300" required>')
        opcoes = re.findall(r'<option value="(\d+)"( selected)?>\d+ min</option>', d)
        self.assertEqual([o for o, _ in opcoes], ["30", "45", "60", "90", "120"])
        self.assertEqual([o for o, s in opcoes if s], ["60"])

    def test_data_padrao_acompanha_a_semana_vista_mas_nunca_o_passado(self):
        self.assertRegex(self.pagina(self.c), r'<input id="d" name="data" type="date" value="2030-07-17" min="%s"' % HOJE)
        self.assertRegex(self.pagina(self.c, ref="2020-01-10"), r'<input id="d" name="data" type="date" value="%s"' % HOJE)

    def test_abre_sozinha_pelo_atalho_com_o_paciente_escolhido(self):
        html = self.html(self.c, "/agenda?pid=2")
        self.assertRegex(html, r'<dialog id="dlg-agendar"[^>]*data-abrir')
        self.assertRegex(html, r'<option value="2" selected>')
        self.assertNotRegex(self.pagina(self.c), r'<dialog id="dlg-agendar"[^>]*data-abrir')
        self.assertRegex(self.html(self.c, "/agenda?novo=1"), r'<dialog id="dlg-agendar"[^>]*data-abrir')

    def test_so_pacientes_ativos_na_lista(self):
        with self.app.app_context():
            db.definir_paciente_ativo(2, False)
        html = self.pagina(self.c)
        select = re.search(r'<select id="p".*?</select>', html, re.S).group(0)
        self.assertIn("Paciente Teste", select)
        self.assertNotIn("Segundo Paciente", select)
        self.assertNotRegex(self.html(self.c, "/agenda?pid=2"), r'<dialog id="dlg-agendar"[^>]*data-abrir')

    def test_profissional_logado_vem_selecionado(self):
        html = self.pagina(self.logar("fono"))
        self.assertRegex(html, r'<option value="%d" selected>Fono Teste' % self.uid("fono"))
        self.assertNotRegex(self.pagina(self.c), r'<option value="\d+" selected>\w+ Teste \(')


class TesteCliqueNoHorarioDaGrade(BaseGrade):
    """Clicar num espaço livre da grade abre "Novo agendamento" com o dia (e o horário, pelo app.js) preenchidos."""
    REGEX_COLUNA = re.compile(r'<div class="coluna-dia(?: hoje)?"(?: data-agendar="([^"]*)" title="([^"]*)")?>')

    def colunas(self, html):
        return [(dia or None) for dia, _ in self.REGEX_COLUNA.findall(html)]

    def test_dias_de_hoje_em_diante_aceitam_o_clique(self):
        html = self.pagina(self.logar("recep"))
        self.assertEqual(self.colunas(html), ["2030-07-%d" % d for d in range(14, 21)])
        self.assertIn('title="Clique num horário livre para agendar"', html)

    def test_dias_que_ja_passaram_nao_aceitam_o_clique(self):
        self.assertEqual(self.colunas(self.pagina(self.logar("recep"), ref="2020-03-12")), [None] * 7)
        semana_de_hoje = self.colunas(self.pagina(self.logar("recep"), ref=HOJE))
        self.assertEqual(len(semana_de_hoje), 7)
        for dia in semana_de_hoje:
            self.assertTrue(dia is None or dia >= HOJE, dia)
        self.assertIn(HOJE, semana_de_hoje)
        self.assertEqual(self.colunas(self.pagina(self.logar("recep"), ref=ONTEM, vista="dia")), [None])

    def test_vista_do_dia_tambem_aceita(self):
        self.assertEqual(self.colunas(self.pagina(self.logar("recep"), ref="2030-07-16", vista="dia")), ["2030-07-16"])

    def test_vale_para_todos_os_perfis_que_agendam(self):
        for login in ("admin", "psi", "fono", "recep"):
            self.assertEqual(self.colunas(self.pagina(self.logar(login), vista="dia")), [REF], login)

    def test_o_clique_e_tratado_no_app_js_e_tem_cursor_de_clique(self):
        js = (Path(__file__).resolve().parent.parent / "app" / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn('closest("[data-agendar]")', js)
        self.assertIn(".coluna-dia[data-agendar]{cursor:pointer}", CSS)

    def test_bloco_de_atendimento_continua_abrindo_os_detalhes(self):
        aid = self.ag("2030-07-16", "09:00", prof="psi")
        html = self.pagina(self.logar("recep"))
        self.assertIn('data-abrir-dialogo="dlg-ev-%d"' % aid, html)

    def selecionado(self, html):
        d = re.search(r'<select id="f" name="prof">.*?</select>', html, re.S).group(0)
        return [int(v) for v in re.findall(r'<option value="(\d+)" selected>', d)]

    def test_um_unico_profissional_no_filtro_ja_vem_escolhido(self):
        c = self.logar("recep")
        psi, fono = self.uid("psi"), self.uid("fono")
        self.assertEqual(self.selecionado(self.pagina(c, "profs=%d" % psi)), [psi])
        self.assertEqual(self.selecionado(self.pagina(c, "profs=%d&profs=%d" % (psi, fono))), [])
        self.assertEqual(self.selecionado(self.pagina(c, "profs=0")), [])
        self.assertEqual(self.selecionado(self.pagina(c, "profs=%d&profs=0" % psi)), [])
        self.assertEqual(self.selecionado(self.pagina(c)), [])

    def test_profissional_logado_continua_sendo_ele_mesmo(self):
        fono = self.uid("fono")
        c = self.logar("fono")
        self.assertEqual(self.selecionado(self.pagina(c, "profs=%d" % self.uid("psi"))), [fono])

    def test_o_servidor_continua_conferindo_o_agendamento_feito_pela_grade(self):
        """O clique só preenche o formulário: quem decide é o servidor (o profissional só agenda para si)."""
        c = self.logar("fono")
        resp = self.post("/agenda/novo", {"pid": "1", "data": REF, "hora": "10:00", "duracao": "60", "tipo": "ABA",
                                          "prof": str(self.uid("psi"))}, cliente=c)
        self.assertEqual(resp.status_code, 403)


class TesteTodosOsPerfisNaGrade(BaseGrade):
    def test_semana_dia_e_lista_abrem_para_todos(self):
        self.ag(HOJE, "09:00", prof="fono")
        self.ag(AMANHA, "10:00", pid=2)
        self.ag(ONTEM, "08:00", status="faltou")
        for login in ("admin", "psi", "fono", "neuro", "recep"):
            c = self.logar(login)
            for vista in ("semana", "dia", "lista"):
                self.assertEqual(c.get("/agenda?vista=%s" % vista).status_code, 200, (login, vista))
            self.assertEqual(c.get("/agenda?vista=semana&filtrado=1&status=faltou&profs=0&q=a").status_code, 200)

    def test_todas_as_classes_de_posicao_usadas_existem_no_css(self):
        self.ag("2030-07-16", "09:00", 60, prof="psi")
        self.ag("2030-07-16", "09:00", 45, prof="fono", pid=2)
        self.ag("2030-07-16", "09:20", 90, prof="neuro")
        self.ag("2030-07-17", "21:45", 15)
        self.ag("2030-07-17", "06:00", 240, pid=2)
        definidas = set(re.findall(r"\.([A-Za-z][\w-]*)\s*\{", CSS))
        usadas = {c for e in self.eventos(self.pagina(self.logar("admin"))) for c in e["classes"]}
        self.assertGreater(len(usadas), 8)
        self.assertEqual(usadas - definidas, set())

    def test_o_css_tem_todas_as_posicoes_possiveis(self):
        definidas = set(re.findall(r"\.([A-Za-z][\w-]*)\s*\{", CSS))
        self.assertTrue({"i%d" % n for n in range(192)} <= definidas)
        self.assertTrue({"d%d" % n for n in range(1, 193)} <= definidas)
        self.assertTrue({"l%dn%d" % (k, n) for n in range(1, 5) for k in range(n)} <= definidas)
