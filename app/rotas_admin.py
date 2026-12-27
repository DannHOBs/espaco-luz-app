"""Área do administrador: usuários, especialidades, trava de relatórios, termos e registro de acessos."""
import logging
import re
import sqlite3
import time
from datetime import date, datetime
from functools import wraps
from pathlib import Path

from flask import (Blueprint, current_app, flash, get_flashed_messages, redirect, render_template, request,
                   session, url_for)
from werkzeug.exceptions import RequestEntityTooLarge

from . import auditoria, backup, cadastro, documentos, saude, termo
from . import calendario as cal
from . import db, permissoes, seguranca
from .seguranca import csrf_ok, negar, perfil_obrigatorio, usuario_atual
from .versao import VERSAO

bp = Blueprint("admin", __name__, url_prefix="/admin")

MENSAGENS = {
    "criado": ("Usuário criado.", True),
    "salvo": ("Alterações salvas.", True),
    "senha": ("Senha redefinida.", True),
    "duplicado": ("Já existe um usuário com esse login.", False),
    "invalido": ("Confira nome, login (3 a 40 caracteres: letras minúsculas, números, ponto, hífen ou sublinhado), perfil e especialidade (obrigatória para profissional).", False),
    "senha_fraca": ("Senha inválida: use pelo menos %d caracteres." % seguranca.TAMANHO_MIN_SENHA, False),
    "proprio": ("Você não pode desativar nem mudar o perfil da sua própria conta.", False),
    "horario_invalido": ("Confira os horários de atendimento: em cada dia marcado preencha início e fim (de 5 em 5 minutos, entre 06h e 22h), com o início antes do fim e sem sobreposição entre as faixas do mesmo dia.", False),
    "esp_criada": ("Especialidade criada.", True),
    "esp_duplicada": ("Essa especialidade já existe.", False),
    "esp_invalida": ("Nome de especialidade inválido (2 a 40 caracteres).", False),
    "regra_salva": ("Configuração salva.", True),
    "conv_criado": ("Convênio cadastrado.", True),
    "conv_salvo": ("Convênio atualizado.", True),
    "conv_duplicado": ("Já existe um convênio com esse nome.", False),
    "conv_invalido": ("Nome de convênio inválido (2 a 60 caracteres).", False),
    "termo_salvo": ("Texto do termo salvo. Uma nova versão foi criada.", True),
    "termo_igual": ("O texto não mudou.", True),
    "termo_restaurado": ("Voltou para o texto padrão. Uma nova versão foi criada.", True),
    "clinica_salva": ("Dados da clínica salvos. Os próximos termos impressos já saem com eles.", True),
    "termo_invalido": ("O texto do termo não pode ficar vazio nem passar de %d caracteres." % termo.LIMITE_TEXTO, False),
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


def ler_disponibilidade():
    """Lê os dias e horários de atendimento do formulário.

    Campos: dia_N (marcado = atende), ini_N_K e fim_N_K (N = 0 segunda ... 6 domingo; K = faixa 0 a 2).
    Retorna (faixas, erro): faixas = [(dia, 'HH:MM', 'HH:MM'), ...]; erro é True se algo estiver inválido.
    """
    faixas = []
    for dia in range(7):
        if request.form.get("dia_%d" % dia) != "1":
            continue                                     # dia desmarcado: o que estiver digitado é ignorado
        do_dia = []
        for k in range(cal.FAIXAS_POR_DIA):
            ini = request.form.get("ini_%d_%d" % (dia, k), "").strip()
            fim = request.form.get("fim_%d_%d" % (dia, k), "").strip()
            if not ini and not fim:
                continue
            if not (re.fullmatch(r"\d\d:\d\d", ini) and re.fullmatch(r"\d\d:\d\d", fim)):
                return None, True
            try:
                a, b = cal.minutos(ini), cal.minutos(fim)
            except ValueError:
                return None, True
            if (a % cal.UNIDADE or b % cal.UNIDADE or a >= b or a < cal.INICIO_MIN or b > cal.FIM_MIN
                    or int(ini[3:]) > 59 or int(fim[3:]) > 59):
                return None, True
            do_dia.append((a, b))
        if not do_dia:
            return None, True                            # dia marcado sem nenhuma faixa
        do_dia.sort()
        if any(proximo[0] < anterior[1] for anterior, proximo in zip(do_dia, do_dia[1:])):
            return None, True                            # faixas se sobrepõem
        faixas += [(dia, cal.hora_texto(a), cal.hora_texto(b)) for a, b in do_dia]
    return faixas, False


def disponibilidade_para_formulario(faixas):
    """[{dia_semana, inicio, fim}] -> {dia: [(inicio, fim), ...]} para preencher os campos."""
    por_dia = {}
    for f in faixas:
        por_dia.setdefault(f["dia_semana"], []).append((f["inicio"], f["fim"]))
    return por_dia


# ---------- Usuários ----------
@bp.get("/usuarios")
@perfil_obrigatorio("administrador")
def usuarios():
    msg, ok = _msg()
    disponibilidades = db.listar_disponibilidades()
    return render_template(
        "usuarios.html", usuarios=db.listar_usuarios(),
        especialidades=[e for e in db.listar_especialidades() if e["ativa"]],
        resumos={uid: cal.resumo_disponibilidade(f) for uid, f in disponibilidades.items()},
        disp={}, dias_semana=cal.DIAS_SEMANA, n_faixas=cal.FAIXAS_POR_DIA,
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
    financeiro = perfil == "profissional" and request.form.get("acesso_financeiro") == "1"
    if (not re.fullmatch(r"[a-z0-9._-]{3,40}", login) or not nome
            or perfil not in permissoes.PERFIS or (perfil == "profissional" and esp is None)):
        return redirect(url_for("admin.usuarios", msg="invalido"))
    if seguranca.validar_senha_nova(senha):
        return redirect(url_for("admin.usuarios", msg="senha_fraca"))
    faixas = []
    if perfil == "profissional":
        faixas, erro = ler_disponibilidade()
        if erro:
            return redirect(url_for("admin.usuarios", msg="horario_invalido"))
    try:
        novo_id = db.criar_usuario(login, nome, seguranca.criar_hash(senha), perfil, esp, financeiro)
    except sqlite3.IntegrityError:
        return redirect(url_for("admin.usuarios", msg="duplicado"))
    if faixas:
        db.salvar_disponibilidade(novo_id, faixas)
    quem = usuario_atual()["usuario"]
    db.registrar_acesso(quem, "usuario_criado", "%s (%s)%s" % (login, perfil, ", com acesso ao financeiro" if financeiro else ""))
    if financeiro:
        db.registrar_acesso(quem, "acesso_financeiro_alterado", "%s: concedido" % login)
    return redirect(url_for("admin.usuarios", msg="criado"))


@bp.get("/usuarios/<int:uid>")
@perfil_obrigatorio("administrador")
def usuario_editar(uid):
    alvo = db.obter_usuario_por_id(uid)
    if not alvo:
        return redirect(url_for("admin.usuarios"))
    msg, ok = _msg()
    faixas = db.obter_disponibilidade(uid)
    return render_template(
        "usuario_editar.html", alvo=alvo, especialidades=db.listar_especialidades(),
        proprio=alvo["id"] == usuario_atual()["id"], msg=msg, msg_ok=ok,
        disp=disponibilidade_para_formulario(faixas), resumo=cal.resumo_disponibilidade(faixas),
        dias_semana=cal.DIAS_SEMANA, n_faixas=cal.FAIXAS_POR_DIA)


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
    faixas = None
    if perfil == "profissional":
        faixas, erro = ler_disponibilidade()
        if erro:
            return redirect(url_for("admin.usuario_editar", uid=uid, msg="horario_invalido"))
    # A permissão de financeiro só existe para o profissional; ao mudar de perfil ela é zerada.
    financeiro = perfil == "profissional" and request.form.get("acesso_financeiro") == "1"
    financeiro_antes = alvo["perfil"] == "profissional" and bool(alvo["acesso_financeiro"])
    faixas_antes = sorted((f["dia_semana"], f["inicio"], f["fim"]) for f in db.obter_disponibilidade(uid))
    db.atualizar_usuario(uid, nome, perfil, esp, ativo, financeiro)
    if faixas is not None:                      # só profissional tem horários; para os outros nada muda
        db.salvar_disponibilidade(uid, faixas)
    # Auditoria: só o que mudou, sem gravar nome nem senha.
    mudancas = []
    if alvo["perfil"] != perfil:
        mudancas.append("perfil %s -> %s" % (alvo["perfil"], perfil))
    if bool(alvo["ativo"]) != ativo:
        mudancas.append("situação %s -> %s" % ("ativo" if alvo["ativo"] else "inativo", "ativo" if ativo else "inativo"))
    if alvo["especialidade_id"] != esp:
        mudancas.append("especialidade alterada")
    if alvo["nome"] != nome:
        mudancas.append("nome alterado")
    if faixas is not None and sorted(faixas) != faixas_antes:
        mudancas.append("horários de atendimento alterados")
    if financeiro != financeiro_antes:
        mudancas.append("acesso ao financeiro %s" % ("concedido" if financeiro else "retirado"))
    quem = usuario_atual()["usuario"]
    db.registrar_acesso(quem, "usuario_alterado", "%s: %s" % (alvo["usuario"], "; ".join(mudancas) or "sem mudanças"))
    if financeiro != financeiro_antes:
        db.registrar_acesso(quem, "acesso_financeiro_alterado",
                            "%s: %s" % (alvo["usuario"], "concedido" if financeiro else "retirado"))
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
    db.alterar_senha(uid, seguranca.criar_hash(nova))     # as sessões abertas com a senha antiga deixam de valer
    if uid == usuario_atual()["id"]:
        seguranca.renovar_marca_da_senha(db.obter_usuario_por_id(uid))   # o próprio administrador continua aqui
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
    antes = db.obter_regras().get(eid, {"restrito": False, "admin_le": False, "leitores": set()})
    ativa = request.form.get("ativa") == "1"
    restrito, admin_le = request.form.get("restrito") == "1", request.form.get("admin_le") == "1"
    db.definir_especialidade_ativa(eid, ativa)
    db.salvar_regra(eid, restrito, admin_le, leitores)
    mudancas = []
    if bool(esp["ativa"]) != ativa:
        mudancas.append("especialidade %s" % ("ativada" if ativa else "desativada"))
    if antes["restrito"] != restrito:
        mudancas.append("trava %s" % ("ligada" if restrito else "desligada"))
    if antes["admin_le"] != admin_le:
        mudancas.append("leitura pelo administrador %s" % ("liberada" if admin_le else "retirada"))
    if set(antes["leitores"]) != leitores:
        mudancas.append("especialidades leitoras alteradas")
    db.registrar_acesso(usuario_atual()["usuario"], "regra_relatorio_alterada",
                        "%s: %s" % (esp["nome"], "; ".join(mudancas) or "sem mudanças"))
    return redirect(url_for("admin.especialidades", msg="regra_salva"))


# ---------- Registro de acessos ----------
ACESSOS_POR_PAGINA = 100


def _data_do_filtro(texto):
    try:
        return date.fromisoformat((texto or "").strip()).isoformat()
    except ValueError:
        return None


@bp.get("/acessos")
@perfil_obrigatorio("administrador")
def acessos():
    """Registro de auditoria com filtros (usuário, tipo de evento, paciente, período) e conferência dos selos."""
    quem = usuario_atual()["usuario"]
    f = {"usuario": request.args.get("usuario", "").strip()[:40], "grupo": request.args.get("grupo", ""),
         "paciente": request.args.get("paciente", "").strip()[:12],
         "de": _data_do_filtro(request.args.get("de")), "ate": _data_do_filtro(request.args.get("ate"))}
    if f["grupo"] != "sensiveis" and f["grupo"] not in auditoria.CATEGORIAS:
        f["grupo"] = ""
    pid = int(f["paciente"]) if f["paciente"].isdigit() and int(f["paciente"]) < 2 ** 31 else None
    pagina = max(1, request.args.get("pagina", 1, type=int) or 1)
    linhas, total = db.buscar_acessos(
        usuario=f["usuario"] or None, eventos=auditoria.eventos_da_categoria(f["grupo"]) if f["grupo"] else None,
        paciente_id=pid, de=f["de"], ate=f["ate"], limite=ACESSOS_POR_PAGINA,
        deslocamento=(pagina - 1) * ACESSOS_POR_PAGINA)
    for a in linhas:
        a["rotulo"] = auditoria.rotulo(a["evento"])
        a["sensivel"] = auditoria.eh_sensivel(a["evento"])
    paginas = max(1, -(-total // ACESSOS_POR_PAGINA))
    ativos = {k: v for k, v in (("usuario", f["usuario"]), ("grupo", f["grupo"]), ("paciente", pid), ("de", f["de"]),
                                ("ate", f["ate"])) if v}

    def link(n):
        return url_for("admin.acessos", **dict(ativos, pagina=n if n > 1 else None))

    resposta = render_template(
        "acessos.html", acessos=linhas, total=total, pagina=pagina, paginas=paginas, f=f, link=link,
        categorias=auditoria.CATEGORIAS, usuarios_registro=db.listar_usuarios_do_registro(),
        integridade=db.verificar_cadeia_acessos(), paciente=db.obter_paciente(pid) if pid else None,
        filtrado=bool(ativos), por_pagina=ACESSOS_POR_PAGINA)
    if pagina == 1:         # quem consultou o registro também fica registrado (aparece na próxima consulta)
        db.registrar_acesso(quem, "auditoria_consultada",
                            ", ".join("%s=%s" % kv for kv in ativos.items()) or "sem filtros", pid)
    return resposta


# ---------- Backup e restauração ----------
log = logging.getLogger("espacoluz.backup")
PALAVRA_DE_CONFIRMACAO = "RESTAURAR"
MENSAGENS_BACKUP = {
    "senha_curta": "A senha do backup precisa ter pelo menos %d caracteres." % backup.SENHA_MINIMA,
    "senha_longa": "A senha do backup é longa demais.",
    "senha_diferente": "A senha e a confirmação são diferentes.",
}


def _pasta_backups():
    return Path(current_app.config["PASTA_BACKUPS"])


def _caminho_do_banco():
    return current_app.config["DB_CAMINHO"]


CHAVE_DIAS_COPIAS = "copias_automaticas_dias"


def dias_das_copias():
    """Por quantos dias as cópias automáticas .db (sem senha) ficam guardadas. O administrador escolhe na tela de backup."""
    try:
        dias = int(db.obter_config(CHAVE_DIAS_COPIAS, backup.DIAS_COPIAS_PADRAO))
    except (TypeError, ValueError):
        dias = backup.DIAS_COPIAS_PADRAO
    return dias if dias in backup.OPCOES_DIAS_COPIAS else backup.DIAS_COPIAS_PADRAO


def manutencao_dos_backups(quem):
    """Apaga os restos de operações interrompidas e as cópias automáticas vencidas que já têm um backup criptografado
    mais novo. Roda ao abrir o programa (quem = "sistema") e depois de cada backup criado. Devolve os nomes apagados."""
    pasta = Path(current_app.config["PASTA_BACKUPS"])
    restos = backup.limpar_temporarios(current_app.config["PASTA_DADOS"], pasta)
    if restos:
        log.info("Restos de operações interrompidas apagados: %d", restos)
    apagadas = backup.limpar_copias_automaticas(pasta, dias_das_copias())
    if apagadas:
        db.registrar_acesso(quem, "copias_automaticas_apagadas",
                            "prazo de %d dias: %s" % (dias_das_copias(), ", ".join(apagadas)))
    return apagadas


def _pagina_backup(resultado=None, arquivo_verificado=None):
    pasta = _pasta_backups()
    ultimo = backup.ultimo_backup(pasta)
    dias = dias_das_copias()
    return render_template(
        "backup.html", itens=backup.listar_backups(pasta), pasta=str(pasta), ultimo=ultimo,
        avisos=get_flashed_messages(with_categories=True), resultado=resultado,
        arquivo_verificado=arquivo_verificado, senha_minima=backup.SENHA_MINIMA,
        palavra=PALAVRA_DE_CONFIRMACAO, copias=backup.situacao_copias(pasta, dias), dias_copias=dias,
        opcoes_dias=backup.OPCOES_DIAS_COPIAS, limite_gb=backup.LIMITE_BANCO // 1024 ** 3)


@bp.get("/backup")
@perfil_obrigatorio("administrador")
def backup_tela():
    return _pagina_backup()


@bp.post("/backup/criar")
@perfil_obrigatorio("administrador")
def backup_criar():
    if not csrf_ok():
        return "Pedido inválido.", 400
    senha, repeticao = request.form.get("senha", ""), request.form.get("repita", "")
    erro = backup.validar_senha_do_backup(senha, repeticao)
    if erro:
        flash(MENSAGENS_BACKUP[erro], "erro")
        return redirect(url_for("admin.backup_tela"))
    try:
        r = backup.criar_backup(_caminho_do_banco(), _pasta_backups(), senha,
                                request.form.get("copia_em", "").strip() or None)
    except backup.BackupErro as e:                 # sem espaço no disco, banco grande demais: a mensagem já explica
        flash(str(e), "erro")
        return redirect(url_for("admin.backup_tela"))
    except Exception:
        log.exception("Falha ao criar o backup")
        flash("Não foi possível criar o backup. Confira se há espaço livre no disco e tente de novo.", "erro")
        return redirect(url_for("admin.backup_tela"))
    quem = usuario_atual()["usuario"]
    db.registrar_acesso(quem, "backup_criado", r["arquivo"].name)
    flash("Backup criado: %s. Guarde a senha: sem ela o arquivo não pode ser aberto e o sistema não consegue recuperá-la."
          % r["arquivo"].name, "ok")
    if r["copia_extra"]:
        flash("Uma cópia também foi salva em %s." % r["copia_extra"].parent, "ok")
    if r["erro_copia"]:
        flash("O backup foi criado, mas " + r["erro_copia"][0].lower() + r["erro_copia"][1:], "erro")
    try:
        apagadas = manutencao_dos_backups(quem)
    except Exception:
        log.exception("Falha ao apagar as cópias automáticas antigas")
        apagadas = []
    if apagadas:
        flash("Com o backup novo, %d cópia%s automática%s antiga%s (sem senha) %s apagada%s."
              % ((len(apagadas),) + (("", "", "", "foi", "") if len(apagadas) == 1 else ("s", "s", "s", "foram", "s"))),
              "ok")
    return redirect(url_for("admin.backup_tela"))


@bp.post("/backup/prazo-copias")
@perfil_obrigatorio("administrador")
def backup_prazo_copias():
    """Por quantos dias guardar as cópias automáticas .db (sem senha)."""
    if not csrf_ok():
        return "Pedido inválido.", 400
    try:
        dias = int(request.form.get("dias", ""))
    except ValueError:
        dias = None
    if dias not in backup.OPCOES_DIAS_COPIAS:
        flash("Escolha um dos prazos da lista.", "erro")
        return redirect(url_for("admin.backup_tela"))
    antes = dias_das_copias()
    if dias != antes:
        db.salvar_config(CHAVE_DIAS_COPIAS, str(dias))
        db.registrar_acesso(usuario_atual()["usuario"], "prazo_copias_alterado", "%d -> %d dias" % (antes, dias))
    flash("As cópias automáticas serão guardadas por %d dias (e só apagadas quando houver um backup criptografado "
          "mais novo)." % dias, "ok")
    return redirect(url_for("admin.backup_tela"))


def _arquivo_do_formulario():
    nome = request.form.get("arquivo", "")
    return nome, backup.caminho_seguro(_pasta_backups(), nome)


def _explicar(erro):
    if isinstance(erro, backup.BackupErro):
        return str(erro)
    return "Não foi possível concluir a operação."


@bp.post("/backup/verificar")
@perfil_obrigatorio("administrador")
def backup_verificar():
    """Abre o backup e confere se está inteiro, sem alterar nada."""
    if not csrf_ok():
        return "Pedido inválido.", 400
    nome, caminho = _arquivo_do_formulario()
    if caminho is None:
        flash("Arquivo de backup não encontrado.", "erro")
        return redirect(url_for("admin.backup_tela"))
    try:
        info = backup.verificar_backup(caminho, request.form.get("senha", ""), db.VERSAO_ESQUEMA)
    except backup.BackupErro as e:
        flash(_explicar(e), "erro")
        return redirect(url_for("admin.backup_tela"))
    except Exception:
        log.exception("Falha ao verificar o backup")
        flash("Não foi possível verificar o backup.", "erro")
        return redirect(url_for("admin.backup_tela"))
    db.registrar_acesso(usuario_atual()["usuario"], "backup_verificado", nome)
    return _pagina_backup(resultado=info, arquivo_verificado=nome)


@bp.post("/backup/restaurar")
@perfil_obrigatorio("administrador")
def backup_restaurar():
    if not csrf_ok():
        return "Pedido inválido.", 400
    nome, caminho = _arquivo_do_formulario()
    if caminho is None:
        flash("Arquivo de backup não encontrado.", "erro")
        return redirect(url_for("admin.backup_tela"))
    if request.form.get("confirmar", "").strip().upper() != PALAVRA_DE_CONFIRMACAO:
        flash("Para restaurar, digite %s no campo de confirmação." % PALAVRA_DE_CONFIRMACAO, "erro")
        return redirect(url_for("admin.backup_tela"))
    quem = usuario_atual()["usuario"]
    try:
        info = backup.restaurar(_caminho_do_banco(), _pasta_backups(), caminho,
                                request.form.get("senha", ""), db.VERSAO_ESQUEMA)
    except backup.BackupErro as e:
        db.registrar_acesso(quem, "restauracao_recusada", nome)
        flash(_explicar(e) + " Nada foi alterado.", "erro")
        return redirect(url_for("admin.backup_tela"))
    except Exception:
        log.exception("Falha ao restaurar o backup")
        flash("Não foi possível restaurar o backup. Nada foi alterado.", "erro")
        return redirect(url_for("admin.backup_tela"))
    db.fechar_conexao()
    db.preparar_banco(_caminho_do_banco())      # se o backup for de uma versão anterior, atualiza (com cópia antes)
    db.registrar_acesso(quem, "backup_restaurado", "%s (cópia de segurança: %s)" % (nome, info["copia_de_seguranca"]))
    current_app.config["SESSOES_DESDE"] = time.time()    # nenhuma sessão aberta antes continua valendo
    session.clear()                              # quem estava logado pode nem existir mais no backup
    flash("Backup restaurado. Os dados anteriores foram guardados em %s. Entre novamente." % info["copia_de_seguranca"], "ok")
    return redirect(url_for("principal.login"))


@bp.post("/backup/importar")
@perfil_obrigatorio("administrador")
def backup_importar():
    if not csrf_ok():
        return "Pedido inválido.", 400
    arquivo = request.files.get("arquivo")
    if arquivo is None or not arquivo.filename:
        flash("Escolha o arquivo de backup (.eluzbak) para importar.", "erro")
        return redirect(url_for("admin.backup_tela"))
    if not arquivo.filename.lower().endswith(backup.EXTENSAO):
        flash("Só é possível importar arquivos %s." % backup.EXTENSAO, "erro")
        return redirect(url_for("admin.backup_tela"))
    try:
        destino = backup.importar_backup(_pasta_backups(), arquivo.filename, arquivo.stream)   # copiado aos poucos
    except backup.BackupErro as e:
        flash(str(e), "erro")
        return redirect(url_for("admin.backup_tela"))
    db.registrar_acesso(usuario_atual()["usuario"], "backup_importado", destino.name)
    flash("Backup importado como %s. Use \"Verificar\" para conferir a senha e o conteúdo." % destino.name, "ok")
    return redirect(url_for("admin.backup_tela"))


@bp.post("/backup/excluir")
@perfil_obrigatorio("administrador")
def backup_excluir():
    if not csrf_ok():
        return "Pedido inválido.", 400
    nome = request.form.get("arquivo", "")
    if backup.apagar_backup(_pasta_backups(), nome):
        db.registrar_acesso(usuario_atual()["usuario"], "backup_excluido", nome)
        flash("Arquivo %s excluído." % nome, "ok")
    else:
        flash("Arquivo de backup não encontrado.", "erro")
    return redirect(url_for("admin.backup_tela"))


@bp.post("/backup/abrir-pasta")
@perfil_obrigatorio("administrador")
def backup_abrir_pasta():
    if not csrf_ok():
        return "Pedido inválido.", 400
    pasta = _pasta_backups()
    pasta.mkdir(parents=True, exist_ok=True)
    if not backup.abrir_pasta(pasta):
        flash("Não foi possível abrir a pasta automaticamente. Ela fica em: %s" % pasta, "erro")
    return redirect(url_for("admin.backup_tela"))


# ---------- Saúde do sistema ----------
def _pagina_saude(resultado_banco=None, resultado_registro=None):
    itens = saude.montar(
        versao_programa=VERSAO, esquema_banco=db.versao_do_banco(), esquema_esperado=db.VERSAO_ESQUEMA,
        caminho_banco=_caminho_do_banco(), tamanho_documentos=db.tamanho_dos_documentos(),
        pasta_backups=_pasta_backups(), dias_copias=dias_das_copias(),
        ultima_verificacao=db.ultima_verificacao_de_backup(),
        resultado_banco=resultado_banco, resultado_registro=resultado_registro)
    geral, problemas, avisos = saude.resumo(itens)
    return render_template("saude.html", itens=itens, geral=geral, frase=saude.frase_do_resumo(problemas, avisos),
                           conferido=resultado_banco is not None,
                           informacoes=saude.informacoes(current_app.config["PASTA_DADOS"], _pasta_backups()))


@bp.get("/saude")
@perfil_obrigatorio("administrador")
def saude_tela():
    return _pagina_saude()


@bp.post("/saude/conferir")
@perfil_obrigatorio("administrador")
def saude_conferir():
    """Confere na hora a integridade do banco e a sequência de selos do registro de acessos (pode levar alguns
    segundos num banco grande, por isso só roda quando o administrador pede)."""
    if not csrf_ok():
        return "Pedido inválido.", 400
    resultado_banco = db.conferir_integridade()
    resultado_registro = db.verificar_cadeia_acessos()
    db.registrar_acesso(usuario_atual()["usuario"], "saude_conferida",
                        "banco %s, registro %s" % ("ok" if resultado_banco == "ok" else "com problema",
                                                   "ok" if resultado_registro["ok"] else "alterado"))
    return _pagina_saude(resultado_banco, resultado_registro)


# ---------- Convênios ----------
@bp.get("/convenios")
@perfil_obrigatorio("administrador")
def convenios():
    texto, ok = _msg()
    return render_template("convenios.html", convenios=db.listar_convenios(), msg=texto, msg_ok=ok)


@bp.post("/convenios/novo")
@perfil_obrigatorio("administrador")
def convenio_novo():
    if not csrf_ok():
        return "Pedido inválido.", 400
    nome = cadastro.limpar_nome(request.form.get("nome"), 60)
    if len(nome) < 2:
        return redirect(url_for("admin.convenios", msg="conv_invalido"))
    try:
        cid = db.criar_convenio(nome)
    except db.ConvenioDuplicadoError:
        return redirect(url_for("admin.convenios", msg="conv_duplicado"))
    db.registrar_acesso(usuario_atual()["usuario"], "convenio_criado", "convenio %d" % cid)
    return redirect(url_for("admin.convenios", msg="conv_criado"))


@bp.post("/convenios/<int:cid>")
@perfil_obrigatorio("administrador")
def convenio_salvar(cid):
    if not csrf_ok():
        return "Pedido inválido.", 400
    if not db.obter_convenio(cid):
        return redirect(url_for("admin.convenios"))
    nome = cadastro.limpar_nome(request.form.get("nome"), 60)
    if len(nome) < 2:
        return redirect(url_for("admin.convenios", msg="conv_invalido"))
    try:
        db.atualizar_convenio(cid, nome, request.form.get("ativo") == "1")
    except db.ConvenioDuplicadoError:
        return redirect(url_for("admin.convenios", msg="conv_duplicado"))
    db.registrar_acesso(usuario_atual()["usuario"], "convenio_alterado", "convenio %d" % cid)
    return redirect(url_for("admin.convenios", msg="conv_salvo"))


# ---------- Termo de consentimento ----------
def _versao_do_termo():
    try:
        return int(db.obter_config("termo_versao", str(termo.VERSAO_INICIAL)))
    except ValueError:
        return termo.VERSAO_INICIAL


@bp.get("/termo")
@perfil_obrigatorio("administrador")
def termo_editar():
    texto, ok = _msg()
    return render_template("termo_editar.html", texto_termo=db.obter_config("termo_texto", termo.TEXTO_PADRAO),
                           clinica=termo.dados_da_clinica(db.obter_config), limite_dado=termo.LIMITE_DADO_DA_CLINICA,
                           versao=_versao_do_termo(), limite=termo.LIMITE_TEXTO, msg=texto, msg_ok=ok)


@bp.post("/termo/clinica")
@perfil_obrigatorio("administrador")
def termo_clinica_salvar():
    if not csrf_ok():
        return "Pedido inválido.", 400
    lim = termo.LIMITE_DADO_DA_CLINICA
    db.salvar_config("clinica_nome", cadastro.limpar_nome(request.form.get("clinica_nome"), lim))
    db.salvar_config("dpo_nome", cadastro.limpar_nome(request.form.get("dpo_nome"), lim))
    db.salvar_config("dpo_contato", cadastro.limpar_nome(request.form.get("dpo_contato"), lim))
    db.salvar_config("clinica_documento", cadastro.limpar_nome(request.form.get("clinica_documento"), lim))
    db.salvar_config("clinica_endereco", cadastro.limpar_nome(request.form.get("clinica_endereco"), lim))
    db.registrar_acesso(usuario_atual()["usuario"], "termo_clinica_alterada", "dados da clínica no termo")
    return redirect(url_for("admin.termo_editar", msg="clinica_salva"))


@bp.post("/termo")
@perfil_obrigatorio("administrador")
def termo_salvar():
    if not csrf_ok():
        return "Pedido inválido.", 400
    if request.form.get("acao") == "padrao":
        novo, codigo = termo.TEXTO_PADRAO, "termo_restaurado"
    else:
        novo, codigo = request.form.get("texto", "").replace("\r\n", "\n").strip(), "termo_salvo"
    if not novo or len(novo) > termo.LIMITE_TEXTO:
        return redirect(url_for("admin.termo_editar", msg="termo_invalido"))
    if novo == db.obter_config("termo_texto", termo.TEXTO_PADRAO):
        return redirect(url_for("admin.termo_editar", msg="termo_igual"))
    nova_versao = _versao_do_termo() + 1
    db.salvar_config("termo_texto", novo)
    db.salvar_config("termo_versao", str(nova_versao))
    db.registrar_acesso(usuario_atual()["usuario"], "termo_alterado", "versao %d" % nova_versao)
    return redirect(url_for("admin.termo_editar", msg=codigo))


# ---------- Banco de termos (responsabilidades, uso de imagem, avaliação...) ----------
MENSAGENS_TERMOS = {
    "criado": ("Termo cadastrado (versão 1).", True),
    "salvo": ("Alterações salvas.", True),
    "nova_versao": ("Texto salvo como uma nova versão. As versões anteriores continuam guardadas.", True),
}
ERRO_DOCX = ("Envie um documento do Word salvo como .docx. O formato .doc antigo, PDF e imagens não podem ser "
             "importados (no Word, use Arquivo > Salvar como > Documento do Word).")


def _gestor_de_termos(funcao):
    """Telas do banco de termos: a regra fica em permissoes.pode_gerir_termos."""
    @wraps(funcao)
    def interno(*args, **kwargs):
        u = usuario_atual()
        if u is None:
            return redirect(url_for("principal.login"))
        if not permissoes.pode_gerir_termos(u):
            return negar()
        return funcao(*args, **kwargs)
    return interno


def _agora():
    return datetime.now().isoformat(sep=" ", timespec="seconds")


def _ler_modelo_do_formulario():
    """(campos, erro). 'erro' é um texto pronto para mostrar, ou None."""
    minimo, maximo = termo.TAMANHO_NOME_MODELO
    f = {"nome": cadastro.limpar_nome(request.form.get("nome"), maximo),
         "texto": request.form.get("texto", "").replace("\r\n", "\n").strip(),
         "ativo": request.form.get("ativo") == "1"}
    if len(f["nome"]) < minimo:
        return f, "Dê um nome ao termo (de %d a %d caracteres)." % (minimo, maximo)
    if not f["texto"]:
        return f, "O texto do termo não pode ficar vazio."
    if len(f["texto"]) > termo.LIMITE_TEXTO_MODELO:
        return f, "O texto passa de %d caracteres. Divida em termos menores." % termo.LIMITE_TEXTO_MODELO
    return f, None


def _tela_do_modelo(m, f, erro=None, msg=None, msg_ok=False, codigo=200):
    return render_template(
        "termo_modelo.html", m=m, f=f, erro=erro, msg=msg, msg_ok=msg_ok, titulo_tela=m["nome"] if m else "Novo termo",
        versoes=db.listar_versoes_do_termo(m["id"]) if m else [], marcadores=termo.MARCADORES,
        limite=termo.LIMITE_TEXTO_MODELO, limite_nome=termo.TAMANHO_NOME_MODELO[1],
        limite_mb=documentos.LIMITE_BYTES // 1024 // 1024), codigo


@bp.get("/termos")
@_gestor_de_termos
def termos():
    msg, ok = MENSAGENS_TERMOS.get(request.args.get("msg"), (None, False))
    return render_template("termos.html", modelos=db.listar_termos_modelos(), versao_lgpd=_versao_do_termo(),
                           msg=msg, msg_ok=ok)


@bp.get("/termos/novo")
@_gestor_de_termos
def termo_modelo_novo():
    return _tela_do_modelo(None, {"nome": "", "texto": "", "ativo": True})


@bp.post("/termos/novo")
@_gestor_de_termos
def termo_modelo_criar():
    if not csrf_ok():
        return "Pedido inválido.", 400
    f, erro = _ler_modelo_do_formulario()
    if erro:
        return _tela_do_modelo(None, f, erro, codigo=400)
    quem = usuario_atual()["usuario"]
    try:
        mid = db.criar_termo_modelo(f["nome"], f["texto"], quem, _agora())
    except db.TermoDuplicadoError:
        return _tela_do_modelo(None, f, "Já existe um termo com esse nome.", codigo=400)
    db.registrar_acesso(quem, "termo_modelo_criado", "modelo %d, versao 1" % mid)
    return redirect(url_for("admin.termo_modelo", mid=mid, msg="criado"))


@bp.get("/termos/<int:mid>")
@_gestor_de_termos
def termo_modelo(mid):
    m = db.obter_termo_modelo(mid)
    if not m:
        return redirect(url_for("admin.termos"))
    msg, ok = MENSAGENS_TERMOS.get(request.args.get("msg"), (None, False))
    return _tela_do_modelo(m, {"nome": m["nome"], "texto": m["texto"], "ativo": bool(m["ativo"])}, msg=msg, msg_ok=ok)


@bp.post("/termos/<int:mid>")
@_gestor_de_termos
def termo_modelo_salvar(mid):
    if not csrf_ok():
        return "Pedido inválido.", 400
    m = db.obter_termo_modelo(mid)
    if not m:
        return redirect(url_for("admin.termos"))
    f, erro = _ler_modelo_do_formulario()
    if erro:
        return _tela_do_modelo(m, f, erro, codigo=400)
    quem = usuario_atual()["usuario"]
    try:
        nova = db.salvar_termo_modelo(mid, f["nome"], f["ativo"], f["texto"], quem, _agora())
    except db.TermoDuplicadoError:
        return _tela_do_modelo(m, f, "Já existe outro termo com esse nome.", codigo=400)
    # Auditoria: só o que mudou (número da versão, nome alterado, situação), nunca o texto.
    mudancas = []
    if nova:
        mudancas.append("versao %d" % nova)
    if f["nome"] != m["nome"]:
        mudancas.append("nome alterado")
    if f["ativo"] != bool(m["ativo"]):
        mudancas.append("modelo %s" % ("ativado" if f["ativo"] else "desativado"))
    db.registrar_acesso(quem, "termo_modelo_alterado", "modelo %d: %s" % (mid, "; ".join(mudancas) or "sem mudanças"))
    return redirect(url_for("admin.termo_modelo", mid=mid, msg="nova_versao" if nova else "salvo"))


@bp.post("/termos/importar")
@_gestor_de_termos
def termos_importar():
    """Lê o texto de um .docx e devolve o formulário já preenchido. NADA é salvo aqui e o arquivo não é guardado:
    o administrador confere o texto e clica em Salvar."""
    try:
        if not csrf_ok():
            return "Pedido inválido.", 400
        arquivo = request.files.get("arquivo")
        dados = arquivo.read(documentos.LIMITE_BYTES + 1) if arquivo else b""
        nome_arquivo = (arquivo.filename or "") if arquivo else ""
        mid = request.form.get("mid", type=int)
    except RequestEntityTooLarge:
        return redirect(url_for("admin.termos"))
    m = db.obter_termo_modelo(mid) if mid else None
    if mid and not m:
        return redirect(url_for("admin.termos"))
    f = ({"nome": m["nome"], "texto": m["texto"], "ativo": bool(m["ativo"])} if m
         else {"nome": "", "texto": "", "ativo": True})
    erro, texto = None, None
    if not dados:
        erro = "Escolha o arquivo do Word (.docx) para importar."
    elif len(dados) > documentos.LIMITE_BYTES:
        erro = "O arquivo é maior que %d MB." % (documentos.LIMITE_BYTES // 1024 // 1024)
    elif documentos.detectar_formato(dados) != "docx" or not nome_arquivo.lower().endswith(".docx"):
        erro = ERRO_DOCX
    else:
        texto, erro = termo.extrair_texto_docx(dados)
    if erro:
        return _tela_do_modelo(m, f, erro, codigo=400)
    f["texto"] = texto
    if not m:                                       # termo novo: o nome do arquivo vira a sugestão de nome
        f["nome"] = cadastro.limpar_nome(re.sub(r"[_-]+", " ", Path(nome_arquivo).stem), termo.TAMANHO_NOME_MODELO[1])
    return _tela_do_modelo(m, f, msg="Texto importado do Word. Confira, ajuste as marcações entre colchetes e clique "
                                     "em Salvar: nada foi salvo ainda.", msg_ok=True)


# ---------- Cadastros com o mesmo nome ----------
@bp.get("/duplicados")
@perfil_obrigatorio("administrador")
def duplicados():
    return render_template("duplicados.html", grupos=db.listar_grupos_duplicados())
