"""Telas e ações do dia a dia (início, pacientes, agenda, relatórios, login)."""
import re
import time
import unicodedata
from datetime import date, datetime, timedelta

from flask import (Blueprint, current_app, flash, get_flashed_messages, redirect, render_template, request,
                   session, url_for)

from . import backup, cadastro, contatos, financeiro, rotas_documentos, rotas_registros, termo
from . import calendario as cal
from . import db, permissoes, seguranca
from .seguranca import br_data, csrf_ok, login_obrigatorio, negar, perfil_obrigatorio, usuario_atual

bp = Blueprint("principal", __name__)

SERVICOS = cadastro.SERVICOS
DESEMPENHOS = ("Não realizou", "Com ajuda total", "Com ajuda parcial", "Com independência")
STATUS_ORDEM = ("agendado", "realizado", "faltou", "cancelado")
STATUS_NOMES = {"agendado": "Agendado", "realizado": "Realizado", "faltou": "Faltou", "cancelado": "Cancelado"}
MOTIVOS_REAGENDAMENTO = {
    "familia": "Pedido da família",
    "profissional": "Pedido do profissional",
    "clinica": "Imprevisto da clínica",
    "outro": "Outro motivo",
}
DIAS_PARA_EVOLUIR = 30          # evoluções pendentes: só os atendimentos realizados nos últimos 30 dias
VISTAS = ("semana", "dia", "lista")
PERIODOS = ("todos", "semana", "hoje")
DIAS = ("segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo")
MESES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
         "setembro", "outubro", "novembro", "dezembro")
MENSAGENS = {
    "ok": ("Atendimento agendado.", True),
    "conflito": ("Este paciente já tem atendimento que se sobrepõe a esse horário.", False),
    "conflito_prof": ("Este profissional já tem atendimento que se sobrepõe a esse horário.", False),
    "invalido": ("Dados inválidos. Confira paciente, data (de hoje em diante), horário (entre 06h e 22h, de 5 em 5 minutos), duração, tipo e profissional.", False),
}
MENSAGENS_ATENDIMENTO = {
    "confirmado": ("Confirmação registrada.", True),
    "confirmacao_desfeita": ("Confirmação desfeita.", True),
    "reagendado": ("Atendimento reagendado. O histórico da remarcação ficou guardado.", True),
    "sem_mudanca": ("Nada mudou: o novo horário é igual ao atual.", False),
    "nao_confirma": ("Só dá para confirmar atendimento agendado, de hoje em diante.", False),
    "nao_reagenda": ("Só dá para reagendar atendimento que ainda está como Agendado.", False),
    "paciente_arquivado": ("Este paciente está arquivado: restaure a ficha antes de reagendar.", False),
    "confirmacao_invalida": ("Escolha com quem falou e por qual meio.", False),
    "evolucao_ja_existe": ("Este atendimento já tem evolução registrada. Para mudar o texto, edite a evolução na ficha.", False),
    "evolucao_sem_atendimento": ("Não dá para registrar evolução de atendimento que faltou ou foi cancelado.", False),
    "cobranca_nao_cria": ("Não dá para criar cobrança: o atendimento foi cancelado ou já tem uma cobrança ativa.", False),
    **rotas_registros.MENSAGENS_ATENDIMENTO,
}
MENSAGENS_FICHA = {
    "ok": ("Evolução salva.", True),
    "editado": ("Evolução atualizada. A versão anterior ficou guardada no histórico.", True),
    "sem_mudanca": ("Nada mudou na evolução, então nada foi gravado.", True),
    "paciente_ok": ("Dados do paciente atualizados.", True),
    "paciente_criado": ("Paciente cadastrado. Se quiser, imprima o termo de consentimento para o responsável assinar.", True),
    "arquivado": ("Paciente arquivado. Nada foi apagado: ele pode ser restaurado a qualquer momento.", True),
    "restaurado": ("Paciente restaurado.", True),
    "documento_enviado": rotas_documentos.MENSAGENS["enviado"],
    "removido": rotas_documentos.MENSAGENS["removido"],
}


def mensagem_da_agenda():
    """Texto do aviso da agenda (vem do endereço: ?msg=...). Retorna (texto, é_sucesso)."""
    codigo = request.args.get("msg")
    if codigo == "fora_horario":
        prof = db.obter_usuario_por_id(request.args.get("pm", type=int) or 0)
        if prof and prof["perfil"] == "profissional":
            resumo = cal.resumo_disponibilidade(db.obter_disponibilidade(prof["id"]))
            return ("%s atende apenas em: %s. Para agendar fora desse horário, peça ao administrador um encaixe "
                    "ou ajuste os horários no cadastro do profissional." % (prof["nome"], resumo)), False
        return "Horário fora do atendimento do profissional.", False
    return MENSAGENS.get(codigo, (None, False))


def mensagem_do_atendimento():
    """Aviso da tela do atendimento: os próprios avisos, ou os mesmos da agenda (conflito, fora do horário...)."""
    codigo = request.args.get("msg")
    if codigo in MENSAGENS_ATENDIMENTO:
        return MENSAGENS_ATENDIMENTO[codigo]
    if codigo == "ok":
        return None, False
    return mensagem_da_agenda()


def hoje():
    """Data de hoje no relógio do computador."""
    return date.today()


def agora_em_minutos():
    agora = datetime.now()
    return agora.hour * 60 + agora.minute


def normalizar(texto):
    sem_acento = unicodedata.normalize("NFD", texto or "").encode("ascii", "ignore").decode()
    return sem_acento.lower().strip()


def rotulo_data(iso, hoje_iso):
    d = date.fromisoformat(iso)
    rotulo = "%s, %s" % (DIAS[d.weekday()], d.strftime("%d/%m"))
    return rotulo + (" (hoje)" if iso == hoje_iso else "")


def data_extenso(d):
    return "%s, %d de %s de %d" % (DIAS[d.weekday()], d.day, MESES[d.month - 1], d.year)


def escopo_do_usuario(u):
    """Profissional vê só os próprios atendimentos (painel, agenda e ficha); os demais perfis veem todos."""
    return permissoes.escopo_agenda(u)


def ler_data(texto, padrao):
    try:
        return date.fromisoformat(texto)
    except (TypeError, ValueError):
        return padrao


def destino_seguro(padrao):
    """Volta para a tela de onde o usuário veio, só se for um endereço da agenda deste programa."""
    destino = request.form.get("voltar", "")
    if destino.startswith("/agenda") and "//" not in destino and "\\" not in destino \
            and "\n" not in destino and "\r" not in destino:
        return destino
    return padrao


# ---------- Entrada e saída ----------
LOGIN_VALIDO = re.compile(r"[a-z0-9._-]{3,40}")


@bp.route("/primeiro-acesso", methods=["GET", "POST"])
def primeiro_acesso():
    """Cria o primeiro administrador quando o sistema acabou de ser instalado (banco sem nenhum usuário).

    Depois que existe qualquer usuário, esta tela deixa de existir: ninguém consegue criar um
    administrador por aqui em um sistema já em uso.
    """
    if db.contar_usuarios() > 0:
        return redirect(url_for("principal.login"))
    erro, dados = None, {"nome": "", "usuario": ""}
    if request.method == "POST":
        dados = {"nome": request.form.get("nome", "").strip()[:80], "usuario": request.form.get("u", "").strip().lower()[:200]}
        senha, repita = request.form.get("s", ""), request.form.get("r", "")
        if not csrf_ok():
            erro = "Sessão expirada. Tente novamente."
        elif not dados["nome"]:
            erro = "Informe o seu nome."
        elif not LOGIN_VALIDO.fullmatch(dados["usuario"]):
            erro = "Usuário inválido: use de 3 a 40 caracteres entre letras minúsculas, números, ponto, hífen ou sublinhado."
        elif seguranca.validar_senha_nova(senha):
            erro = seguranca.validar_senha_nova(senha)
        elif senha != repita:
            erro = "As senhas são diferentes."
        else:
            if db.criar_primeiro_administrador(dados["usuario"], dados["nome"], seguranca.criar_hash(senha)) is None:
                return redirect(url_for("principal.login"))
            db.registrar_acesso(dados["usuario"], "primeiro_administrador_criado")
            flash("Administrador criado. Entre com o usuário e a senha que você acabou de escolher.", "ok")
            return redirect(url_for("principal.login"))
    return render_template("primeiro_acesso.html", erro=erro, dados=dados)


