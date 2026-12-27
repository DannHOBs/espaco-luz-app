"""Cálculos do calendário da agenda (semana, dia, mini calendário e posição dos blocos).

A grade vai das 06h às 22h e cada "unidade" vale 5 minutos. Como a política de segurança
do programa não aceita estilos escritos dentro das páginas, a posição de cada bloco é
dada por classes de CSS prontas (i0, i1 ... para o início e d1, d2 ... para a duração).
"""
from datetime import date, timedelta

INICIO_MIN = 6 * 60
FIM_MIN = 22 * 60
UNIDADE = 5                                   # minutos por unidade da grade
N_UNIDADES = (FIM_MIN - INICIO_MIN) // UNIDADE
DURACOES = (30, 45, 60, 90, 120)              # opções do formulário (minutos)
DURACAO_PADRAO = 60
DURACAO_MIN, DURACAO_MAX = 15, 240
MAX_FAIXAS = 4                                # blocos lado a lado no mesmo horário

DIAS_CURTOS = ("Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom")
DIAS_LONGOS = ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira",
               "sábado", "domingo")
MESES = ("Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho", "Agosto",
         "Setembro", "Outubro", "Novembro", "Dezembro")
MESES_CURTOS = ("Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez")
CABECALHO_MINI = ("Dom", "Seg", "Ter", "Qua", "Qui", "Sex", "Sáb")
DIAS_SEMANA = ("Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo")   # 0 = segunda (como no Python)
DIAS_ABREV = ("Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom")
FAIXAS_POR_DIA = 3


def minutos(hora):
    """'09:30' -> 570"""
    h, m = hora.split(":")
    return int(h) * 60 + int(m)


