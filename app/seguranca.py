"""Senhas, proteção CSRF, bloqueio de login, cabeçalhos e controle de acesso."""
import base64
import hashlib
import hmac
import os
import time
from datetime import date, datetime, timedelta
from functools import lru_cache, wraps
from urllib.parse import urlsplit

from flask import abort, current_app, flash, g, redirect, render_template, request, session, url_for

from .versao import VERSAO
from . import backup, db, documentos, permissoes

SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 14, 8, 1
TAMANHO_MAX_SENHA = 256
TAMANHO_MIN_SENHA = 10
MAX_FALHAS = 5
MINUTOS_BLOQUEIO = 15
MINUTOS_INATIVIDADE = 15            # sem uso por esse tempo, o sistema pede a senha de novo
SEGUNDOS_ENTRE_REGISTROS = 60       # a hora do último uso só é regravada na sessão uma vez por minuto
LIMITE_PEDIDO_COMUM = 2 * 1024 * 1024
LIMITE_PEDIDO_BACKUP = backup.LIMITE_ARQUIVO + 1024 * 1024   # o maior backup possível mais os campos do formulário
AVISO_INATIVIDADE = ("Por segurança, o sistema foi bloqueado depois de %d minutos sem uso. "
                     "Entre de novo para continuar de onde parou." % MINUTOS_INATIVIDADE)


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


# ---------- Sessão ----------
def relogio():
    """Segundos do relógio do computador (separado para os testes conseguirem "avançar o tempo")."""
    return time.time()


def marca_da_senha(usuario):
    """Resumo da senha atual, guardado na sessão. Quando a senha muda (redefinida pelo administrador ou trocada
    pela própria pessoa), as sessões abertas antes deixam de valer. Não dá para descobrir a senha a partir dele."""
    chave = current_app.config["SECRET_KEY"].encode()
    return hmac.new(chave, usuario["senha_hash"].encode(), hashlib.sha256).hexdigest()[:32]


def abrir_sessao(usuario):
    agora_s = relogio()
    session.clear()
    session.permanent = True
    session["ok"] = True
    session["uid"] = usuario["id"]
    session["t"] = agora_s           # quando entrou (a restauração de backup invalida as sessões anteriores)
    session["ult"] = agora_s         # último uso (bloqueio por inatividade)
    session["sh"] = marca_da_senha(usuario)


def renovar_marca_da_senha(usuario):
    """Quem trocou a própria senha continua nesta sessão; as outras sessões dessa pessoa deixam de valer."""
    session["sh"] = marca_da_senha(usuario)


def destino_interno(texto):
    """Endereço para onde voltar depois de entrar de novo: só uma tela deste programa, nunca um site de fora."""
    if not texto or len(texto) > 500 or any(c in texto for c in "\\\r\n\t") or not texto.startswith("/") \
            or texto.startswith("//"):
        return None
    partes = urlsplit(texto)
    if partes.scheme or partes.netloc:
        return None
    if partes.path in ("/login", "/sair", "/bloquear", "/sessao/ativa", "/primeiro-acesso", "/__iniciar") \
            or partes.path.startswith("/static/"):
        return None
    return texto


def _encerrar_por_inatividade():
    usuario = db.obter_usuario_por_id(session.get("uid") or 0)
    if usuario is not None:
        db.registrar_acesso(usuario["usuario"], "sessao_bloqueada", "inatividade")
    session.clear()
    g.sessao_bloqueada = True


# ---------- Acesso ----------
def usuario_atual():
    if "usuario_atual" not in g:
        agora_s = relogio()
        if session.get("ok"):
            if session.get("t", 0) < current_app.config.get("SESSOES_DESDE", 0):
                session.clear()                 # depois de restaurar um backup, as sessões de antes não valem
            elif agora_s - session.get("ult", 0) > MINUTOS_INATIVIDADE * 60:
                _encerrar_por_inatividade()
        uid = session.get("uid")
        usuario = db.obter_usuario_por_id(uid) if uid else None
        if usuario is not None and not usuario["ativo"]:
            usuario = None
        if usuario is not None and not hmac.compare_digest(session.get("sh", ""), marca_da_senha(usuario)):
            usuario = None                      # a senha mudou depois que esta sessão foi aberta
        if usuario is None and session.get("ok"):
            session.clear()
        if usuario is not None and agora_s - session.get("ult", 0) >= SEGUNDOS_ENTRE_REGISTROS:
            session["ult"] = agora_s
        g.usuario_atual = usuario
    return g.usuario_atual


def ir_para_o_login():
    """Sem sessão válida: volta ao login. Numa tela comum (GET), lembra o endereço para voltar a ela depois."""
    if g.get("sessao_bloqueada"):
        flash(AVISO_INATIVIDADE, "ok")
    voltar = destino_interno(request.full_path.rstrip("?")) if request.method == "GET" else None
    return redirect(url_for("principal.login", next=voltar) if voltar else url_for("principal.login"))


def negar():
    """Resposta padrão para acesso não permitido (e registro do ocorrido)."""
    u = usuario_atual()
    db.registrar_acesso(u["usuario"] if u else None, "acesso_negado", "%s %s" % (request.method, request.path))
    return render_template("acesso_negado.html"), 403


