"""Testes dos cálculos do calendário (sem banco de dados)."""
import unittest
from datetime import date

from app import calendario as c


class TesteSemanaEMes(unittest.TestCase):
    def test_semana_comeca_no_domingo_como_na_agenda_de_referencia(self):
        # 15/07/2025 é terça: a semana da imagem de referência vai de 13 (domingo) a 19 (sábado)
        dias = c.dias_da_semana(date(2025, 7, 15))
        self.assertEqual([d.day for d in dias], [13, 14, 15, 16, 17, 18, 19])
        self.assertEqual(dias[0].weekday(), 6)    # domingo
        self.assertEqual(dias[-1].weekday(), 5)   # sábado

    def test_qualquer_dia_da_semana_leva_a_mesma_semana(self):
        base = c.dias_da_semana(date(2025, 7, 15))
        for dia in base:
            self.assertEqual(c.dias_da_semana(dia), base)

    def test_domingo_abre_a_semana_e_sabado_fecha(self):
        self.assertEqual(c.inicio_da_semana(date(2025, 7, 13)), date(2025, 7, 13))
        self.assertEqual(c.inicio_da_semana(date(2025, 7, 19)), date(2025, 7, 13))
        self.assertEqual(c.inicio_da_semana(date(2025, 7, 20)), date(2025, 7, 20))

    def test_titulo_do_periodo(self):
        self.assertEqual(c.titulo_periodo(c.dias_da_semana(date(2025, 7, 15))), "Julho 2025")
        self.assertEqual(c.titulo_periodo(c.dias_da_semana(date(2026, 10, 28))), "Outubro 2026")
        self.assertEqual(c.titulo_periodo(c.dias_da_semana(date(2026, 10, 30))), "Outubro 2026")   # 25 a 31/10
        self.assertEqual(c.titulo_periodo(c.dias_da_semana(date(2025, 10, 29))), "Out – Nov 2025")  # 26/10 a 01/11
        self.assertEqual(c.titulo_periodo(c.dias_da_semana(date(2026, 12, 30))), "Dez 2026 – Jan 2027")

    def test_titulo_do_dia(self):
        self.assertEqual(c.rotulo_dia_longo(date(2025, 7, 15)), "Terça-feira, 15 de julho de 2025")
        self.assertEqual(c.rotulo_dia_longo(date(2026, 10, 24)), "Sábado, 24 de outubro de 2026")

    def test_somar_meses_vira_o_ano(self):
        self.assertEqual(c.somar_meses(date(2026, 12, 15), 1), date(2027, 1, 1))
        self.assertEqual(c.somar_meses(date(2026, 1, 31), -1), date(2025, 12, 1))
        self.assertEqual(c.somar_meses(date(2026, 3, 31), 0), date(2026, 3, 1))
        self.assertEqual(c.somar_meses(date(2026, 3, 5), 12), date(2027, 3, 1))


class TesteMiniCalendario(unittest.TestCase):
    def numeros(self, semana):
        return [d["numero"] for d in semana["dias"]]

    def test_julho_de_2025_igual_a_imagem_de_referencia(self):
        g = c.grade_do_mes(date(2025, 7, 15), date(2025, 7, 15), set(), "semana")
        self.assertEqual(len(g), 5)
        self.assertEqual(self.numeros(g[0]), [29, 30, 1, 2, 3, 4, 5])
        self.assertEqual(self.numeros(g[1]), [6, 7, 8, 9, 10, 11, 12])
        self.assertEqual(self.numeros(g[2]), [13, 14, 15, 16, 17, 18, 19])
        self.assertEqual(self.numeros(g[-1]), [27, 28, 29, 30, 31, 1, 2])

    def test_dias_de_outros_meses_vem_marcados_como_fora(self):
        g = c.grade_do_mes(date(2025, 7, 15), date(2025, 7, 15), set(), "semana")
        self.assertEqual([d["do_mes"] for d in g[0]["dias"]], [False, False, True, True, True, True, True])
        self.assertEqual([d["do_mes"] for d in g[-1]["dias"]], [True, True, True, True, True, False, False])

    def test_hoje_e_semana_atual_e_pontinhos(self):
        g = c.grade_do_mes(date(2025, 7, 15), date(2025, 7, 15), {"2025-07-16", "2025-08-01"}, "semana")
        self.assertEqual([i for i, s in enumerate(g) if s["atual"]], [2])
        self.assertEqual([d["numero"] for s in g for d in s["dias"] if d["hoje"]], [15])
        com_ponto = [(d["numero"], d["do_mes"]) for s in g for d in s["dias"] if d["tem"]]
        # 16/07 e também 1º de agosto, que aparece (esmaecido) na última linha do mini calendário
        self.assertEqual(com_ponto, [(16, True), (1, False)])

    def test_vista_dia_marca_o_dia_e_nao_a_semana(self):
        g = c.grade_do_mes(date(2025, 7, 15), date(2025, 7, 1), set(), "dia")
        self.assertEqual([d["numero"] for s in g for d in s["dias"] if d["selecionado"]], [15])
        self.assertFalse(any(s["atual"] for s in g))

    def test_meses_de_quatro_e_seis_semanas(self):
        fev_2026 = c.grade_do_mes(date(2026, 2, 10), date(2026, 2, 10), set(), "semana")   # começa no domingo, 28 dias
        self.assertEqual(len(fev_2026), 4)
        mar_2025 = c.grade_do_mes(date(2025, 3, 10), date(2025, 3, 10), set(), "semana")   # 1º é sábado, 31 dias
        self.assertEqual(len(mar_2025), 6)

    def test_toda_linha_tem_sete_dias_em_sequencia(self):
        for mes in range(1, 13):
            g = c.grade_do_mes(date(2026, mes, 10), date(2026, 1, 1), set(), "semana")
            todos = [d["data"] for s in g for d in s["dias"]]
            self.assertEqual(len(todos), 7 * len(g))
            self.assertTrue(all((b - a).days == 1 for a, b in zip(todos, todos[1:])), mes)
            self.assertEqual(todos[0].weekday(), 6)       # sempre começa no domingo


