"""Regras do cadastro de pacientes: limpeza, conferência e formatação dos dados.

Este módulo não depende do Flask nem do banco: só recebe texto e devolve dados limpos ou mensagens de erro.
Assim as regras (CPF, CID, telefone, datas...) ficam fáceis de testar uma a uma.
"""
import re
import unicodedata
from datetime import date

SERVICOS = ("Avaliação", "Reabilitação", "ABA")
FORMAS_PAGAMENTO = {"particular": "Particular", "convenio": "Convênio"}
PARENTESCOS = ("Mãe", "Pai", "Avó", "Avô", "Tio ou tia", "Irmão ou irmã", "Responsável legal", "Outro")
UFS = ("AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT", "PA", "PB", "PE", "PI",
       "PR", "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO")
MAIORIDADE = 18
IDADE_MAXIMA = 120
MAX_RESPONSAVEIS = 2

# Campos de texto simples: (nome do campo no formulário, rótulo para mensagens, tamanho máximo)
TEXTOS = (
    ("logradouro", "Endereço", 80), ("numero", "Número", 10), ("complemento", "Complemento", 40),
    ("bairro", "Bairro", 50), ("cidade", "Cidade", 60), ("escola", "Escola", 60), ("serie", "Série", 30),
    ("emerg_nome", "Nome do contato de emergência", 60), ("carteirinha", "Carteirinha", 30),
)


# ---------- Nomes ----------
def limpar_nome(texto, limite=80):
    """Tira espaços sobrando e corta no limite."""
    return re.sub(r"\s+", " ", (texto or "")).strip()[:limite]


def chave_nome(texto):
    """Forma "comparável" do nome: sem acento, sem maiúsculas, sem pontuação e sem espaços repetidos.

    "  João   da SILVA " e "joao da silva" têm a mesma chave. Usada para achar cadastros duplicados.
    """
    sem_acento = unicodedata.normalize("NFKD", texto or "")
    sem_acento = "".join(c for c in sem_acento if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", sem_acento.lower()).strip()


def so_digitos(texto):
    return re.sub(r"\D", "", texto or "")


# ---------- CPF ----------
def cpf_valido(digitos):
    """Confere os 11 dígitos e os dois dígitos verificadores."""
    if not re.fullmatch(r"\d{11}", digitos or "") or len(set(digitos)) == 1:
        return False
    for tamanho in (9, 10):
        soma = sum(int(digitos[i]) * (tamanho + 1 - i) for i in range(tamanho))
        resto = (soma * 10) % 11
        if (0 if resto == 10 else resto) != int(digitos[tamanho]):
            return False
    return True


def formatar_cpf(digitos):
    d = digitos or ""
    return "%s.%s.%s-%s" % (d[:3], d[3:6], d[6:9], d[9:]) if len(d) == 11 else d


def ler_cpf(texto):
    """(cpf só com dígitos ou None, erro ou None). Em branco é permitido."""
    digitos = so_digitos(texto)
    if not digitos:
        return None, None
    return (digitos, None) if cpf_valido(digitos) else (None, "CPF inválido: confira os números.")


# ---------- Telefone e CEP ----------
def ler_telefone(texto, rotulo="Telefone"):
    """(telefone só com dígitos ou None, erro ou None). Aceita (12) 91234-5678, +55 12 91234-5678 etc."""
    digitos = so_digitos(texto)
    if not digitos:
        return None, None
    if len(digitos) in (12, 13) and digitos.startswith("55"):
        digitos = digitos[2:]
    if len(digitos) not in (10, 11) or digitos[0] == "0":
        return None, "%s inválido: informe o DDD e o número (10 ou 11 dígitos)." % rotulo
    return digitos, None


def formatar_telefone(digitos):
    d = digitos or ""
    if len(d) == 11:
        return "(%s) %s-%s" % (d[:2], d[2:7], d[7:])
    if len(d) == 10:
        return "(%s) %s-%s" % (d[:2], d[2:6], d[6:])
    return d


def ler_cep(texto):
    digitos = so_digitos(texto)
    if not digitos:
        return None, None
    return (digitos, None) if len(digitos) == 8 else (None, "CEP inválido: são 8 números.")


def formatar_cep(digitos):
    d = digitos or ""
    return "%s-%s" % (d[:5], d[5:]) if len(d) == 8 else d


# ---------- CID ----------
# CID-10: F84.0, F90, G40.9   |   CID-11: 6A02, 6A02.0
_CID = re.compile(r"[A-Z][0-9]{2}(\.[0-9A-Z]{1,4})?|[0-9][A-Z][0-9]{2}(\.[0-9A-Z]{1,2})?")


def ler_cid(texto):
    """(cids em texto "F84.0, F90.0" ou None, erro ou None). Vários códigos separados por vírgula, ponto e vírgula ou espaço."""
    partes = [p for p in re.split(r"[,;\s]+", (texto or "").upper()) if p]
    if not partes:
        return None, None
    if len(partes) > 10:
        return None, "Informe no máximo 10 códigos de CID."
    for p in partes:
        if not _CID.fullmatch(p):
            return None, "CID inválido: \"%s\". Exemplos: F84.0, F90.0, 6A02." % p[:12]
    unicos = list(dict.fromkeys(partes))
    return ", ".join(unicos), None


# ---------- Datas e idade ----------
def ler_data(texto):
    try:
        return date.fromisoformat((texto or "").strip())
    except ValueError:
        return None


def calcular_idade(nascimento_iso, hoje=None):
    """Idade em anos completos, ou None se a data não for válida."""
    nasc = ler_data(nascimento_iso)
    if nasc is None:
        return None
    hoje = hoje or date.today()
    return hoje.year - nasc.year - ((hoje.month, hoje.day) < (nasc.month, nasc.day))


# ---------- E-mail ----------
def ler_email(texto):
    t = (texto or "").strip().lower()
    if not t:
        return None, None
    if len(t) > 100 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]{2,}", t):
        return None, "E-mail inválido."
    return t, None