def hora_texto(total):
    return "%02d:%02d" % (total // 60, total % 60)


def rotulo_hora(total):
    """570 -> '09h30' (como na agenda de referência)"""
    return "%02dh%02d" % (total // 60, total % 60)


def horario_valido(hora, duracao):
    """O atendimento precisa começar em múltiplo de 5 minutos e caber entre 06h e 22h."""
    try:
        ini = minutos(hora)
    except (ValueError, AttributeError):
        return False
    if ini % UNIDADE != 0 or not DURACAO_MIN <= duracao <= DURACAO_MAX or duracao % UNIDADE != 0:
        return False
    return ini >= INICIO_MIN and ini + duracao <= FIM_MIN


def sobrepoe(ini_a, fim_a, ini_b, fim_b):
    return ini_a < fim_b and ini_b < fim_a


def inicio_da_semana(d):
    """A semana começa no domingo."""
    return d - timedelta(days=(d.weekday() + 1) % 7)


def dias_da_semana(d):
    ini = inicio_da_semana(d)
    return [ini + timedelta(days=i) for i in range(7)]


def titulo_periodo(dias):
    """'Outubro 2026' ou 'Out – Nov 2026' quando a semana cruza dois meses."""
    primeiro, ultimo = dias[0], dias[-1]
    if primeiro.month == ultimo.month:
        return "%s %d" % (MESES[primeiro.month - 1], primeiro.year)
    if primeiro.year == ultimo.year:
        return "%s – %s %d" % (MESES_CURTOS[primeiro.month - 1], MESES_CURTOS[ultimo.month - 1], ultimo.year)
    return "%s %d – %s %d" % (MESES_CURTOS[primeiro.month - 1], primeiro.year,
                              MESES_CURTOS[ultimo.month - 1], ultimo.year)


def rotulo_dia_longo(d):
    return "%s, %d de %s de %d" % (DIAS_LONGOS[d.weekday()].capitalize(), d.day,
                                   MESES[d.month - 1].lower(), d.year)


def somar_meses(d, n):
    """Primeiro dia do mês, n meses depois."""
    total = d.year * 12 + (d.month - 1) + n
    return date(total // 12, total % 12 + 1, 1)


def classes_posicao(ini, fim):
    """Classes de CSS do bloco: início, duração (recortados para caber na grade)."""
    ini = max(ini, INICIO_MIN)
    fim = min(max(fim, ini + UNIDADE), FIM_MIN)
    return "i%d d%d" % ((ini - INICIO_MIN) // UNIDADE, max(1, (fim - ini) // UNIDADE))


def distribuir_em_faixas(eventos):
    """Quando atendimentos se sobrepõem no mesmo dia, coloca-os lado a lado.

    Cada evento (dict com 'ini' e 'fim' em minutos) ganha 'faixa' (0, 1...) e 'faixas'
    (quantos blocos dividem aquele horário, no máximo MAX_FAIXAS).
    """
    ordenados = sorted(eventos, key=lambda e: (e["ini"], e["fim"]))
    grupo, fim_grupo = [], -1

    def fechar(g):
        if not g:
            return
        fins = []                                   # fim do último bloco de cada faixa
        for e in g:
            for k, f in enumerate(fins):
                if f <= e["ini"]:
                    e["faixa"], fins[k] = k, e["fim"]
                    break
            else:
                e["faixa"] = len(fins)
                fins.append(e["fim"])
        total = min(len(fins), MAX_FAIXAS)
        for e in g:
            e["faixas"] = total
            e["faixa"] = min(e["faixa"], MAX_FAIXAS - 1)

    for e in ordenados:
        if grupo and e["ini"] >= fim_grupo:
            fechar(grupo)
            grupo, fim_grupo = [], -1
        grupo.append(e)
        fim_grupo = max(fim_grupo, e["fim"])
    fechar(grupo)
    return ordenados


def grade_do_mes(ref, hoje, com_atendimento, vista):
    """Mini calendário do mês de 'ref': lista de semanas (4 a 6), cada uma com 7 dias."""
    primeiro = ref.replace(day=1)
    ultimo = somar_meses(primeiro, 1) - timedelta(days=1)
    semana_ref = inicio_da_semana(ref)
    semanas = []
    d = inicio_da_semana(primeiro)
    while d <= ultimo:
        dias = []
        for i in range(7):
            dia = d + timedelta(days=i)
            dias.append({
                "data": dia, "iso": dia.isoformat(), "numero": dia.day,
                "do_mes": dia.month == primeiro.month, "hoje": dia == hoje,
                "tem": dia.isoformat() in com_atendimento,
                "selecionado": vista == "dia" and dia == ref,
            })
        semanas.append({"dias": dias, "atual": vista == "semana" and d == semana_ref})
        d += timedelta(days=7)
    return semanas


# ---------- Horários de atendimento dos profissionais ----------
def hora_curta(total):
    """480 -> '8h'; 510 -> '8h30'"""
    h, m = divmod(total, 60)
    return "%dh" % h if m == 0 else "%dh%02d" % (h, m)


def faixas_por_dia(faixas):
    """[{dia_semana, inicio, fim}, ...] -> {dia: [(ini, fim), ...]} em minutos, em ordem."""
    por_dia = {}
    for f in faixas:
        por_dia.setdefault(f["dia_semana"], []).append((minutos(f["inicio"]), minutos(f["fim"])))
    return {dia: sorted(v) for dia, v in por_dia.items()}


def _lista_em_texto(itens, ultimo=" e "):
    if len(itens) <= 1:
        return "".join(itens)
    return ", ".join(itens[:-1]) + ultimo + itens[-1]


def resumo_disponibilidade(faixas):
    """'Seg e Qua: 8h às 12h e 13h às 17h · Sex: 8h às 12h' (dias com o mesmo horário ficam juntos)."""
    por_dia = faixas_por_dia(faixas)
    if not por_dia:
        return "horários não definidos"
    grupos = {}
    for dia in sorted(por_dia):
        grupos.setdefault(tuple(por_dia[dia]), []).append(dia)
    partes = []
    for intervalos, dias in grupos.items():           # a ordem segue o primeiro dia de cada grupo
        horas = _lista_em_texto(["%s às %s" % (hora_curta(a), hora_curta(b)) for a, b in intervalos])
        partes.append("%s: %s" % (_lista_em_texto([DIAS_ABREV[d] for d in dias]), horas))
    return " · ".join(partes)


def dentro_da_disponibilidade(faixas, dia_semana, ini, fim):
    """O atendimento (ini a fim, em minutos) cabe inteiro numa faixa do dia?"""
    return any(a <= ini and fim <= b for a, b in faixas_por_dia(faixas).get(dia_semana, []))


def intervalos_indisponiveis(intervalos_do_dia):
    """Partes da grade (06h às 22h) fora das faixas de atendimento do dia: [(ini, fim), ...]."""
    livres, cursor = [], INICIO_MIN
    for a, b in sorted(intervalos_do_dia):
        a, b = max(a, INICIO_MIN), min(b, FIM_MIN)
        if a > cursor:
            livres.append((cursor, a))
        cursor = max(cursor, b)
    if cursor < FIM_MIN:
        livres.append((cursor, FIM_MIN))
    return livres


# ---------- Horários livres ----------
def horarios_livres(intervalos_do_dia, ocupados, duracao=DURACAO_PADRAO, a_partir_de=0):
    """Inícios (em minutos) em que cabe um atendimento inteiro: dentro das faixas do dia, sem bater com os `ocupados`
    [(ini, fim), ...] e não antes de `a_partir_de`. Depois de um atendimento, o próximo livre começa quando ele acaba."""
    livres = []
    for a, b in sorted(intervalos_do_dia):
        cursor, b = max(a, INICIO_MIN), min(b, FIM_MIN)
        while cursor + duracao <= b:
            batidas = [f for i, f in ocupados if sobrepoe(cursor, cursor + duracao, i, f)]
            if batidas:
                cursor = max(batidas)
                continue
            if cursor >= a_partir_de:
                livres.append(cursor)
            cursor += duracao
    return livres


def mensagem_horarios_livres(nome_profissional, dias):
    """Texto pronto para mandar à família. `dias` = [(data, [inícios em minutos]), ...]."""
    linhas = ["%s, dia %d: %s" % (DIAS_SEMANA[d.weekday()], d.day, _lista_em_texto([hora_curta(h) for h in horas]))
              for d, horas in dias if horas]
    if not linhas:
        return ""
    return "Olá! Estes são os horários livres de %s:\n\n%s\n\nAlgum fica bom para você?" % (
        nome_profissional, "\n".join(linhas))