CHAVE_ULTIMO_LOGIN = "ultimo_login"


def _usuario_lembrado():
    """Último usuário que entrou com sucesso neste computador (só o login, nunca a senha).
    Fica no banco local, porque a janela do programa abre em modo privado e não guarda nada ao fechar.
    Usuário desativado ou que não existe mais não é sugerido."""
    login_salvo = db.obter_config(CHAVE_ULTIMO_LOGIN)
    u = db.obter_usuario(login_salvo) if login_salvo else None
    return u["usuario"] if u and u["ativo"] else None


@bp.route("/login", methods=["GET", "POST"])
def login():
    if db.contar_usuarios() == 0:
        return redirect(url_for("principal.primeiro_acesso"))
    erro = None
    trocar = request.args.get("trocar") == "1"
    lembrado = None if trocar else _usuario_lembrado()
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
                    seguranca.abrir_sessao(usuario)
                    db.salvar_config(CHAVE_ULTIMO_LOGIN, usuario["usuario"])
                    db.registrar_acesso(usuario["usuario"], "login_ok")
                    # Depois do bloqueio por inatividade, volta para a tela em que a pessoa estava.
                    return redirect(seguranca.destino_interno(request.args.get("next")) or url_for("principal.home"))
                seguranca.registrar_falha(nome)
                # Só registra o nome se o usuário existe (evita gravar uma senha digitada no campo errado).
                db.registrar_acesso(usuario["usuario"] if usuario else None, "login_falha")
                erro = "Usuário ou senha incorretos."
                # Senha errada: o usuário digitado continua no campo, mas só se ele existe (se a pessoa digitou a
                # senha no campo errado, ela não volta para a tela).
                if usuario:
                    lembrado = usuario["usuario"]
    return render_template("login.html", erro=erro, avisos=get_flashed_messages(with_categories=True),
                           lembrado=lembrado, trocar=trocar)


@bp.get("/sair")
def sair():
    u = usuario_atual()
    if u:
        db.registrar_acesso(u["usuario"], "sair")
    session.clear()
    return redirect(url_for("principal.login"))


@bp.get("/bloquear")
def bloquear():
    """A tela ficou parada por muito tempo (app.js): encerra a sessão e pede a senha de novo.
    Depois de entrar, a pessoa volta para a tela em que estava."""
    u = usuario_atual()
    if u:
        db.registrar_acesso(u["usuario"], "sessao_bloqueada", "inatividade")
    session.clear()
    flash(seguranca.AVISO_INATIVIDADE, "ok")
    voltar = seguranca.destino_interno(request.args.get("voltar"))
    return redirect(url_for("principal.login", next=voltar) if voltar else url_for("principal.login"))


@bp.get("/sessao/ativa")
@login_obrigatorio
def sessao_ativa():
    """Enquanto a pessoa digita um texto longo sem trocar de tela, o app.js avisa por aqui que ela continua usando."""
    return "", 204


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
            seguranca.renovar_marca_da_senha(db.obter_usuario_por_id(u["id"]))   # as outras sessões saem
            db.registrar_acesso(u["usuario"], "senha_propria_alterada")
            msg, ok = "Senha alterada.", True
    return render_template("minha_senha.html", msg=msg, msg_ok=ok)


DIAS_SEM_BACKUP = 7


def aviso_de_backup(usuario):
    """Lembrete para o administrador quando não há backup criptografado recente."""
    if not permissoes.eh_admin(usuario):
        return None
    ultimo = backup.ultimo_backup(current_app.config["PASTA_BACKUPS"])
    if ultimo is None:
        return "Ainda não foi feito nenhum backup criptografado dos dados."
    dias = (datetime.now() - ultimo).days
    if dias >= DIAS_SEM_BACKUP:
        return "O último backup foi feito há %d dias (%s)." % (dias, ultimo.strftime("%d/%m/%Y"))
    return None


# ---------- Início (painel) ----------
@bp.get("/")
@login_obrigatorio
def home():
    u = usuario_atual()
    escopo = escopo_do_usuario(u)
    hoje_iso = hoje().isoformat()
    resumo = db.resumo_agenda(hoje_iso, escopo)
    atendimentos_hoje = [a for a in db.listar_dia(hoje_iso, escopo) if a["status"] != "cancelado"]
    pode_evolucao = permissoes.pode_registrar_relatorio(u)
    if pode_evolucao:                                      # só o que a própria pessoa escreveu; ninguém mais vê isto aqui
        retomar = db.listar_retomar(u["id"], [a["paciente_id"] for a in atendimentos_hoje])
        for a in atendimentos_hoje:
            a["retomar"] = retomar.get(a["paciente_id"])
    mes_passado = cal.somar_meses(hoje(), -1)
    resumo_fin = (db.resumo_financeiro(hoje_iso, hoje_iso[:7], permissoes.escopo_financeiro(u))
                  if permissoes.pode_ver_financeiro(u) else None)
    desde_evolucao = (hoje() - timedelta(days=DIAS_PARA_EVOLUIR)).isoformat()
    return render_template(
        "inicio.html", mes_passado=mes_passado.isoformat()[:7], nome_mes_passado=MESES[mes_passado.month - 1],
        aviso_backup=aviso_de_backup(u), resumo_fin=resumo_fin,
        hoje_extenso=data_extenso(hoje()), escopo=escopo,
        total_hoje=resumo["agendado"] + resumo["realizado"] + resumo["faltou"],
        realizados=resumo["realizado"], pendentes=resumo["agendado"],
        n_pacientes=db.contar_pacientes(),
        atendimentos_hoje=atendimentos_hoje,
        proximos=db.listar_apos(hoje_iso, 5, escopo),
        atrasados_n=db.contar_atrasados(hoje_iso, escopo),
        atrasados=db.listar_atrasados(hoje_iso, escopo, 3),
        sem_evolucao=(db.listar_sem_evolucao(u["id"], desde_evolucao) if pode_evolucao else []),
        sem_evolucao_n=(db.contar_sem_evolucao(u["id"], desde_evolucao) if pode_evolucao else 0),
        a_confirmar=db.listar_a_confirmar((hoje() + timedelta(days=1)).isoformat(),
                                          (hoje() + timedelta(days=2)).isoformat(), escopo))


# ---------- Pacientes ----------
CAMPOS_DO_FORMULARIO = (
    "nome", "data_nascimento", "servico", "cpf", "rg", "cid", "telefone", "cep", "logradouro", "numero",
    "complemento", "bairro", "cidade", "uf", "escola", "serie", "emerg_nome", "emerg_telefone",
    "forma_pagamento", "convenio_id", "carteirinha", "obs_adm", "termo_data")


def _convenios_ativos():
    return {c["id"] for c in db.listar_convenios(apenas_ativos=True)}


def _termo_versao_atual():
    try:
        return int(db.obter_config("termo_versao", str(termo.VERSAO_INICIAL)))
    except ValueError:
        return termo.VERSAO_INICIAL


def _valores_para_o_formulario(p, responsaveis):
    """Dados do paciente já formatados (CPF com pontos, telefone com DDD...) para preencher a tela de edição."""
    v = {c: ("" if p.get(c) is None else str(p[c])) for c in CAMPOS_DO_FORMULARIO}
    v["cpf"] = cadastro.formatar_cpf(p.get("cpf") or "")
    v["telefone"] = cadastro.formatar_telefone(p.get("telefone") or "")
    v["emerg_telefone"] = cadastro.formatar_telefone(p.get("emerg_telefone") or "")
    v["cep"] = cadastro.formatar_cep(p.get("cep") or "")
    v["convenio_id"] = str(p["convenio_id"]) if p.get("convenio_id") else ""
    for n, r in enumerate(responsaveis[:cadastro.MAX_RESPONSAVEIS], 1):
        v.update({"r%d_nome" % n: r["nome"], "r%d_cpf" % n: cadastro.formatar_cpf(r["cpf"] or ""),
                  "r%d_parentesco" % n: r["parentesco"] or "", "r%d_telefone" % n: cadastro.formatar_telefone(r["telefone"] or ""),
                  "r%d_email" % n: r["email"] or "", "r%d_financeiro" % n: "1" if r["financeiro"] else ""})
    return v


