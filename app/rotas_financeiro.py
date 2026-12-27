"""Financeiro: cobranças, pagamentos (totais ou parciais) e recibos para impressão.

Regras de quem pode o quê ficam em permissoes.py; aqui só se aplica. Valores em centavos (veja financeiro.py).
O recibo é só uma página para imprimir: o programa não guarda PDF nem emite documento fiscal.
"""
from datetime import date, datetime
from math import ceil

from flask import Blueprint, redirect, render_template, request, url_for

from . import cadastro, db, financeiro, permissoes, rotas, termo
from .seguranca import csrf_ok, financeiro_obrigatorio, negar, usuario_atual

bp = Blueprint("financeiro", __name__)

POR_PAGINA = 50
FILTROS = {"abertas": "Em aberto", "vencidas": "Vencidas", "pagas": "Pagas", "canceladas": "Canceladas", "todas": "Todas"}
MENSAGENS = {
    "cobranca_criada": ("Cobrança criada.", True),
    "pagamento_ok": ("Pagamento registrado.", True),
    "cancelada": ("Cobrança cancelada.", True),
    "estornado": ("Pagamento estornado.", True),
    "pg_invalido": ("Confira o valor, a forma de pagamento e a data (não pode ser no futuro).", False),
    "pg_acima": ("O valor é maior que o saldo da cobrança.", False),
    "pg_ja_paga": ("Esta cobrança já está paga.", False),
    "pg_cancelada": ("Esta cobrança está cancelada.", False),
    "cancelamento_invalido": ("Escolha o motivo do cancelamento.", False),
    "tem_pagamento": ("Esta cobrança tem pagamento registrado. Estorne o pagamento antes de cancelar.", False),
    "estorno_invalido": ("Escolha o motivo do estorno.", False),
    "estorno_nao_feito": ("Este pagamento já foi estornado.", False),
}


def _agora():
    return datetime.now().isoformat(sep=" ", timespec="seconds")


def _data_ou_none(texto):
    """Data ISO válida (ano entre 2000 e 2100) ou None."""
    try:
        d = date.fromisoformat((texto or "").strip())
    except ValueError:
        return None
    return d.isoformat() if 2000 <= d.year <= 2100 else None


def _enriquecer(c, hoje_iso):
    c["saldo"] = financeiro.saldo(c["valor_centavos"], c["pago"])
    c["situacao"] = financeiro.situacao(c, hoje_iso)
    return c


def _cobranca_visivel(cid):
    """(cobrança, resposta). Resposta não vazia = devolver (não existe ou o perfil não pode ver)."""
    c = db.obter_cobranca(cid)
    if c is None:
        return None, redirect(url_for("financeiro.lista"))
    if not permissoes.pode_ver_cobranca(usuario_atual(), c):
        return None, negar()
    return _enriquecer(c, rotas.hoje().isoformat()), None


def _so_gestores():
    """None se pode gerir cobranças; senão a resposta de acesso negado."""
    return None if permissoes.pode_gerir_cobrancas(usuario_atual()) else negar()


def init_filtros(app):
    app.jinja_env.filters["real"] = financeiro.formatar_valor
    app.jinja_env.filters["valor_campo"] = financeiro.valor_para_campo
    app.jinja_env.globals["situacoes_cobranca"] = financeiro.SITUACOES