# ---------- Formulário completo ----------
def _vazio_para_none(texto):
    return texto or None


def _ler_responsavel(form, n, obrigatorio):
    """Lê o bloco r{n}_*. Devolve (dados ou None, erros)."""
    p = "r%d_" % n
    nome = limpar_nome(form.get(p + "nome"), 80)
    cpf_txt, tel_txt = form.get(p + "cpf", ""), form.get(p + "telefone", "")
    email_txt, parentesco = form.get(p + "email", ""), (form.get(p + "parentesco") or "").strip()
    financeiro = form.get(p + "financeiro") == "1"
    preenchido = any([nome, so_digitos(cpf_txt), so_digitos(tel_txt), email_txt.strip(), parentesco, financeiro])
    if not preenchido and not obrigatorio:
        return None, []
    rotulo = "Responsável %d" % n
    erros = []
    if not nome:
        erros.append("%s: informe o nome." % rotulo)
    cpf, e = ler_cpf(cpf_txt)
    if e:
        erros.append("%s: %s" % (rotulo, e))
    telefone, e = ler_telefone(tel_txt)
    if e:
        erros.append("%s: %s" % (rotulo, e))
    if obrigatorio and not telefone and not e:
        erros.append("%s: informe o telefone." % rotulo)
    email, e = ler_email(email_txt)
    if e:
        erros.append("%s: %s" % (rotulo, e))
    if parentesco and parentesco not in PARENTESCOS:
        erros.append("%s: parentesco inválido." % rotulo)
    return {"nome": nome, "cpf": cpf, "parentesco": parentesco or None, "telefone": telefone,
            "email": email, "financeiro": 1 if financeiro else 0}, erros


