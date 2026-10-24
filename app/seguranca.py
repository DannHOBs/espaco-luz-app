"""Senhas, proteção CSRF, bloqueio de login, cabeçalhos e controle de acesso."""
import base64
import hashlib
import hmac
import os
from datetime import date, datetime, timedelta
from functools import lru_cache, wraps

from flask import g, redirect, render_template, request, session, url_for

from . import db, permissoes

SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 14, 8, 1
TAMANHO_MAX_SENHA = 256
TAMANHO_MIN_SENHA = 10
MAX_FALHAS = 5
MINUTOS_BLOQUEIO = 15


# ---------- Senhas (scrypt, da biblioteca padrão do Python) ----------
def _b64(dados):
    return base64.b64encode(dados).decode()


def _derivar(senha, sal, n, r, p):
    return hashlib.scrypt(senha.encode(), salt=sal, n=n, r=r, p=p, dklen=32,
                          maxmem=128 * 1024 * 1024)


def criar_hash(senha):
    sal = os.urandom(16)
    h = _derivar(senha, sal, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    return "scrypt$%d$%d$%d$%s$%s" % (SCRYPT_N, SCRYPT_R, SCRYPT_P, _b64(sal), _b64(h))


def verificar_hash(armazenado, senha):
    try:
        tipo, n, r, p, sal, esperado = armazenado.split("$")
        if tipo != "scrypt" or len(senha) > TAMANHO_MAX_SENHA:
            return False
        h = _derivar(senha, base64.b64decode(sal), int(n), int(r), int(p))
        return hmac.compare_digest(h, base64.b64decode(esperado))
    except (ValueError, TypeError):
        return False


@lru_cache(maxsize=1)
def _hash_falso():
    return criar_hash("senha-que-ninguem-usa")


def autenticar(usuario, senha):
    """Confere a senha. Se o usuário não existe, gasta o mesmo tempo mesmo assim."""
    if usuario is None or not usuario["ativo"]:
        verificar_hash(_hash_falso(), senha)
        return False
    return verificar_hash(usuario["senha_hash"], senha)


def validar_senha_nova(senha):
    """Retorna uma mensagem de erro, ou None se a senha for aceitável."""
    if len(senha) < TAMANHO_MIN_SENHA:
        return "A senha precisa ter pelo menos %d caracteres." % TAMANHO_MIN_SENHA
    if len(senha) > TAMANHO_MAX_SENHA:
        return "A senha é longa demais."
    return None


# ---------- Bloqueio temporário depois de muitas senhas erradas ----------
def agora():
    return datetime.now()


def _chave_tentativa(login):
    # Guarda só um resumo do que foi digitado (evita gravar uma senha digitada no campo de usuário).
    return hashlib.sha256(login.encode()).hexdigest()[:32]


def esta_bloqueado(login):
    t = db.obter_tentativa(_chave_tentativa(login))
    return bool(t and t["bloqueado_ate"] and t["bloqueado_ate"] > agora().isoformat(timespec="seconds"))


def registrar_falha(login):
    """Conta uma falha. Retorna True se esta falha causou um bloqueio."""
    chave = _chave_tentativa(login)
    t = db.obter_tentativa(chave)
    falhas = (t["falhas"] if t else 0) + 1
    bloqueado_ate = None
    if falhas >= MAX_FALHAS:
        bloqueado_ate = (agora() + timedelta(minutes=MINUTOS_BLOQUEIO)).isoformat(timespec="seconds")
        falhas = 0
    db.gravar_tentativa(chave, falhas, bloqueado_ate)
    return bloqueado_ate is not None


def limpar_falhas(login):
    db.limpar_tentativa(_chave_tentativa(login))


# ---------- CSRF ----------
def token_csrf():
    if "csrf" not in session:
        session["csrf"] = os.urandom(16).hex()
    return session["csrf"]


def csrf_ok():
    esperado = session.get("csrf", "")
    enviado = request.form.get("csrf", "")
    return bool(esperado) and hmac.compare_digest(enviado.encode(), esperado.encode())


# ---------- Acesso ----------
def usuario_atual():
    if "usuario_atual" not in g:
        uid = session.get("uid")
        usuario = db.obter_usuario_por_id(uid) if uid else None
        if usuario is not None and not usuario["ativo"]:
            usuario = None
        if usuario is None and session.get("ok"):
            session.clear()
        g.usuario_atual = usuario
    return g.usuario_atual


def negar():
    """Resposta padrão para acesso não permitido (e registro do ocorrido)."""
    u = usuario_atual()
    db.registrar_acesso(u["usuario"] if u else None, "acesso_negado", request.path)
    return render_template("acesso_negado.html"), 403


def login_obrigatorio(funcao):
    @wraps(funcao)
    def interno(*args, **kwargs):
        if usuario_atual() is None:
            return redirect(url_for("principal.login"))
        return funcao(*args, **kwargs)
    return interno


def perfil_obrigatorio(*perfis):
    def decorador(funcao):
        @wraps(funcao)
        def interno(*args, **kwargs):
            u = usuario_atual()
            if u is None:
                return redirect(url_for("principal.login"))
            if u["perfil"] not in perfis:
                return negar()
            return funcao(*args, **kwargs)
        return interno
    return decorador


# ---------- Configuração geral ----------
def br_data(iso):
    try:
        return date.fromisoformat(iso).strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        return iso


def init_app(app):
    app.jinja_env.globals["csrf_token"] = token_csrf
    app.jinja_env.filters["br"] = br_data

    @app.context_processor
    def contexto():
        return {"demo": app.config.get("DEMO", False), "usuario": usuario_atual(),
                "perfis": permissoes.PERFIS}

    @app.after_request
    def cabecalhos(r):
        r.headers["Cache-Control"] = "no-store"
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["X-Frame-Options"] = "DENY"
        r.headers["Referrer-Policy"] = "same-origin"
        r.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self'; form-action 'self'; frame-ancestors 'none'"
        )
        return r