def _tela_do_cadastro(p=None, valores=None, erros=(), duplicata=None, homonimos=(), codigo=200):
    """Mostra o formulário de cadastro (novo paciente ou edição)."""
    if valores is None:
        valores = _valores_para_o_formulario(p, db.listar_responsaveis(p["id"])) if p else {"forma_pagamento": "particular"}
    return render_template(
        "paciente_form.html", p=p, v=valores, erros=erros, duplicata=duplicata, homonimos=homonimos,
        servicos=SERVICOS, formas=cadastro.FORMAS_PAGAMENTO, parentescos=cadastro.PARENTESCOS, ufs=cadastro.UFS,
        convenios=[c for c in db.listar_convenios() if c["ativo"] or (p and c["id"] == p.get("convenio_id"))],
        n_responsaveis=cadastro.MAX_RESPONSAVEIS,
        termo_versao=_termo_versao_atual()), codigo


def _diferencas(antigo, novos, responsaveis_antigos):
    """Nomes dos campos que mudaram (só os nomes; o valor só é anotado no caso do CID)."""
    mudou = []
    for c in db.COLUNAS_CADASTRO:
        if c in ("termo_versao",):
            continue
        if (antigo.get(c) or None) != (novos.get(c) or None):
            mudou.append(c)
    atuais = [(r["nome"], r["cpf"], r["parentesco"], r["telefone"], r["email"], r["financeiro"]) for r in responsaveis_antigos]
    novos_r = [(r["nome"], r["cpf"], r["parentesco"], r["telefone"], r["email"], r["financeiro"]) for r in novos["responsaveis"]]
    if atuais != novos_r:
        mudou.append("responsaveis")
    return mudou


def _salvar_paciente(pid):
    """Cria (pid=None) ou atualiza o cadastro. Toda a conferência acontece aqui, no servidor."""
    u = usuario_atual()
    antigo = db.obter_paciente(pid) if pid else None
    if pid and antigo is None:
        return redirect(url_for("principal.pacientes"))
    permitidos = _convenios_ativos() | ({antigo["convenio_id"]} if antigo and antigo.get("convenio_id") else set())
    dados, erros = cadastro.ler_formulario(request.form, permitidos, hoje(), _termo_versao_atual())
    if antigo and dados["termo_data"] and dados["termo_data"] == antigo.get("termo_data"):
        dados["termo_versao"] = antigo.get("termo_versao")          # o termo já assinado mantém a versão que foi assinada
    duplicata, homonimos = None, []
    if not erros:
        duplicata, motivo = db.achar_duplicata_exata(dados["nome"], dados["data_nascimento"], dados["cpf"], pid)
        if duplicata:
            erros.append("Este CPF já está cadastrado em outro paciente." if motivo == "cpf"
                         else "Já existe um paciente com este nome e esta data de nascimento.")
    if not erros and not dados["confirmar_homonimo"]:
        mudou_nome = antigo is None or cadastro.chave_nome(antigo["nome"]) != cadastro.chave_nome(dados["nome"])
        homonimos = db.achar_homonimos(dados["nome"], pid) if mudou_nome else []
        if homonimos:
            erros.append("Já existe paciente com este nome (veja abaixo). Se é outra pessoa, marque a confirmação e salve de novo.")
    if erros:
        return _tela_do_cadastro(antigo, request.form, erros, duplicata, homonimos)
    responsaveis_antigos = db.listar_responsaveis(pid) if pid else []
    try:
        if pid:
            db.atualizar_paciente_completo(pid, dados)
        else:
            pid = db.criar_paciente(dados)
    except db.CadastroDuplicadoError as e:        # proteção final: duas pessoas salvando ao mesmo tempo
        duplicata, _ = db.achar_duplicata_exata(dados["nome"], dados["data_nascimento"], dados["cpf"], pid)
        erros.append("Este CPF já está cadastrado em outro paciente." if e.motivo == "cpf"
                     else "Já existe um paciente com este nome e esta data de nascimento.")
        return _tela_do_cadastro(antigo, request.form, erros, duplicata)
    if antigo is None:
        db.registrar_acesso(u["usuario"], "paciente_criado",
                            "paciente %d%s" % (pid, " (nome igual a outro cadastro, confirmado)" if dados["confirmar_homonimo"] else ""),
                            pid)
        return redirect(url_for("principal.ficha", pid=pid, msg="paciente_criado"))
    mudou = _diferencas(antigo, dados, responsaveis_antigos)
    detalhe = "paciente %d" % pid
    if mudou:
        detalhe += ": campos alterados: " + ", ".join(mudou)
        if "cid" in mudou:                         # o CID é diagnóstico: guarda também o valor anterior e o novo
            detalhe += "; cid: %s -> %s" % (antigo.get("cid") or "(vazio)", dados["cid"] or "(vazio)")
    db.registrar_acesso(u["usuario"], "paciente_editado", detalhe, pid)
    return redirect(url_for("principal.ficha", pid=pid, msg="paciente_ok"))


@bp.get("/pacientes")
@login_obrigatorio
def pacientes():
    u = usuario_atual()
    ver_arquivados = permissoes.eh_admin(u) and request.args.get("arquivados") == "1"
    return render_template("pacientes.html", pacientes=db.listar_pacientes(ver_arquivados),
                           servicos=SERVICOS, ver_arquivados=ver_arquivados,
                           pode_cadastrar=permissoes.pode_cadastrar_paciente(u),
                           n_duplicados=db.contar_grupos_duplicados() if permissoes.eh_admin(u) else 0)


@bp.get("/paciente/novo")
@perfil_obrigatorio("administrador", "recepcao")
def paciente_novo():
    return _tela_do_cadastro()


@bp.post("/novo")
@perfil_obrigatorio("administrador", "recepcao")
def novo():
    if not csrf_ok():
        return "Pedido inválido.", 400
    return _salvar_paciente(None)


@bp.get("/paciente/<int:pid>/editar")
@perfil_obrigatorio("administrador", "recepcao")
def paciente_editar_form(pid):
    p = db.obter_paciente(pid)
    if not p:
        return redirect(url_for("principal.pacientes"))
    return _tela_do_cadastro(p)


@bp.post("/paciente/<int:pid>/editar")
@perfil_obrigatorio("administrador", "recepcao")
def paciente_editar(pid):
    if not csrf_ok():
        return "Pedido inválido.", 400
    return _salvar_paciente(pid)


@bp.post("/paciente/<int:pid>/arquivar")
@perfil_obrigatorio("administrador")
def paciente_arquivar(pid):
    if not csrf_ok():
        return "Pedido inválido.", 400
    if db.paciente_existe(pid):
        db.definir_paciente_ativo(pid, False)
        db.registrar_acesso(usuario_atual()["usuario"], "paciente_arquivado", "paciente %d" % pid, pid)
    return redirect(url_for("principal.ficha", pid=pid, msg="arquivado"))


@bp.post("/paciente/<int:pid>/restaurar")
@perfil_obrigatorio("administrador")
def paciente_restaurar(pid):
    if not csrf_ok():
        return "Pedido inválido.", 400
    if db.paciente_existe(pid):
        db.definir_paciente_ativo(pid, True)
        db.registrar_acesso(usuario_atual()["usuario"], "paciente_restaurado", "paciente %d" % pid, pid)
    return redirect(url_for("principal.ficha", pid=pid, msg="restaurado"))