# ---------- Lista ----------
@bp.get("/cobrancas")
@financeiro_obrigatorio
def lista():
    u = usuario_atual()
    escopo = permissoes.escopo_financeiro(u)
    hoje_iso = rotas.hoje().isoformat()
    situacao = request.args.get("situacao", "abertas")
    if situacao not in FILTROS:
        situacao = "abertas"
    busca = cadastro.limpar_nome(request.args.get("q"), 60)
    de, ate = _data_ou_none(request.args.get("de")), _data_ou_none(request.args.get("ate"))
    try:
        pagina = int(request.args.get("pagina", "1"))
    except ValueError:
        pagina = 1
    filtros = dict(situacao=situacao, hoje=hoje_iso, busca=cadastro.chave_nome(busca), de=de, ate=ate, prof_id=escopo)
    total = db.contar_cobrancas(**filtros)
    paginas = max(1, ceil(total / POR_PAGINA))
    pagina = min(max(1, pagina), paginas)
    linhas = [_enriquecer(c, hoje_iso) for c in db.listar_cobrancas(
        limite=POR_PAGINA, deslocamento=(pagina - 1) * POR_PAGINA, **filtros)]

    def link(p):
        return url_for("financeiro.lista", situacao=situacao, q=busca or None, de=de, ate=ate, pagina=p)

    msg, msg_ok = MENSAGENS.get(request.args.get("msg"), (None, False))
    return render_template(
        "cobrancas.html", cobrancas=linhas, resumo=db.resumo_financeiro(hoje_iso, hoje_iso[:7], escopo),
        filtros_nomes=FILTROS, situacao=situacao, q=busca, de=de, ate=ate, total=total, pagina=pagina,
        paginas=paginas, link=link, pode_gerir=permissoes.pode_gerir_cobrancas(u), escopo=escopo,
        msg=msg, msg_ok=msg_ok, filtrado=bool(busca or de or ate or situacao != "abertas"))


# ---------- Nova cobrança ----------
def _tela_nova(valores, erros, codigo=200, paciente=None, atendimento=None):
    return render_template("cobranca_form.html", v=valores, erros=erros, paciente=paciente, atendimento=atendimento,
                           pacientes=[] if paciente else db.listar_pacientes(False), hoje=rotas.hoje().isoformat(),
                           limite_descricao=financeiro.LIMITE_DESCRICAO), codigo


def _atendimento_cobravel(aid, pid=None):
    """(atendimento, erro). Um atendimento só tem uma cobrança ativa e não se cobra o que foi cancelado."""
    a = db.obter_atendimento(aid)
    if a is None or (pid is not None and a["paciente_id"] != pid):
        return None, "O atendimento escolhido não existe para este paciente."
    if a["status"] == "cancelado":
        return None, "Este atendimento foi cancelado."
    if db.obter_cobranca_do_atendimento(aid):
        return None, "Este atendimento já tem uma cobrança ativa."
    return a, None


@bp.get("/cobrancas/nova")
@financeiro_obrigatorio
def nova():
    negado = _so_gestores()
    if negado:
        return negado
    valores = {"descricao": "", "valor": "", "vencimento": rotas.hoje().isoformat()}
    paciente = atendimento = None
    erros = {}
    aid = request.args.get("aid", type=int)
    pid = request.args.get("pid", type=int)
    if aid:
        a, erro = _atendimento_cobravel(aid)
        if erro:
            return redirect(url_for("principal.atendimento", aid=aid, msg="cobranca_nao_cria"))
        atendimento, pid = a, a["paciente_id"]
        valores["descricao"] = "%s em %s" % (a["tipo"], rotas.br_data(a["data"]))
        valores["vencimento"] = max(a["data"], rotas.hoje().isoformat()) if a["status"] == "agendado" else rotas.hoje().isoformat()
    if pid:
        paciente = db.obter_paciente(pid)
        if not paciente or not paciente["ativo"]:
            return redirect(url_for("financeiro.lista"))
        valores["pid"] = str(pid)
    return _tela_nova(valores, erros, 200, paciente, atendimento)


