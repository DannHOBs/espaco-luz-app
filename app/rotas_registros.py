"""Registro de treino de habilidade (passo 17): catálogo de habilidades, registros do paciente e sessões.

Regras de quem pode o quê: permissoes.py. Cálculos (critério, gráfico) e leitura dos formulários: habilidades.py.
O registro de acessos recebe só números (paciente, registro, sessão, atendimento): nunca o objetivo, os passos,
as observações nem os acertos.
"""
from datetime import date, datetime

from flask import Blueprint, redirect, render_template, request, url_for

from . import db, permissoes
from . import habilidades as hab
from .seguranca import csrf_ok, login_obrigatorio, negar, perfil_obrigatorio, usuario_atual

bp = Blueprint("registros", __name__)

MENSAGENS = {
    "registro_criado": ("Registro criado. Agora é só lançar as sessões.", True),
    "registro_editado": ("Registro atualizado. A versão anterior ficou guardada no histórico.", True),
    "registro_sem_mudanca": ("Nada mudou no registro, então nada foi gravado.", True),
    "registro_encerrado": ("Registro encerrado. Ele continua guardado e pode ser reaberto.", True),
    "registro_reaberto": ("Registro reaberto: já dá para lançar sessões de novo.", True),
    "sessao_ok": ("Sessão registrada.", True),
    "sessao_editada": ("Sessão corrigida. A versão anterior ficou guardada no histórico.", True),
    "sessao_sem_mudanca": ("Nada mudou na sessão, então nada foi gravado.", True),
    "registro_fechado": ("Este registro está encerrado: reabra-o para lançar ou corrigir sessões.", False),
}
MENSAGENS_ATENDIMENTO = {
    "sessao_ja_existe": ("Este atendimento já tem sessão lançada nesse registro. Para mudar, corrija a sessão.", False),
    "sessao_sem_atendimento": ("Só dá para lançar sessão de atendimento agendado ou realizado, de hoje para trás.",
                               False),
    "sessao_ok": ("Sessão do registro de habilidade lançada.", True),
}
MENSAGENS_ADMIN = {
    "hab_criada": ("Habilidade cadastrada.", True),
    "hab_salva": ("Habilidade atualizada. Os registros já criados continuam com as tentativas e o critério de antes.",
                  True),
    "hab_invalida": ("Confira os campos: nome de 2 a 80 caracteres, critério e tentativas de 1 a 5.", False),
    "hab_duplicada": ("Já existe uma habilidade com esse nome.", False),
}


def _agora():
    return datetime.now().isoformat(sep=" ", timespec="seconds")


def _hoje():
    return date.today()


# ---------------------------------------------------------------- catálogo (administrador)
@bp.get("/admin/habilidades")
@perfil_obrigatorio("administrador")
def habilidades():
    texto, ok = MENSAGENS_ADMIN.get(request.args.get("msg"), (None, False))
    return render_template("habilidades.html", habilidades=db.listar_habilidades(), criterios=hab.CRITERIOS,
                           tentativas_max=hab.TENTATIVAS_MAX, msg=texto, msg_ok=ok)


@bp.post("/admin/habilidades/nova")
@perfil_obrigatorio("administrador")
def habilidade_nova():
    if not csrf_ok():
        return "Pedido inválido.", 400
    dados, erro = hab.ler_habilidade(request.form)
    if erro:
        return redirect(url_for("registros.habilidades", msg="hab_invalida"))
    u = usuario_atual()
    try:
        hid = db.criar_habilidade(dados["nome"], dados["criterio"], dados["tentativas"], u["usuario"], _agora())
    except db.HabilidadeDuplicadaError:
        return redirect(url_for("registros.habilidades", msg="hab_duplicada"))
    db.registrar_acesso(u["usuario"], "habilidade_criada", "habilidade %d" % hid)
    return redirect(url_for("registros.habilidades", msg="hab_criada"))


