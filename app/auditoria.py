"""Auditoria: nomes legíveis dos eventos, categorias e o selo que protege o registro de acessos.

O que o registro guarda: quem fez, o quê, quando e (quando se aplica) qual paciente. Nunca guarda o conteúdo
clínico de relatórios, senhas ou o texto do cadastro: nas alterações de cadastro só os NOMES dos campos que
mudaram (e, no caso do CID, o valor antigo e o novo, porque é diagnóstico).

Proteção contra adulteração (duas camadas):
  1. O banco recusa UPDATE e DELETE nesta tabela (gatilhos criados na migração 5 -> 6).
  2. Cada evento leva um "selo" (SHA-256) que depende do evento anterior. Se alguém editar, apagar ou inserir
     uma linha por fora do programa (por exemplo, abrindo o arquivo do banco em outro programa), a conferência
     na tela de Acessos avisa em qual evento a sequência quebra.
Limite honesto: quem tiver acesso total ao arquivo do banco e souber refazer a cadeia inteira consegue
reescrevê-la. Por isso o computador precisa de senha do Windows e BitLocker (veja o README).
"""
import hashlib

SEPARADOR = "\x1f"

# evento -> (nome legível, categoria, sensível?)
# "sensível" = vale a atenção do administrador numa revisão (tentativas negadas, mudanças de permissão, dados de
# pacientes alterados, backups, etc.).
EVENTOS = {
    "login_ok": ("Entrou no sistema", "acesso", False),
    "login_falha": ("Tentativa de entrada com senha errada", "acesso", True),
    "login_bloqueado": ("Entrada bloqueada por muitas tentativas", "acesso", True),
    "sair": ("Saiu do sistema", "acesso", False),
    "sessao_bloqueada": ("Sistema bloqueado por inatividade", "acesso", False),
    "primeiro_administrador_criado": ("Primeiro administrador criado", "acesso", True),
    "senha_propria_alterada": ("Alterou a própria senha", "acesso", True),
    "acesso_negado": ("Acesso negado a uma tela ou ação", "acesso", True),
    "ficha_aberta": ("Abriu a ficha de um paciente", "paciente", False),
    "paciente_criado": ("Cadastrou um paciente", "paciente", False),
    "paciente_editado": ("Alterou o cadastro de um paciente", "paciente", True),
    "paciente_arquivado": ("Arquivou um paciente", "paciente", True),
    "paciente_restaurado": ("Restaurou um paciente", "paciente", True),
    "termo_aberto": ("Abriu o termo de consentimento", "paciente", False),
    "relatorios_abertos": ("Abriu as evoluções de um paciente", "clinico", False),
    "relatorio_criado": ("Escreveu uma evolução", "clinico", False),
    "relatorio_editado": ("Editou uma evolução", "clinico", True),
    "relatorio_historico_aberto": ("Abriu o histórico de edições de uma evolução", "clinico", False),
    "documentos_abertos": ("Abriu os relatórios enviados de um paciente", "clinico", False),
    "documento_enviado": ("Enviou um relatório (arquivo)", "clinico", False),
    "documento_baixado": ("Baixou um relatório (arquivo)", "clinico", False),
    "documento_removido": ("Removeu um relatório (arquivo) da ficha", "clinico", True),
    "documento_corrompido": ("Arquivo de relatório com a integridade comprometida", "clinico", True),
    "registros_habilidade_abertos": ("Abriu os registros de habilidade de um paciente", "clinico", False),
    "registro_habilidade_aberto": ("Abriu um registro de habilidade (gráfico)", "clinico", False),
    "registro_habilidade_criado": ("Criou um registro de habilidade", "clinico", False),
    "registro_habilidade_editado": ("Editou um registro de habilidade", "clinico", True),
    "registro_habilidade_encerrado": ("Encerrou um registro de habilidade", "clinico", False),
    "registro_habilidade_reaberto": ("Reabriu um registro de habilidade", "clinico", False),
    "registro_habilidade_historico_aberto": ("Abriu o histórico de um registro de habilidade", "clinico", False),
    "sessao_habilidade_registrada": ("Lançou uma sessão de registro de habilidade", "clinico", False),
    "sessao_habilidade_editada": ("Corrigiu uma sessão de registro de habilidade", "clinico", True),
    "agendamento_criado": ("Criou um agendamento", "agenda", False),
    "agendamento_situacao": ("Mudou a situação de um atendimento", "agenda", False),
    "agendamento_confirmado": ("Registrou a confirmação de um atendimento", "agenda", False),
    "confirmacao_desfeita": ("Desfez a confirmação de um atendimento", "agenda", False),
    "agendamento_reagendado": ("Reagendou um atendimento", "agenda", False),
    "encaixe_fora_do_horario": ("Encaixe fora do horário do profissional", "agenda", True),
    "usuario_criado": ("Criou um usuário", "usuarios", True),
    "usuario_alterado": ("Alterou um usuário", "usuarios", True),
    "acesso_financeiro_alterado": ("Mudou a permissão de acesso ao financeiro", "usuarios", True),
    "senha_redefinida": ("Redefiniu a senha de um usuário", "usuarios", True),
    "especialidade_criada": ("Criou uma especialidade", "configuracao", False),
    "regra_relatorio_alterada": ("Mudou a trava de relatórios", "configuracao", True),
    "convenio_criado": ("Cadastrou um convênio", "configuracao", False),
    "convenio_alterado": ("Alterou um convênio", "configuracao", False),
    "habilidade_criada": ("Cadastrou uma habilidade", "configuracao", False),
    "habilidade_alterada": ("Alterou uma habilidade", "configuracao", False),
    "termo_alterado": ("Alterou o texto do termo", "configuracao", True),
    "termo_clinica_alterada": ("Alterou os dados da clínica no termo", "configuracao", False),
    "termo_modelo_criado": ("Cadastrou um modelo no banco de termos", "configuracao", True),
    "termo_modelo_alterado": ("Alterou um modelo do banco de termos", "configuracao", True),
    "termos_impressos": ("Abriu termos de um paciente para impressão", "paciente", False),
    "backup_criado": ("Criou um backup", "backup", True),
    "backup_verificado": ("Verificou um backup", "backup", False),
    "backup_importado": ("Importou um backup", "backup", True),
    "backup_excluido": ("Excluiu um backup", "backup", True),
    "backup_restaurado": ("Restaurou um backup", "backup", True),
    "restauracao_recusada": ("Restauração de backup recusada", "backup", True),
    "copias_automaticas_apagadas": ("Apagou cópias automáticas antigas (sem senha)", "backup", True),
    "prazo_copias_alterado": ("Mudou o prazo das cópias automáticas", "backup", True),
    "saude_conferida": ("Conferiu a integridade do sistema", "configuracao", False),
    "auditoria_consultada": ("Consultou o registro de acessos", "auditoria", False),
    "cobranca_criada": ("Criou uma cobrança", "financeiro", False),
    "cobranca_aberta": ("Abriu uma cobrança", "financeiro", False),
    "cobranca_cancelada": ("Cancelou uma cobrança", "financeiro", True),
    "pagamento_registrado": ("Registrou um pagamento", "financeiro", False),
    "pagamento_estornado": ("Estornou um pagamento", "financeiro", True),
    "valor_sessao_alterado": ("Mudou o valor da sessão de um paciente", "financeiro", True),
    "pix_alterado": ("Mudou a chave Pix da clínica", "financeiro", True),
    "espera_criada": ("Incluiu alguém na lista de espera", "paciente", False),
    "espera_alterada": ("Mudou a situação de alguém na lista de espera", "paciente", False),
    "recibo_aberto": ("Abriu um recibo para impressão", "financeiro", False),
    "colaboradores_listados": ("Abriu a lista de colaboradores (RH)", "rh", False),
    "colaborador_aberto": ("Abriu a ficha de um colaborador (RH)", "rh", False),
    "colaborador_criado": ("Cadastrou um colaborador (RH)", "rh", False),
    "colaborador_editado": ("Alterou o cadastro de um colaborador (RH)", "rh", True),
}