class TesteHorarios(unittest.TestCase):
    def test_conversoes(self):
        self.assertEqual(c.minutos("09:30"), 570)
        self.assertEqual(c.hora_texto(570), "09:30")
        self.assertEqual(c.rotulo_hora(570), "09h30")
        self.assertEqual(c.rotulo_hora(8 * 60), "08h00")
        for m in (0, 5, 360, 725, 1319):
            self.assertEqual(c.minutos(c.hora_texto(m)), m)

    def test_horario_valido(self):
        validos = [("06:00", 60), ("09:00", 60), ("21:00", 60), ("21:30", 30), ("21:45", 15), ("09:35", 45)]
        for hora, dur in validos:
            self.assertTrue(c.horario_valido(hora, dur), (hora, dur))

    def test_horario_invalido(self):
        invalidos = [("05:55", 30), ("21:30", 60), ("22:00", 15), ("09:07", 30), ("25:00", 30),
                     ("abc", 30), ("", 30), ("09:00", 10), ("09:00", 7), ("09:00", 0), ("09:00", 500),
                     ("09:00", 245), ("21:55", 15), (None, 30)]
        for hora, dur in invalidos:
            self.assertFalse(c.horario_valido(hora, dur), (hora, dur))

    def test_sobreposicao(self):
        self.assertTrue(c.sobrepoe(540, 600, 570, 630))
        self.assertTrue(c.sobrepoe(540, 600, 540, 600))
        self.assertTrue(c.sobrepoe(540, 700, 560, 580))       # um dentro do outro
        self.assertFalse(c.sobrepoe(540, 600, 600, 660))      # um termina quando o outro começa
        self.assertFalse(c.sobrepoe(600, 660, 540, 600))
        self.assertFalse(c.sobrepoe(540, 600, 700, 760))


class TestePosicaoNaGrade(unittest.TestCase):
    def test_classes_de_posicao(self):
        self.assertEqual(c.classes_posicao(c.minutos("08:00"), c.minutos("09:00")), "i24 d12")
        self.assertEqual(c.classes_posicao(360, 390), "i0 d6")
        self.assertEqual(c.classes_posicao(c.minutos("09:30"), c.minutos("10:15")), "i42 d9")
        self.assertEqual(c.classes_posicao(1310, 1320), "i190 d2")

    def test_recorte_dos_que_ultrapassam_a_grade(self):
        self.assertEqual(c.classes_posicao(5 * 60, 7 * 60), "i0 d12")      # começa antes das 6h
        self.assertEqual(c.classes_posicao(21 * 60, 23 * 60), "i180 d12")  # termina depois das 22h

    def test_toda_posicao_possivel_cabe_nas_classes_geradas(self):
        for ini in range(c.INICIO_MIN, c.FIM_MIN, c.UNIDADE):
            for dur in c.DURACOES:
                if c.horario_valido(c.hora_texto(ini), dur):
                    i, d = [int(x[1:]) for x in c.classes_posicao(ini, ini + dur).split()]
                    self.assertTrue(0 <= i < c.N_UNIDADES and 1 <= d <= c.N_UNIDADES - i, (ini, dur))


class TesteFaixas(unittest.TestCase):
    def faixas(self, intervalos):
        eventos = [{"ini": a, "fim": b} for a, b in intervalos]
        c.distribuir_em_faixas(eventos)
        return [(e["faixa"], e["faixas"]) for e in eventos]

    def test_sem_sobreposicao_cada_um_ocupa_a_largura_toda(self):
        self.assertEqual(self.faixas([(540, 600), (600, 660), (700, 760)]), [(0, 1)] * 3)

    def test_dois_ao_mesmo_tempo_ficam_lado_a_lado(self):
        self.assertEqual(self.faixas([(540, 600), (540, 600)]), [(0, 2), (1, 2)])

    def test_tres_em_cadeia(self):
        # 9:00-10:00 e 9:30-10:30 se sobrepõem; 9:00-10:00 de novo: três faixas
        self.assertEqual(self.faixas([(540, 600), (540, 600), (570, 630)]), [(0, 3), (1, 3), (2, 3)])

    def test_faixa_livre_e_reaproveitada_dentro_do_grupo(self):
        # o resultado vem na ordem em que os atendimentos foram entregues:
        # o longo (9:00-11:00) fica numa faixa, e o 9:30-10:00 reaproveita a faixa que o 9:00-9:30 liberou
        r = self.faixas([(540, 660), (540, 570), (570, 600)])
        self.assertEqual(r, [(1, 2), (0, 2), (0, 2)])

    def test_grupos_separados_nao_se_misturam(self):
        r = self.faixas([(540, 600), (540, 600), (800, 860)])
        self.assertEqual(r, [(0, 2), (1, 2), (0, 1)])

    def test_limite_de_quatro_faixas(self):
        r = self.faixas([(540, 600)] * 6)
        self.assertTrue(all(total == c.MAX_FAIXAS for _, total in r))
        self.assertTrue(all(0 <= faixa < c.MAX_FAIXAS for faixa, _ in r))

    def test_entrada_fora_de_ordem_e_ordenada(self):
        eventos = [{"ini": 700, "fim": 760}, {"ini": 540, "fim": 600}]
        saida = c.distribuir_em_faixas(eventos)
        self.assertEqual([e["ini"] for e in saida], [540, 700])


if __name__ == "__main__":
    unittest.main()