def login_obrigatorio(funcao):
    @wraps(funcao)
    def interno(*args, **kwargs):
        if usuario_atual() is None:
            return ir_para_o_login()
        return funcao(*args, **kwargs)
    return interno


def perfil_obrigatorio(*perfis):
    def decorador(funcao):
        @wraps(funcao)
        def interno(*args, **kwargs):
            u = usuario_atual()
            if u is None:
                return ir_para_o_login()
            if u["perfil"] not in perfis:
                return negar()
            return funcao(*args, **kwargs)
        return interno
    return decorador


def financeiro_obrigatorio(funcao):
    """Telas e ações do financeiro: administrador, recepção e profissionais liberados pelo administrador."""
    @wraps(funcao)
    def interno(*args, **kwargs):
        u = usuario_atual()
        if u is None:
            return ir_para_o_login()
        if not permissoes.pode_ver_financeiro(u):
            return negar()
        return funcao(*args, **kwargs)
    return interno


def rh_obrigatorio(funcao):
    """Telas e ações do RH (colaboradores, documentos deles e salários): só quem permissoes.pode_gerir_rh libera."""
    @wraps(funcao)
    def interno(*args, **kwargs):
        u = usuario_atual()
        if u is None:
            return ir_para_o_login()
        if not permissoes.pode_gerir_rh(u):
            return negar()
        return funcao(*args, **kwargs)
    return interno


def _contadores_do_menu(u):
    """Números ao lado das opções do menu: o que ainda pede atenção."""
    hoje = date.today()
    mes_passado = (hoje.replace(day=1) - timedelta(days=1)).isoformat()[:7]
    return {"hoje": db.resumo_agenda(hoje.isoformat(), permissoes.escopo_agenda(u))["agendado"],
            "pacientes": db.contar_pacientes(),
            "espera": db.contar_espera() if permissoes.pode_ver_lista_de_espera(u) else 0,
            "fechamento": db.contar_pacientes_a_fechar(mes_passado) if permissoes.pode_gerir_cobrancas(u) else 0}


# ---------- Configuração geral ----------
def br_data(iso):
    try:
        return date.fromisoformat(iso).strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        return iso


def tamanho_legivel(n):
    if n < 1024:
        return "%d bytes" % n
    if n < 1024 ** 2:
        return "%.1f KB" % (n / 1024)
    return "%.1f MB" % (n / 1024 ** 2)


def init_app(app):
    app.jinja_env.globals["csrf_token"] = token_csrf
    app.jinja_env.filters["br"] = br_data
    app.jinja_env.filters["tamanho"] = tamanho_legivel

    @app.context_processor
    def contexto():
        u = usuario_atual()
        return {"demo": app.config.get("DEMO", False), "usuario": u,
                "perfis": permissoes.PERFIS, "versao": VERSAO,
                "segundos_inatividade": MINUTOS_INATIVIDADE * 60,
                "pode_financeiro_menu": bool(u and permissoes.pode_ver_financeiro(u)),
                "pode_rh_menu": bool(u and permissoes.pode_gerir_rh(u)),
                "pode_espera_menu": bool(u and permissoes.pode_ver_lista_de_espera(u)),
                # Modo privado: a página já sai do servidor com os nomes borrados (sem "piscar" os nomes ao abrir).
                "privado": request.cookies.get("luz_privado") == "1",
                "contadores": _contadores_do_menu(u) if u else {}}

    @app.before_request
    def limitar_tamanho():
        """Pedidos comuns são pequenos. Só a importação de backup, o envio de relatório e a importação de um termo do
        Word (até 15 MB) trazem arquivo."""
        if request.endpoint in ("documentos.enviar", "admin.termos_importar"):
            request.max_content_length = documentos.LIMITE_PEDIDO       # vale também sem o cabeçalho de tamanho
            if request.content_length and request.content_length > documentos.LIMITE_PEDIDO:
                abort(413)
            return None
        limite = LIMITE_PEDIDO_BACKUP if request.endpoint == "admin.backup_importar" else LIMITE_PEDIDO_COMUM
        request.max_content_length = limite
        if request.content_length and request.content_length > limite:
            abort(413)

    @app.before_request
    def proteger_servidor():
        """Só a janela do Espaço Luz usa o servidor local.

        - Host: recusa nomes de site estranhos (proteção contra "DNS rebinding").
        - Token: a janela abre /__iniciar?t=<token> e recebe um cookie; sem ele, tudo é recusado.
          Assim, outro programa ou outra aba do navegador não consegue abrir o sistema.
        """
        hosts = app.config.get("HOSTS_PERMITIDOS")
        if hosts and request.host not in hosts:
            abort(400)
        token = app.config.get("TOKEN_JANELA")
        if not token:
            return None
        if request.path == "/__iniciar":
            if hmac.compare_digest(request.args.get("t", "").encode(), token.encode()):
                resposta = redirect(url_for("principal.login"))
                resposta.set_cookie("espacoluz_janela", token, httponly=True, samesite="Strict")
                return resposta
            return "Acesso não permitido.", 403
        if not hmac.compare_digest(request.cookies.get("espacoluz_janela", "").encode(), token.encode()):
            return "Acesso permitido apenas pela janela do Espaço Luz.", 403
        return None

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
