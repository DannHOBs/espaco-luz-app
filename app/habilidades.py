"""Registro de treino de habilidade (ABA): leitura dos formulários, critério de domínio e o gráfico de linha.

O gráfico é desenhado aqui, no servidor, como SVG (sem biblioteca externa e sem internet): a tela só recebe os
números já calculados. Segue o padrão dos gráficos de ABA:
  - eixo vertical: acertos na sessão (0 até as tentativas do registro);
  - eixo horizontal: sessões em ordem (linha de base primeiro, depois Dia 1, Dia 2...);
  - linha tracejada vertical na troca de fase (linha de base -> intervenção, e a cada troca de passo);
  - os pontos de fases diferentes não se ligam;
  - linha tracejada horizontal no critério de domínio.
"""
import re
from datetime import date

CRITERIOS = {"duracao": "Duração (tempo)", "frequencia": "Frequência"}
NUMERO_DE_PASSOS = 5
TENTATIVAS_MAX = 5
DOMINIO_PADRAO = (90, 3)                 # 90% de acerto em 3 sessões consecutivas

_CONTROLE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


# ---------------------------------------------------------------- leitura de campos
def limpar_linha(texto, minimo, maximo):
    """Texto de uma linha só, sem caracteres de controle e com espaços normalizados. None se ficar fora do tamanho."""
    texto = " ".join(_CONTROLE.sub("", texto or "").split())
    if len(texto) < minimo or len(texto) > maximo:
        return None
    return texto


def limpar_texto(texto, maximo):
    """Texto de várias linhas (observações). Vazio vira None; o excesso é cortado."""
    texto = _CONTROLE.sub("", (texto or "").replace("\r\n", "\n")).strip()[:maximo]
    return texto or None


def ler_inteiro(texto, minimo, maximo):
    try:
        n = int((texto or "").strip())
    except ValueError:
        return None
    return n if minimo <= n <= maximo else None


def ler_data_passada(texto, hoje):
    """Data ISO de 2000 até hoje (sessão não pode ser futura). None se inválida."""
    try:
        d = date.fromisoformat(texto or "")
    except ValueError:
        return None
    return d.isoformat() if date(2000, 1, 1) <= d <= hoje else None


def ler_habilidade(form):
    """(dados, erro) do cadastro de uma habilidade."""
    nome = limpar_linha(form.get("nome"), 2, 80)
    criterio = form.get("criterio", "")
    tentativas = ler_inteiro(form.get("tentativas"), 1, TENTATIVAS_MAX)
    if nome is None or criterio not in CRITERIOS or tentativas is None:
        return None, "Confira os campos: nome de 2 a 80 caracteres, critério e tentativas de 1 a %d." % TENTATIVAS_MAX
    return {"nome": nome, "criterio": criterio, "tentativas": tentativas}, None


def ler_registro(form, habilidade):
    """(campos, erros) do registro de um paciente. Critério vazio = o da habilidade; critério do passo vazio = o do
    registro (fica gravado vazio)."""
    erros = []
    objetivo = limpar_linha(form.get("objetivo"), 3, 300)
    if objetivo is None:
        erros.append("O objetivo precisa ter de 3 a 300 caracteres.")
    criterio = form.get("criterio", "") or (habilidade["criterio"] if habilidade else "")
    if criterio not in CRITERIOS:
        erros.append("Escolha o critério (duração ou frequência).")
    pct = ler_inteiro(form.get("dominio_pct"), 1, 100)
    sessoes = ler_inteiro(form.get("dominio_sessoes"), 1, 10)
    if pct is None or sessoes is None:
        erros.append("O critério de domínio precisa de um percentual de 1 a 100 e de 1 a 10 sessões seguidas.")
    campos = {"objetivo": objetivo or (form.get("objetivo") or "").strip()[:300], "criterio": criterio,
              "dominio_pct": pct if pct is not None else form.get("dominio_pct", ""),
              "dominio_sessoes": sessoes if sessoes is not None else form.get("dominio_sessoes", ""),
              "observacoes": limpar_texto(form.get("observacoes"), 2000)}
    for n in range(1, NUMERO_DE_PASSOS + 1):
        c = form.get("passo%d_criterio" % n, "")
        if c and c not in CRITERIOS:
            erros.append("Critério inválido no passo %d." % n)
        campos["passo%d_criterio" % n] = c or None
        descricao = " ".join(_CONTROLE.sub("", form.get("passo%d_descricao" % n) or "").split())
        if len(descricao) > 150:
            erros.append("A descrição do passo %d pode ter no máximo 150 caracteres." % n)
            descricao = descricao[:150]
        campos["passo%d_descricao" % n] = descricao or None
    return campos, erros