CATEGORIAS = {
    "acesso": "Entradas e acessos negados",
    "paciente": "Pacientes",
    "clinico": "Evoluções e relatórios (conteúdo clínico)",
    "agenda": "Agenda",
    "usuarios": "Usuários e permissões",
    "configuracao": "Configurações",
    "backup": "Backup e restauração",
    "auditoria": "Consultas ao registro",
    "financeiro": "Cobranças e pagamentos",
    "rh": "RH (colaboradores)",
}


def rotulo(evento):
    """Nome legível do evento. Evento desconhecido (de versão futura ou antiga) aparece com o código."""
    return EVENTOS.get(evento, (evento, None, False))[0]


def categoria(evento):
    return EVENTOS.get(evento, (None, None, False))[1]


def eh_sensivel(evento):
    return EVENTOS.get(evento, (None, None, False))[2]


def eventos_da_categoria(chave):
    """Códigos de evento de uma categoria, ou os sensíveis quando chave == 'sensiveis'."""
    if chave == "sensiveis":
        return sorted(e for e, (_, _, s) in EVENTOS.items() if s)
    return sorted(e for e, (_, c, _) in EVENTOS.items() if c == chave)


# ---------------------------------------------------------------- selo (encadeamento)
def calcular_selo(anterior, quando, usuario, evento, detalhe, paciente_id):
    """SHA-256 do evento junto com o selo do evento anterior (cadeia)."""
    partes = (anterior or "", quando or "", usuario or "", evento or "", detalhe or "",
              "" if paciente_id is None else str(paciente_id))
    return hashlib.sha256(SEPARADOR.join(partes).encode("utf-8")).hexdigest()


def conferir_cadeia(linhas):
    """Confere a cadeia de selos. `linhas` vem em ordem de id, cada uma com os campos
    id, quando, usuario, evento, detalhe, paciente_id, hash_anterior, hash.

    Eventos anteriores à proteção (sem selo) são aceitos no início. Depois que a cadeia começa, todo evento
    precisa ter selo, apontar para o selo do anterior e bater com o próprio conteúdo.
    Devolve {"ok": bool, "protegidos": n, "sem_selo": n, "falha_em": id ou None, "motivo": texto ou None}.
    """
    anterior, protegidos, sem_selo = None, 0, 0
    for r in linhas:
        if r["hash"] is None:
            if anterior is not None:
                return _falha(protegidos, sem_selo, r["id"], "evento sem selo no meio do registro protegido")
            sem_selo += 1
            continue
        if (r["hash_anterior"] or "") != (anterior or ""):
            return _falha(protegidos, sem_selo, r["id"], "a sequência foi interrompida (evento apagado ou inserido)")
        esperado = calcular_selo(anterior, r["quando"], r["usuario"], r["evento"], r["detalhe"], r["paciente_id"])
        if esperado != r["hash"]:
            return _falha(protegidos, sem_selo, r["id"], "o conteúdo do evento foi alterado")
        anterior = r["hash"]
        protegidos += 1
    return {"ok": True, "protegidos": protegidos, "sem_selo": sem_selo, "falha_em": None, "motivo": None}


def _falha(protegidos, sem_selo, evento_id, motivo):
    return {"ok": False, "protegidos": protegidos, "sem_selo": sem_selo, "falha_em": evento_id, "motivo": motivo}