@bp.get("/paciente/<int:pid>")
@login_obrigatorio
def ficha(pid):
    completo = db.obter_paciente(pid)
    if not completo:
        return redirect(url_for("principal.pacientes"))
    u = usuario_atual()
    p = permissoes.filtrar_paciente(u, completo)          # o que o perfil não pode ver nem sai do servidor
    responsaveis = permissoes.filtrar_responsaveis(u, db.listar_responsaveis(pid)) if aba_dados(request) else []
    if p.get("convenio_id"):
        convenio = db.obter_convenio(p["convenio_id"])
        p["convenio_nome"] = convenio["nome"] if convenio else None
    clinico = permissoes.pode_ver_conteudo_clinico(u)
    abas = [("dados", "Dados"), ("atendimentos", "Atendimentos")]
    if clinico:
        abas.append(("evolucoes", "Evoluções"))
        abas.append(("documentos", "Relatórios"))
        abas.append(("registros", "Registros"))
    pode_fin = permissoes.pode_ver_financeiro(u)
    if pode_fin:
        abas.append(("financeiro", "Financeiro"))
    aba = request.args.get("aba", "dados")
    if aba not in [a[0] for a in abas]:
        aba = "dados"

    relatorios, atendimentos, cobrancas, documentos, registros = [], [], [], [], []
    sessoes_por_atendimento = {}
    if aba == "documentos":
        documentos = rotas_documentos.documentos_da_ficha(u, pid, p["ativo"])
    if aba == "registros":
        registros = rotas_registros.registros_da_ficha(u, pid, p["ativo"])
    if aba == "financeiro":
        hoje_iso = hoje().isoformat()
        cobrancas = db.listar_cobrancas(pid=pid, prof_id=permissoes.escopo_financeiro(u), limite=200)
        for c in cobrancas:
            c["saldo"] = financeiro.saldo(c["valor_centavos"], c["pago"])
            c["situacao"] = financeiro.situacao(c, hoje_iso)
    if aba == "atendimentos":
        atendimentos = db.listar_agenda_paciente(pid, escopo_do_usuario(u))   # profissional: só os próprios
    elif aba == "evolucoes":
        regras = db.obter_regras()
        for r in db.listar_relatorios(pid):
            if permissoes.pode_ler_relatorio(u, r, regras):
                r["visivel"] = True
                r["editavel"] = bool(p["ativo"]) and permissoes.pode_editar_relatorio(u, r)
                relatorios.append(r)
            else:
                # O conteúdo restrito nem chega à tela: só a data e a especialidade.
                relatorios.append({"visivel": False, "data": r["data"],
                                   "autor_especialidade": r["autor_especialidade"]})
        # Registro de habilidade: os acertos lançados no mesmo atendimento aparecem junto da evolução.
        visiveis = [r for r in relatorios if r["visivel"]]
        sessoes_por_atendimento = rotas_registros.sessoes_das_evolucoes(u, visiveis)
        for r in visiveis:
            a = db.obter_agendamento(r["agendamento_id"]) if r.get("agendamento_id") else None
            r["atendimento_acessivel"] = bool(a) and permissoes.pode_alterar_agendamento(u, a)
        db.registrar_acesso(u["usuario"], "relatorios_abertos", "paciente %d" % pid, pid)
    db.registrar_acesso(u["usuario"], "ficha_aberta", "paciente %d" % pid, pid)
    msg, msg_ok = MENSAGENS_FICHA.get(request.args.get("msg"), (None, False))
    return render_template(
        "ficha.html", p=p, aba=aba, abas=abas, relatorios=relatorios, atendimentos=atendimentos, cobrancas=cobrancas,
        documentos=documentos, pode_enviar_documento=bool(p["ativo"]) and permissoes.pode_enviar_documento(u),
        registros=registros, sessoes_por_atendimento=sessoes_por_atendimento,
        pode_criar_registro=bool(p["ativo"]) and permissoes.pode_registrar_habilidade(u),
        pode_gerir_cobrancas=permissoes.pode_gerir_cobrancas(u),
        msg=msg, msg_ok=msg_ok, clinico=clinico, servicos=SERVICOS, responsaveis=responsaveis,
        pode_cadastrar=permissoes.pode_cadastrar_paciente(u), fmt=cadastro,
        pode_financeiro=permissoes.pode_ver_financeiro(u), pode_ver_historico=permissoes.eh_admin(u),
        cadastro_incompleto=not completo.get("data_nascimento"),
        arquivado=not p["ativo"], pode_arquivar=permissoes.eh_admin(u),
        pode_registrar=bool(p["ativo"]) and permissoes.pode_registrar_relatorio(u))


def aba_dados(requisicao):
    return requisicao.args.get("aba", "dados") == "dados"


@bp.get("/paciente/<int:pid>/termo")
@perfil_obrigatorio("administrador", "recepcao")
def termo_do_paciente(pid):
    """Página de impressão do termo de consentimento (para o responsável assinar)."""
    p = db.obter_paciente(pid)
    if not p:
        return redirect(url_for("principal.pacientes"))
    clinica = termo.dados_da_clinica(db.obter_config)
    paragrafos, assinantes = termo.montar_termo(
        db.obter_config("termo_texto", termo.TEXTO_PADRAO), p, db.listar_responsaveis(pid), hoje(), clinica)
    db.registrar_acesso(usuario_atual()["usuario"], "termo_aberto", "paciente %d" % pid, pid)
    return render_template("termo.html", p=p, paragrafos=paragrafos, assinantes=assinantes,
                           versao=_termo_versao_atual(), hoje=hoje(), clinica=clinica["nome"],
                           contato_faltando=not termo.contato_completo(clinica),
                           eh_admin=permissoes.eh_admin(usuario_atual()))


# ---------- Banco de termos: escolher um ou vários e imprimir tudo de uma vez, já preenchido ----------
TERMO_LGPD = "lgpd"                 # o termo de consentimento, que continua nas configurações
NOME_TERMO_LGPD = "Termo de consentimento (LGPD)"
MAX_TERMOS_POR_IMPRESSAO = 30


def _termos_disponiveis():
    """[(chave, nome, versão)]: o termo de consentimento LGPD e os modelos ativos do banco de termos."""
    return [(TERMO_LGPD, NOME_TERMO_LGPD, _termo_versao_atual())] + [
        (str(m["id"]), m["nome"], m["versao"]) for m in db.listar_termos_modelos(apenas_ativos=True)]


def _texto_do_termo(chave):
    """(texto, nome, versão, registro, folha_continua) do termo escolhido, ou None se não existe ou está desativado.
    'registro' vai para a auditoria: só números, nunca o nome nem o texto do termo."""
    if chave == TERMO_LGPD:
        versao = _termo_versao_atual()
        return (db.obter_config("termo_texto", termo.TEXTO_PADRAO), NOME_TERMO_LGPD, versao,
                "consentimento LGPD v%d" % versao, False)
    if not (chave.isdigit() and len(chave) <= 9):
        return None
    m = db.obter_termo_modelo(int(chave))
    if not m or not m["ativo"]:
        return None
    # Os termos do banco podem ter várias páginas: a folha continua na página seguinte em vez de cortar o texto.
    return m["texto"], m["nome"], m["versao"], "modelo %d v%d" % (m["id"], m["versao"]), True


@bp.get("/paciente/<int:pid>/termos")
@login_obrigatorio
def termos_do_paciente(pid):
    """Escolher quais termos imprimir para o responsável assinar."""
    u = usuario_atual()
    if not permissoes.pode_imprimir_termos(u):
        return negar()
    p = db.obter_paciente(pid)
    if not p:
        return redirect(url_for("principal.pacientes"))
    return render_template("termos_escolher.html", p=p, termos=_termos_disponiveis(), eh_admin=permissoes.eh_admin(u),
                           sem_escolha=request.args.get("msg") == "nenhum")


