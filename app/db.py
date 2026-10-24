"""Banco de dados SQLite local (substitui o D1 da Cloudflare).

A versão do esquema fica gravada no próprio banco (PRAGMA user_version).
Ao abrir um banco antigo que já tem dados, o programa faz uma CÓPIA dele
(pasta "backups") antes de migrar para a versão nova.
"""
import sqlite3
from datetime import datetime
from pathlib import Path

from flask import current_app, g

VERSAO_ESQUEMA = 2

ESQUEMA_V1 = """
CREATE TABLE usuarios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario TEXT NOT NULL UNIQUE,
    senha_hash TEXT NOT NULL,
    ativo INTEGER NOT NULL DEFAULT 1,
    criado TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE pacientes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL,
    idade INTEGER,
    servico TEXT,
    criado TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE agendamentos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    paciente_id INTEGER NOT NULL REFERENCES pacientes(id),
    data TEXT NOT NULL,
    hora TEXT NOT NULL,
    tipo TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'agendado',
    criado TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_agendamentos_data ON agendamentos(data, hora);
CREATE TABLE relatorios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    paciente_id INTEGER NOT NULL REFERENCES pacientes(id),
    agendamento_id INTEGER REFERENCES agendamentos(id),
    data TEXT NOT NULL,
    tipo TEXT NOT NULL,
    objetivos TEXT NOT NULL,
    desempenho TEXT NOT NULL,
    observacoes TEXT,
    criado TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_relatorios_paciente ON relatorios(paciente_id, data);
"""

# Versão 1 -> 2: perfis, especialidades, trava de relatórios, autoria,
# registro de acessos e bloqueio de login.
MIGRACAO_1_PARA_2 = """
CREATE TABLE especialidades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL UNIQUE COLLATE NOCASE,
    ativa INTEGER NOT NULL DEFAULT 1
);
INSERT INTO especialidades (nome) VALUES
    ('Psicólogo'), ('Fonoaudiólogo'), ('Terapeuta Ocupacional'),
    ('Aplicador ABA'), ('Neuropsicólogo');

ALTER TABLE usuarios ADD COLUMN nome TEXT;
ALTER TABLE usuarios ADD COLUMN perfil TEXT NOT NULL DEFAULT 'administrador';
ALTER TABLE usuarios ADD COLUMN especialidade_id INTEGER REFERENCES especialidades(id);
UPDATE usuarios SET nome = usuario WHERE nome IS NULL;
UPDATE usuarios SET usuario = lower(usuario);

ALTER TABLE agendamentos ADD COLUMN profissional_id INTEGER REFERENCES usuarios(id);
ALTER TABLE relatorios ADD COLUMN autor_id INTEGER REFERENCES usuarios(id);
ALTER TABLE relatorios ADD COLUMN autor_especialidade_id INTEGER REFERENCES especialidades(id);

CREATE TABLE regras_relatorio (
    especialidade_id INTEGER PRIMARY KEY REFERENCES especialidades(id),
    restrito INTEGER NOT NULL DEFAULT 0,
    admin_le INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE regras_relatorio_leitores (
    especialidade_id INTEGER NOT NULL REFERENCES especialidades(id),
    leitora_id INTEGER NOT NULL REFERENCES especialidades(id),
    PRIMARY KEY (especialidade_id, leitora_id)
);
INSERT INTO regras_relatorio (especialidade_id, restrito)
    SELECT id, 1 FROM especialidades WHERE nome = 'Psicólogo';

CREATE TABLE registro_acessos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    quando TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    usuario TEXT,
    evento TEXT NOT NULL,
    detalhe TEXT
);
CREATE TABLE tentativas_login (
    chave TEXT PRIMARY KEY,
    falhas INTEGER NOT NULL DEFAULT 0,
    bloqueado_ate TEXT
);
"""

MIGRACOES = {1: MIGRACAO_1_PARA_2}


class BancoMaisNovoError(Exception):
    """O banco foi criado por uma versão mais nova do programa."""


