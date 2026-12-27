"""Lista de espera: quem procurou a clínica e ainda não tem horário. Só o necessário para ligar de volta."""
from flask import Blueprint, redirect, render_template, request, url_for

from . import cadastro, contatos, db
from .rotas_financeiro import _agora
from .seguranca import csrf_ok, perfil_obrigatorio, usuario_atual

bp = Blueprint("espera", __name__)

MENSAGENS = {
    "ok": ("Incluído na lista de espera.", True),
    "nome": ("Informe o nome.", False),
    "telefone": ("Telefone inválido: use DDD e número, ou deixe em branco.", False),
}


@bp.get("/espera")
@perfil_obrigatorio("administrador", "recepcao")
def tela():
    pessoas = db.listar_espera()
    for p in pessoas:
        p["telefone_fmt"] = cadastro.formatar_telefone(p["telefone"] or "")
        p["whatsapp"] = contatos.link_whatsapp(
            "Olá, %s! Aqui é do Espaço Luz. Abriu um horário na nossa agenda. Ainda tem interesse?" % p["nome"].split(" ")[0],
            p["telefone"]) if p["telefone"] else None
    msg, msg_ok = MENSAGENS.get(request.args.get("msg"), (None, False))
    return render_template("espera.html", esperando=[p for p in pessoas if p["situacao"] == "esperando"],
                           chamados=[p for p in pessoas if p["situacao"] == "chamado"], servicos=cadastro.SERVICOS,
                           msg=msg, msg_ok=msg_ok)


@bp.post("/espera/nova")
@perfil_obrigatorio("administrador", "recepcao")
def nova():
    if not csrf_ok():
        return "Pedido inválido.", 400
    nome = cadastro.limpar_nome(request.form.get("nome"), 80)
    if not nome:
        return redirect(url_for("espera.tela", msg="nome"))
    telefone, erro = cadastro.ler_telefone(request.form.get("telefone"))
    if erro:
        return redirect(url_for("espera.tela", msg="telefone"))
    servico = request.form.get("servico", "")
    u = usuario_atual()
    eid = db.criar_espera(nome, telefone, servico if servico in cadastro.SERVICOS else None,
                          cadastro.limpar_nome(request.form.get("horario"), 80) or None,
                          cadastro.limpar_nome(request.form.get("origem"), 60) or None, u["usuario"], _agora())
    db.registrar_acesso(u["usuario"], "espera_criada", "espera %d" % eid)
    return redirect(url_for("espera.tela", msg="ok"))


@bp.post("/espera/<int:eid>/situacao")
@perfil_obrigatorio("administrador", "recepcao")
def situacao(eid):
    if not csrf_ok():
        return "Pedido inválido.", 400
    nova_situacao = request.form.get("situacao", "")
    if nova_situacao in ("esperando", "chamado", "encerrado") and db.mudar_espera(eid, nova_situacao, _agora()):
        db.registrar_acesso(usuario_atual()["usuario"], "espera_alterada", "espera %d: %s" % (eid, nova_situacao))
    return redirect(url_for("espera.tela"))