@bp.post("/admin/habilidades/<int:hid>")
@perfil_obrigatorio("administrador")
def habilidade_salvar(hid):
    if not csrf_ok():
        return "Pedido inválido.", 400
    if not db.obter_habilidade(hid):
        return redirect(url_for("registros.habilidades"))
    dados, erro = hab.ler_habilidade(request.form)
    if erro:
        return redirect(url_for("registros.habilidades", msg="hab_invalida"))
    try:
        db.atualizar_habilidade(hid, dados["nome"], dados["criterio"], dados["tentativas"],
                                request.form.get("ativo") == "1")
    except db.HabilidadeDuplicadaError:
        return redirect(url_for("registros.habilidades", msg="hab_duplicada"))
    db.registrar_acesso(usuario_atual()["usuario"], "habilidade_alterada", "habilidade %d" % hid)
    return redirect(url_for("registros.habilidades", msg="hab_salva"))


# ---------------------------------------------------------------- partes usadas por outras telas
def registros_da_ficha(usuario, pid, paciente_ativo):
    """Registros para a aba "Registros" da ficha, já com o gráfico. O que a trava não deixa ler vem só com a
    especialidade: habilidade, objetivo e resultados nem chegam à tela."""
    regras = db.obter_regras()
    itens = []
    for r in db.listar_registros_habilidade(pid):
        if not permissoes.pode_ler_registro_habilidade(usuario, r, regras):
            itens.append({"visivel": False, "autor_especialidade": r["autor_especialidade"]})
            continue
        r["visivel"] = True
        r.update(hab.resumo(r, db.listar_sessoes_registro(r["id"])))
        r["criterio_nome"] = hab.CRITERIOS.get(r["criterio"], r["criterio"])
        r["pode_lancar"] = (bool(paciente_ativo) and r["encerrado_em"] is None
                            and permissoes.pode_lancar_sessao(usuario, r, regras))
        itens.append(r)
    db.registrar_acesso(usuario["usuario"], "registros_habilidade_abertos", "paciente %d" % pid, pid)
    return itens


def sessoes_das_evolucoes(usuario, relatorios):
    """{atendimento: [sessões]} para mostrar, em cada evolução, os acertos lançados no mesmo atendimento.
    Só entram as sessões de registros que o perfil pode ler."""
    regras = db.obter_regras()
    por_atendimento = {}
    for s in db.listar_sessoes_dos_atendimentos([r.get("agendamento_id") for r in relatorios]):
        if permissoes.pode_ler_registro_habilidade(usuario, s, regras):
            por_atendimento.setdefault(s["agendamento_id"], []).append(s)
    return por_atendimento


def _atendimento_aceita_sessao(a):
    return a["status"] in ("agendado", "realizado") and a["data"] <= _hoje().isoformat()


def registros_do_atendimento(usuario, a, paciente_ativo):
    """Registros em andamento do paciente, para a tela do atendimento: cada um com a sessão já lançada neste
    atendimento (se houver) e se o perfil pode lançar agora."""
    if not permissoes.pode_ver_conteudo_clinico(usuario):
        return []
    regras = db.obter_regras()
    itens = []
    aceita = bool(paciente_ativo) and _atendimento_aceita_sessao(a)
    for r in db.listar_registros_habilidade(a["paciente_id"]):
        if r["encerrado_em"] is not None or not permissoes.pode_ler_registro_habilidade(usuario, r, regras):
            continue
        sessao = db.obter_sessao_do_atendimento(r["id"], a["id"])
        itens.append({"id": r["id"], "habilidade_nome": r["habilidade_nome"], "tentativas": r["tentativas"],
                      "sessao": sessao,
                      "sessao_editavel": bool(sessao) and permissoes.pode_editar_sessao(usuario, sessao),
                      "pode_lancar": sessao is None and aceita and permissoes.pode_lancar_sessao(usuario, r, regras)})
    return itens