def _copia_de_seguranca(conn, caminho, versao):
    pasta = Path(caminho).parent / "backups"
    pasta.mkdir(exist_ok=True)
    nome = "antes-da-migracao-v%d-para-v%d-%s.db" % (
        versao, versao + 1, datetime.now().strftime("%Y%m%d-%H%M%S"))
    destino = sqlite3.connect(pasta / nome)
    try:
        conn.backup(destino)
    finally:
        destino.close()


def _migrar(conn, versao):
    script = "BEGIN;\n%s\nPRAGMA user_version = %d;\nCOMMIT;" % (MIGRACOES[versao], versao + 1)
    try:
        conn.executescript(script)
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise


def preparar_banco(caminho):
    """Cria o banco na primeira vez, ou migra um banco antigo com cópia de segurança."""
    conn = sqlite3.connect(caminho)
    try:
        versao = conn.execute("PRAGMA user_version").fetchone()[0]
        if versao > VERSAO_ESQUEMA:
            raise BancoMaisNovoError(
                "Este banco de dados foi criado por uma versão mais nova do programa. "
                "Atualize o Espaço Luz antes de abrir estes dados."
            )
        versao_inicial = versao
        if versao == 0:
            conn.executescript(ESQUEMA_V1)
            conn.execute("PRAGMA user_version = 1")
            conn.commit()
            versao = 1
        if versao < VERSAO_ESQUEMA:
            if versao_inicial >= 1:
                _copia_de_seguranca(conn, caminho, versao)
            while versao < VERSAO_ESQUEMA:
                _migrar(conn, versao)
                versao += 1
    finally:
        conn.close()


def conexao():
    if "db" not in g:
        conn = sqlite3.connect(current_app.config["DB_CAMINHO"])
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


def init_app(app):
    @app.teardown_appcontext
    def fechar(_erro):
        conn = g.pop("db", None)
        if conn is not None:
            conn.close()


def _linhas(cursor):
    return [dict(r) for r in cursor.fetchall()]


def _uma(cursor):
    r = cursor.fetchone()
    return dict(r) if r else None


# ---------- Usuários ----------
_USUARIO_SQL = (
    "SELECT u.id, u.usuario, u.nome, u.senha_hash, u.ativo, u.perfil, u.especialidade_id, "
    "e.nome AS especialidade FROM usuarios u "
    "LEFT JOIN especialidades e ON e.id = u.especialidade_id "
)


def contar_usuarios():
    return conexao().execute("SELECT COUNT(*) FROM usuarios").fetchone()[0]


def obter_usuario(login):
    return _uma(conexao().execute(_USUARIO_SQL + "WHERE u.usuario = ?", (login,)))


def obter_usuario_por_id(uid):
    return _uma(conexao().execute(_USUARIO_SQL + "WHERE u.id = ?", (uid,)))


def listar_usuarios():
    return _linhas(conexao().execute(_USUARIO_SQL + "ORDER BY u.ativo DESC, u.nome COLLATE NOCASE"))


def listar_profissionais_ativos():
    return _linhas(conexao().execute(
        _USUARIO_SQL + "WHERE u.perfil = 'profissional' AND u.ativo = 1 "
        "ORDER BY u.nome COLLATE NOCASE"))


def criar_usuario(login, nome, senha_hash, perfil, especialidade_id=None):
    conn = conexao()
    with conn:
        conn.execute(
            "INSERT INTO usuarios (usuario, nome, senha_hash, perfil, especialidade_id) "
            "VALUES (?, ?, ?, ?, ?)", (login, nome, senha_hash, perfil, especialidade_id))


def atualizar_usuario(uid, nome, perfil, especialidade_id, ativo):
    conn = conexao()
    with conn:
        conn.execute(
            "UPDATE usuarios SET nome = ?, perfil = ?, especialidade_id = ?, ativo = ? WHERE id = ?",
            (nome, perfil, especialidade_id, 1 if ativo else 0, uid))


