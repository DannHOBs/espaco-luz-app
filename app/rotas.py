"""Telas e ações do dia a dia (pacientes, agenda, relatórios, login)."""
from datetime import date, datetime

from flask import Blueprint, redirect, render_template, request, session, url_for

from . import db, permissoes, seguranca
from .seguranca import csrf_ok, login_obrigatorio, negar, usuario_atual

bp = Blueprint("principal", __name__)

SERVICOS = ("Avaliação", "Reabilitação", "ABA")
DESEMPENHOS = ("Não realizou", "Com ajuda total", "Com ajuda parcial", "Com independência")
DIAS = ("segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo")
MENSAGENS = {
    "ok": ("Atendimento agendado.", True),
    "conflito": ("Este paciente já tem atendimento nesse dia e horário.", False),
    "conflito_prof": ("Este profissional já tem atendimento nesse dia e horário.", False),
    "invalido": ("Dados inválidos. Confira paciente, data (de hoje em diante), horário, tipo e profissional.", False),
}


def hoje():
    """Data de hoje no relógio do computador."""
    return date.today()


def rotulo_data(iso, hoje_iso):
    d = date.fromisoformat(iso)
    rotulo = "%s, %s" % (DIAS[d.weekday()], d.strftime("%d/%m"))
    return rotulo + (" (hoje)" if iso == hoje_iso else "")


# ---------- Entrada e saída ----------
@bp.route("/login", methods=["GET", "POST"])
def login():
    erro = None
    if request.method == "POST":
        if not csrf_ok():
            erro = "Sessão expirada. Tente novamente."
        else:
            nome = request.form.get("u", "").strip().lower()[:80]
            senha = request.form.get("s", "")
            if seguranca.esta_bloqueado(nome):
                db.registrar_acesso(None, "login_bloqueado")
                erro = "Muitas tentativas. Aguarde %d minutos e tente de novo." % seguranca.MINUTOS_BLOQUEIO
            else:
                usuario = db.obter_usuario(nome)
                if seguranca.autenticar(usuario, senha):
                    seguranca.limpar_falhas(nome)
                    session.clear()
                    session.permanent = True
                    session["ok"] = True
                    session["uid"] = usuario["id"]
                    db.registrar_acesso(usuario["usuario"], "login_ok")
                    return redirect(url_for("principal.home"))
                seguranca.registrar_falha(nome)
                # Só registra o nome se o usuário existe (evita gravar uma senha digitada no campo errado).
                db.registrar_acesso(usuario["usuario"] if usuario else None, "login_falha")
                erro = "Usuário ou senha incorretos."
    return render_template("login.html", erro=erro, sem_usuarios=db.contar_usuarios() == 0)


@bp.get("/sair")
def sair():
    u = usuario_atual()
    if u:
        db.registrar_acesso(u["usuario"], "sair")
    session.clear()
    return redirect(url_for("principal.login"))


@bp.route("/minha-senha", methods=["GET", "POST"])
@login_obrigatorio
def minha_senha():
    u = usuario_atual()
    msg, ok = None, False
    if request.method == "POST":
        atual = request.form.get("atual", "")
        nova = request.form.get("nova", "")
        if not csrf_ok():
            msg = "Sessão expirada. Tente novamente."
        elif not seguranca.verificar_hash(u["senha_hash"], atual):
            msg = "A senha atual está incorreta."
        elif seguranca.validar_senha_nova(nova):
            msg = seguranca.validar_senha_nova(nova)
        elif nova != request.form.get("repita", ""):
            msg = "A nova senha e a confirmação são diferentes."
        else:
            db.alterar_senha(u["id"], seguranca.criar_hash(nova))
            db.registrar_acesso(u["usuario"], "senha_propria_alterada")
            msg, ok = "Senha alterada.", True
    return render_template("minha_senha.html", msg=msg, msg_ok=ok)


# ---------- Pacientes ----------
@bp.get("/")
@login_obrigatorio
def home():
    return render_template("home.html", pacientes=db.listar_pacientes(), servicos=SERVICOS)


@bp.post("/novo")
@login_obrigatorio
def novo():
    if not csrf_ok():
        return "Pedido inválido.", 400
    nome = request.form.get("nome", "").strip()[:80]
    servico = request.form.get("servico", "")
    try:
        idade = max(0, min(120, int(request.form.get("idade") or 0)))
    except ValueError:
        idade = 0
    if nome and servico in SERVICOS:
        db.inserir_paciente(nome, idade, servico)
    return redirect(url_for("principal.home"))


@bp.get("/paciente/<int:pid>")
@login_obrigatorio
def ficha(pid):
    p = db.obter_paciente(pid)
    if not p:
        return redirect(url_for("principal.home"))
    u = usuario_atual()
    clinico = permissoes.pode_ver_conteudo_clinico(u)
    relatorios = []
    if clinico:
        regras = db.obter_regras()
        for r in db.listar_relatorios(pid):
            if permissoes.pode_ler_relatorio(u, r, regras):
                r["visivel"] = True
                relatorios.append(r)
            else:
                # O conteúdo restrito nem chega à tela: só a data e a especialidade.
                relatorios.append({"visivel": False, "data": r["data"],
                                   "autor_especialidade": r["autor_especialidade"]})
    db.registrar_acesso(u["usuario"], "ficha_aberta", "paciente %d" % pid)
    msg = "Relatório salvo." if request.args.get("msg") == "ok" else None
    return render_template(
        "ficha.html", p=p, relatorios=relatorios, msg=msg, clinico=clinico,
        pode_registrar=permissoes.pode_registrar_relatorio(u))


