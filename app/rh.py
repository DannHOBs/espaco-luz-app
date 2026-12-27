"""RH: leitura e conferência do cadastro de colaboradores (quem trabalha na clínica).

Regras de quem pode o quê ficam em permissoes.py (pode_gerir_rh: só o administrador). Aqui só se confere o que foi
digitado, do mesmo jeito que o cadastro de pacientes (cadastro.py): CPF com dígitos verificadores, datas válidas,
telefone com DDD. O CPF é obrigatório e único; o banco também recusa repetir.
"""
from datetime import date

from . import cadastro

# Sugestões que aparecem enquanto se digita a profissão (pode digitar outra).
PROFISSOES = (
    "Psicólogo(a)", "Neuropsicólogo(a)", "Fonoaudiólogo(a)", "Terapeuta ocupacional", "Fisioterapeuta",
    "Psicopedagogo(a)", "Nutricionista", "Médico(a)", "Aplicador(a) ABA", "Recepcionista",
    "Auxiliar administrativo(a)", "Auxiliar de limpeza",
)

# Conselhos profissionais mais comuns na clínica. "Nenhum" = profissão sem conselho (recepção, por exemplo).
CONSELHOS = {
    "CRP": "CRP – Psicologia",
    "CRFa": "CRFa – Fonoaudiologia",
    "CREFITO": "CREFITO – Fisioterapia e Terapia Ocupacional",
    "CRM": "CRM – Medicina",
    "CRN": "CRN – Nutrição",
    "CRESS": "CRESS – Serviço Social",
    "COREN": "COREN – Enfermagem",
    "CREF": "CREF – Educação Física",
    "Outro": "Outro conselho",
}

# Campos de texto simples: (nome do campo, rótulo, tamanho máximo).
TEXTOS = (("rg", "RG", 20), ("cargo", "Cargo ou função", 60), ("conselho_numero", "Número no conselho", 20))

# Nomes legíveis dos campos, usados no registro de acessos (só o NOME do campo que mudou, nunca o valor).
NOMES_DOS_CAMPOS = {
    "nome": "nome", "cpf": "CPF", "rg": "RG", "nascimento": "nascimento", "profissao": "profissão",
    "conselho_sigla": "conselho", "conselho_numero": "número no conselho", "conselho_uf": "UF do conselho",
    "cargo": "cargo", "telefone": "telefone", "email": "e-mail", "admissao": "admissão",
    "desligamento": "desligamento", "ativo": "situação",
}


def _data(texto, rotulo, erros, minimo_ano=1900, hoje=None, futuro_ok=False):
    """Data ISO ou None (em branco). Data inválida, antes de 1900 ou no futuro (quando não pode) vira erro."""
    t = (texto or "").strip()
    if not t:
        return None
    d = cadastro.ler_data(t)
    hoje = hoje or date.today()
    if d is None or d.year < minimo_ano or (not futuro_ok and d > hoje):
        erros.append("%s inválida." % rotulo)
        return None
    return d.isoformat()


def ler_formulario(form, hoje=None, editando=False):
    """(dados, erros). 'dados' é o que vai para o banco; 'erros' é a lista de textos prontos para mostrar."""
    hoje = hoje or date.today()
    erros = []
    dados = {}

    nome = cadastro.limpar_nome(form.get("nome"), 80)
    if len(nome) < 3:
        erros.append("Informe o nome completo.")
    dados["nome"] = nome

    cpf_digitado = (form.get("cpf") or "").strip()
    cpf, erro = cadastro.ler_cpf(cpf_digitado)
    if not cpf_digitado:
        erros.append("Informe o CPF.")
    elif erro:
        erros.append(erro)
    dados["cpf"] = cpf

    profissao = cadastro.limpar_nome(form.get("profissao"), 60)
    if len(profissao) < 3:
        erros.append("Informe a profissão.")
    dados["profissao"] = profissao

    for campo, _rotulo, limite in TEXTOS:
        dados[campo] = cadastro.limpar_nome(form.get(campo), limite) or None

    sigla = (form.get("conselho_sigla") or "").strip()
    if sigla and sigla not in CONSELHOS:
        erros.append("Escolha o conselho profissional da lista.")
        sigla = ""
    dados["conselho_sigla"] = sigla or None
    uf = (form.get("conselho_uf") or "").strip().upper()
    if uf and uf not in cadastro.UFS:
        erros.append("Escolha o estado (UF) do conselho da lista.")
        uf = ""
    dados["conselho_uf"] = uf or None
    if sigla and not (dados["conselho_numero"] and uf):
        erros.append("Para o conselho %s, informe o número e o estado (UF) do registro." % sigla)
    if not sigla:
        dados["conselho_numero"] = dados["conselho_uf"] = None

    dados["telefone"], erro = cadastro.ler_telefone(form.get("telefone"))
    if erro:
        erros.append(erro)
    dados["email"], erro = cadastro.ler_email(form.get("email"))
    if erro:
        erros.append(erro)

    dados["nascimento"] = _data(form.get("nascimento"), "Data de nascimento", erros, hoje=hoje)
    dados["admissao"] = _data(form.get("admissao"), "Data de admissão", erros, minimo_ano=1950, hoje=hoje,
                              futuro_ok=True)
    if editando:
        dados["ativo"] = form.get("ativo") == "1"
        dados["desligamento"] = _data(form.get("desligamento"), "Data de desligamento", erros, minimo_ano=1950,
                                      hoje=hoje, futuro_ok=True)
        if dados["desligamento"] and dados["admissao"] and dados["desligamento"] < dados["admissao"]:
            erros.append("A data de desligamento não pode ser antes da admissão.")
        if dados["ativo"]:
            dados["desligamento"] = None
    else:
        dados["ativo"] = True
        dados["desligamento"] = None
    return dados, erros


def para_o_formulario(colaborador):
    """Valores do banco no formato da tela (CPF e telefone com pontuação)."""
    v = {k: ("" if val is None else val) for k, val in colaborador.items()}
    v["cpf"] = cadastro.formatar_cpf(colaborador.get("cpf"))
    v["telefone"] = cadastro.formatar_telefone(colaborador.get("telefone"))
    v["ativo"] = "1" if colaborador.get("ativo") else ""
    return v


def campos_alterados(antes, depois):
    """Nomes legíveis dos campos que mudaram (para o registro de acessos, sem os valores)."""
    mudou = []
    for campo, nome in NOMES_DOS_CAMPOS.items():
        if campo in depois and (antes.get(campo) or None) != (depois.get(campo) or None):
            if campo == "ativo" and bool(antes.get("ativo")) == bool(depois.get("ativo")):
                continue
            mudou.append(nome)
    return mudou


def conselho_legivel(c):
    """Texto como "CRP 06/12345 (SP)", ou "" quando não há conselho."""
    if not c.get("conselho_sigla"):
        return ""
    return "%s %s (%s)" % (c["conselho_sigla"], c.get("conselho_numero") or "", c.get("conselho_uf") or "")