# ---------------------------------------------------------------- registro do paciente
def _paciente_ativo(pid):
    """(paciente, resposta). Resposta não vazia = devolver (não existe ou está arquivado)."""
    p = db.obter_paciente(pid)
    if not p:
        return None, redirect(url_for("principal.pacientes"))
    if not p["ativo"]:
        return None, redirect(url_for("principal.ficha", pid=pid))
    return p, None


def _registro_legivel(rid):
    """(registro, resposta). Resposta não vazia = devolver (não existe ou a trava não deixa ler)."""
    r = db.obter_registro_habilidade(rid)
    if r is None:
        return None, redirect(url_for("principal.pacientes"))
    if not permissoes.pode_ler_registro_habilidade(usuario_atual(), r, db.obter_regras()):
        return None, negar()
    return r, None


def _form_registro(p, f, habilidades_ativas, registro=None, erros=(), status=200):
    return render_template(
        "registro_form.html", p=p, f=f, registro=registro, habilidades=habilidades_ativas, erros=erros,
        criterios=hab.CRITERIOS, numero_de_passos=hab.NUMERO_DE_PASSOS, tentativas_max=hab.TENTATIVAS_MAX,
        pode_gerir_habilidades=permissoes.pode_gerir_habilidades(usuario_atual())), status


def _campos_em_branco():
    f = {c: "" for c in db.CAMPOS_DO_REGISTRO}
    f.update(dominio_pct=hab.DOMINIO_PADRAO[0], dominio_sessoes=hab.DOMINIO_PADRAO[1], habilidade_id="",
             tentativas="")
    return f


@bp.route("/paciente/<int:pid>/registros/novo", methods=["GET", "POST"])
@login_obrigatorio
def registro_novo(pid):
    u = usuario_atual()
    if not permissoes.pode_registrar_habilidade(u):
        return negar()
    p, resposta = _paciente_ativo(pid)
    if resposta:
        return resposta
    ativas = db.listar_habilidades(apenas_ativas=True)
    if request.method == "GET":
        f = _campos_em_branco()
        escolhida = request.args.get("habilidade", type=int)
        if escolhida:
            f["habilidade_id"] = escolhida
        return _form_registro(p, f, ativas)
    if not csrf_ok():
        return "Pedido inválido.", 400
    habilidade = db.obter_habilidade(request.form.get("habilidade_id", type=int) or 0)
    campos, erros = hab.ler_registro(request.form, habilidade)
    tentativas_texto = request.form.get("tentativas", "")
    tentativas = hab.ler_inteiro(tentativas_texto, 1, hab.TENTATIVAS_MAX) if tentativas_texto else (
        habilidade["tentativas"] if habilidade else None)
    if habilidade is None or not habilidade["ativo"]:
        erros.insert(0, "Escolha uma habilidade ativa.")
    if tentativas is None:
        erros.append("As tentativas por sessão vão de 1 a %d." % hab.TENTATIVAS_MAX)
    if erros:
        f = dict(campos, habilidade_id=habilidade["id"] if habilidade else "", tentativas=tentativas_texto)
        return _form_registro(p, f, ativas, erros=erros, status=400)
    rid = db.criar_registro_habilidade(pid, habilidade["id"], tentativas, campos, u["id"], u["especialidade_id"],
                                       _agora())
    db.registrar_acesso(u["usuario"], "registro_habilidade_criado", "paciente %d, registro %d" % (pid, rid), pid)
    return redirect(url_for("registros.registro", rid=rid, msg="registro_criado"))


