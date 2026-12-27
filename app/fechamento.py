"""Fechamento do mês: junta as sessões de cada paciente e monta a mensagem de cobrança. Só contas, sem banco nem tela.

O que vale: cada sessão realizada vira UMA cobrança, no valor da sessão combinado com aquele paciente. A falta só entra se
a pessoa marcar isso na hora de fechar. Convênio não entra no fechamento automático (o repasse segue outra conta).
"""
from .calendario import MESES, _lista_em_texto


def ler_mes(texto, hoje):
    """'AAAA-MM' válido (de 2000 até o mês atual) ou o mês atual."""
    atual = hoje.isoformat()[:7]
    texto = texto or ""
    if len(texto) == 7 and texto[4] == "-" and texto[:4].isdigit() and texto[5:].isdigit() \
            and texto.isascii() and 1 <= int(texto[5:]) <= 12 and "2000-01" <= texto <= atual:
        return texto
    return atual


def nome_do_mes(mes):
    return MESES[int(mes[5:]) - 1]


def cobravel(sessao, incluir_faltas):
    """Esta sessão pode virar cobrança agora?"""
    return (sessao["cobranca_id"] is None and sessao["forma_pagamento"] == "particular" and bool(sessao["ativo"])
            and bool(sessao["valor_sessao"]) and (sessao["status"] == "realizado" or incluir_faltas))


def agrupar(sessoes):
    """Uma linha por paciente, na ordem em que vieram, com os dias, o total do mês e a situação da conta."""
    contas = {}
    for s in sessoes:
        c = contas.setdefault(s["paciente_id"], {
            "pid": s["paciente_id"], "nome": s["nome"], "convenio": s["forma_pagamento"] != "particular",
            "ativo": bool(s["ativo"]), "valor_sessao": s["valor_sessao"], "dias": [], "realizadas": 0, "faltas": 0,
            "cobrado": 0, "pago": 0, "a_fechar": 0, "n_a_fechar": 0, "faltas_sem_cobranca": 0, "cobrancas": []})
        falta = s["status"] == "faltou"
        c["dias"].append({"dia": int(s["data"][8:]), "falta": falta, "cobrada": s["cobranca_id"] is not None})
        c["faltas" if falta else "realizadas"] += 1
        if s["cobranca_id"] is not None:
            c["cobrado"] += s["valor_centavos"]
            c["pago"] += s["pago"]
            c["cobrancas"].append(s["cobranca_id"])
        elif falta:
            c["faltas_sem_cobranca"] += 1
        else:
            c["n_a_fechar"] += 1
            c["a_fechar"] += (s["valor_sessao"] or 0) if cobravel(s, False) else 0
    for c in contas.values():
        c["saldo"] = c["cobrado"] - c["pago"]
        c["total"] = c["cobrado"] + c["a_fechar"]
        c["situacao"] = _situacao(c)
    return list(contas.values())


def _situacao(c):
    if c["a_fechar"]:
        return "a_fechar"
    if c["saldo"] > 0:
        return "a_receber"
    if c["cobrado"]:
        return "recebido"
    if c["convenio"]:
        return "convenio"
    if c["realizadas"] and c["ativo"] and not c["valor_sessao"]:
        return "sem_valor"
    return "nada"


def resumo(contas):
    return {"realizadas": sum(c["realizadas"] for c in contas), "faltas": sum(c["faltas"] for c in contas),
            "total": sum(c["total"] for c in contas), "falta_receber": sum(c["saldo"] for c in contas),
            "n_a_fechar": sum(1 for c in contas if c["situacao"] == "a_fechar"),
            "a_fechar": sum(c["a_fechar"] for c in contas),
            "sem_valor": sum(1 for c in contas if c["situacao"] == "sem_valor")}


def mensagem(conta, mes, nome_contato, pix, valor_texto):
    """Mensagem de cobrança pronta. Leva só o primeiro nome do paciente e nada sobre o atendimento em si."""
    dias = [str(d["dia"]) for d in conta["dias"] if d["cobrada"]]
    n = len(dias)
    texto = "Olá, %s! Segue o fechamento de %s de %s: %s (%s %s), total de %s." % (
        nome_contato.split(" ")[0], nome_do_mes(mes).lower(), conta["nome"].split(" ")[0],
        "1 sessão" if n == 1 else "%d sessões" % n, "dia" if n == 1 else "dias", _lista_em_texto(dias), valor_texto)
    if conta["pago"]:
        texto = texto.replace(", total de", ", falta receber")
    if pix:
        texto += " A chave Pix é %s." % pix
    return texto + " Qualquer dúvida, é só chamar."