def ler_sessao(form, tentativas, hoje):
    """(campos, erros) do lançamento de uma sessão."""
    erros = []
    data = ler_data_passada(form.get("data"), hoje)
    if data is None:
        erros.append("A data é obrigatória e não pode ser futura.")
    acertos = ler_inteiro(form.get("acertos"), 0, tentativas)
    if acertos is None:
        erros.append("Marque o número de acertos (de 0 a %d)." % tentativas)
    passo_texto = form.get("passo", "")
    passo = ler_inteiro(passo_texto, 1, NUMERO_DE_PASSOS) if passo_texto else None
    if passo_texto and passo is None:
        erros.append("Passo inválido.")
    campos = {"data": data or form.get("data", ""), "acertos": acertos, "passo": passo,
              "linha_de_base": form.get("linha_de_base") == "1",
              "observacao": limpar_texto(form.get("observacao"), 500)}
    return campos, erros


def passos_do_registro(registro):
    """Passos preenchidos: [{numero, criterio, criterio_nome, descricao}]. O critério vazio herda o do registro."""
    passos = []
    for n in range(1, NUMERO_DE_PASSOS + 1):
        descricao = registro.get("passo%d_descricao" % n)
        proprio = registro.get("passo%d_criterio" % n)
        if descricao or proprio:
            criterio = proprio or registro["criterio"]
            passos.append({"numero": n, "criterio": criterio, "criterio_nome": CRITERIOS.get(criterio, criterio),
                           "descricao": descricao, "herdado": proprio is None})
    return passos