def ler_formulario(form, convenios_ativos, hoje=None, termo_versao_atual=1):
    """Lê o formulário de cadastro do paciente.

    `convenios_ativos`: conjunto com os ids dos convênios ativos.
    Devolve (dados, erros). Se `erros` não estiver vazia, nada deve ser gravado.
    `dados` tem as colunas do paciente + "responsaveis" (lista) + "confirmar_homonimo".
    """
    hoje = hoje or date.today()
    erros = []
    dados = {"nome": limpar_nome(form.get("nome"), 80)}
    if len(dados["nome"]) < 2:
        erros.append("Informe o nome completo do paciente.")

    nasc = ler_data(form.get("data_nascimento"))
    idade = None
    if nasc is None:
        erros.append("Informe a data de nascimento.")
        dados["data_nascimento"] = None
    elif nasc > hoje:
        erros.append("A data de nascimento não pode ser no futuro.")
        dados["data_nascimento"] = None
    else:
        idade = calcular_idade(nasc.isoformat(), hoje)
        if idade > IDADE_MAXIMA:
            erros.append("Confira a data de nascimento: a idade passaria de %d anos." % IDADE_MAXIMA)
        dados["data_nascimento"] = nasc.isoformat()

    servico = form.get("servico", "")
    if servico not in SERVICOS:
        erros.append("Escolha o tipo de atendimento.")
    dados["servico"] = servico

    for campo, leitor in (("cpf", ler_cpf), ("cep", ler_cep), ("cid", ler_cid)):
        valor, e = leitor(form.get(campo, ""))
        dados[campo] = valor
        if e:
            erros.append(e)
    for campo, rotulo in (("telefone", "Telefone"), ("emerg_telefone", "Telefone de emergência")):
        valor, e = ler_telefone(form.get(campo, ""), rotulo)
        dados[campo] = valor
        if e:
            erros.append(e)

    rg = re.sub(r"\s+", "", form.get("rg", "")).upper()
    if rg and not re.fullmatch(r"[0-9A-Z.\-/]{3,20}", rg):
        erros.append("RG inválido: use números e letras, até 20 caracteres.")
        rg = ""
    dados["rg"] = _vazio_para_none(rg)

    for campo, rotulo, limite in TEXTOS:
        bruto = limpar_nome(form.get(campo), 1000)
        if len(bruto) > limite:
            erros.append("%s: no máximo %d caracteres." % (rotulo, limite))
            bruto = bruto[:limite]
        dados[campo] = _vazio_para_none(bruto)
    uf = (form.get("uf") or "").strip().upper()
    if uf and uf not in UFS:
        erros.append("Estado (UF) inválido.")
        uf = ""
    dados["uf"] = _vazio_para_none(uf)
    obs = (form.get("obs_adm") or "").strip()
    if len(obs) > 500:
        erros.append("Observações administrativas: no máximo 500 caracteres.")
        obs = obs[:500]
    dados["obs_adm"] = _vazio_para_none(obs)

    forma = form.get("forma_pagamento", "particular")
    if forma not in FORMAS_PAGAMENTO:
        erros.append("Escolha particular ou convênio.")
        forma = "particular"
    dados["forma_pagamento"] = forma
    dados["convenio_id"] = None
    if forma == "convenio":
        try:
            cid_conv = int(form.get("convenio_id", ""))
        except ValueError:
            cid_conv = None
        if cid_conv in convenios_ativos:
            dados["convenio_id"] = cid_conv
        else:
            erros.append("Escolha um convênio da lista (cadastre-o antes, no menu Convênios, se não estiver nela).")
    else:
        dados["carteirinha"] = None

    termo = (form.get("termo_data") or "").strip()
    dados["termo_data"] = None
    if termo:
        t = ler_data(termo)
        if t is None or t > hoje:
            erros.append("Data do termo de consentimento inválida (não pode ser no futuro).")
        else:
            dados["termo_data"] = t.isoformat()
    dados["termo_versao"] = termo_versao_atual if dados["termo_data"] else None

    menor = idade is None or idade < MAIORIDADE
    responsaveis = []
    for n in range(1, MAX_RESPONSAVEIS + 1):
        resp, e = _ler_responsavel(form, n, obrigatorio=(n == 1 and menor))
        erros.extend(e)
        if resp is not None:
            responsaveis.append(resp)
    if sum(r["financeiro"] for r in responsaveis) > 1:
        erros.append("Marque só um responsável como responsável financeiro.")
    dados["responsaveis"] = responsaveis
    dados["confirmar_homonimo"] = form.get("confirmar_homonimo") == "1"
    return dados, erros