def alterar_senha(uid, senha_hash):
    conn = conexao()
    with conn:
        conn.execute("UPDATE usuarios SET senha_hash = ? WHERE id = ?", (senha_hash, uid))


# ---------- Especialidades e trava de relatórios ----------
def listar_especialidades():
    return _linhas(conexao().execute(
        "SELECT id, nome, ativa FROM especialidades ORDER BY ativa DESC, nome COLLATE NOCASE"))


def obter_especialidade(eid):
    return _uma(conexao().execute("SELECT id, nome, ativa FROM especialidades WHERE id = ?", (eid,)))


def criar_especialidade(nome):
    conn = conexao()
    with conn:
        conn.execute("INSERT INTO especialidades (nome) VALUES (?)", (nome,))


def definir_especialidade_ativa(eid, ativa):
    conn = conexao()
    with conn:
        conn.execute("UPDATE especialidades SET ativa = ? WHERE id = ?", (1 if ativa else 0, eid))


def obter_regras():
    """Retorna {id_da_especialidade_do_autor: {restrito, admin_le, leitores}}."""
    c = conexao()
    regras = {}
    for r in c.execute("SELECT especialidade_id, restrito, admin_le FROM regras_relatorio"):
        regras[r["especialidade_id"]] = {
            "restrito": bool(r["restrito"]), "admin_le": bool(r["admin_le"]), "leitores": set()}
    for r in c.execute("SELECT especialidade_id, leitora_id FROM regras_relatorio_leitores"):
        regra = regras.setdefault(
            r["especialidade_id"], {"restrito": False, "admin_le": False, "leitores": set()})
        regra["leitores"].add(r["leitora_id"])
    return regras


def salvar_regra(eid, restrito, admin_le, leitores):
    conn = conexao()
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO regras_relatorio (especialidade_id, restrito, admin_le) "
            "VALUES (?, ?, ?)", (eid, 1 if restrito else 0, 1 if admin_le else 0))
        conn.execute("DELETE FROM regras_relatorio_leitores WHERE especialidade_id = ?", (eid,))
        for leitora in set(leitores):
            if leitora != eid:
                conn.execute(
                    "INSERT INTO regras_relatorio_leitores (especialidade_id, leitora_id) "
                    "VALUES (?, ?)", (eid, leitora))


# ---------- Registro de acessos e bloqueio de login ----------
def registrar_acesso(usuario, evento, detalhe=None):
    conn = conexao()
    with conn:
        conn.execute(
            "INSERT INTO registro_acessos (quando, usuario, evento, detalhe) "
            "VALUES (datetime('now','localtime'), ?, ?, ?)", (usuario, evento, detalhe))


def listar_acessos(limite=200):
    return _linhas(conexao().execute(
        "SELECT quando, usuario, evento, detalhe FROM registro_acessos "
        "ORDER BY id DESC LIMIT ?", (limite,)))


def obter_tentativa(chave):
    return _uma(conexao().execute(
        "SELECT chave, falhas, bloqueado_ate FROM tentativas_login WHERE chave = ?", (chave,)))


def gravar_tentativa(chave, falhas, bloqueado_ate):
    conn = conexao()
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO tentativas_login (chave, falhas, bloqueado_ate) VALUES (?, ?, ?)",
            (chave, falhas, bloqueado_ate))


def limpar_tentativa(chave):
    conn = conexao()
    with conn:
        conn.execute("DELETE FROM tentativas_login WHERE chave = ?", (chave,))


# ---------- Pacientes ----------
def contar_pacientes():
    return conexao().execute("SELECT COUNT(*) FROM pacientes").fetchone()[0]


def listar_pacientes():
    return _linhas(conexao().execute(
        "SELECT id, nome, idade, servico FROM pacientes ORDER BY nome COLLATE NOCASE, id"))


def inserir_paciente(nome, idade, servico):
    conn = conexao()
    with conn:
        conn.execute("INSERT INTO pacientes (nome, idade, servico) VALUES (?, ?, ?)",
                     (nome, idade, servico))


