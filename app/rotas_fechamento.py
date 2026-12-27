"""Tela do fechamento do mês: uma conta por paciente, cobrar com a mensagem pronta e dar baixa.

Usa as mesmas cobranças e pagamentos do menu Cobranças (com auditoria, estorno e recibo): aqui só muda o jeito de lançar.
"""
from datetime import date

from flask import Blueprint, redirect, render_template, request, url_for

from . import calendario as cal
from . import contatos, db, fechamento, financeiro, permissoes, rotas
from .rotas_financeiro import _agora, _data_ou_none, _so_gestores
from .seguranca import csrf_ok, financeiro_obrigatorio, negar, usuario_atual

bp = Blueprint("fechamento", __name__)

LIMITE_PIX = 140
MENSAGENS = {
    "fechado": ("Contas fechadas. Agora é só usar o botão Cobrar de cada família.", True),
    "nada": ("Não havia sessão para fechar. Confira se o paciente é particular e tem o valor da sessão.", False),
    "recebido": ("Recebido. O recibo está em Cobranças.", True),
    "valor_ok": ("Valor da sessão guardado. Ele vale para os próximos fechamentos.", True),
    "valor_invalido": ("Valor inválido. Use vírgula nos centavos (exemplo: 180,00).", False),
    "pix_ok": ("Chave Pix guardada.", True),
    "vencimento": ("Informe uma data de vencimento válida.", False),
    "pg_invalido": ("Confira a forma de pagamento e a data (não pode ser no futuro).", False),
    "mudou": ("O saldo mudou enquanto a tela estava aberta. Confira os valores e tente de novo.", False),
}


def _voltar(mes, msg):
    return redirect(url_for("fechamento.tela", mes=mes, msg=msg))


def _mes_do_formulario():
    return fechamento.ler_mes(request.form.get("mes"), rotas.hoje())


def _recusa():
    """Conferência comum das ações: pedido legítimo e perfil que pode cobrar."""
    return ("Pedido inválido.", 400) if not csrf_ok() else _so_gestores()


@bp.get("/fechamento")
@financeiro_obrigatorio
def tela():
    u = usuario_atual()
    hoje = rotas.hoje()
    mes = fechamento.ler_mes(request.args.get("mes"), hoje)
    primeiro = date.fromisoformat(mes + "-01")
    gerir = permissoes.pode_gerir_cobrancas(u)
    contas = fechamento.agrupar(db.listar_sessoes_do_mes(mes, permissoes.escopo_financeiro(u)))
    pix = db.obter_config("pix_chave", "")
    for c in contas:
        if gerir and c["saldo"] > 0:
            resp = db.obter_responsavel_financeiro(c["pid"])
            paciente = db.obter_paciente(c["pid"])
            c["contato"] = resp["nome"] if resp else paciente["nome"]
            telefone = (resp or {}).get("telefone") or paciente.get("telefone")
            c["telefone"] = telefone
            c["mensagem"] = fechamento.mensagem(c, mes, c["contato"], pix, financeiro.formatar_valor(c["saldo"]))
            c["whatsapp"] = contatos.link_whatsapp(c["mensagem"], telefone)
    msg, msg_ok = MENSAGENS.get(request.args.get("msg"), (None, False))
    vencimento = cal.somar_meses(primeiro, 1).replace(day=10)
    return render_template(
        "fechamento.html", contas=contas, resumo=fechamento.resumo(contas), mes=mes,
        nome_mes=fechamento.nome_do_mes(mes), ano=mes[:4], mes_anterior=cal.somar_meses(primeiro, -1).isoformat()[:7],
        mes_proximo=cal.somar_meses(primeiro, 1).isoformat()[:7] if mes < hoje.isoformat()[:7] else None,
        mes_atual=mes == hoje.isoformat()[:7], pode_gerir=gerir, eh_admin=permissoes.eh_admin(u), pix=pix,
        vencimento=max(vencimento, hoje).isoformat(), hoje=hoje.isoformat(), formas=financeiro.FORMAS,
        limite_pix=LIMITE_PIX, msg=msg, msg_ok=msg_ok)


