"""Quem pode fazer o quê. Todas as regras de permissão ficam neste arquivo."""

PERFIS = {
    "administrador": "Administrador",
    "profissional": "Profissional",
    "recepcao": "Recepção",
}


def eh_admin(usuario):
    return usuario["perfil"] == "administrador"


def pode_ver_conteudo_clinico(usuario):
    """Recepção nunca vê o conteúdo clínico dos relatórios."""
    return usuario["perfil"] in ("administrador", "profissional")


def pode_registrar_relatorio(usuario):
    """Só profissional com especialidade definida escreve relatórios."""
    return usuario["perfil"] == "profissional" and usuario["especialidade_id"] is not None


def pode_editar_relatorio(usuario, relatorio):
    """Só o autor (profissional) edita o que escreveu. Administrador e recepção nunca editam."""
    return (usuario["perfil"] == "profissional" and relatorio.get("autor_id") is not None
            and relatorio["autor_id"] == usuario["id"])


def pode_ler_relatorio(usuario, relatorio, regras):
    """Aplica a trava de relatórios configurada pelo administrador.

    - Recepção: nunca.
    - Autor do relatório: sempre.
    - Relatório sem regra de restrição para a especialidade do autor: profissionais e admin.
    - Relatório restrito: só profissionais da mesma especialidade, das especialidades
      liberadas pelo administrador e, se a regra permitir, o administrador.
    - Relatório antigo, sem autor/especialidade registrados: profissionais e admin.
    """
    if not pode_ver_conteudo_clinico(usuario):
        return False
    if relatorio.get("autor_id") is not None and relatorio["autor_id"] == usuario["id"]:
        return True
    esp_autor = relatorio.get("autor_especialidade_id")
    if esp_autor is None:
        return True
    regra = regras.get(esp_autor)
    if not regra or not regra["restrito"]:
        return True
    if eh_admin(usuario):
        return regra["admin_le"]
    esp_leitor = usuario["especialidade_id"]
    return esp_leitor is not None and (esp_leitor == esp_autor or esp_leitor in regra["leitores"])


# ---------- Relatórios enviados como arquivo (documentos) ----------
def pode_enviar_documento(usuario):
    """Enviar relatório em arquivo: a mesma regra de escrever evolução (profissional com especialidade)."""
    return pode_registrar_relatorio(usuario)


def pode_ler_documento(usuario, documento, regras):
    """A trava de relatórios vale também para os arquivos enviados: a especialidade de quem enviou decide.
    Recepção nunca abre; o administrador só se a regra da especialidade permitir."""
    return pode_ler_relatorio(usuario, documento, regras)


def pode_remover_documento(usuario, documento):
    """Só quem enviou o documento pode tirá-lo da ficha (e o arquivo continua guardado)."""
    return (usuario["perfil"] == "profissional" and documento.get("autor_id") is not None
            and documento["autor_id"] == usuario["id"] and documento.get("removido_em") is None)


# ---------- Registro de treino de habilidade (ABA) ----------
def pode_gerir_habilidades(usuario):
    """Cadastrar, renomear e desativar as habilidades do catálogo: só o administrador."""
    return eh_admin(usuario)


def pode_registrar_habilidade(usuario):
    """Criar registros e lançar sessões: profissional com especialidade e administrador. Recepção nunca."""
    return eh_admin(usuario) or pode_registrar_relatorio(usuario)


def pode_ler_registro_habilidade(usuario, registro, regras):
    """O registro é conteúdo clínico: vale a mesma trava de relatórios (a especialidade de quem criou decide).
    Recepção nunca vê."""
    return pode_ler_relatorio(usuario, registro, regras)


def pode_editar_registro_habilidade(usuario, registro):
    """Editar, encerrar e reabrir o registro: quem criou, ou o administrador."""
    if not pode_registrar_habilidade(usuario):
        return False
    return eh_admin(usuario) or (registro.get("autor_id") is not None and registro["autor_id"] == usuario["id"])


def pode_lancar_sessao(usuario, registro, regras):
    """Lançar uma sessão: quem pode registrar e pode ler aquele registro (vários aplicadores atendem o mesmo
    programa)."""
    return pode_registrar_habilidade(usuario) and pode_ler_registro_habilidade(usuario, registro, regras)


def pode_editar_sessao(usuario, sessao):
    """Corrigir uma sessão: só quem a lançou."""
    return (pode_registrar_habilidade(usuario) and sessao.get("autor_id") is not None
            and sessao["autor_id"] == usuario["id"])


# ---------- Cadastro de pacientes: quem cadastra e quem vê o quê ----------
# Dados de identificação e endereço: só quem faz o cadastro (recepção) e o administrador.
CAMPOS_PESSOAIS = ("cpf", "rg", "cep", "logradouro", "numero", "complemento", "bairro", "cidade", "uf")
# Dados administrativos e financeiros (convênio, carteirinha, observações da recepção, termo de consentimento).
CAMPOS_ADMINISTRATIVOS = ("obs_adm", "termo_data", "termo_versao", "atualizado_em")
# Dados de pagamento: quem tem acesso ao financeiro (veja pode_ver_financeiro).
CAMPOS_FINANCEIROS = ("forma_pagamento", "convenio_id", "convenio_nome", "carteirinha", "valor_sessao_centavos")
# Do responsável, o profissional vê só quem é e como falar com a pessoa (sem CPF, e-mail e dados financeiros).
CAMPOS_DO_RESPONSAVEL_PARA_PROFISSIONAL = ("id", "nome", "parentesco", "telefone")