@bp.get("/paciente/<int:pid>/termos/imprimir")
@login_obrigatorio
def termos_imprimir(pid):
    """Uma única página de impressão com todos os termos escolhidos, cada um numa folha, já preenchidos."""
    u = usuario_atual()
    if not permissoes.pode_imprimir_termos(u):
        return negar()
    p = db.obter_paciente(pid)
    if not p:
        return redirect(url_for("principal.pacientes"))
    responsaveis = db.listar_responsaveis(pid)
    clinica = termo.dados_da_clinica(db.obter_config)
    hoje_d = hoje()
    folhas, registro, vistos = [], [], set()
    for chave in request.args.getlist("m")[:MAX_TERMOS_POR_IMPRESSAO]:
        if chave in vistos:
            continue
        vistos.add(chave)
        achado = _texto_do_termo(chave)
        if achado is None:
            continue
        texto, nome, versao, anotacao, continua = achado
        paragrafos, assinantes = termo.montar_termo(texto, p, responsaveis, hoje_d, clinica)
        faltando = termo.dados_faltando(texto, p, responsaveis, hoje_d, clinica)
        folhas.append({"nome": nome, "versao": versao, "paragrafos": paragrafos, "assinantes": assinantes,
                       "continua": continua, "faltando": [desc for _, desc in faltando],
                       "falta_clinica": any(m in termo.MARCADORES_DA_CLINICA for m, _ in faltando)})
        registro.append(anotacao)
    if not folhas:
        return redirect(url_for("principal.termos_do_paciente", pid=pid, msg="nenhum"))
    db.registrar_acesso(u["usuario"], "termos_impressos", "paciente %d: %s" % (pid, ", ".join(registro)), pid)
    return render_template("termos_imprimir.html", p=p, folhas=folhas, hoje=hoje_d, clinica=clinica["nome"],
                           eh_admin=permissoes.eh_admin(u))


# ---------- Agenda ----------
def _profissionais_visiveis(escopo):
    """Lista de profissionais da agenda: o profissional vê só a si mesmo; os demais perfis veem todos."""
    return [p for p in db.listar_profissionais_ativos() if escopo is None or p["id"] == escopo]


def _agenda_lista():
    hoje_iso = hoje().isoformat()
    periodo = request.args.get("periodo", "todos")
    if periodo not in PERIODOS:
        periodo = "todos"
    u = usuario_atual()
    escopo = escopo_do_usuario(u)                          # profissional: só a própria agenda, sempre
    prof_filtro = escopo or request.args.get("prof", type=int)
    ate = {"hoje": hoje_iso, "semana": (hoje() + timedelta(days=6)).isoformat()}.get(periodo)
    dias = {}
    for a in db.listar_agenda(hoje_iso, ate, prof_filtro):
        dias.setdefault(a["data"], []).append(a)
    grupos = [{"rotulo": rotulo_data(d, hoje_iso), "itens": v} for d, v in dias.items()]
    pid_sel = request.args.get("pid", type=int)
    if pid_sel and not db.paciente_ativo(pid_sel):
        pid_sel = None
    msg, msg_ok = mensagem_da_agenda()
    return render_template(
        "agenda_lista.html", vista="lista", grupos=grupos,
        atrasados=db.listar_atrasados(hoje_iso, prof_filtro),
        pacientes=db.listar_pacientes(), profissionais=_profissionais_visiveis(escopo),
        prof_padrao=escopo, escopo=escopo,
        prof_filtro=None if escopo else prof_filtro, periodo=periodo, pid_sel=pid_sel,
        abrir=request.args.get("novo") == "1" or pid_sel is not None,
        servicos=SERVICOS, duracoes=cal.DURACOES, duracao_padrao=cal.DURACAO_PADRAO,
        data_padrao=hoje_iso, hoje=hoje_iso, msg=msg, msg_ok=msg_ok)


