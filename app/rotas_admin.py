"""Área do administrador: usuários, especialidades, trava de relatórios e registro de acessos."""
import re
import sqlite3

from flask import Blueprint, redirect, render_template, request, url_for

from . import db, permissoes, seguranca
from .seguranca import csrf_ok, perfil_obrigatorio, usuario_atual

bp = Blueprint("admin", __name__, url_prefix="/admin")

MENSAGENS = {
    "criado": ("Usuário criado.", True),
    "salvo": ("Alterações salvas.", True),
    "senha": ("Senha redefinida.", True),
    "duplicado": ("Já existe um usuário com esse login.", False),
    "invalido": ("Confira nome, login (3 a 40 caracteres: letras minúsculas, números, ponto, hífen ou sublinhado), perfil e especialidade (obrigatória para profissional).", False),
    "senha_fraca": ("Senha inválida: use pelo menos %d caracteres." % seguranca.TAMANHO_MIN_SENHA, False),
    "proprio": ("Você não pode desativar nem mudar o perfil da sua própria conta.", False),
    "esp_criada": ("Especialidade criada.", True),
    "esp_duplicada": ("Essa especialidade já existe.", False),
    "esp_invalida": ("Nome de especialidade inválido (2 a 40 caracteres).", False),
    "regra_salva": ("Configuração salva.", True),
}


def _msg():
    return MENSAGENS.get(request.args.get("msg"), (None, False))


def _especialidade_valida(texto):
    """Retorna o id de uma especialidade ativa, ou None."""
    try:
        e = db.obter_especialidade(int(texto))
    except (TypeError, ValueError):
        return None
    return e["id"] if e and e["ativa"] else None


# ---------- Usuários ----------
@bp.get("/usuarios")
@perfil_obrigatorio("administrador")
def usuarios():
    msg, ok = _msg()
    return render_template(
        "usuarios.html", usuarios=db.listar_usuarios(),
        especialidades=[e for e in db.listar_especialidades() if e["ativa"]],
        msg=msg, msg_ok=ok)


@bp.post("/usuarios/novo")
@perfil_obrigatorio("administrador")
def usuario_novo():
    if not csrf_ok():
        return "Pedido inválido.", 400
    login = request.form.get("login", "").strip().lower()
    nome = request.form.get("nome", "").strip()[:80]
    perfil = request.form.get("perfil", "")
    senha = request.form.get("senha", "")
    esp = None
    if perfil == "profissional":
        esp = _especialidade_valida(request.form.get("especialidade"))
    if (not re.fullmatch(r"[a-z0-9._-]{3,40}", login) or not nome
            or perfil not in permissoes.PERFIS or (perfil == "profissional" and esp is None)):
        return redirect(url_for("admin.usuarios", msg="invalido"))
    if seguranca.validar_senha_nova(senha):
        return redirect(url_for("admin.usuarios", msg="senha_fraca"))
    try:
        db.criar_usuario(login, nome, seguranca.criar_hash(senha), perfil, esp)
    except sqlite3.IntegrityError:
        return redirect(url_for("admin.usuarios", msg="duplicado"))
    db.registrar_acesso(usuario_atual()["usuario"], "usuario_criado", "%s (%s)" % (login, perfil))
    return redirect(url_for("admin.usuarios", msg="criado"))


@bp.get("/usuarios/<int:uid>")
@perfil_obrigatorio("administrador")
def usuario_editar(uid):
    alvo = db.obter_usuario_por_id(uid)
    if not alvo:
        return redirect(url_for("admin.usuarios"))
    msg, ok = _msg()
    return render_template(
        "usuario_editar.html", alvo=alvo, especialidades=db.listar_especialidades(),
        proprio=alvo["id"] == usuario_atual()["id"], msg=msg, msg_ok=ok)


