"""RH: cadastro de colaboradores (passo 2 do RH). Documentos e salário vêm nos próximos passos.

Só o administrador entra (rh_obrigatorio, regra em permissoes.pode_gerir_rh). Recepção e profissionais recebem
"acesso negado", e a tentativa fica no registro de acessos. O registro guarda quem abriu ou mudou qual ficha e os
NOMES dos campos alterados, nunca o CPF, o RG ou outros valores.
"""
from datetime import datetime

from flask import Blueprint, redirect, render_template, request, url_for

from . import cadastro, db, rh
from .seguranca import csrf_ok, rh_obrigatorio, usuario_atual

bp = Blueprint("rh", __name__, url_prefix="/rh")

MENSAGENS = {
    "criado": ("Colaborador cadastrado.", True),
    "salvo": ("Cadastro do colaborador atualizado.", True),
}


def _agora():
    return datetime.now().isoformat(sep=" ", timespec="seconds")


def _registrar(evento, cid=None, detalhe=None):
    texto = "colaborador %d" % cid if cid else None
    if detalhe:
        texto = "%s: %s" % (texto, detalhe) if texto else detalhe
    db.registrar_acesso(usuario_atual()["usuario"], evento, texto)


def _tela_form(valores, erros, colaborador=None, duplicado=None, codigo=200):
    return render_template(
        "rh_colaborador_form.html", v=valores, erros=erros, c=colaborador, duplicado=duplicado,
        profissoes=rh.PROFISSOES, conselhos=rh.CONSELHOS, ufs=cadastro.UFS), codigo


# ---------- Lista ----------
@bp.get("/")
@rh_obrigatorio
def lista():
    todos = request.args.get("todos") == "1"
    colaboradores = db.listar_colaboradores(incluir_inativos=todos)
    for c in colaboradores:
        c["conselho"] = rh.conselho_legivel(c)
    _registrar("colaboradores_listados")
    msg, msg_ok = MENSAGENS.get(request.args.get("msg"), (None, False))
    return render_template("rh_colaboradores.html", colaboradores=colaboradores, todos=todos,
                           inativos=db.contar_colaboradores(False) - db.contar_colaboradores(True),
                           msg=msg, msg_ok=msg_ok)


# ---------- Novo ----------
@bp.get("/novo")
@rh_obrigatorio
def novo():
    return _tela_form({}, [])


@bp.post("/novo")
@rh_obrigatorio
def novo_salvar():
    if not csrf_ok():
        return "Pedido inválido.", 400
    dados, erros = rh.ler_formulario(request.form)
    duplicado = None
    if not erros:
        duplicado = db.colaborador_com_cpf(dados["cpf"])
        if duplicado:
            erros.append("Já existe um colaborador com este CPF.")
    if erros:
        return _tela_form(request.form.to_dict(), erros, duplicado=duplicado, codigo=422)
    try:
        cid = db.criar_colaborador(dados, usuario_atual()["usuario"], _agora())
    except db.ColaboradorDuplicadoError:
        return _tela_form(request.form.to_dict(), ["Já existe um colaborador com este CPF."], codigo=422)
    _registrar("colaborador_criado", cid)
    return redirect(url_for("rh.ficha", cid=cid, msg="criado"))


# ---------- Ficha ----------
@bp.get("/<int:cid>")
@rh_obrigatorio
def ficha(cid):
    c = db.obter_colaborador(cid)
    if c is None:
        return redirect(url_for("rh.lista"))
    _registrar("colaborador_aberto", cid)
    c["conselho"] = rh.conselho_legivel(c)
    c["cpf_formatado"] = cadastro.formatar_cpf(c["cpf"])
    c["telefone_formatado"] = cadastro.formatar_telefone(c["telefone"])
    msg, msg_ok = MENSAGENS.get(request.args.get("msg"), (None, False))
    return render_template("rh_colaborador.html", c=c, msg=msg, msg_ok=msg_ok)


# ---------- Editar ----------
@bp.get("/<int:cid>/editar")
@rh_obrigatorio
def editar(cid):
    c = db.obter_colaborador(cid)
    if c is None:
        return redirect(url_for("rh.lista"))
    return _tela_form(rh.para_o_formulario(c), [], colaborador=c)


@bp.post("/<int:cid>/editar")
@rh_obrigatorio
def editar_salvar(cid):
    if not csrf_ok():
        return "Pedido inválido.", 400
    c = db.obter_colaborador(cid)
    if c is None:
        return redirect(url_for("rh.lista"))
    dados, erros = rh.ler_formulario(request.form, editando=True)
    duplicado = None
    if not erros:
        duplicado = db.colaborador_com_cpf(dados["cpf"], excluir_id=cid)
        if duplicado:
            erros.append("Já existe outro colaborador com este CPF.")
    if erros:
        return _tela_form(request.form.to_dict(), erros, colaborador=c, duplicado=duplicado, codigo=422)
    mudou = rh.campos_alterados(c, dados)
    if mudou:
        try:
            db.atualizar_colaborador(cid, dados, usuario_atual()["usuario"], _agora())
        except db.ColaboradorDuplicadoError:
            return _tela_form(request.form.to_dict(), ["Já existe outro colaborador com este CPF."], colaborador=c,
                              codigo=422)
        _registrar("colaborador_editado", cid, ", ".join(mudou))
    return redirect(url_for("rh.ficha", cid=cid, msg="salvo"))