def _agenda_grade(vista):
    hoje_d = hoje()
    hoje_iso = hoje_d.isoformat()
    u = usuario_atual()
    escopo = escopo_do_usuario(u)                          # profissional: só a própria agenda, sempre
    ref = ler_data(request.args.get("ref"), hoje_d)
    dias = cal.dias_da_semana(ref) if vista == "semana" else [ref]

    filtrado = request.args.get("filtrado") == "1"
    status_sel = [s for s in request.args.getlist("status") if s in STATUS_ORDEM] if filtrado else []
    status_sel = status_sel or list(STATUS_ORDEM)
    profs_sel = set()
    for t in request.args.getlist("profs"):
        try:
            profs_sel.add(int(t))
        except ValueError:
            pass
    if escopo:
        profs_sel = set()                                  # o filtro por profissional nem existe para ele
    efetivos = {escopo} if escopo else profs_sel           # quem a grade realmente mostra
    busca = request.args.get("q", "").strip()[:80]
    termo = normalizar(busca)

    def passa(e):
        if e["status"] not in status_sel:
            return False
        if efetivos and (e["profissional_id"] or 0) not in efetivos:
            return False
        return not termo or termo in normalizar(e["nome"])

    por_dia, fora_da_grade = {}, []
    da_semana = db.listar_agenda_intervalo(dias[0].isoformat(), dias[-1].isoformat())
    for e in da_semana:
        if not passa(e):
            continue
        ini = cal.minutos(e["hora"])
        fim = ini + e["duracao_min"]
        e.update(ini=ini, fim=fim, rotulo="%s-%s" % (cal.rotulo_hora(ini), cal.rotulo_hora(fim)),
                 posicao=cal.classes_posicao(ini, fim),
                 atrasado=e["status"] == "agendado" and e["data"] < hoje_iso)
        if ini >= cal.FIM_MIN or fim <= cal.INICIO_MIN:
            fora_da_grade.append(e)        # dados antigos fora do horário da grade
        else:
            por_dia.setdefault(e["data"], []).append(e)

    # Com um único profissional escolhido, o que está fora do horário dele fica sombreado.
    destaque, faixas_do_prof, livres_por_dia, texto_livres = None, {}, {}, ""
    if len(efetivos) == 1 and 0 not in efetivos:
        prof = db.obter_usuario_por_id(next(iter(efetivos)))
        faixas = db.obter_disponibilidade(prof["id"]) if prof and prof["perfil"] == "profissional" else []
        if faixas:
            faixas_do_prof = cal.faixas_por_dia(faixas)
            destaque = {"nome": prof["nome"], "resumo": cal.resumo_disponibilidade(faixas)}
            # Os livres olham todos os atendimentos do profissional, mesmo os que a busca ou o filtro escondeu.
            for d in dias:
                if d < hoje_d:
                    continue
                ocupados = [(cal.minutos(e["hora"]), cal.minutos(e["hora"]) + e["duracao_min"]) for e in da_semana
                            if e["data"] == d.isoformat() and e["profissional_id"] == prof["id"]
                            and e["status"] in ("agendado", "realizado")]
                livres_por_dia[d] = cal.horarios_livres(faixas_do_prof.get(d.weekday(), []), ocupados,
                                                        a_partir_de=agora_em_minutos() if d == hoje_d else 0)
            texto_livres = cal.mensagem_horarios_livres(prof["nome"], sorted(livres_por_dia.items()))

    colunas = []
    for d in dias:
        eventos = cal.distribuir_em_faixas(por_dia.get(d.isoformat(), []))
        for e in eventos:
            e["faixa_classe"] = "l%dn%d" % (e["faixa"], e["faixas"])
        sombras = [cal.classes_posicao(a, b) for a, b in
                   cal.intervalos_indisponiveis(faixas_do_prof.get(d.weekday(), []))] if destaque else []
        colunas.append({"data": d, "iso": d.isoformat(), "curto": cal.DIAS_CURTOS[d.weekday()],
                        "numero": d.day, "hoje": d == hoje_d, "eventos": eventos, "sombras": sombras,
                        "livres": [{"hora": cal.hora_texto(m), "posicao": cal.classes_posicao(m, m + cal.DURACAO_PADRAO)}
                                   for m in livres_por_dia.get(d, [])]})

    agora = agora_em_minutos()
    linha_agora = None
    if hoje_d in dias and cal.INICIO_MIN <= agora < cal.FIM_MIN:
        linha_agora = "i%d" % ((agora - cal.INICIO_MIN) // cal.UNIDADE)

    mes_ini = cal.inicio_da_semana(ref.replace(day=1))
    marcados = db.datas_com_atendimento(mes_ini.isoformat(), (mes_ini + timedelta(days=41)).isoformat(), escopo)

    def url(**mudancas):
        params = {"vista": vista, "ref": ref.isoformat()}
        if filtrado:
            params["filtrado"] = "1"
            params["status"] = status_sel
        if profs_sel:
            params["profs"] = sorted(profs_sel)
        if busca:
            params["q"] = busca
        params.update(mudancas)
        return url_for("principal.agenda", **{k: v for k, v in params.items() if v is not None})

    passo = timedelta(days=7 if vista == "semana" else 1)
    pid_sel = request.args.get("pid", type=int)
    if pid_sel and not db.paciente_ativo(pid_sel):
        pid_sel = None
    msg, msg_ok = mensagem_da_agenda()
    return render_template(
        "agenda.html", vista=vista, ref=ref, colunas=colunas, url=url,
        titulo_periodo=cal.titulo_periodo(dias) if vista == "semana" else cal.rotulo_dia_longo(ref),
        anterior=(ref - passo).isoformat(), proximo=(ref + passo).isoformat(),
        horas=[(h, "%02dh" % h) for h in range(cal.INICIO_MIN // 60, cal.FIM_MIN // 60)],
        linha_agora=linha_agora, fora_da_grade=fora_da_grade, destaque=destaque,
        n_livres=sum(len(v) for v in livres_por_dia.values()), texto_livres=texto_livres,
        whatsapp_livres=contatos.link_whatsapp(texto_livres) if texto_livres else None,
        n_atendimentos=sum(1 for v in por_dia.values() for e in v if e["status"] != "cancelado"),
        mini=cal.grade_do_mes(ref, hoje_d, marcados, vista), mini_titulo="%s %d" % (cal.MESES[ref.month - 1], ref.year),
        mes_anterior=cal.somar_meses(ref, -1).isoformat(), mes_proximo=cal.somar_meses(ref, 1).isoformat(),
        cabecalho_mini=cal.CABECALHO_MINI,
        status_ordem=STATUS_ORDEM, status_nomes=STATUS_NOMES, status_sel=status_sel,
        profs_sel=profs_sel, busca=busca,
        atrasados_n=db.contar_atrasados(hoje_iso, escopo),
        pacientes=db.listar_pacientes(), profissionais=_profissionais_visiveis(escopo),
        # Com um único profissional no filtro, ele já vem escolhido ao agendar (inclusive clicando na grade).
        prof_padrao=escopo or (next(iter(profs_sel)) if len(profs_sel) == 1 and 0 not in profs_sel else None),
        escopo=escopo,
        servicos=SERVICOS, duracoes=cal.DURACOES, duracao_padrao=cal.DURACAO_PADRAO,
        data_padrao=max(ref, hoje_d).isoformat(), hoje=hoje_iso, pid_sel=pid_sel,
        abrir=request.args.get("novo") == "1" or pid_sel is not None,
        msg=msg, msg_ok=msg_ok)


@bp.get("/agenda")
@login_obrigatorio
def agenda():
    vista = request.args.get("vista", "semana")
    if vista not in VISTAS:
        vista = "semana"
    return _agenda_lista() if vista == "lista" else _agenda_grade(vista)


def _horario_do_profissional_ok(prof_id, data, hora, duracao):
    """O horário cabe nos dias e horários de atendimento do profissional? Profissional sem horários cadastrados
    aceita qualquer um. Fora do horário só o administrador, marcando "encaixe", e isso fica no registro de acessos."""
    if prof_id is None:
        return True
    faixas = db.obter_disponibilidade(prof_id)
    ini = cal.minutos(hora)
    if not faixas or cal.dentro_da_disponibilidade(faixas, data.weekday(), ini, ini + duracao):
        return True
    usuario = usuario_atual()
    if permissoes.eh_admin(usuario) and request.form.get("encaixe") == "1":
        db.registrar_acesso(usuario["usuario"], "encaixe_fora_do_horario",
                            "profissional %d em %s %s" % (prof_id, data.isoformat(), hora))
        return True
    return False


@bp.post("/agenda/novo")
@login_obrigatorio
def agenda_novo():
    if not csrf_ok():
        return "Pedido inválido.", 400
    try:
        pid = int(request.form.get("pid", ""))
        data = date.fromisoformat(request.form.get("data", ""))
        hora = datetime.strptime(request.form.get("hora", ""), "%H:%M").strftime("%H:%M")
        duracao = int(request.form.get("duracao") or cal.DURACAO_PADRAO)
        prof_texto = request.form.get("prof", "")
        prof_id = int(prof_texto) if prof_texto else None
    except ValueError:
        return redirect(url_for("principal.agenda", msg="invalido"))
    u = usuario_atual()
    if u["perfil"] == "profissional":                      # o profissional só agenda para si mesmo
        if prof_id is None:
            prof_id = u["id"]
        elif not permissoes.pode_agendar_para(u, prof_id):
            return negar()
    tipo = request.form.get("tipo", "")
    invalido = redirect(url_for("principal.agenda", msg="invalido", ref=data.isoformat()))
    if (tipo not in SERVICOS or data < hoje() or not db.paciente_ativo(pid)
            or not cal.horario_valido(hora, duracao)):
        return invalido
    if prof_id is not None:
        prof = db.obter_usuario_por_id(prof_id)
        if not prof or prof["perfil"] != "profissional" or not prof["ativo"]:
            return invalido
    iso = data.isoformat()
    if not _horario_do_profissional_ok(prof_id, data, hora, duracao):
        return redirect(url_for("principal.agenda", msg="fora_horario", pm=prof_id, ref=iso))
    if db.ha_conflito(pid, iso, hora, duracao):
        return redirect(url_for("principal.agenda", msg="conflito", ref=iso))
    if prof_id is not None and db.ha_conflito_profissional(prof_id, iso, hora, duracao):
        return redirect(url_for("principal.agenda", msg="conflito_prof", ref=iso))
    aid = db.criar_agendamento(pid, iso, hora, tipo, prof_id, duracao)
    db.registrar_acesso(u["usuario"], "agendamento_criado",
                        "agendamento %d em %s %s, profissional %s" % (aid, iso, hora, prof_id or "a definir"), pid)
    return redirect(url_for("principal.agenda", msg="ok", ref=iso))


@bp.post("/agenda/<int:aid>/status")
@login_obrigatorio
def agenda_status(aid):
    if not csrf_ok():
        return "Pedido inválido.", 400
    voltar = destino_seguro(url_for("principal.agenda"))
    a = db.obter_agendamento(aid)
    if a is None:
        return redirect(voltar)
    u = usuario_atual()
    if not permissoes.pode_alterar_agendamento(u, a):      # profissional: só atendimento dele
        return negar()
    status = request.form.get("status", "")
    if status in ("realizado", "cancelado", "faltou") and db.mudar_status(aid, status):
        db.registrar_acesso(u["usuario"], "agendamento_situacao",
                            "agendamento %d: agendado -> %s" % (aid, status), a["paciente_id"])
    return redirect(voltar)


# ---------- Tela do atendimento: confirmação de presença e reagendamento ----------
def _atendimento_permitido(aid):
    """(atendimento, resposta). Se a resposta não for None, é para devolvê-la (não existe ou não é permitido)."""
    a = db.obter_atendimento(aid)
    if a is None:
        return None, redirect(url_for("principal.agenda"))
    if not permissoes.pode_confirmar_ou_reagendar(usuario_atual(), a):
        return None, negar()
    return a, None


def _contatos_do_atendimento(a, u):
    """Contatos com telefone, já filtrados pelo que o perfil pode ver."""
    paciente = permissoes.filtrar_paciente(u, db.obter_paciente(a["paciente_id"]))
    return contatos.contatos_do_paciente(paciente, permissoes.filtrar_responsaveis(u, db.listar_responsaveis(a["paciente_id"])))


def _voltar_ao_atendimento(aid, msg, **extra):
    return redirect(url_for("principal.atendimento", aid=aid, msg=msg, **extra))


@bp.get("/agenda/<int:aid>")
@login_obrigatorio
def atendimento(aid):
    a, resposta = _atendimento_permitido(aid)
    if resposta is not None:
        return resposta
    u = usuario_atual()
    escopo = escopo_do_usuario(u)
    ini = cal.minutos(a["hora"])
    a["rotulo"] = "%s-%s" % (cal.rotulo_hora(ini), cal.rotulo_hora(ini + a["duracao_min"]))
    a["data_rotulo"] = rotulo_data(a["data"], hoje().isoformat())
    agendado = a["status"] == "agendado"
    lista_contatos = _contatos_do_atendimento(a, u)
    msg, msg_ok = mensagem_do_atendimento()
    evolucao = db.obter_evolucao_do_atendimento(aid) if permissoes.pode_ver_conteudo_clinico(u) else None
    cobranca = None
    if permissoes.pode_ver_financeiro(u):
        cobranca = db.obter_cobranca_do_atendimento(aid)
        if cobranca and permissoes.pode_ver_cobranca(u, cobranca):
            cobranca["saldo"] = financeiro.saldo(cobranca["valor_centavos"], cobranca["pago"])
            cobranca["situacao"] = financeiro.situacao(cobranca, hoje().isoformat())
        else:
            cobranca = None
    return render_template(
        "atendimento.html", a=a, contatos=lista_contatos, meios=contatos.MEIOS,
        motivos=MOTIVOS_REAGENDAMENTO, historico=db.listar_reagendamentos(aid),
        status_nomes=STATUS_NOMES, hoje=hoje().isoformat(), escopo=escopo, prof_padrao=a["profissional_id"],
        profissionais=_profissionais_visiveis(escopo), duracoes=cal.DURACOES,
        pode_confirmar=agendado and a["data"] >= hoje().isoformat(),
        pode_reagendar=agendado and bool(db.paciente_ativo(a["paciente_id"])),
        evolucao=evolucao, cobranca=cobranca,
        pode_criar_cobranca=(permissoes.pode_gerir_cobrancas(u) and cobranca is None and a["status"] != "cancelado"
                             and bool(db.paciente_ativo(a["paciente_id"]))
                             and db.obter_cobranca_do_atendimento(aid) is None),
        pode_registrar_evolucao=(permissoes.pode_registrar_relatorio(u) and evolucao is None
                                 and a["status"] in ("agendado", "realizado")
                                 and bool(db.paciente_ativo(a["paciente_id"]))),
        registros_habilidade=rotas_registros.registros_do_atendimento(u, a, db.paciente_ativo(a["paciente_id"])),
        pode_criar_registro=(permissoes.pode_registrar_habilidade(u) and bool(db.paciente_ativo(a["paciente_id"]))),
        mensagem_pronta=contatos.mensagem_de_confirmacao(a["nome"], br_data(a["data"]), a["hora"]),
        msg=msg, msg_ok=msg_ok)


@bp.post("/agenda/<int:aid>/confirmar")
@login_obrigatorio
def agenda_confirmar(aid):
    if not csrf_ok():
        return "Pedido inválido.", 400
    a, resposta = _atendimento_permitido(aid)
    if resposta is not None:
        return resposta
    u = usuario_atual()
    if a["status"] != "agendado" or a["data"] < hoje().isoformat():
        return _voltar_ao_atendimento(aid, "nao_confirma")
    meio = request.form.get("meio", "")
    com = contatos.quem_confirmou(request.form.get("quem", ""), _contatos_do_atendimento(a, u))
    if meio not in contatos.MEIOS or com is None:
        return _voltar_ao_atendimento(aid, "confirmacao_invalida")
    if db.confirmar_agendamento(aid, datetime.now().strftime("%Y-%m-%d %H:%M"), u["usuario"], com, meio):
        db.registrar_acesso(u["usuario"], "agendamento_confirmado",
                            "agendamento %d em %s %s, por %s" % (aid, a["data"], a["hora"], meio), a["paciente_id"])
    return _voltar_ao_atendimento(aid, "confirmado")


@bp.post("/agenda/<int:aid>/desfazer-confirmacao")
@login_obrigatorio
def agenda_desfazer_confirmacao(aid):
    if not csrf_ok():
        return "Pedido inválido.", 400
    a, resposta = _atendimento_permitido(aid)
    if resposta is not None:
        return resposta
    u = usuario_atual()
    if db.desfazer_confirmacao(aid):
        db.registrar_acesso(u["usuario"], "confirmacao_desfeita",
                            "agendamento %d em %s %s" % (aid, a["data"], a["hora"]), a["paciente_id"])
    return _voltar_ao_atendimento(aid, "confirmacao_desfeita")


@bp.post("/agenda/<int:aid>/reagendar")
@login_obrigatorio
def agenda_reagendar(aid):
    if not csrf_ok():
        return "Pedido inválido.", 400
    a, resposta = _atendimento_permitido(aid)
    if resposta is not None:
        return resposta
    u = usuario_atual()
    if a["status"] != "agendado":
        return _voltar_ao_atendimento(aid, "nao_reagenda")
    if not db.paciente_ativo(a["paciente_id"]):
        return _voltar_ao_atendimento(aid, "paciente_arquivado")
    try:
        data = date.fromisoformat(request.form.get("data", ""))
        hora = datetime.strptime(request.form.get("hora", ""), "%H:%M").strftime("%H:%M")
        duracao = int(request.form.get("duracao") or a["duracao_min"])
        prof_texto = request.form.get("prof", "")
        prof_id = int(prof_texto) if prof_texto else None
    except ValueError:
        return _voltar_ao_atendimento(aid, "invalido")
    if u["perfil"] == "profissional":                      # o profissional só mantém o atendimento para si mesmo
        if prof_id is None:
            prof_id = u["id"]
        elif not permissoes.pode_agendar_para(u, prof_id):
            return negar()
    motivo = request.form.get("motivo", "")
    if motivo not in MOTIVOS_REAGENDAMENTO or data < hoje() or not cal.horario_valido(hora, duracao):
        return _voltar_ao_atendimento(aid, "invalido")
    if prof_id is not None:
        prof = db.obter_usuario_por_id(prof_id)
        if not prof or prof["perfil"] != "profissional" or not prof["ativo"]:
            return _voltar_ao_atendimento(aid, "invalido")
    iso = data.isoformat()
    if (iso, hora, duracao, prof_id) == (a["data"], a["hora"], a["duracao_min"], a["profissional_id"]):
        return _voltar_ao_atendimento(aid, "sem_mudanca")
    if not _horario_do_profissional_ok(prof_id, data, hora, duracao):
        return _voltar_ao_atendimento(aid, "fora_horario", pm=prof_id)
    if db.ha_conflito(a["paciente_id"], iso, hora, duracao, excluir_id=aid):
        return _voltar_ao_atendimento(aid, "conflito")
    if prof_id is not None and db.ha_conflito_profissional(prof_id, iso, hora, duracao, excluir_id=aid):
        return _voltar_ao_atendimento(aid, "conflito_prof")
    if db.reagendar(aid, iso, hora, duracao, prof_id, motivo, u["usuario"],
                    datetime.now().strftime("%Y-%m-%d %H:%M")):
        db.registrar_acesso(u["usuario"], "agendamento_reagendado",
                            "agendamento %d: %s %s -> %s %s, motivo %s, profissional %s -> %s" % (
                                aid, a["data"], a["hora"], iso, hora, motivo,
                                a["profissional_id"] or "a definir", prof_id or "a definir"), a["paciente_id"])
    return _voltar_ao_atendimento(aid, "reagendado")


# ---------- Evoluções: o registro do atendimento, escrito no sistema pelo profissional ----------
# (Por dentro a tabela e os endereços ainda se chamam "relatorio": "Relatórios" na tela são os documentos enviados.)
def _problema_com_a_evolucao(a):
    """Código do aviso se este atendimento não puder receber uma evolução agora, ou None."""
    if a["status"] in ("faltou", "cancelado"):
        return "evolucao_sem_atendimento"
    if db.obter_evolucao_do_atendimento(a["id"]):
        return "evolucao_ja_existe"
    return None



def _form_relatorio(p, aid, f, erro=None, rid=None):
    return render_template(
        "relatorio.html", p=p, aid=aid, rid=rid, f=f, erro=erro, servicos=SERVICOS,
        desempenhos=DESEMPENHOS, hoje=hoje().isoformat())


def _ler_relatorio_do_formulario():
    """Retorna (campos, erro). 'erro' é texto quando algo está inválido."""
    try:
        data = date.fromisoformat(request.form.get("data", ""))
    except ValueError:
        data = None
    f = {
        "data": data.isoformat() if data else request.form.get("data", ""),
        "tipo": request.form.get("tipo", ""),
        "objetivos": request.form.get("objetivos", "").strip()[:1000],
        "desempenho": request.form.get("desempenho", ""),
        "observacoes": request.form.get("observacoes", "").strip()[:2000],
        "orientacao_familia": request.form.get("orientacao_familia", "").strip()[:1000],
        "retomar": " ".join(request.form.get("retomar", "").split())[:160],
    }
    if (data is None or f["tipo"] not in SERVICOS or f["desempenho"] not in DESEMPENHOS
            or not f["objetivos"] or data > hoje()):
        return f, "Confira os campos: objetivos são obrigatórios e a data não pode ser futura."
    return f, None


@bp.get("/relatorio/novo")
@login_obrigatorio
def relatorio_novo():
    u = usuario_atual()
    if not permissoes.pode_registrar_relatorio(u):
        return negar()
    aid = request.args.get("aid", type=int)
    pid = request.args.get("pid", type=int)
    f = {"data": hoje().isoformat(), "tipo": SERVICOS[0], "objetivos": "",
         "desempenho": "Com ajuda parcial", "observacoes": "", "orientacao_familia": "", "retomar": ""}
    if aid:
        a = db.obter_agendamento(aid)
        if not a:
            return redirect(url_for("principal.agenda"))
        if not permissoes.pode_alterar_agendamento(u, a):
            return negar()
        problema = _problema_com_a_evolucao(a)
        if problema:
            return _voltar_ao_atendimento(aid, problema)
        pid = a["paciente_id"]
        f["data"] = min(a["data"], f["data"])
        f["tipo"] = a["tipo"]
    p = db.obter_paciente(pid) if pid else None
    if not p:
        return redirect(url_for("principal.pacientes"))
    if not p["ativo"]:
        return redirect(url_for("principal.ficha", pid=pid))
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
    except ValueError:
        return redirect(url_for("principal.pacientes"))
    p = db.obter_paciente(pid)
    if not p:
        return redirect(url_for("principal.pacientes"))
    if not p["ativo"]:
        return redirect(url_for("principal.ficha", pid=pid))
    aid = request.form.get("aid", type=int)
    f, erro = _ler_relatorio_do_formulario()
    if erro:
        return _form_relatorio(p, aid, f, erro), 400
    a = db.obter_agendamento(aid) if aid else None
    if a and not permissoes.pode_alterar_agendamento(u, a):
        return negar()
    if a and a["paciente_id"] != pid:
        a = None
    if a:
        problema = _problema_com_a_evolucao(a)
        if problema:
            return _voltar_ao_atendimento(a["id"], problema)
    db.criar_relatorio(pid, a["id"] if a else None, f["data"], f["tipo"],
                       f["objetivos"], f["desempenho"], f["observacoes"],
                       autor_id=u["id"], autor_especialidade_id=u["especialidade_id"],
                       orientacao_familia=f["orientacao_familia"] or None, retomar=f["retomar"] or None)
    # O registro guarda só quem escreveu e para qual paciente: o conteúdo do relatório nunca vai para ele.
    db.registrar_acesso(u["usuario"], "relatorio_criado",
                        "paciente %d%s" % (pid, ", atendimento %d marcado como realizado" % a["id"]
                                           if a and a["status"] == "agendado" else ""), pid)
    return redirect(url_for("principal.ficha", pid=pid, aba="evolucoes", msg="ok"))


@bp.route("/relatorio/<int:rid>/editar", methods=["GET", "POST"])
@login_obrigatorio
def relatorio_editar(rid):
    """Só o próprio autor edita o relatório que escreveu."""
    u = usuario_atual()
    r = db.obter_relatorio(rid)
    if not r:
        return redirect(url_for("principal.pacientes"))
    if not permissoes.pode_editar_relatorio(u, r):
        return negar()
    p = db.obter_paciente(r["paciente_id"])
    if not p["ativo"]:
        return redirect(url_for("principal.ficha", pid=p["id"]))
    if request.method == "GET":
        f = {k: r[k] or "" for k in ("data", "tipo", "objetivos", "desempenho", "observacoes", "orientacao_familia", "retomar")}
        return _form_relatorio(p, r["agendamento_id"], f, rid=rid)
    if not csrf_ok():
        return "Pedido inválido.", 400
    f, erro = _ler_relatorio_do_formulario()
    if erro:
        return _form_relatorio(p, r["agendamento_id"], f, erro, rid=rid), 400
    versao = db.atualizar_relatorio(rid, f["data"], f["tipo"], f["objetivos"], f["desempenho"], f["observacoes"],
                                    f["orientacao_familia"] or None, editor_id=u["id"],
                                    retomar=f["retomar"] or None)
    if versao is None:
        return redirect(url_for("principal.ficha", pid=p["id"], aba="evolucoes", msg="sem_mudanca"))
    # Só números no registro: o texto da evolução (nem o antigo, nem o novo) nunca vai para ele.
    db.registrar_acesso(u["usuario"], "relatorio_editado",
                        "paciente %d, evolução %d, versão %d" % (p["id"], rid, versao), p["id"])
    return redirect(url_for("principal.ficha", pid=p["id"], aba="evolucoes", msg="editado"))


# Nomes dos campos da evolução como aparecem na tela (na ordem da tela).
ROTULOS_DA_EVOLUCAO = (("data", "Data"), ("tipo", "Tipo de atendimento"), ("objetivos", "Objetivos"),
                       ("desempenho", "Desempenho"), ("observacoes", "Observações"),
                       ("orientacao_familia", "Orientações para a família"),
                       ("retomar", "Para retomar na próxima sessão"))


@bp.get("/relatorio/<int:rid>/historico")
@login_obrigatorio
def relatorio_historico(rid):
    """Todas as versões de uma evolução. Quem pode ler a evolução pode ver o histórico dela (a mesma trava);
    ninguém edita nem apaga nada daqui."""
    u = usuario_atual()
    r = db.obter_relatorio(rid)
    if not r:
        return redirect(url_for("principal.pacientes"))
    if not permissoes.pode_ler_relatorio(u, r, db.obter_regras()):
        return negar()
    p = permissoes.filtrar_paciente(u, db.obter_paciente(r["paciente_id"]))
    anteriores = db.listar_versoes_relatorio(rid)
    atual = {c: r[c] for c, _ in ROTULOS_DA_EVOLUCAO}
    atual.update(versao=len(anteriores) + 1, atual=True,
                 escrita_em=r["editado_em"] or r["criado_em"],
                 escrita_por_nome=(r["editado_por_nome"] or r["autor_nome"]) if r["editado_em"] else r["autor_nome"])
    versoes = [atual] + anteriores                       # da mais nova para a mais antiga
    for i, v in enumerate(versoes):
        mais_antiga = versoes[i + 1] if i + 1 < len(versoes) else None
        v["mudou"] = [rotulo for c, rotulo in ROTULOS_DA_EVOLUCAO
                      if mais_antiga is not None and (v[c] or "") != (mais_antiga[c] or "")]
    # Editada antes do passo 15: a versão mais antiga guardada já é fruto de uma edição (não nasceu na criação),
    # então o texto original não existe mais.
    sem_registro_antigo = versoes[-1]["escrita_em"] != r["criado_em"]
    for v in versoes:
        v["original"] = v is versoes[-1] and not sem_registro_antigo
    db.registrar_acesso(u["usuario"], "relatorio_historico_aberto",
                        "paciente %d, evolução %d" % (p["id"], rid), p["id"])
    return render_template("relatorio_historico.html", p=p, r=r, versoes=versoes,
                           sem_registro_antigo=sem_registro_antigo)