@bp.get("/registro-habilidade/<int:rid>")
@login_obrigatorio
def registro(rid):
    r, resposta = _registro_legivel(rid)
    if resposta:
        return resposta
    u = usuario_atual()
    p = permissoes.filtrar_paciente(u, db.obter_paciente(r["paciente_id"]))
    regras = db.obter_regras()
    r.update(hab.resumo(r, db.listar_sessoes_registro(rid)))
    r["criterio_nome"] = hab.CRITERIOS.get(r["criterio"], r["criterio"])
    aberto = bool(p["ativo"]) and r["encerrado_em"] is None
    for s in r["sessoes"]:
        s["editavel"] = aberto and permissoes.pode_editar_sessao(u, s)
    db.registrar_acesso(u["usuario"], "registro_habilidade_aberto",
                        "paciente %d, registro %d" % (r["paciente_id"], rid), r["paciente_id"])
    texto, ok = MENSAGENS.get(request.args.get("msg"), (None, False))
    tem_historico = r["versoes_anteriores"] > 0 or any(s["versoes_anteriores"] for s in r["sessoes"])
    return render_template(
        "registro.html", p=p, r=r, msg=texto, msg_ok=ok, tem_historico=tem_historico,
        pode_lancar=aberto and permissoes.pode_lancar_sessao(u, r, regras),
        pode_editar=bool(p["ativo"]) and permissoes.pode_editar_registro_habilidade(u, r), aberto=aberto)


@bp.route("/registro-habilidade/<int:rid>/editar", methods=["GET", "POST"])
@login_obrigatorio
def registro_editar(rid):
    u = usuario_atual()
    r = db.obter_registro_habilidade(rid)
    if r is None:
        return redirect(url_for("principal.pacientes"))
    if not permissoes.pode_editar_registro_habilidade(u, r):
        return negar()
    p, resposta = _paciente_ativo(r["paciente_id"])
    if resposta:
        return resposta
    if r["encerrado_em"] is not None:
        return redirect(url_for("registros.registro", rid=rid, msg="registro_fechado"))
    habilidade = {"id": r["habilidade_id"], "nome": r["habilidade_nome"], "criterio": r["criterio"],
                  "tentativas": r["tentativas"], "ativo": 1}
    if request.method == "GET":
        f = {c: ("" if r[c] is None else r[c]) for c in db.CAMPOS_DO_REGISTRO}
        return _form_registro(p, f, [habilidade], registro=r)
    if not csrf_ok():
        return "Pedido inválido.", 400
    campos, erros = hab.ler_registro(request.form, habilidade)
    if erros:
        return _form_registro(p, campos, [habilidade], registro=r, erros=erros, status=400)
    versao = db.atualizar_registro_habilidade(rid, campos, u["id"], _agora())
    if versao is None:
        return redirect(url_for("registros.registro", rid=rid, msg="registro_sem_mudanca"))
    db.registrar_acesso(u["usuario"], "registro_habilidade_editado",
                        "paciente %d, registro %d, versão %d" % (r["paciente_id"], rid, versao), r["paciente_id"])
    return redirect(url_for("registros.registro", rid=rid, msg="registro_editado"))


def _mudar_situacao(rid, encerrar):
    u = usuario_atual()
    r = db.obter_registro_habilidade(rid)
    if r is None:
        return redirect(url_for("principal.pacientes"))
    if not permissoes.pode_editar_registro_habilidade(u, r):
        return negar()
    if not csrf_ok():
        return "Pedido inválido.", 400
    p, resposta = _paciente_ativo(r["paciente_id"])
    if resposta:
        return resposta
    mudou = db.encerrar_registro_habilidade(rid, u["id"], _agora()) if encerrar else db.reabrir_registro_habilidade(rid)
    if mudou:
        db.registrar_acesso(u["usuario"], "registro_habilidade_encerrado" if encerrar else "registro_habilidade_reaberto",
                            "paciente %d, registro %d" % (p["id"], rid), p["id"])
    return redirect(url_for("registros.registro", rid=rid,
                            msg=("registro_encerrado" if encerrar else "registro_reaberto") if mudou else None))


@bp.post("/registro-habilidade/<int:rid>/encerrar")
@login_obrigatorio
def registro_encerrar(rid):
    return _mudar_situacao(rid, True)


@bp.post("/registro-habilidade/<int:rid>/reabrir")
@login_obrigatorio
def registro_reabrir(rid):
    return _mudar_situacao(rid, False)


