"""Relatórios enviados como arquivo (passo 11): enviar, baixar e remover da ficha.

As regras de quem pode o quê ficam em permissoes.py; as de formato e tamanho, em documentos.py.
O registro de acessos recebe só quem fez, o quê e qual paciente: nunca o título nem o nome do arquivo.
"""
import io
from datetime import date, datetime

from flask import Blueprint, current_app, redirect, render_template, request, send_file, url_for
from werkzeug.exceptions import RequestEntityTooLarge

from . import db, documentos, permissoes
from .seguranca import csrf_ok, login_obrigatorio, negar, usuario_atual

bp = Blueprint("documentos", __name__)

MENSAGENS = {
    "enviado": ("Relatório enviado.", True),
    "removido": ("Relatório removido da ficha. O arquivo continua guardado com segurança no banco de dados.", True),
}


def _agora():
    return datetime.now().isoformat(sep=" ", timespec="seconds")


def mensagem(codigo):
    return MENSAGENS.get(codigo, (None, False))


def documentos_da_ficha(usuario, pid, paciente_ativo):
    """Lista de documentos para a ficha. O que a trava de relatórios não deixa ler vem só com data e especialidade:
    o título e o arquivo nem chegam à tela."""
    regras = db.obter_regras()
    itens = []
    for d in db.listar_documentos(pid):
        if permissoes.pode_ler_documento(usuario, d, regras):
            d["visivel"] = True
            d["formato_nome"] = documentos.nome_do_formato(d["formato"])
            d["tipo_nome"] = documentos.TIPOS.get(d["tipo"], d["tipo"])
            d["removivel"] = bool(paciente_ativo) and permissoes.pode_remover_documento(usuario, d)
            itens.append(d)
        else:
            itens.append({"visivel": False, "data": d["data"], "autor_especialidade": d["autor_especialidade"]})
    db.registrar_acesso(usuario["usuario"], "documentos_abertos", "paciente %d" % pid, pid)
    return itens


def _formulario(p, f, erro=None, status=200):
    return render_template(
        "documento_form.html", p=p, f=f, erro=erro, tipos=documentos.TIPOS, hoje=date.today().isoformat(),
        extensoes=documentos.EXTENSOES_ACEITAS, limite_mb=documentos.LIMITE_BYTES // 1024 // 1024), status


def _paciente_para_enviar(pid):
    """(paciente, resposta). Resposta não vazia = devolver (não existe ou está arquivado)."""
    p = db.obter_paciente(pid)
    if not p:
        return None, redirect(url_for("principal.pacientes"))
    if not p["ativo"]:
        return None, redirect(url_for("principal.ficha", pid=pid))
    return p, None


@bp.get("/paciente/<int:pid>/documentos/novo")
@login_obrigatorio
def novo(pid):
    if not permissoes.pode_enviar_documento(usuario_atual()):
        return negar()
    p, resposta = _paciente_para_enviar(pid)
    if resposta:
        return resposta
    return _formulario(p, {"titulo": "", "tipo": "relatorio", "data": date.today().isoformat()})


@bp.post("/paciente/<int:pid>/documentos")
@login_obrigatorio
def enviar(pid):
    u = usuario_atual()
    if not permissoes.pode_enviar_documento(u):
        return negar()
    try:
        if not csrf_ok():
            return "Pedido inválido.", 400
        campos = {"titulo": request.form.get("titulo", ""), "tipo": request.form.get("tipo", ""),
                  "data": request.form.get("data", "")}
        arquivo = request.files.get("arquivo")
        dados = arquivo.read(documentos.LIMITE_BYTES + 1) if arquivo else b""
    except RequestEntityTooLarge:
        return _grande_demais(pid)
    p, resposta = _paciente_para_enviar(pid)
    if resposta:
        return resposta
    titulo = documentos.ler_titulo(campos["titulo"])
    data = documentos.ler_data(campos["data"])
    if titulo is None or campos["tipo"] not in documentos.TIPOS or data is None:
        return _formulario(p, campos, "Confira os campos: o título precisa ter de 3 a 120 caracteres e a data não "
                                      "pode ser futura.", 400)
    formato, erro = documentos.validar_arquivo(arquivo.filename if arquivo else "", dados)
    if erro:
        return _formulario(p, campos, erro, 400)
    did = db.criar_documento(pid, titulo, campos["tipo"], data, formato, dados, documentos.impressao_digital(dados),
                             u["id"], u["especialidade_id"], _agora())
    db.registrar_acesso(u["usuario"], "documento_enviado", "paciente %d, documento %d (%s)" % (pid, did, formato), pid)
    return redirect(url_for("principal.ficha", pid=pid, aba="documentos", msg="documento_enviado"))


def _grande_demais(pid):
    p = db.obter_paciente(pid)
    if not p or not p["ativo"]:
        return redirect(url_for("principal.pacientes"))
    return _formulario(p, {"titulo": "", "tipo": "relatorio", "data": date.today().isoformat()},
                       "O arquivo é maior que %d MB. Escolha um arquivo menor." % (documentos.LIMITE_BYTES // 1024 // 1024),
                       413)


def _documento_legivel(did):
    """(documento, resposta). Resposta não vazia = devolver (não existe, foi removido ou o perfil não pode ler)."""
    d = db.obter_documento(did)
    if d is None or d["removido_em"] is not None:
        return None, redirect(url_for("principal.pacientes"))
    if not permissoes.pode_ler_documento(usuario_atual(), d, db.obter_regras()):
        return None, negar()
    return d, None


@bp.get("/documentos/<int:did>/baixar")
@login_obrigatorio
def baixar(did):
    d, resposta = _documento_legivel(did)
    if resposta:
        return resposta
    u = usuario_atual()
    dados = db.obter_conteudo_do_documento(did)
    if dados is None or documentos.impressao_digital(dados) != d["sha256"]:
        # O arquivo não é mais igual ao que foi enviado: não entregamos algo que pode estar adulterado.
        current_app.logger.error("Documento %d com a impressão digital diferente da gravada", did)
        db.registrar_acesso(u["usuario"], "documento_corrompido", "paciente %d, documento %d" % (d["paciente_id"], did),
                            d["paciente_id"])
        return "Este arquivo não passou na conferência de integridade e não foi entregue. Avise o administrador.", 500
    db.registrar_acesso(u["usuario"], "documento_baixado", "paciente %d, documento %d" % (d["paciente_id"], did),
                        d["paciente_id"])
    return send_file(io.BytesIO(dados), mimetype=documentos.tipo_para_o_navegador(d["formato"]), as_attachment=True,
                     download_name=documentos.nome_para_baixar(d["titulo"], d["formato"], d["data"]))


@bp.post("/documentos/<int:did>/remover")
@login_obrigatorio
def remover(did):
    u = usuario_atual()
    d = db.obter_documento(did)
    if d is None:
        return redirect(url_for("principal.pacientes"))
    if not permissoes.pode_remover_documento(u, d):
        return negar()
    if not csrf_ok():
        return "Pedido inválido.", 400
    p = db.obter_paciente(d["paciente_id"])
    if p and p["ativo"] and db.remover_documento(did, u["usuario"], _agora()):
        db.registrar_acesso(u["usuario"], "documento_removido", "paciente %d, documento %d" % (d["paciente_id"], did),
                            d["paciente_id"])
        return redirect(url_for("principal.ficha", pid=d["paciente_id"], aba="documentos", msg="removido"))
    return redirect(url_for("principal.ficha", pid=d["paciente_id"], aba="documentos"))