@bp.post("/usuarios/<int:uid>")
@perfil_obrigatorio("administrador")
def usuario_salvar(uid):
    if not csrf_ok():
        return "Pedido inválido.", 400
    alvo = db.obter_usuario_por_id(uid)
    if not alvo:
        return redirect(url_for("admin.usuarios"))
    nome = request.form.get("nome", "").strip()[:80]
    perfil = request.form.get("perfil", "")
    ativo = request.form.get("ativo") == "1"
    esp = None
    if perfil == "profissional":
        esp = _especialidade_valida(request.form.get("especialidade"))
        # Mantém a especialidade atual se ela foi desativada mas continua selecionada.
        if esp is None and str(alvo["especialidade_id"]) == request.form.get("especialidade"):
            esp = alvo["especialidade_id"]
    if not nome or perfil not in permissoes.PERFIS or (perfil == "profissional" and esp is None):
        return redirect(url_for("admin.usuario_editar", uid=uid, msg="invalido"))
    if alvo["id"] == usuario_atual()["id"] and (not ativo or perfil != "administrador"):
        return redirect(url_for("admin.usuario_editar", uid=uid, msg="proprio"))
    db.atualizar_usuario(uid, nome, perfil, esp, ativo)
    db.registrar_acesso(usuario_atual()["usuario"], "usuario_alterado", alvo["usuario"])
    return redirect(url_for("admin.usuario_editar", uid=uid, msg="salvo"))


@bp.post("/usuarios/<int:uid>/senha")
@perfil_obrigatorio("administrador")
def usuario_senha(uid):
    if not csrf_ok():
        return "Pedido inválido.", 400
    alvo = db.obter_usuario_por_id(uid)
    if not alvo:
        return redirect(url_for("admin.usuarios"))
    nova = request.form.get("nova", "")
    if seguranca.validar_senha_nova(nova):
        return redirect(url_for("admin.usuario_editar", uid=uid, msg="senha_fraca"))
    db.alterar_senha(uid, seguranca.criar_hash(nova))
    db.registrar_acesso(usuario_atual()["usuario"], "senha_redefinida", alvo["usuario"])
    return redirect(url_for("admin.usuario_editar", uid=uid, msg="senha"))


# ---------- Especialidades e trava de relatórios ----------
@bp.get("/especialidades")
@perfil_obrigatorio("administrador")
def especialidades():
    msg, ok = _msg()
    return render_template(
        "especialidades.html", especialidades=db.listar_especialidades(),
        regras=db.obter_regras(), msg=msg, msg_ok=ok)


@bp.post("/especialidades/nova")
@perfil_obrigatorio("administrador")
def especialidade_nova():
    if not csrf_ok():
        return "Pedido inválido.", 400
    nome = request.form.get("nome", "").strip()
    if not 2 <= len(nome) <= 40:
        return redirect(url_for("admin.especialidades", msg="esp_invalida"))
    try:
        db.criar_especialidade(nome)
    except sqlite3.IntegrityError:
        return redirect(url_for("admin.especialidades", msg="esp_duplicada"))
    db.registrar_acesso(usuario_atual()["usuario"], "especialidade_criada", nome)
    return redirect(url_for("admin.especialidades", msg="esp_criada"))


@bp.post("/especialidades/<int:eid>")
@perfil_obrigatorio("administrador")
def especialidade_salvar(eid):
    if not csrf_ok():
        return "Pedido inválido.", 400
    esp = db.obter_especialidade(eid)
    if not esp:
        return redirect(url_for("admin.especialidades"))
    todas = {e["id"] for e in db.listar_especialidades()}
    leitores = set()
    for texto in request.form.getlist("leitores"):
        try:
            if int(texto) in todas:
                leitores.add(int(texto))
        except ValueError:
            pass
    db.definir_especialidade_ativa(eid, request.form.get("ativa") == "1")
    db.salvar_regra(eid, request.form.get("restrito") == "1",
                    request.form.get("admin_le") == "1", leitores)
    db.registrar_acesso(usuario_atual()["usuario"], "regra_relatorio_alterada", esp["nome"])
    return redirect(url_for("admin.especialidades", msg="regra_salva"))


# ---------- Registro de acessos ----------
@bp.get("/acessos")
@perfil_obrigatorio("administrador")
def acessos():
    return render_template("acessos.html", acessos=db.listar_acessos())