def obter_paciente(pid):
    return _uma(conexao().execute(
        "SELECT id, nome, idade, servico FROM pacientes WHERE id = ?", (pid,)))


def paciente_existe(pid):
    return obter_paciente(pid) is not None


# ---------- Agenda ----------
def listar_agenda(a_partir_de):
    return _linhas(conexao().execute(
        "SELECT a.id, a.data, a.hora, a.tipo, a.status, p.nome, "
        "u.nome AS profissional_nome, e.nome AS profissional_especialidade "
        "FROM agendamentos a JOIN pacientes p ON p.id = a.paciente_id "
        "LEFT JOIN usuarios u ON u.id = a.profissional_id "
        "LEFT JOIN especialidades e ON e.id = u.especialidade_id "
        "WHERE a.data >= ? ORDER BY a.data, a.hora", (a_partir_de,)))


def ha_conflito(pid, data, hora):
    n = conexao().execute(
        "SELECT COUNT(*) FROM agendamentos "
        "WHERE paciente_id = ? AND data = ? AND hora = ? AND status != 'cancelado'",
        (pid, data, hora)).fetchone()[0]
    return n > 0


def ha_conflito_profissional(prof_id, data, hora):
    n = conexao().execute(
        "SELECT COUNT(*) FROM agendamentos "
        "WHERE profissional_id = ? AND data = ? AND hora = ? AND status != 'cancelado'",
        (prof_id, data, hora)).fetchone()[0]
    return n > 0


def criar_agendamento(pid, data, hora, tipo, profissional_id=None):
    conn = conexao()
    with conn:
        conn.execute(
            "INSERT INTO agendamentos (paciente_id, data, hora, tipo, profissional_id) "
            "VALUES (?, ?, ?, ?, ?)", (pid, data, hora, tipo, profissional_id))


def obter_agendamento(aid):
    return _uma(conexao().execute(
        "SELECT id, paciente_id, data, tipo, status FROM agendamentos WHERE id = ?", (aid,)))


def mudar_status(aid, status):
    """Só muda atendimentos que ainda estão 'agendado'. Retorna quantos foram alterados."""
    conn = conexao()
    with conn:
        cur = conn.execute(
            "UPDATE agendamentos SET status = ? WHERE id = ? AND status = 'agendado'", (status, aid))
    return cur.rowcount


# ---------- Relatórios de sessão ----------
def listar_relatorios(pid):
    return _linhas(conexao().execute(
        "SELECT r.id, r.data, r.tipo, r.objetivos, r.desempenho, r.observacoes, "
        "r.autor_id, r.autor_especialidade_id, u.nome AS autor_nome, "
        "e.nome AS autor_especialidade "
        "FROM relatorios r LEFT JOIN usuarios u ON u.id = r.autor_id "
        "LEFT JOIN especialidades e ON e.id = r.autor_especialidade_id "
        "WHERE r.paciente_id = ? ORDER BY r.data DESC, r.id DESC", (pid,)))


def criar_relatorio(pid, aid, data, tipo, objetivos, desempenho, observacoes,
                    autor_id=None, autor_especialidade_id=None):
    """Grava o relatório e, se veio de um agendamento, marca-o como realizado.
    As duas operações acontecem juntas: ou as duas valem, ou nenhuma.
    A especialidade do autor fica gravada no relatório (a trava segue o relatório,
    mesmo que o profissional mude de especialidade depois)."""
    conn = conexao()
    with conn:
        conn.execute(
            "INSERT INTO relatorios (paciente_id, agendamento_id, data, tipo, objetivos, "
            "desempenho, observacoes, autor_id, autor_especialidade_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (pid, aid, data, tipo, objetivos, desempenho, observacoes,
             autor_id, autor_especialidade_id))
        if aid:
            conn.execute(
                "UPDATE agendamentos SET status = 'realizado' WHERE id = ? AND status = 'agendado'",
                (aid,))