ROTULOS_DO_REGISTRO = (("objetivo", "Objetivo"), ("criterio", "Critério"), ("dominio_pct", "Percentual de domínio"),
                       ("dominio_sessoes", "Sessões seguidas"), ("passo1_criterio", "Passo 1 (critério)"),
                       ("passo1_descricao", "Passo 1"), ("passo2_criterio", "Passo 2 (critério)"),
                       ("passo2_descricao", "Passo 2"), ("passo3_criterio", "Passo 3 (critério)"),
                       ("passo3_descricao", "Passo 3"), ("passo4_criterio", "Passo 4 (critério)"),
                       ("passo4_descricao", "Passo 4"), ("passo5_criterio", "Passo 5 (critério)"),
                       ("passo5_descricao", "Passo 5"), ("observacoes", "Observações"))


@bp.get("/registro-habilidade/<int:rid>/historico")
@login_obrigatorio
def registro_historico(rid):
    """Versões anteriores do registro e das sessões corrigidas. Quem lê o registro vê o histórico (mesma trava)."""
    r, resposta = _registro_legivel(rid)
    if resposta:
        return resposta
    u = usuario_atual()
    p = permissoes.filtrar_paciente(u, db.obter_paciente(r["paciente_id"]))
    versoes = db.listar_versoes_registro_habilidade(rid)
    sequencia = [dict(r, versao=len(versoes) + 1, atual=True)] + versoes
    for i, v in enumerate(sequencia):
        anterior = sequencia[i + 1] if i + 1 < len(sequencia) else None
        v["mudou"] = [rotulo for c, rotulo in ROTULOS_DO_REGISTRO if anterior is not None and v[c] != anterior[c]]
        v["passos"] = hab.passos_do_registro(v)
        v["criterio_nome"] = hab.CRITERIOS.get(v["criterio"], v["criterio"])
    sessoes = hab.rotular_sessoes(db.listar_sessoes_registro(rid))
    corrigidas = []
    for s in sessoes:
        if s["versoes_anteriores"]:
            corrigidas.append(dict(s, versoes=db.listar_versoes_sessao_registro(s["id"])))
    db.registrar_acesso(u["usuario"], "registro_habilidade_historico_aberto",
                        "paciente %d, registro %d" % (r["paciente_id"], rid), r["paciente_id"])
    return render_template("registro_historico.html", p=p, r=r, versoes=sequencia, corrigidas=corrigidas)


# ---------------------------------------------------------------- sessões
def _form_sessao(p, r, f, aid=None, sid=None, erros=(), status=200):
    return render_template("sessao_form.html", p=p, r=r, f=f, aid=aid, sid=sid, erros=erros,
                           passos=hab.passos_do_registro(r), hoje=_hoje().isoformat(),
                           acertos_possiveis=list(range(r["tentativas"] + 1))), status


def _atendimento_para_sessao(u, r, aid):
    """(atendimento, resposta). Confere se o atendimento é do mesmo paciente, se o perfil mexe nele e se ele pode
    receber sessão (agendado ou realizado, de hoje para trás, sem sessão deste registro)."""
    a = db.obter_agendamento(aid)
    if a is None or a["paciente_id"] != r["paciente_id"]:
        return None, redirect(url_for("registros.registro", rid=r["id"]))
    if not permissoes.pode_alterar_agendamento(u, a):
        return None, negar()
    if not _atendimento_aceita_sessao(a):
        return None, redirect(url_for("principal.atendimento", aid=aid, msg="sessao_sem_atendimento"))
    if db.obter_sessao_do_atendimento(r["id"], aid):
        return None, redirect(url_for("principal.atendimento", aid=aid, msg="sessao_ja_existe"))
    return a, None


