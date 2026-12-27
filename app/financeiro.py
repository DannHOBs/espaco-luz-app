"""Regras puras do financeiro: valores em centavos, valor por extenso, situação da cobrança.

Dinheiro é guardado sempre em CENTAVOS (número inteiro), nunca em decimal: assim 0,10 + 0,20 dá exatamente 0,30.
"""
import re

LIMITE_CENTAVOS = 99_999_999          # R$ 999.999,99
LIMITE_DESCRICAO = 120

FORMAS = {
    "dinheiro": "Dinheiro",
    "pix": "Pix",
    "cartao_debito": "Cartão de débito",
    "cartao_credito": "Cartão de crédito",
    "transferencia": "Transferência",
    "convenio": "Repasse do convênio",
    "outro": "Outra forma",
}
MOTIVOS_CANCELAMENTO = {
    "lancamento_errado": "Lançamento errado",
    "desistencia": "Desistência do atendimento",
    "duplicada": "Cobrança duplicada",
    "outro": "Outro motivo",
}
MOTIVOS_ESTORNO = {
    "lancamento_errado": "Valor ou forma lançados errado",
    "devolucao": "Devolução ao responsável",
    "duplicado": "Pagamento duplicado",
    "outro": "Outro motivo",
}
SITUACOES = {
    "aberta": "Em aberto",
    "parcial": "Pago em parte",
    "vencida": "Vencida",
    "paga": "Paga",
    "cancelada": "Cancelada",
}

_COM_VIRGULA = re.compile(r"^(\d{1,3}(\.\d{3})+|\d+),(\d{1,2})$")
_SEM_VIRGULA = re.compile(r"^(\d{1,3}(\.\d{3})+|\d+)$")


def ler_valor(texto):
    """(centavos, None) ou (None, mensagem). Aceita 150, 150,5, 150,50, 1.250,50 e R$ 150,00.

    Só vírgula como separador de centavos e ponto como separador de milhar: "150.5" é recusado em vez de adivinhado.
    """
    bruto = (texto or "").strip()
    bruto = re.sub(r"^R\$\s*", "", bruto).replace(" ", "")
    if not bruto:
        return None, "Informe o valor."
    m = _COM_VIRGULA.match(bruto)
    if m:
        inteiro, centavos = bruto.rsplit(",", 1)[0].replace(".", ""), bruto.rsplit(",", 1)[1].ljust(2, "0")
    elif _SEM_VIRGULA.match(bruto):
        inteiro, centavos = bruto.replace(".", ""), "00"
    else:
        return None, "Valor inválido. Use números, com vírgula nos centavos (exemplo: 150,00)."
    total = int(inteiro) * 100 + int(centavos)
    if total <= 0:
        return None, "O valor precisa ser maior que zero."
    if total > LIMITE_CENTAVOS:
        return None, "Valor alto demais: o máximo é R$ 999.999,99."
    return total, None


def formatar_valor(centavos):
    """12550 -> 'R$ 125,50'; 125000 -> 'R$ 1.250,00'."""
    centavos = int(centavos or 0)
    sinal = "-" if centavos < 0 else ""
    reais, cents = divmod(abs(centavos), 100)
    return "%sR$ %s,%02d" % (sinal, "{:,}".format(reais).replace(",", "."), cents)


def valor_para_campo(centavos):
    """12550 -> '125,50' (para preencher um campo de formulário)."""
    reais, cents = divmod(int(centavos), 100)
    return "%d,%02d" % (reais, cents)


# ---------------------------------------------------------------- valor por extenso (para o recibo)
_UNIDADES = ("zero", "um", "dois", "três", "quatro", "cinco", "seis", "sete", "oito", "nove", "dez", "onze", "doze",
             "treze", "quatorze", "quinze", "dezesseis", "dezessete", "dezoito", "dezenove")
_DEZENAS = ("", "", "vinte", "trinta", "quarenta", "cinquenta", "sessenta", "setenta", "oitenta", "noventa")
_CENTENAS = ("", "cento", "duzentos", "trezentos", "quatrocentos", "quinhentos", "seiscentos", "setecentos",
             "oitocentos", "novecentos")


def _ate_999(n):
    """1..999 por extenso."""
    if n == 100:
        return "cem"
    partes = []
    c, resto = divmod(n, 100)
    if c:
        partes.append(_CENTENAS[c])
    if resto:
        if resto < 20:
            partes.append(_UNIDADES[resto])
        else:
            d, u = divmod(resto, 10)
            partes.append(_DEZENAS[d] + (" e " + _UNIDADES[u] if u else ""))
    return " e ".join(partes)


def _inteiro_por_extenso(n):
    """1..999.999 por extenso."""
    if n < 1000:
        return _ate_999(n)
    milhar, resto = divmod(n, 1000)
    texto = "mil" if milhar == 1 else _ate_999(milhar) + " mil"
    if resto:
        # "mil e cem", "dois mil e quinhentos", "mil e um", mas "mil duzentos e cinquenta"
        liga = " e " if resto < 100 or resto % 100 == 0 else " "
        texto += liga + _ate_999(resto)
    return texto


def por_extenso(centavos):
    """12550 -> 'cento e vinte e cinco reais e cinquenta centavos'."""
    centavos = int(centavos)
    if not 0 < centavos <= LIMITE_CENTAVOS:
        raise ValueError("valor fora do limite")
    reais, cents = divmod(centavos, 100)
    partes = []
    if reais:
        partes.append("%s %s" % (_inteiro_por_extenso(reais), "real" if reais == 1 else "reais"))
    if cents:
        partes.append("%s %s" % (_inteiro_por_extenso(cents), "centavo" if cents == 1 else "centavos"))
    return " e ".join(partes)


# ---------------------------------------------------------------- situação
def saldo(valor_centavos, pago_centavos):
    return int(valor_centavos) - int(pago_centavos or 0)


def situacao(cobranca, hoje_iso):
    """Código da situação: cancelada, paga, vencida, parcial ou aberta (nessa ordem de prioridade).

    `cobranca` precisa ter status, valor_centavos, pago (soma dos pagamentos não estornados) e vencimento.
    """
    if cobranca["status"] == "cancelada":
        return "cancelada"
    pago = int(cobranca.get("pago") or 0)
    if pago >= cobranca["valor_centavos"]:
        return "paga"
    if cobranca["vencimento"] < hoje_iso:
        return "vencida"
    return "parcial" if pago > 0 else "aberta"
