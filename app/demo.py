"""Dados FICTÍCIOS para testar o programa. Só é usado com: python run.py --demo"""
from datetime import date, timedelta

from . import cadastro, db, seguranca

SENHA_DEMO = "luz2026-demo"
USUARIOS_DEMO = (
    # login, nome, perfil, especialidade
    ("teste", "Administração (demo)", "administrador", None),
    ("psi", "Ana Psicóloga (demo)", "profissional", "Psicólogo"),
    ("fono", "Bruno Fono (demo)", "profissional", "Fonoaudiólogo"),
    ("recep", "Carla Recepção (demo)", "recepcao", None),
)


def _paciente_demo(nome, anos, servico, cpf, cid, responsavel, parentesco):
    """Cadastro fictício completo, montado pelo mesmo leitor de formulário que a tela usa."""
    hoje = date.today()
    form = {"nome": nome, "data_nascimento": (hoje - timedelta(days=int(365.25 * anos) + 60)).isoformat(),
            "servico": servico, "cpf": cpf, "cid": cid, "cidade": "Taubaté", "uf": "SP",
            "r1_nome": responsavel, "r1_parentesco": parentesco, "r1_telefone": "(12) 91234-5678",
            "r1_financeiro": "1"}
    dados, erros = cadastro.ler_formulario(form, set(), hoje, 1)
    if erros:
        raise RuntimeError("cadastro de demonstração inválido: %s" % erros)
    db.criar_paciente(dados)


def popular_demo():
    if db.contar_usuarios() == 0:
        hash_demo = seguranca.criar_hash(SENHA_DEMO)
        especialidades = {e["nome"]: e["id"] for e in db.listar_especialidades()}
        for login, nome, perfil, esp in USUARIOS_DEMO:
            db.criar_usuario(login, nome, hash_demo, perfil, especialidades.get(esp))
    if db.contar_pacientes(apenas_ativos=False) == 0:
        _paciente_demo("Lucas Almeida", 6, "ABA", "529.982.247-25", "F84.0", "Mariana Almeida (demo)", "Mãe")
        _paciente_demo("Helena Costa", 9, "Avaliação", "", "", "Roberto Costa (demo)", "Pai")
        psi, fono = db.obter_usuario("psi"), db.obter_usuario("fono")
        hoje = date.today().isoformat()
        db.criar_relatorio(1, None, hoje, "Avaliação", "[Psicologia – restrito] Observação fictícia.",
                           "Com ajuda parcial", "", psi["id"], psi["especialidade_id"],
                           retomar="O pedido de ajuda com as figuras (fictício)")
        db.criar_relatorio(1, None, hoje, "ABA", "[Fonoaudiologia] Pedidos com apoio visual (fictício).",
                           "Com ajuda parcial", "", fono["id"], fono["especialidade_id"],
                           retomar="Soprar bolhas de sabão com turnos (fictício)")
        # Uma edição de exemplo, para o botão "Ver histórico" já aparecer na demonstração (passo 15).
        rid = db.conexao().execute("SELECT MAX(id) FROM relatorios").fetchone()[0]
        db.atualizar_relatorio(rid, hoje, "ABA", "[Fonoaudiologia] Pedidos com apoio visual e gestos (fictício, editado).",
                               "Com ajuda parcial", "Correção de exemplo da demonstração.", None, editor_id=fono["id"],
                               retomar="Soprar bolhas de sabão com turnos (fictício)")


def popular_agenda_demo():
    """Atendimentos fictícios espalhados pela semana, para ver a agenda preenchida (só no modo demonstração)."""
    if db.contar_agendamentos() != 0:
        return
    pacientes = db.listar_pacientes()
    psi, fono = db.obter_usuario("psi"), db.obter_usuario("fono")
    if len(pacientes) < 2 or not psi or not fono:
        return
    a, b = pacientes[0]["id"], pacientes[1]["id"]
    hoje = date.today()

    def dia(n):
        return (hoje + timedelta(days=n)).isoformat()

    # (dias a partir de hoje, hora, duração em minutos, paciente, profissional, tipo, situação final)
    modelo = [
        (0, "09:00", 60, a, psi, "ABA", "agendado"),
        (0, "09:00", 60, b, fono, "Avaliação", "agendado"),       # mesmo horário: aparece lado a lado
        (0, "10:30", 45, b, psi, "Avaliação", "agendado"),
        (0, "14:00", 90, a, fono, "Reabilitação", "agendado"),
        (1, "09:00", 60, a, psi, "ABA", "agendado"),
        (1, "11:00", 60, b, fono, "Avaliação", "agendado"),
        (3, "15:00", 60, a, fono, "Reabilitação", "cancelado"),
        (-1, "09:00", 60, a, psi, "ABA", "agendado"),             # passou e ficou sem baixa
        (-1, "10:00", 60, b, fono, "Avaliação", "realizado"),
        (-2, "14:00", 60, a, psi, "ABA", "faltou"),
        (-3, "09:30", 45, b, psi, "Avaliação", "realizado"),
    ]
    for dias, hora, dur, pid, prof, tipo, situacao in modelo:
        db.criar_agendamento(pid, dia(dias), hora, tipo, prof["id"], dur)
        if situacao != "agendado":
            novo_id = db.conexao().execute("SELECT MAX(id) FROM agendamentos").fetchone()[0]
            db.mudar_status(novo_id, situacao)