# ---------- Agenda ----------
@bp.get("/agenda")
@login_obrigatorio
def agenda():
    u = usuario_atual()
    hoje_iso = hoje().isoformat()
    dias = {}
    for a in db.listar_agenda(hoje_iso):
        dias.setdefault(a["data"], []).append(a)
    grupos = [{"rotulo": rotulo_data(d, hoje_iso), "itens": v} for d, v in dias.items()]
    msg, msg_ok = MENSAGENS.get(request.args.get("msg"), (None, False))
    return render_template(
        "agenda.html", grupos=grupos, pacientes=db.listar_pacientes(),
        profissionais=db.listar_profissionais_ativos(),
        prof_padrao=u["id"] if u["perfil"] == "profissional" else None,
        servicos=SERVICOS, hoje=hoje_iso, msg=msg, msg_ok=msg_ok)


@bp.post("/agenda/novo")
@login_obrigatorio
def agenda_novo():
    if not csrf_ok():
        return "Pedido inválido.", 400
    try:
        pid = int(request.form.get("pid", ""))
        data = date.fromisoformat(request.form.get("data", ""))
        hora = datetime.strptime(request.form.get("hora", ""), "%H:%M").strftime("%H:%M")
        prof_texto = request.form.get("prof", "")
        prof_id = int(prof_texto) if prof_texto else None
    except ValueError:
        return redirect(url_for("principal.agenda", msg="invalido"))
    tipo = request.form.get("tipo", "")
    if tipo not in SERVICOS or data < hoje() or not db.paciente_existe(pid):
        return redirect(url_for("principal.agenda", msg="invalido"))
    if prof_id is not None:
        prof = db.obter_usuario_por_id(prof_id)
        if not prof or prof["perfil"] != "profissional" or not prof["ativo"]:
            return redirect(url_for("principal.agenda", msg="invalido"))
    if db.ha_conflito(pid, data.isoformat(), hora):
        return redirect(url_for("principal.agenda", msg="conflito"))
    if prof_id is not None and db.ha_conflito_profissional(prof_id, data.isoformat(), hora):
        return redirect(url_for("principal.agenda", msg="conflito_prof"))
    db.criar_agendamento(pid, data.isoformat(), hora, tipo, prof_id)
    return redirect(url_for("principal.agenda", msg="ok"))


@bp.post("/agenda/<int:aid>/status")
@login_obrigatorio
def agenda_status(aid):
    if not csrf_ok():
        return "Pedido inválido.", 400
    status = request.form.get("status", "")
    if status in ("realizado", "cancelado"):
        db.mudar_status(aid, status)
    return redirect(url_for("principal.agenda"))


# ---------- Relatórios de sessão (só profissionais) ----------
def _form_relatorio(p, aid, f, erro=None):
    return render_template(
        "relatorio.html", p=p, aid=aid, f=f, erro=erro, servicos=SERVICOS,
        desempenhos=DESEMPENHOS, hoje=hoje().isoformat())


@bp.get("/relatorio/novo")
@login_obrigatorio
def relatorio_novo():
    u = usuario_atual()
    if not permissoes.pode_registrar_relatorio(u):
        return negar()
    aid = request.args.get("aid", type=int)
    pid = request.args.get("pid", type=int)
    f = {"data": hoje().isoformat(), "tipo": SERVICOS[0], "objetivos": "",
         "desempenho": "Com ajuda parcial", "observacoes": ""}
    if aid:
        a = db.obter_agendamento(aid)
        if not a:
            return redirect(url_for("principal.agenda"))
        pid = a["paciente_id"]
        f["data"] = min(a["data"], f["data"])
        f["tipo"] = a["tipo"]
    p = db.obter_paciente(pid) if pid else None
    if not p:
        return redirect(url_for("principal.home"))
    return _form_relatorio(p, aid, f)


@bp.post("/relatorio/novo")
@login_obrigatorio
def relatorio_salvar():
    u = usuario_atual()
    if not permissoes.pode_registrar_relatorio(u):
        return negar()
    if not csrf_ok():
        return "Pedido inválido.", 400
    try:
        pid = int(request.form.get("pid", ""))
        data = date.fromisoformat(request.form.get("data", ""))
    except ValueError:
        return redirect(url_for("principal.home"))
    p = db.obter_paciente(pid)
    if not p:
        return redirect(url_for("principal.home"))
    aid = request.form.get("aid", type=int)
    f = {
        "data": data.isoformat(),
        "tipo": request.form.get("tipo", ""),
        "objetivos": request.form.get("objetivos", "").strip()[:1000],
        "desempenho": request.form.get("desempenho", ""),
        "observacoes": request.form.get("observacoes", "").strip()[:2000],
    }
    if (f["tipo"] not in SERVICOS or f["desempenho"] not in DESEMPENHOS
            or not f["objetivos"] or data > hoje()):
        return _form_relatorio(
            p, aid, f, "Confira os campos: objetivos são obrigatórios e a data não pode ser futura."), 400
    a = db.obter_agendamento(aid) if aid else None
    if a and a["paciente_id"] != pid:
        a = None
    db.criar_relatorio(pid, a["id"] if a else None, f["data"], f["tipo"],
                       f["objetivos"], f["desempenho"], f["observacoes"],
                       autor_id=u["id"], autor_especialidade_id=u["especialidade_id"])
    return redirect(url_for("principal.ficha", pid=pid, msg="ok"))