@bp.post("/fechamento/fechar")
@financeiro_obrigatorio
def fechar():
    """Cria as cobranças das sessões do mês: de um paciente (pid) ou de todos."""
    recusa = _recusa()
    if recusa:
        return recusa
    u, mes = usuario_atual(), _mes_do_formulario()
    vencimento = _data_ou_none(request.form.get("vencimento"))
    if not vencimento:
        return _voltar(mes, "vencimento")
    faltas = request.form.get("faltas") == "1"
    pid = None
    if request.form.get("pid"):
        pid = request.form.get("pid", type=int)
        if not pid:
            return _voltar(mes, "nada")
    itens = [(s["paciente_id"], s["id"],
              "%s em %s%s" % (s["tipo"], rotas.br_data(s["data"]), " (falta)" if s["status"] == "faltou" else ""),
              s["valor_sessao"])
             for s in db.listar_sessoes_do_mes(mes, None, pid) if fechamento.cobravel(s, faltas)]
    criadas = db.criar_cobrancas_do_fechamento(itens, vencimento, u["usuario"], _agora()) if itens else []
    for cid, p, centavos in criadas:
        db.registrar_acesso(u["usuario"], "cobranca_criada", "cobranca %d, %s, vence %s (fechamento %s)" % (
            cid, financeiro.formatar_valor(centavos), vencimento, mes), p)
    return _voltar(mes, "fechado" if criadas else "nada")


@bp.post("/fechamento/receber")
@financeiro_obrigatorio
def receber():
    """Dá baixa no saldo inteiro do mês de um paciente. Pagamento em parte continua no menu Cobranças."""
    recusa = _recusa()
    if recusa:
        return recusa
    u, mes = usuario_atual(), _mes_do_formulario()
    pid, esperado = request.form.get("pid", type=int), request.form.get("esperado", type=int)
    forma, pago_em = request.form.get("forma", ""), _data_ou_none(request.form.get("data"))
    if not pid or not esperado or forma not in financeiro.FORMAS or not pago_em or pago_em > rotas.hoje().isoformat():
        return _voltar(mes, "pg_invalido")
    contas = fechamento.agrupar(db.listar_sessoes_do_mes(mes, None, pid))
    feitos = db.quitar_cobrancas(contas[0]["cobrancas"] if contas else [], esperado, forma, pago_em, u["usuario"], _agora())
    if not feitos:
        return _voltar(mes, "mudou")
    for pgid, cid, centavos in feitos:
        db.registrar_acesso(u["usuario"], "pagamento_registrado", "pagamento %d, cobranca %d, %s, %s" % (
            pgid, cid, financeiro.formatar_valor(centavos), financeiro.FORMAS[forma]), pid)
    return _voltar(mes, "recebido")


@bp.post("/fechamento/valor")
@financeiro_obrigatorio
def valor():
    recusa = _recusa()
    if recusa:
        return recusa
    mes, pid = _mes_do_formulario(), request.form.get("pid", type=int)
    if not pid or not db.paciente_ativo(pid):
        return _voltar(mes, "valor_invalido")
    centavos, erro = financeiro.ler_valor(request.form.get("valor"))
    if erro:
        return _voltar(mes, "valor_invalido")
    antigo = db.obter_paciente(pid)["valor_sessao_centavos"]
    if antigo != centavos:
        db.definir_valor_sessao(pid, centavos)
        db.registrar_acesso(usuario_atual()["usuario"], "valor_sessao_alterado", "%s -> %s" % (
            financeiro.formatar_valor(antigo) if antigo else "(sem valor)", financeiro.formatar_valor(centavos)), pid)
    return _voltar(mes, "valor_ok")


@bp.post("/fechamento/pix")
@financeiro_obrigatorio
def pix():
    """A chave que vai nas mensagens. Só o administrador muda: é para onde o dinheiro das famílias vai."""
    if not csrf_ok():
        return "Pedido inválido.", 400
    u = usuario_atual()
    if not permissoes.eh_admin(u):
        return negar()
    chave = " ".join(request.form.get("pix", "").split())[:LIMITE_PIX]
    if chave != db.obter_config("pix_chave", ""):
        db.salvar_config("pix_chave", chave)
        db.registrar_acesso(u["usuario"], "pix_alterado")
    return _voltar(_mes_do_formulario(), "pix_ok")