def popular_registros_demo():
    """Habilidades e um registro de treino com sessões, tudo FICTÍCIO, para ver o gráfico na demonstração."""
    if db.listar_habilidades():
        return
    agora = date.today().isoformat() + " 08:00:00"
    sentar = db.criar_habilidade("Sentar", "duracao", 5, "teste", agora)
    apontar = db.criar_habilidade("Apontar SIM e NÃO", "frequencia", 5, "teste", agora)
    db.criar_habilidade("Imitar gestos", "frequencia", 3, "teste", agora)
    pacientes = db.listar_pacientes()
    fono = db.obter_usuario("fono")
    if not pacientes or not fono:
        return
    campos = {c: None for c in db.CAMPOS_DO_REGISTRO}
    campos.update(objetivo="Apontar o SIM e o NÃO quando perguntado (exemplo fictício)", criterio="frequencia",
                  dominio_pct=90, dominio_sessoes=3, passo1_descricao="Apontar com apoio de cartão",
                  passo2_descricao="Apontar sem apoio", observacoes="Registro de demonstração.")
    rid = db.criar_registro_habilidade(pacientes[0]["id"], apontar, 5, campos, fono["id"], fono["especialidade_id"],
                                       agora)
    hoje = date.today()
    # (dias atrás, linha de base?, passo, acertos)
    for dias, base, passo, acertos in ((20, 1, None, 1), (19, 1, None, 0), (18, 1, None, 1),
                                       (15, 0, 1, 2), (13, 0, 1, 3), (11, 0, 1, 5), (9, 0, 1, 5), (8, 0, 1, 5),
                                       (6, 0, 2, 3), (4, 0, 2, 4), (2, 0, 2, 4)):
        db.criar_sessao_registro(rid, None, (hoje - timedelta(days=dias)).isoformat(), base, passo, acertos, None,
                                 fono["id"], agora)
    campos_sentar = dict(campos, objetivo="Permanecer sentado na atividade (exemplo fictício)", criterio="duracao",
                         passo1_descricao="1 minuto", passo2_descricao="3 minutos", observacoes=None)
    db.criar_registro_habilidade(pacientes[0]["id"], sentar, 5, campos_sentar, fono["id"], fono["especialidade_id"],
                                 agora)


def popular_disponibilidade_demo():
    """Horários de atendimento de exemplo para a profissional "psi" (segunda e quarta o dia todo, sexta de manhã).
    O "fono" fica sem horários cadastrados, para mostrar a agenda sem restrição."""
    if db.contar_disponibilidades() != 0:
        return
    psi = db.obter_usuario("psi")
    if not psi:
        return
    db.salvar_disponibilidade(psi["id"], [
        (0, "08:00", "12:00"), (0, "13:00", "17:00"),
        (2, "08:00", "12:00"), (2, "13:00", "17:00"),
        (4, "08:00", "12:00"),
    ])


def popular_rh_demo():
    """Colaboradores fictícios para ver a tela de RH preenchida (só no modo demonstração)."""
    from . import rh
    if db.contar_colaboradores(apenas_ativos=False) != 0:
        return
    hoje = date.today()
    exemplos = (
        {"nome": "Beatriz Lima (demo)", "cpf": "111.444.777-35", "profissao": "Psicólogo(a)",
         "cargo": "Coordenadora clínica", "conselho_sigla": "CRP", "conselho_numero": "06/00000",
         "conselho_uf": "SP", "admissao": "2024-02-01", "telefone": "(12) 91234-5678"},
        {"nome": "Diego Souza (demo)", "cpf": "123.456.789-09", "profissao": "Fonoaudiólogo(a)",
         "conselho_sigla": "CRFa", "conselho_numero": "2-00000", "conselho_uf": "SP", "admissao": "2025-03-10"},
        {"nome": "Elisa Rocha (demo)", "cpf": "529.982.247-25", "profissao": "Recepcionista",
         "admissao": "2023-08-15"},
    )
    for form in exemplos:
        dados, erros = rh.ler_formulario(form, hoje)
        if erros:
            raise RuntimeError("colaborador de demonstração inválido: %s" % erros)
        db.criar_colaborador(dados, "demo", hoje.isoformat())


def popular_fechamento_demo():
    """Sessões realizadas no mês passado, valor da sessão e lista de espera, tudo fictício."""
    if db.contar_espera() or db.obter_config("demo_fechamento"):
        return
    pacientes, psi = db.listar_pacientes(), db.obter_usuario("psi")
    if len(pacientes) < 2 or not psi:
        return
    ultimo = date.today().replace(day=1) - timedelta(days=1)
    for n, (p, centavos) in enumerate(zip(pacientes[:2], (18000, 20000))):
        db.definir_valor_sessao(p["id"], centavos)
        for semana in range(4):
            aid = db.criar_agendamento(p["id"], ultimo.replace(day=3 + n + 7 * semana).isoformat(), "%02d:00" % (9 + n),
                                       "ABA" if n else "Avaliação", psi["id"])
            db.mudar_status(aid, "faltou" if n and semana == 2 else "realizado")
    db.salvar_config("pix_chave", "contato@exemplo.com (fictícia)")
    quando = date.today().isoformat() + " 08:00:00"
    db.criar_espera("Bianca (demo)", "12912345678", "Avaliação", "Terça à tarde", "Instagram", "recep", quando)
    db.criar_espera("Paulo (demo)", None, "ABA", "De manhã", "Indicação", "recep", quando)
    db.salvar_config("demo_fechamento", "1")
