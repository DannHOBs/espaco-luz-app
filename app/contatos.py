"""Contatos do paciente usados na confirmação de presença.

Quem pode ser contatado: cada responsável cadastrado com telefone (o primeiro cadastrado é o contato principal),
o próprio paciente e o contato de emergência. O programa não envia mensagem nenhuma (funciona sem internet):
mostra os telefones e uma mensagem pronta para copiar e colar onde a recepção costuma falar com as famílias.
"""
from urllib.parse import quote

from . import cadastro

# meio usado na confirmação -> nome na tela
MEIOS = {
    "telefone": "Ligação",
    "whatsapp": "WhatsApp",
    "pessoalmente": "Pessoalmente",
    "outro": "Outro meio",
}
CHAVE_OUTRA_PESSOA = "outra"


def contatos_do_paciente(paciente, responsaveis):
    """Lista de contatos com telefone, na ordem: responsáveis, paciente, contato de emergência.

    `paciente` e `responsaveis` já vêm filtrados pelo perfil de quem está olhando (permissoes.filtrar_*).
    Cada contato: chave (usada no formulário), nome, papel, telefone (só dígitos) e telefone_fmt.
    """
    contatos = []
    for r in responsaveis:
        if r.get("telefone"):
            contatos.append(_contato("r%d" % r["id"], r["nome"], r.get("parentesco") or "Responsável", r["telefone"]))
    if paciente.get("telefone"):
        contatos.append(_contato("paciente", paciente["nome"], "Paciente", paciente["telefone"]))
    if paciente.get("emerg_telefone"):
        contatos.append(_contato("emergencia", paciente.get("emerg_nome") or "Contato de emergência",
                                 "Contato de emergência", paciente["emerg_telefone"]))
    return contatos


def _contato(chave, nome, papel, telefone):
    return {"chave": chave, "nome": nome, "papel": papel, "telefone": telefone,
            "telefone_fmt": cadastro.formatar_telefone(telefone)}


def quem_confirmou(chave, contatos):
    """Texto de "com quem" para a chave escolhida no formulário, ou None se a escolha não existe.
    Só aceita pessoas da lista de contatos (ou "outra pessoa"): o formulário não grava texto livre."""
    if chave == CHAVE_OUTRA_PESSOA:
        return "Outra pessoa"
    for c in contatos:
        if c["chave"] == chave:
            return "%s (%s)" % (c["nome"], c["papel"].lower() if c["papel"] != "Paciente" else "paciente")
    return None


def mensagem_de_confirmacao(nome_paciente, data_br, hora, clinica="Espaço Luz"):
    """Texto pronto para copiar e colar numa conversa com o responsável."""
    primeiro = (nome_paciente or "").split(" ")[0]
    return ("Olá! Aqui é do %s. Estamos confirmando o atendimento de %s no dia %s, às %s. "
            "Pode confirmar a presença? Obrigado!" % (clinica, primeiro, data_br, hora))


def link_whatsapp(texto, telefone=None):
    """Endereço que abre o WhatsApp com a mensagem escrita. Quem envia é a pessoa, lá dentro; o programa não envia nada.
    Sem telefone de celular válido, o WhatsApp pergunta para quem mandar."""
    digitos = "".join(c for c in telefone or "" if c.isdigit())
    numero = "55" + digitos if len(digitos) in (10, 11) else ""
    return "https://wa.me/%s?text=%s" % (numero, quote(texto, safe=""))