def pode_cadastrar_paciente(usuario):
    """Cadastrar e editar o cadastro do paciente, imprimir o termo: recepção e administrador."""
    return usuario["perfil"] in ("administrador", "recepcao")


def pode_ver_dados_pessoais(usuario):
    return pode_cadastrar_paciente(usuario)


# ---------- Termos (consentimento LGPD e banco de termos) ----------
def pode_gerir_termos(usuario):
    """Cadastrar, editar, importar do Word e desativar modelos de termo: só o administrador."""
    return eh_admin(usuario)


def pode_imprimir_termos(usuario):
    """Imprimir termos já preenchidos com os dados do paciente (podem levar CPF e endereço): quem faz o cadastro,
    ou seja, recepção e administrador. O profissional não imprime."""
    return pode_cadastrar_paciente(usuario)


def filtrar_paciente(usuario, paciente):
    """Cópia do paciente só com o que o perfil pode ver. O filtro é feito aqui, no servidor, antes da tela:
    o dado restrito nunca chega ao navegador (não basta escondê-lo na página)."""
    if paciente is None:
        return None
    visto = dict(paciente)
    if not pode_ver_dados_pessoais(usuario):
        for campo in CAMPOS_PESSOAIS + CAMPOS_ADMINISTRATIVOS:
            visto.pop(campo, None)
    if not pode_ver_financeiro(usuario):
        for campo in CAMPOS_FINANCEIROS:
            visto.pop(campo, None)
    return visto


def filtrar_responsaveis(usuario, responsaveis):
    if pode_ver_dados_pessoais(usuario):
        return [dict(r) for r in responsaveis]
    campos = CAMPOS_DO_RESPONSAVEL_PARA_PROFISSIONAL + (("financeiro",) if pode_ver_financeiro(usuario) else ())
    return [{c: r[c] for c in campos} for r in responsaveis]


# ---------- Financeiro (cobranças, pagamentos, recibos) ----------
def pode_ver_financeiro(usuario):
    """Administrador e recepção têm acesso ao financeiro. O profissional só se o administrador liberar
    (campo "acesso ao financeiro" no cadastro do usuário)."""
    if usuario["perfil"] in ("administrador", "recepcao"):
        return True
    return usuario["perfil"] == "profissional" and bool(usuario.get("acesso_financeiro"))


def pode_gerir_cobrancas(usuario):
    """Criar e cancelar cobranças e registrar pagamentos: administrador e recepção. O profissional liberado
    (veja pode_ver_financeiro) só consulta."""
    return usuario["perfil"] in ("administrador", "recepcao")


def pode_estornar_pagamento(usuario):
    """Estornar um pagamento já registrado é decisão do administrador."""
    return usuario["perfil"] == "administrador"


def escopo_financeiro(usuario):
    """Número do profissional que limita o financeiro, ou None para quem vê tudo. O profissional liberado vê só as
    cobranças dos atendimentos dele."""
    return usuario["id"] if usuario["perfil"] == "profissional" else None


def pode_ver_cobranca(usuario, cobranca):
    if not pode_ver_financeiro(usuario):
        return False
    escopo = escopo_financeiro(usuario)
    return escopo is None or cobranca.get("atend_profissional_id") == escopo


# ---------- RH (colaboradores, documentos deles e salários) ----------
def pode_gerir_rh(usuario):
    """Ver e mexer em tudo do RH (ficha do colaborador, RG, CPF, conselho, documentos e salário): só o administrador.
    Recepção e profissionais não veem nem o menu, mesmo com acesso ao financeiro."""
    return eh_admin(usuario)


def pode_ver_lista_de_espera(usuario):
    """Nome e telefone de quem ainda não é paciente: quem faz os cadastros (administrador e recepção)."""
    return pode_cadastrar_paciente(usuario)


# ---------- Agenda: o profissional só enxerga e mexe na própria ----------
def escopo_agenda(usuario):
    """Número do profissional que limita a agenda, ou None quando o perfil vê a agenda de todos."""
    return usuario["id"] if usuario["perfil"] == "profissional" else None


def pode_alterar_agendamento(usuario, agendamento):
    """Marcar realizado, faltou ou cancelar; registrar sessão a partir do atendimento.

    Administrador e recepção: qualquer atendimento. Profissional: só os que estão no nome dele
    (atendimento "a definir" não é de ninguém e o profissional não mexe nele)."""
    if usuario["perfil"] in ("administrador", "recepcao"):
        return True
    return (usuario["perfil"] == "profissional" and agendamento.get("profissional_id") is not None
            and agendamento["profissional_id"] == usuario["id"])


def pode_confirmar_ou_reagendar(usuario, agendamento):
    """Confirmar presença, desfazer a confirmação e reagendar seguem a mesma regra de alterar o atendimento:
    administrador e recepção em qualquer um; profissional só nos dele."""
    return pode_alterar_agendamento(usuario, agendamento)


def pode_agendar_para(usuario, profissional_id):
    """O profissional só agenda para si mesmo; administrador e recepção agendam para qualquer um."""
    if usuario["perfil"] == "profissional":
        return profissional_id == usuario["id"]
    return True