@bp.post("/cobrancas/nova")
@financeiro_obrigatorio
def nova_salvar():
    if not csrf_ok():
        return "Pedido inválido.", 400
    negado = _so_gestores()
    if negado:
        return negado
    u = usuario_atual()
    form = request.form
    valores = {"pid": form.get("pid", ""), "aid": form.get("aid", ""),
               "descricao": cadastro.limpar_nome(form.get("descricao"), financeiro.LIMITE_DESCRICAO),
               "valor": form.get("valor", "").strip()[:20], "vencimento": form.get("vencimento", "")}
    erros = {}
    try:
        pid = int(valores["pid"])
    except ValueError:
        pid = 0
    paciente = db.obter_paciente(pid) if pid else None
    if not paciente or not paciente["ativo"]:
        erros["pid"] = "Escolha o paciente."
        paciente = None
    aid = None
    atendimento = None
    if valores["aid"]:
        try:
            aid = int(valores["aid"])
        except ValueError:
            aid = 0
        atendimento, erro = _atendimento_cobravel(aid, pid)
        if erro:
            erros["aid"] = erro
    if not valores["descricao"]:
        erros["descricao"] = "Descreva a cobrança (exemplo: Sessão de fonoaudiologia, 12/11)."
    centavos, erro_valor = financeiro.ler_valor(valores["valor"])
    if erro_valor:
        erros["valor"] = erro_valor
    vencimento = _data_ou_none(valores["vencimento"])
    if not vencimento:
        erros["vencimento"] = "Informe uma data de vencimento válida."
    if erros:
        return _tela_nova(valores, erros, 400, paciente if form.get("fixo") else None, atendimento)
    cid = db.criar_cobranca(pid, aid, valores["descricao"], centavos, vencimento, u["usuario"], _agora())
    db.registrar_acesso(u["usuario"], "cobranca_criada",
                        "cobranca %d, %s, vence %s" % (cid, financeiro.formatar_valor(centavos), vencimento), pid)
    return redirect(url_for("financeiro.ver", cid=cid, msg="cobranca_criada"))


# ---------- Detalhe ----------
@bp.get("/cobrancas/<int:cid>")
@financeiro_obrigatorio
def ver(cid):
    c, resposta = _cobranca_visivel(cid)
    if resposta is not None:
        return resposta
    u = usuario_atual()
    db.registrar_acesso(u["usuario"], "cobranca_aberta", "cobranca %d" % cid, c["paciente_id"])
    pagamentos = db.listar_pagamentos(cid)
    gerir = permissoes.pode_gerir_cobrancas(u)
    ativos = [p for p in pagamentos if not p["estornado_em"]]
    msg, msg_ok = MENSAGENS.get(request.args.get("msg"), (None, False))
    return render_template(
        "cobranca.html", c=c, pagamentos=pagamentos, formas=financeiro.FORMAS,
        motivos_cancelamento=financeiro.MOTIVOS_CANCELAMENTO, motivos_estorno=financeiro.MOTIVOS_ESTORNO,
        hoje=rotas.hoje().isoformat(), pode_pagar=gerir and c["situacao"] in ("aberta", "parcial", "vencida"),
        pode_cancelar=gerir and c["status"] == "ativa" and not ativos,
        tem_pagamento_ativo=bool(ativos), pode_estornar=permissoes.pode_estornar_pagamento(u) and c["status"] == "ativa",
        msg=msg, msg_ok=msg_ok)


def _voltar(cid, msg):
    return redirect(url_for("financeiro.ver", cid=cid, msg=msg))


# ---------- Pagamento ----------
@bp.post("/cobrancas/<int:cid>/pagamento")
@financeiro_obrigatorio
def pagamento(cid):
    if not csrf_ok():
        return "Pedido inválido.", 400
    negado = _so_gestores()
    if negado:
        return negado
    c, resposta = _cobranca_visivel(cid)
    if resposta is not None:
        return resposta
    u = usuario_atual()
    centavos, erro = financeiro.ler_valor(request.form.get("valor"))
    forma = request.form.get("forma", "")
    pago_em = _data_ou_none(request.form.get("data"))
    if erro or forma not in financeiro.FORMAS or not pago_em or pago_em > rotas.hoje().isoformat():
        return _voltar(cid, "pg_invalido")
    pgid, motivo = db.registrar_pagamento(cid, centavos, forma, pago_em, u["usuario"], _agora())
    if motivo:
        return _voltar(cid, {"acima_do_saldo": "pg_acima", "ja_paga": "pg_ja_paga",
                             "cobranca_cancelada": "pg_cancelada"}.get(motivo, "pg_invalido"))
    db.registrar_acesso(u["usuario"], "pagamento_registrado",
                        "pagamento %d, cobranca %d, %s, %s" % (pgid, cid, financeiro.formatar_valor(centavos),
                                                               financeiro.FORMAS[forma]), c["paciente_id"])
    return _voltar(cid, "pagamento_ok")