@bp.route("/registro-habilidade/<int:rid>/sessao", methods=["GET", "POST"])
@login_obrigatorio
def sessao_nova(rid):
    u = usuario_atual()
    r = db.obter_registro_habilidade(rid)
    if r is None:
        return redirect(url_for("principal.pacientes"))
    if not permissoes.pode_lancar_sessao(u, r, db.obter_regras()):
        return negar()
    p, resposta = _paciente_ativo(r["paciente_id"])
    if resposta:
        return resposta
    if r["encerrado_em"] is not None:
        return redirect(url_for("registros.registro", rid=rid, msg="registro_fechado"))
    aid = (request.args if request.method == "GET" else request.form).get("aid", type=int)
    a = None
    if aid:
        a, resposta = _atendimento_para_sessao(u, r, aid)
        if resposta:
            return resposta
    if request.method == "GET":
        ja_tem = db.listar_sessoes_registro(rid)
        f = {"data": a["data"] if a else _hoje().isoformat(), "acertos": None,
             "passo": ja_tem[-1]["passo"] if ja_tem else None,
             "linha_de_base": not ja_tem, "observacao": ""}
        return _form_sessao(p, r, f, aid=aid)
    if not csrf_ok():
        return "Pedido inválido.", 400
    f, erros = hab.ler_sessao(request.form, r["tentativas"], _hoje())
    if erros:
        return _form_sessao(p, r, f, aid=aid, erros=erros, status=400)
    sid = db.criar_sessao_registro(rid, aid, f["data"], f["linha_de_base"], f["passo"], f["acertos"],
                                   f["observacao"], u["id"], _agora())
    db.registrar_acesso(u["usuario"], "sessao_habilidade_registrada",
                        "paciente %d, registro %d, sessão %d%s" % (r["paciente_id"], rid, sid,
                                                                   ", atendimento %d" % aid if aid else ""),
                        r["paciente_id"])
    if aid:
        return redirect(url_for("principal.atendimento", aid=aid, msg="sessao_ok"))
    return redirect(url_for("registros.registro", rid=rid, msg="sessao_ok"))


@bp.route("/sessao-habilidade/<int:sid>/editar", methods=["GET", "POST"])
@login_obrigatorio
def sessao_editar(sid):
    u = usuario_atual()
    s = db.obter_sessao_registro(sid)
    if s is None:
        return redirect(url_for("principal.pacientes"))
    r = db.obter_registro_habilidade(s["registro_id"])
    if not permissoes.pode_editar_sessao(u, s) or not permissoes.pode_ler_registro_habilidade(u, r, db.obter_regras()):
        return negar()
    p, resposta = _paciente_ativo(r["paciente_id"])
    if resposta:
        return resposta
    if r["encerrado_em"] is not None:
        return redirect(url_for("registros.registro", rid=r["id"], msg="registro_fechado"))
    if request.method == "GET":
        f = {"data": s["data"], "acertos": s["acertos"], "passo": s["passo"],
             "linha_de_base": bool(s["linha_de_base"]), "observacao": s["observacao"] or ""}
        return _form_sessao(p, r, f, aid=s["agendamento_id"], sid=sid)
    if not csrf_ok():
        return "Pedido inválido.", 400
    f, erros = hab.ler_sessao(request.form, r["tentativas"], _hoje())
    if erros:
        return _form_sessao(p, r, f, aid=s["agendamento_id"], sid=sid, erros=erros, status=400)
    versao = db.atualizar_sessao_registro(sid, f["data"], f["linha_de_base"], f["passo"], f["acertos"],
                                          f["observacao"], u["id"], _agora())
    if versao is None:
        return redirect(url_for("registros.registro", rid=r["id"], msg="sessao_sem_mudanca"))
    db.registrar_acesso(u["usuario"], "sessao_habilidade_editada",
                        "paciente %d, registro %d, sessão %d, versão %d" % (r["paciente_id"], r["id"], sid, versao),
                        r["paciente_id"])
    return redirect(url_for("registros.registro", rid=r["id"], msg="sessao_editada"))