# ---------------------------------------------------------------- critério de domínio
def meta_de_acertos(pct, tentativas):
    """Acertos necessários numa sessão, arredondando para cima (90% de 5 = 4,5 -> 5)."""
    return max(1, -(-pct * tentativas // 100))


def rotular_sessoes(sessoes):
    """Acrescenta 'rotulo' (LB, LB 2..., Dia 1, Dia 2...) e 'pct' em cada sessão, na ordem recebida."""
    base = dia = 0
    total_base = sum(1 for s in sessoes if s["linha_de_base"])
    for s in sessoes:
        if s["linha_de_base"]:
            base += 1
            s["rotulo"] = "LB" if total_base == 1 else "LB %d" % base
            s["rotulo_curto"] = "LB" if total_base == 1 else "LB%d" % base
        else:
            dia += 1
            s["rotulo"] = "Dia %d" % dia
            s["rotulo_curto"] = str(dia)
    return sessoes


def avaliar_criterio(sessoes, meta, sessoes_seguidas):
    """Quando o critério foi atingido: [{passo, data, sessao_id}].

    Conta só as sessões de intervenção (fora da linha de base), em ordem. A sequência zera quando uma sessão fica
    abaixo da meta ou quando o passo muda (cada passo precisa atingir o critério por conta própria)."""
    conquistas, seguidas, passo_atual, ja_atingiu = [], 0, object(), set()
    for s in sessoes:
        if s["linha_de_base"]:
            continue
        if s["passo"] != passo_atual:
            passo_atual, seguidas = s["passo"], 0
        seguidas = seguidas + 1 if s["acertos"] >= meta else 0
        if seguidas >= sessoes_seguidas and passo_atual not in ja_atingiu:
            ja_atingiu.add(passo_atual)
            conquistas.append({"passo": passo_atual, "data": s["data"], "sessao_id": s["id"]})
    return conquistas


# ---------------------------------------------------------------- gráfico (SVG)
ESQ, DIR, TOPO, BASE = 46, 18, 34, 46
ALTURA_UTIL = 200
LARGURA_MINIMA = 520


def _fases(sessoes):
    """Agrupa as sessões consecutivas da mesma fase: linha de base, ou intervenção num mesmo passo."""
    fases = []
    for i, s in enumerate(sessoes):
        chave = ("base", None) if s["linha_de_base"] else ("intervencao", s["passo"])
        if not fases or fases[-1]["chave"] != chave:
            fases.append({"chave": chave, "indices": []})
        fases[-1]["indices"].append(i)
    return fases


def _nome_da_fase(chave):
    tipo, passo = chave
    if tipo == "base":
        return "Linha de base"
    return "Passo %d" % passo if passo else "Intervenção"


def montar_grafico(sessoes, tentativas, meta):
    """Números prontos para o SVG da tela. `sessoes` já rotuladas (rotular_sessoes) e na ordem do gráfico.
    Devolve None quando ainda não há sessão."""
    n = len(sessoes)
    if n == 0:
        return None
    espaco = 46 if n <= 15 else 34 if n <= 30 else 24
    largura_util = max(n * espaco, LARGURA_MINIMA - ESQ - DIR)
    largura = ESQ + largura_util + DIR
    altura = TOPO + ALTURA_UTIL + BASE

    def x(i):
        return round(ESQ + largura_util * (i + 0.5) / n, 1)

    def y(v):
        return round(TOPO + ALTURA_UTIL - ALTURA_UTIL * v / tentativas, 1)

    pontos = []
    for i, s in enumerate(sessoes):
        pontos.append({"x": x(i), "y": y(s["acertos"]), "acertos": s["acertos"], "rotulo": s["rotulo"],
                       "rotulo_curto": s["rotulo_curto"], "data": s["data"], "base": bool(s["linha_de_base"]),
                       "atingiu": (not s["linha_de_base"]) and s["acertos"] >= meta,
                       "passo": s["passo"]})
    fases, divisoes = [], []
    for k, fase in enumerate(_fases(sessoes)):
        idx = fase["indices"]
        fases.append({"nome": _nome_da_fase(fase["chave"]), "base": fase["chave"][0] == "base",
                      "x": round((x(idx[0]) + x(idx[-1])) / 2, 1),
                      "linha": " ".join("%s,%s" % (pontos[i]["x"], pontos[i]["y"]) for i in idx)})
        if k > 0:
            divisoes.append(round((x(idx[0] - 1) + x(idx[0])) / 2, 1))
    return {
        "largura": largura, "altura": altura, "esq": ESQ, "dir": largura - DIR, "topo": TOPO,
        "chao": TOPO + ALTURA_UTIL, "pontos": pontos, "fases": fases, "divisoes": divisoes,
        "eixo_y": [{"valor": v, "y": y(v)} for v in range(tentativas + 1)],
        "meta": meta, "meta_y": y(meta), "tentativas": tentativas,
        "mostrar_datas": n <= 20, "y_rotulo": TOPO + ALTURA_UTIL + 18, "y_data": TOPO + ALTURA_UTIL + 32,
        "y_fase": TOPO - 12, "meio_y": TOPO + ALTURA_UTIL / 2,
    }


def resumo(registro, sessoes):
    """Tudo o que a tela precisa de um registro: passos, meta, sessões rotuladas, conquistas e o gráfico."""
    meta = meta_de_acertos(registro["dominio_pct"], registro["tentativas"])
    rotular_sessoes(sessoes)
    conquistas = avaliar_criterio(sessoes, meta, registro["dominio_sessoes"])
    return {"passos": passos_do_registro(registro), "meta": meta, "sessoes": sessoes, "conquistas": conquistas,
            "grafico": montar_grafico(sessoes, registro["tentativas"], meta),
            "ultima": max(sessoes, key=lambda s: (s["data"], s["id"])) if sessoes else None}