# ---------- Cancelamento e estorno ----------
@bp.post("/cobrancas/<int:cid>/cancelar")
@financeiro_obrigatorio
def cancelar(cid):
    if not csrf_ok():
        return "Pedido inválido.", 400
    negado = _so_gestores()
    if negado:
        return negado
    c, resposta = _cobranca_visivel(cid)
    if resposta is not None:
        return resposta
    u = usuario_atual()
    motivo = request.form.get("motivo", "")
    if motivo not in financeiro.MOTIVOS_CANCELAMENTO:
        return _voltar(cid, "cancelamento_invalido")
    if c["status"] != "ativa":
        return _voltar(cid, "pg_cancelada")
    if not db.cancelar_cobranca(cid, motivo, u["usuario"], _agora()):
        return _voltar(cid, "tem_pagamento")
    db.registrar_acesso(u["usuario"], "cobranca_cancelada",
                        "cobranca %d, %s, motivo: %s" % (cid, financeiro.formatar_valor(c["valor_centavos"]),
                                                         financeiro.MOTIVOS_CANCELAMENTO[motivo]), c["paciente_id"])
    return _voltar(cid, "cancelada")


@bp.post("/pagamentos/<int:pgid>/estornar")
@financeiro_obrigatorio
def estornar(pgid):
    if not csrf_ok():
        return "Pedido inválido.", 400
    u = usuario_atual()
    if not permissoes.pode_estornar_pagamento(u):
        return negar()
    pg = db.obter_pagamento(pgid)
    if pg is None:
        return redirect(url_for("financeiro.lista"))
    c, resposta = _cobranca_visivel(pg["cobranca_id"])
    if resposta is not None:
        return resposta
    motivo = request.form.get("motivo", "")
    if motivo not in financeiro.MOTIVOS_ESTORNO:
        return _voltar(c["id"], "estorno_invalido")
    if not db.estornar_pagamento(pgid, motivo, u["usuario"], _agora()):
        return _voltar(c["id"], "estorno_nao_feito")
    db.registrar_acesso(u["usuario"], "pagamento_estornado",
                        "pagamento %d, cobranca %d, %s, motivo: %s" % (
                            pgid, c["id"], financeiro.formatar_valor(pg["valor_centavos"]),
                            financeiro.MOTIVOS_ESTORNO[motivo]), c["paciente_id"])
    return _voltar(c["id"], "estornado")


# ---------- Recibo (só para imprimir) ----------
@bp.get("/pagamentos/<int:pgid>/recibo")
@financeiro_obrigatorio
def recibo(pgid):
    pg = db.obter_pagamento(pgid)
    if pg is None:
        return redirect(url_for("financeiro.lista"))
    c, resposta = _cobranca_visivel(pg["cobranca_id"])
    if resposta is not None:
        return resposta
    u = usuario_atual()
    paciente = db.obter_paciente(c["paciente_id"])
    responsavel = db.obter_responsavel_financeiro(c["paciente_id"])
    if responsavel:
        # o CPF só aparece para quem pode ver o CPF dos responsáveis
        responsavel = (permissoes.filtrar_responsaveis(u, [responsavel]) or [None])[0]
    pagador = (responsavel or {}).get("nome") or paciente["nome"]
    pagador_cpf = (responsavel or {}).get("cpf") or ""
    via = db.contar_vias_do_recibo(pgid) + 1
    db.registrar_acesso(u["usuario"], "recibo_aberto", "pagamento %d, cobranca %d" % (pgid, c["id"]), c["paciente_id"])
    return render_template(
        "recibo.html", pg=pg, c=c, paciente=paciente, pagador=pagador, pagador_cpf=pagador_cpf,
        extenso=financeiro.por_extenso(pg["valor_centavos"]), forma=financeiro.FORMAS.get(pg["forma"], pg["forma"]),
        clinica=termo.dados_da_clinica(db.obter_config), via=via, saldo=c["saldo"], hoje=rotas.hoje())
