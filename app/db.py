"""Banco de dados SQLite local (substitui o D1 da Cloudflare).

A versão do esquema fica gravada no próprio banco (PRAGMA user_version).
Ao abrir um banco antigo que já tem dados, o programa faz uma CÓPIA dele
(pasta "backups") antes de migrar para a versão nova.
"""
import logging
import sqlite3
from datetime import datetime
from pathlib import Path

from flask import current_app, g

from . import auditoria, cadastro
from .calendario import minutos

VERSAO_ESQUEMA = 15
log = logging.getLogger("espacoluz.db")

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

# Versão 2 -> 3: duração dos atendimentos, arquivar pacientes e data de edição dos relatórios.
MIGRACAO_2_PARA_3 = """
ALTER TABLE agendamentos ADD COLUMN duracao_min INTEGER NOT NULL DEFAULT 60;
ALTER TABLE pacientes ADD COLUMN ativo INTEGER NOT NULL DEFAULT 1;
ALTER TABLE relatorios ADD COLUMN editado_em TEXT;
"""

# Versão 3 -> 4: dias e horários de atendimento dos profissionais.
MIGRACAO_3_PARA_4 = """
CREATE TABLE disponibilidade (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario_id INTEGER NOT NULL REFERENCES usuarios(id),
    dia_semana INTEGER NOT NULL CHECK (dia_semana BETWEEN 0 AND 6),
    inicio TEXT NOT NULL,
    fim TEXT NOT NULL
);
CREATE INDEX idx_disponibilidade_usuario ON disponibilidade(usuario_id, dia_semana, inicio);
"""

# Versão 4 -> 5: cadastro completo do paciente, responsáveis, convênios e termo de consentimento.
# Os pacientes que já existem são mantidos como estão (nada é apagado nem juntado): só ganham colunas novas
# em branco e a "chave do nome" usada para achar duplicatas. A idade antiga continua guardada.
MIGRACAO_4_PARA_5 = """
CREATE TABLE convenios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL,
    nome_chave TEXT NOT NULL UNIQUE,
    ativo INTEGER NOT NULL DEFAULT 1,
    criado TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE configuracoes (
    chave TEXT PRIMARY KEY,
    valor TEXT NOT NULL,
    atualizado TEXT
);
ALTER TABLE pacientes ADD COLUMN nome_chave TEXT;
ALTER TABLE pacientes ADD COLUMN data_nascimento TEXT;
ALTER TABLE pacientes ADD COLUMN cpf TEXT;
ALTER TABLE pacientes ADD COLUMN rg TEXT;
ALTER TABLE pacientes ADD COLUMN cid TEXT;
ALTER TABLE pacientes ADD COLUMN telefone TEXT;
ALTER TABLE pacientes ADD COLUMN cep TEXT;
ALTER TABLE pacientes ADD COLUMN logradouro TEXT;
ALTER TABLE pacientes ADD COLUMN numero TEXT;
ALTER TABLE pacientes ADD COLUMN complemento TEXT;
ALTER TABLE pacientes ADD COLUMN bairro TEXT;
ALTER TABLE pacientes ADD COLUMN cidade TEXT;
ALTER TABLE pacientes ADD COLUMN uf TEXT;
ALTER TABLE pacientes ADD COLUMN escola TEXT;
ALTER TABLE pacientes ADD COLUMN serie TEXT;
ALTER TABLE pacientes ADD COLUMN emerg_nome TEXT;
ALTER TABLE pacientes ADD COLUMN emerg_telefone TEXT;
ALTER TABLE pacientes ADD COLUMN forma_pagamento TEXT NOT NULL DEFAULT 'particular'
    CHECK (forma_pagamento IN ('particular', 'convenio'));
ALTER TABLE pacientes ADD COLUMN convenio_id INTEGER REFERENCES convenios(id);
ALTER TABLE pacientes ADD COLUMN carteirinha TEXT;
ALTER TABLE pacientes ADD COLUMN obs_adm TEXT;
ALTER TABLE pacientes ADD COLUMN termo_data TEXT;
ALTER TABLE pacientes ADD COLUMN termo_versao INTEGER;
ALTER TABLE pacientes ADD COLUMN atualizado_em TEXT;
UPDATE pacientes SET nome_chave = chave_nome(nome);
CREATE INDEX idx_pacientes_nome_chave ON pacientes(nome_chave);
-- Trava de duplicidade no próprio banco: mesmo nome + mesma data de nascimento, ou o mesmo CPF.
CREATE UNIQUE INDEX ux_pacientes_nome_nascimento ON pacientes(nome_chave, data_nascimento)
    WHERE data_nascimento IS NOT NULL;
CREATE UNIQUE INDEX ux_pacientes_cpf ON pacientes(cpf) WHERE cpf IS NOT NULL;
CREATE TABLE responsaveis (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    paciente_id INTEGER NOT NULL REFERENCES pacientes(id),
    nome TEXT NOT NULL,
    cpf TEXT,
    parentesco TEXT,
    telefone TEXT,
    email TEXT,
    financeiro INTEGER NOT NULL DEFAULT 0,
    criado TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_responsaveis_paciente ON responsaveis(paciente_id, id);
"""

# Versão 5 -> 6 (passo 8): permissão de acesso ao financeiro e registro de acessos protegido.
# - usuarios.acesso_financeiro: liberado pelo administrador; só tem efeito para o perfil profissional.
# - registro_acessos ganha o paciente (para "quem viu este paciente"), o selo encadeado de cada evento e
#   gatilhos que fazem o banco recusar qualquer UPDATE ou DELETE. Os eventos antigos ficam como estão (sem selo).
MIGRACAO_5_PARA_6 = """
ALTER TABLE usuarios ADD COLUMN acesso_financeiro INTEGER NOT NULL DEFAULT 0;
ALTER TABLE registro_acessos ADD COLUMN paciente_id INTEGER;
ALTER TABLE registro_acessos ADD COLUMN hash_anterior TEXT;
ALTER TABLE registro_acessos ADD COLUMN hash TEXT;
UPDATE registro_acessos SET paciente_id = CAST(substr(detalhe, 10) AS INTEGER)
    WHERE detalhe GLOB 'paciente [0-9]*';
CREATE INDEX idx_acessos_paciente ON registro_acessos(paciente_id, id);
CREATE INDEX idx_acessos_usuario ON registro_acessos(usuario, id);
CREATE INDEX idx_acessos_evento ON registro_acessos(evento, id);
CREATE TRIGGER registro_acessos_nao_altera BEFORE UPDATE ON registro_acessos
BEGIN SELECT RAISE(ABORT, 'O registro de acessos não pode ser alterado.'); END;
CREATE TRIGGER registro_acessos_nao_apaga BEFORE DELETE ON registro_acessos
BEGIN SELECT RAISE(ABORT, 'O registro de acessos não pode ser apagado.'); END;
"""

# Versão 6 -> 7 (passo 9): confirmação de presença e reagendamento com histórico.
# - agendamentos.confirmado_*: quando, quem registrou (login), com quem falou e por qual meio.
#   A confirmação é independente da situação (agendado/realizado/faltou/cancelado).
# - reagendamentos: uma linha por remarcação (de onde -> para onde, motivo, quem). Só cresce: o banco recusa
#   UPDATE e DELETE, como no registro de acessos.
MIGRACAO_6_PARA_7 = """
ALTER TABLE agendamentos ADD COLUMN confirmado_em TEXT;
ALTER TABLE agendamentos ADD COLUMN confirmado_por TEXT;
ALTER TABLE agendamentos ADD COLUMN confirmado_com TEXT;
ALTER TABLE agendamentos ADD COLUMN confirmado_meio TEXT;
CREATE TABLE reagendamentos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agendamento_id INTEGER NOT NULL REFERENCES agendamentos(id),
    de_data TEXT NOT NULL,
    de_hora TEXT NOT NULL,
    de_duracao INTEGER NOT NULL,
    de_profissional_id INTEGER REFERENCES usuarios(id),
    para_data TEXT NOT NULL,
    para_hora TEXT NOT NULL,
    para_duracao INTEGER NOT NULL,
    para_profissional_id INTEGER REFERENCES usuarios(id),
    motivo TEXT NOT NULL,
    por_usuario TEXT NOT NULL,
    quando TEXT NOT NULL
);
CREATE INDEX idx_reagendamentos_agendamento ON reagendamentos(agendamento_id, id);
CREATE INDEX idx_agendamentos_confirmacao ON agendamentos(data, status, confirmado_em);
CREATE TRIGGER reagendamentos_nao_altera BEFORE UPDATE ON reagendamentos
BEGIN SELECT RAISE(ABORT, 'O histórico de reagendamentos não pode ser alterado.'); END;
CREATE TRIGGER reagendamentos_nao_apaga BEFORE DELETE ON reagendamentos
BEGIN SELECT RAISE(ABORT, 'O histórico de reagendamentos não pode ser apagado.'); END;
"""

# Versão 7 -> 8 (passo 10): a "evolução" (antigo relatório de sessão) ganha o campo de orientação à família.
# A tabela continua se chamando "relatorios" por dentro: nada é copiado nem renomeado, os registros ficam como estão.
MIGRACAO_7_PARA_8 = """
ALTER TABLE relatorios ADD COLUMN orientacao_familia TEXT;
CREATE INDEX idx_relatorios_agendamento ON relatorios(agendamento_id);
"""

# Versão 8 -> 9 (passo 12): cobranças, pagamentos (totais ou parciais) e recibos.
# - Dinheiro em centavos (inteiro). Uma cobrança pode ter vários pagamentos; o saldo é calculado, não gravado.
# - O banco recusa apagar cobranças e pagamentos, mudar valor/vencimento/paciente de uma cobrança e mudar valor, forma
#   ou data de um pagamento. Só se pode CANCELAR uma cobrança e ESTORNAR um pagamento (ficam marcados, com motivo e quem
#   fez); para corrigir um valor, cancela-se e lança-se de novo.
MIGRACAO_8_PARA_9 = """
CREATE TABLE cobrancas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    paciente_id INTEGER NOT NULL REFERENCES pacientes(id),
    agendamento_id INTEGER REFERENCES agendamentos(id),
    descricao TEXT NOT NULL,
    valor_centavos INTEGER NOT NULL CHECK (valor_centavos > 0),
    vencimento TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ativa' CHECK (status IN ('ativa', 'cancelada')),
    criado_em TEXT NOT NULL,
    criado_por TEXT NOT NULL,
    cancelada_em TEXT,
    cancelada_por TEXT,
    motivo_cancelamento TEXT
);
CREATE INDEX idx_cobrancas_paciente ON cobrancas(paciente_id, vencimento);
CREATE INDEX idx_cobrancas_agendamento ON cobrancas(agendamento_id);
CREATE INDEX idx_cobrancas_vencimento ON cobrancas(status, vencimento);
CREATE TABLE pagamentos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cobranca_id INTEGER NOT NULL REFERENCES cobrancas(id),
    valor_centavos INTEGER NOT NULL CHECK (valor_centavos > 0),
    forma TEXT NOT NULL,
    pago_em TEXT NOT NULL,
    recebido_por TEXT NOT NULL,
    criado_em TEXT NOT NULL,
    estornado_em TEXT,
    estornado_por TEXT,
    motivo_estorno TEXT
);
CREATE INDEX idx_pagamentos_cobranca ON pagamentos(cobranca_id);
CREATE INDEX idx_pagamentos_data ON pagamentos(pago_em);
CREATE TRIGGER cobrancas_nao_apaga BEFORE DELETE ON cobrancas
BEGIN SELECT RAISE(ABORT, 'Cobranças não podem ser apagadas: cancele a cobrança.'); END;
CREATE TRIGGER pagamentos_nao_apaga BEFORE DELETE ON pagamentos
BEGIN SELECT RAISE(ABORT, 'Pagamentos não podem ser apagados: estorne o pagamento.'); END;
CREATE TRIGGER cobrancas_so_cancela BEFORE UPDATE ON cobrancas
WHEN NEW.paciente_id IS NOT OLD.paciente_id OR NEW.agendamento_id IS NOT OLD.agendamento_id
  OR NEW.descricao IS NOT OLD.descricao OR NEW.valor_centavos IS NOT OLD.valor_centavos
  OR NEW.vencimento IS NOT OLD.vencimento OR NEW.criado_em IS NOT OLD.criado_em OR NEW.criado_por IS NOT OLD.criado_por
  OR OLD.status = 'cancelada'
BEGIN SELECT RAISE(ABORT, 'Uma cobrança só pode ser cancelada: valor e vencimento não mudam.'); END;
CREATE TRIGGER pagamentos_so_estorna BEFORE UPDATE ON pagamentos
WHEN NEW.cobranca_id IS NOT OLD.cobranca_id OR NEW.valor_centavos IS NOT OLD.valor_centavos
  OR NEW.forma IS NOT OLD.forma OR NEW.pago_em IS NOT OLD.pago_em OR NEW.recebido_por IS NOT OLD.recebido_por
  OR NEW.criado_em IS NOT OLD.criado_em OR OLD.estornado_em IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'Um pagamento só pode ser estornado: valor, forma e data não mudam.'); END;
"""

# Versão 9 -> 10 (passo 11): relatórios enviados como arquivo (PDF, Word, JPG, PNG), guardados DENTRO do banco.
# - Guardar no banco faz o arquivo entrar sozinho no backup criptografado e na restauração.
# - O banco recusa apagar documentos e mudar título, tipo, data, formato ou conteúdo. O único ajuste permitido é
#   REMOVER (marca quem e quando; o arquivo continua guardado, só deixa de aparecer na ficha).
# - O autor e a especialidade dele ficam gravados no documento: a trava de relatórios segue o documento.
MIGRACAO_9_PARA_10 = """
CREATE TABLE documentos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    paciente_id INTEGER NOT NULL REFERENCES pacientes(id),
    titulo TEXT NOT NULL,
    tipo TEXT NOT NULL,
    data TEXT NOT NULL,
    formato TEXT NOT NULL CHECK (formato IN ('pdf', 'docx', 'jpg', 'png')),
    tamanho INTEGER NOT NULL CHECK (tamanho > 0),
    sha256 TEXT NOT NULL,
    conteudo BLOB NOT NULL,
    autor_id INTEGER REFERENCES usuarios(id),
    autor_especialidade_id INTEGER REFERENCES especialidades(id),
    enviado_em TEXT NOT NULL,
    removido_em TEXT,
    removido_por TEXT
);
CREATE INDEX idx_documentos_paciente ON documentos(paciente_id, data);
CREATE TRIGGER documentos_nao_apaga BEFORE DELETE ON documentos
BEGIN SELECT RAISE(ABORT, 'Documentos não podem ser apagados: remova o documento da ficha.'); END;
CREATE TRIGGER documentos_so_remove BEFORE UPDATE ON documentos
WHEN NEW.paciente_id IS NOT OLD.paciente_id OR NEW.titulo IS NOT OLD.titulo OR NEW.tipo IS NOT OLD.tipo
  OR NEW.data IS NOT OLD.data OR NEW.formato IS NOT OLD.formato OR NEW.tamanho IS NOT OLD.tamanho
  OR NEW.sha256 IS NOT OLD.sha256 OR NEW.conteudo IS NOT OLD.conteudo OR NEW.autor_id IS NOT OLD.autor_id
  OR NEW.autor_especialidade_id IS NOT OLD.autor_especialidade_id OR NEW.enviado_em IS NOT OLD.enviado_em
  OR OLD.removido_em IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'Um documento só pode ser removido: título, data e conteúdo não mudam.'); END;
"""

# Versão 10 -> 11 (passo 13): banco de termos (responsabilidades, uso de imagem, avaliação...), além do termo de
# consentimento LGPD, que continua como estava (texto e versão nas configurações, data assinada no cadastro).
# - Cada modelo tem versões numeradas. O banco recusa apagar modelos e recusa alterar ou apagar uma versão: mudar o
#   texto cria a versão seguinte, e as anteriores ficam guardadas. Do modelo só mudam o nome e se está ativo.
MIGRACAO_10_PARA_11 = """
CREATE TABLE termos_modelos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL,
    nome_chave TEXT NOT NULL UNIQUE,
    ativo INTEGER NOT NULL DEFAULT 1,
    criado_em TEXT NOT NULL,
    criado_por TEXT NOT NULL
);
CREATE TABLE termos_versoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    modelo_id INTEGER NOT NULL REFERENCES termos_modelos(id),
    versao INTEGER NOT NULL CHECK (versao >= 1),
    texto TEXT NOT NULL,
    criado_em TEXT NOT NULL,
    criado_por TEXT NOT NULL,
    UNIQUE (modelo_id, versao)
);
CREATE TRIGGER termos_modelos_nao_apaga BEFORE DELETE ON termos_modelos
BEGIN SELECT RAISE(ABORT, 'Modelos de termo não podem ser apagados: desative o modelo.'); END;
CREATE TRIGGER termos_versoes_nao_altera BEFORE UPDATE ON termos_versoes
BEGIN SELECT RAISE(ABORT, 'Uma versão de termo não pode ser alterada: salve o texto novo como outra versão.'); END;
CREATE TRIGGER termos_versoes_nao_apaga BEFORE DELETE ON termos_versoes
BEGIN SELECT RAISE(ABORT, 'Versões de termo não podem ser apagadas.'); END;
"""

# Versão 11 -> 12 (passo 15, Lote B): histórico de edição das evoluções.
# - Toda vez que o conteúdo de uma evolução muda, o PRÓPRIO BANCO guarda a versão anterior em relatorios_versoes
#   (gatilho relatorios_guarda_versao). Assim o histórico existe mesmo que algum trecho do programa esqueça de gravá-lo.
# - O banco recusa apagar evoluções, recusa mudar de quem é a evolução (paciente, atendimento, autor, especialidade,
#   data de criação) e recusa alterar ou apagar uma versão guardada.
# - As evoluções que já existem ficam como estão. As que já tinham sido editadas antes desta versão não têm o texto
#   anterior (ele não era guardado): a tela avisa isso.
# - relatorios.editado_por: quem fez a última edição (hoje é sempre o autor; fica gravado para não depender disso).
MIGRACAO_11_PARA_12 = """
ALTER TABLE relatorios ADD COLUMN editado_por INTEGER REFERENCES usuarios(id);
CREATE TABLE relatorios_versoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    relatorio_id INTEGER NOT NULL REFERENCES relatorios(id),
    versao INTEGER NOT NULL CHECK (versao >= 1),
    data TEXT NOT NULL,
    tipo TEXT NOT NULL,
    objetivos TEXT NOT NULL,
    desempenho TEXT NOT NULL,
    observacoes TEXT,
    orientacao_familia TEXT,
    escrita_em TEXT,
    escrita_por INTEGER REFERENCES usuarios(id),
    substituida_em TEXT NOT NULL,
    substituida_por INTEGER REFERENCES usuarios(id),
    UNIQUE (relatorio_id, versao)
);
CREATE TRIGGER relatorios_nao_apaga BEFORE DELETE ON relatorios
BEGIN SELECT RAISE(ABORT, 'Evoluções não podem ser apagadas.'); END;
CREATE TRIGGER relatorios_dono_fixo BEFORE UPDATE ON relatorios
WHEN NEW.paciente_id IS NOT OLD.paciente_id OR NEW.agendamento_id IS NOT OLD.agendamento_id
  OR NEW.autor_id IS NOT OLD.autor_id OR NEW.autor_especialidade_id IS NOT OLD.autor_especialidade_id
  OR NEW.criado IS NOT OLD.criado
BEGIN SELECT RAISE(ABORT, 'O paciente, o atendimento e o autor de uma evolução não mudam.'); END;
CREATE TRIGGER relatorios_guarda_versao AFTER UPDATE ON relatorios
WHEN NEW.data IS NOT OLD.data OR NEW.tipo IS NOT OLD.tipo OR NEW.objetivos IS NOT OLD.objetivos
  OR NEW.desempenho IS NOT OLD.desempenho OR NEW.observacoes IS NOT OLD.observacoes
  OR NEW.orientacao_familia IS NOT OLD.orientacao_familia
BEGIN
  INSERT INTO relatorios_versoes (relatorio_id, versao, data, tipo, objetivos, desempenho, observacoes,
      orientacao_familia, escrita_em, escrita_por, substituida_em, substituida_por)
  VALUES (OLD.id, (SELECT COALESCE(MAX(versao), 0) + 1 FROM relatorios_versoes WHERE relatorio_id = OLD.id),
      OLD.data, OLD.tipo, OLD.objetivos, OLD.desempenho, OLD.observacoes, OLD.orientacao_familia,
      COALESCE(OLD.editado_em, datetime(OLD.criado, 'localtime')), COALESCE(OLD.editado_por, OLD.autor_id),
      COALESCE(NEW.editado_em, datetime('now', 'localtime')), NEW.editado_por);
END;
CREATE TRIGGER relatorios_versoes_nao_altera BEFORE UPDATE ON relatorios_versoes
BEGIN SELECT RAISE(ABORT, 'O histórico de uma evolução não pode ser alterado.'); END;
CREATE TRIGGER relatorios_versoes_nao_apaga BEFORE DELETE ON relatorios_versoes
BEGIN SELECT RAISE(ABORT, 'O histórico de uma evolução não pode ser apagado.'); END;
"""

# Versão 12 -> 13 (passo 17): registro de treino de habilidade (ABA).
# - habilidades: catálogo criado pelo administrador (nome, critério padrão, tentativas por sessão de 1 a 5).
#   Não se apaga: desativa-se.
# - registros_habilidade: o "programa" de um paciente (habilidade, objetivo, critério de domínio, passos 1 a 5 com o
#   próprio critério, observações). Autor e especialidade ficam gravados: a trava de relatórios vale para ele.
#   As tentativas são copiadas da habilidade na criação e não mudam (o gráfico continua comparável).
# - registros_sessoes: o resultado de cada sessão (acertos de 0 até as tentativas), ligado ou não a um atendimento.
# - Nada se apaga. Toda edição de um registro ou de uma sessão guarda a versão anterior (gatilhos do próprio banco).
#   O banco também recusa mudar de quem é o registro/sessão e recusa acertos acima das tentativas.
MIGRACAO_12_PARA_13 = """
CREATE TABLE habilidades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL,
    nome_chave TEXT NOT NULL UNIQUE,
    criterio TEXT NOT NULL CHECK (criterio IN ('duracao', 'frequencia')),
    tentativas INTEGER NOT NULL CHECK (tentativas BETWEEN 1 AND 5),
    ativo INTEGER NOT NULL DEFAULT 1,
    criado_em TEXT NOT NULL,
    criado_por TEXT NOT NULL
);
CREATE TRIGGER habilidades_nao_apaga BEFORE DELETE ON habilidades
BEGIN SELECT RAISE(ABORT, 'Habilidades não podem ser apagadas: desative a habilidade.'); END;

CREATE TABLE registros_habilidade (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    paciente_id INTEGER NOT NULL REFERENCES pacientes(id),
    habilidade_id INTEGER NOT NULL REFERENCES habilidades(id),
    tentativas INTEGER NOT NULL CHECK (tentativas BETWEEN 1 AND 5),
    objetivo TEXT NOT NULL,
    criterio TEXT NOT NULL CHECK (criterio IN ('duracao', 'frequencia')),
    dominio_pct INTEGER NOT NULL DEFAULT 90 CHECK (dominio_pct BETWEEN 1 AND 100),
    dominio_sessoes INTEGER NOT NULL DEFAULT 3 CHECK (dominio_sessoes BETWEEN 1 AND 10),
    passo1_criterio TEXT CHECK (passo1_criterio IN ('duracao', 'frequencia')), passo1_descricao TEXT,
    passo2_criterio TEXT CHECK (passo2_criterio IN ('duracao', 'frequencia')), passo2_descricao TEXT,
    passo3_criterio TEXT CHECK (passo3_criterio IN ('duracao', 'frequencia')), passo3_descricao TEXT,
    passo4_criterio TEXT CHECK (passo4_criterio IN ('duracao', 'frequencia')), passo4_descricao TEXT,
    passo5_criterio TEXT CHECK (passo5_criterio IN ('duracao', 'frequencia')), passo5_descricao TEXT,
    observacoes TEXT,
    autor_id INTEGER REFERENCES usuarios(id),
    autor_especialidade_id INTEGER REFERENCES especialidades(id),
    criado_em TEXT NOT NULL,
    editado_em TEXT,
    editado_por INTEGER REFERENCES usuarios(id),
    encerrado_em TEXT,
    encerrado_por INTEGER REFERENCES usuarios(id)
);
CREATE INDEX idx_registros_habilidade_paciente ON registros_habilidade(paciente_id, id);
CREATE TABLE registros_habilidade_versoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    registro_id INTEGER NOT NULL REFERENCES registros_habilidade(id),
    versao INTEGER NOT NULL CHECK (versao >= 1),
    objetivo TEXT NOT NULL,
    criterio TEXT NOT NULL,
    dominio_pct INTEGER NOT NULL,
    dominio_sessoes INTEGER NOT NULL,
    passo1_criterio TEXT, passo1_descricao TEXT, passo2_criterio TEXT, passo2_descricao TEXT,
    passo3_criterio TEXT, passo3_descricao TEXT, passo4_criterio TEXT, passo4_descricao TEXT,
    passo5_criterio TEXT, passo5_descricao TEXT,
    observacoes TEXT,
    escrita_em TEXT,
    escrita_por INTEGER REFERENCES usuarios(id),
    substituida_em TEXT NOT NULL,
    substituida_por INTEGER REFERENCES usuarios(id),
    UNIQUE (registro_id, versao)
);
CREATE TRIGGER registros_habilidade_nao_apaga BEFORE DELETE ON registros_habilidade
BEGIN SELECT RAISE(ABORT, 'Registros de habilidade não podem ser apagados: encerre o registro.'); END;
CREATE TRIGGER registros_habilidade_dono_fixo BEFORE UPDATE ON registros_habilidade
WHEN NEW.paciente_id IS NOT OLD.paciente_id OR NEW.habilidade_id IS NOT OLD.habilidade_id
  OR NEW.tentativas IS NOT OLD.tentativas OR NEW.autor_id IS NOT OLD.autor_id
  OR NEW.autor_especialidade_id IS NOT OLD.autor_especialidade_id OR NEW.criado_em IS NOT OLD.criado_em
BEGIN SELECT RAISE(ABORT, 'O paciente, a habilidade, as tentativas e o autor de um registro não mudam.'); END;
CREATE TRIGGER registros_habilidade_guarda_versao AFTER UPDATE ON registros_habilidade
WHEN NEW.objetivo IS NOT OLD.objetivo OR NEW.criterio IS NOT OLD.criterio OR NEW.dominio_pct IS NOT OLD.dominio_pct
  OR NEW.dominio_sessoes IS NOT OLD.dominio_sessoes OR NEW.observacoes IS NOT OLD.observacoes
  OR NEW.passo1_criterio IS NOT OLD.passo1_criterio OR NEW.passo1_descricao IS NOT OLD.passo1_descricao
  OR NEW.passo2_criterio IS NOT OLD.passo2_criterio OR NEW.passo2_descricao IS NOT OLD.passo2_descricao
  OR NEW.passo3_criterio IS NOT OLD.passo3_criterio OR NEW.passo3_descricao IS NOT OLD.passo3_descricao
  OR NEW.passo4_criterio IS NOT OLD.passo4_criterio OR NEW.passo4_descricao IS NOT OLD.passo4_descricao
  OR NEW.passo5_criterio IS NOT OLD.passo5_criterio OR NEW.passo5_descricao IS NOT OLD.passo5_descricao
BEGIN
  INSERT INTO registros_habilidade_versoes (registro_id, versao, objetivo, criterio, dominio_pct, dominio_sessoes,
      passo1_criterio, passo1_descricao, passo2_criterio, passo2_descricao, passo3_criterio, passo3_descricao,
      passo4_criterio, passo4_descricao, passo5_criterio, passo5_descricao, observacoes,
      escrita_em, escrita_por, substituida_em, substituida_por)
  VALUES (OLD.id, (SELECT COALESCE(MAX(versao), 0) + 1 FROM registros_habilidade_versoes WHERE registro_id = OLD.id),
      OLD.objetivo, OLD.criterio, OLD.dominio_pct, OLD.dominio_sessoes,
      OLD.passo1_criterio, OLD.passo1_descricao, OLD.passo2_criterio, OLD.passo2_descricao,
      OLD.passo3_criterio, OLD.passo3_descricao, OLD.passo4_criterio, OLD.passo4_descricao,
      OLD.passo5_criterio, OLD.passo5_descricao, OLD.observacoes,
      COALESCE(OLD.editado_em, OLD.criado_em), COALESCE(OLD.editado_por, OLD.autor_id),
      COALESCE(NEW.editado_em, datetime('now', 'localtime')), NEW.editado_por);
END;
CREATE TRIGGER registros_habilidade_versoes_nao_altera BEFORE UPDATE ON registros_habilidade_versoes
BEGIN SELECT RAISE(ABORT, 'O histórico de um registro de habilidade não pode ser alterado.'); END;
CREATE TRIGGER registros_habilidade_versoes_nao_apaga BEFORE DELETE ON registros_habilidade_versoes
BEGIN SELECT RAISE(ABORT, 'O histórico de um registro de habilidade não pode ser apagado.'); END;

CREATE TABLE registros_sessoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    registro_id INTEGER NOT NULL REFERENCES registros_habilidade(id),
    agendamento_id INTEGER REFERENCES agendamentos(id),
    data TEXT NOT NULL,
    linha_de_base INTEGER NOT NULL DEFAULT 0 CHECK (linha_de_base IN (0, 1)),
    passo INTEGER CHECK (passo BETWEEN 1 AND 5),
    acertos INTEGER NOT NULL CHECK (acertos BETWEEN 0 AND 5),
    observacao TEXT,
    autor_id INTEGER REFERENCES usuarios(id),
    criado_em TEXT NOT NULL,
    editado_em TEXT,
    editado_por INTEGER REFERENCES usuarios(id)
);
CREATE INDEX idx_registros_sessoes_registro ON registros_sessoes(registro_id, data, id);
CREATE INDEX idx_registros_sessoes_agendamento ON registros_sessoes(agendamento_id);
-- Um atendimento recebe no máximo uma sessão de cada registro.
CREATE UNIQUE INDEX ux_registros_sessoes_atendimento ON registros_sessoes(registro_id, agendamento_id)
    WHERE agendamento_id IS NOT NULL;
CREATE TABLE registros_sessoes_versoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sessao_id INTEGER NOT NULL REFERENCES registros_sessoes(id),
    versao INTEGER NOT NULL CHECK (versao >= 1),
    data TEXT NOT NULL,
    linha_de_base INTEGER NOT NULL,
    passo INTEGER,
    acertos INTEGER NOT NULL,
    observacao TEXT,
    escrita_em TEXT,
    escrita_por INTEGER REFERENCES usuarios(id),
    substituida_em TEXT NOT NULL,
    substituida_por INTEGER REFERENCES usuarios(id),
    UNIQUE (sessao_id, versao)
);
CREATE TRIGGER registros_sessoes_limite_insere BEFORE INSERT ON registros_sessoes
WHEN NEW.acertos > (SELECT tentativas FROM registros_habilidade WHERE id = NEW.registro_id)
BEGIN SELECT RAISE(ABORT, 'Os acertos não podem passar do número de tentativas do registro.'); END;
CREATE TRIGGER registros_sessoes_limite_altera BEFORE UPDATE ON registros_sessoes
WHEN NEW.acertos > (SELECT tentativas FROM registros_habilidade WHERE id = NEW.registro_id)
BEGIN SELECT RAISE(ABORT, 'Os acertos não podem passar do número de tentativas do registro.'); END;
CREATE TRIGGER registros_sessoes_nao_apaga BEFORE DELETE ON registros_sessoes
BEGIN SELECT RAISE(ABORT, 'Sessões de um registro de habilidade não podem ser apagadas.'); END;
CREATE TRIGGER registros_sessoes_dono_fixo BEFORE UPDATE ON registros_sessoes
WHEN NEW.registro_id IS NOT OLD.registro_id OR NEW.agendamento_id IS NOT OLD.agendamento_id
  OR NEW.autor_id IS NOT OLD.autor_id OR NEW.criado_em IS NOT OLD.criado_em
BEGIN SELECT RAISE(ABORT, 'O registro, o atendimento e o autor de uma sessão não mudam.'); END;
CREATE TRIGGER registros_sessoes_guarda_versao AFTER UPDATE ON registros_sessoes
WHEN NEW.data IS NOT OLD.data OR NEW.linha_de_base IS NOT OLD.linha_de_base OR NEW.passo IS NOT OLD.passo
  OR NEW.acertos IS NOT OLD.acertos OR NEW.observacao IS NOT OLD.observacao
BEGIN
  INSERT INTO registros_sessoes_versoes (sessao_id, versao, data, linha_de_base, passo, acertos, observacao,
      escrita_em, escrita_por, substituida_em, substituida_por)
  VALUES (OLD.id, (SELECT COALESCE(MAX(versao), 0) + 1 FROM registros_sessoes_versoes WHERE sessao_id = OLD.id),
      OLD.data, OLD.linha_de_base, OLD.passo, OLD.acertos, OLD.observacao,
      COALESCE(OLD.editado_em, OLD.criado_em), COALESCE(OLD.editado_por, OLD.autor_id),
      COALESCE(NEW.editado_em, datetime('now', 'localtime')), NEW.editado_por);
END;
CREATE TRIGGER registros_sessoes_versoes_nao_altera BEFORE UPDATE ON registros_sessoes_versoes
BEGIN SELECT RAISE(ABORT, 'O histórico de uma sessão não pode ser alterado.'); END;
CREATE TRIGGER registros_sessoes_versoes_nao_apaga BEFORE DELETE ON registros_sessoes_versoes
BEGIN SELECT RAISE(ABORT, 'O histórico de uma sessão não pode ser apagado.'); END;
"""

# Versão 13 -> 14 (RH, passo 1): colaboradores, documentos deles e histórico de salário. Só o administrador usa.
# - colaboradores: ficha da pessoa que trabalha na clínica (não é o mesmo que "usuarios", que é quem entra no sistema).
#   Ninguém é apagado: quem sai é desativado (com a data de desligamento). O CPF é único e tem 11 dígitos.
# - colaboradores_documentos: RG, CPF, carteira do conselho etc., guardados DENTRO do banco, como os documentos dos
#   pacientes (entram sozinhos no backup criptografado). Nada se apaga nem se altera: só se remove da ficha.
# - colaboradores_salarios: cada mudança de salário é uma linha nova com a data em que passa a valer. O valor nunca é
#   alterado nem apagado; um lançamento errado é cancelado (com motivo) e lança-se o certo.
MIGRACAO_13_PARA_14 = """
CREATE TABLE colaboradores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL,
    cpf TEXT NOT NULL UNIQUE CHECK (length(cpf) = 11 AND cpf NOT GLOB '*[^0-9]*'),
    rg TEXT,
    nascimento TEXT,
    profissao TEXT NOT NULL,
    conselho_sigla TEXT,
    conselho_numero TEXT,
    conselho_uf TEXT CHECK (conselho_uf IS NULL OR length(conselho_uf) = 2),
    cargo TEXT,
    telefone TEXT,
    email TEXT,
    admissao TEXT,
    desligamento TEXT,
    ativo INTEGER NOT NULL DEFAULT 1 CHECK (ativo IN (0, 1)),
    criado_em TEXT NOT NULL,
    criado_por TEXT NOT NULL,
    atualizado_em TEXT,
    atualizado_por TEXT
);
CREATE INDEX idx_colaboradores_nome ON colaboradores(ativo, nome);
CREATE TRIGGER colaboradores_nao_apaga BEFORE DELETE ON colaboradores
BEGIN SELECT RAISE(ABORT, 'Colaboradores não podem ser apagados: desative o colaborador.'); END;

CREATE TABLE colaboradores_documentos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    colaborador_id INTEGER NOT NULL REFERENCES colaboradores(id),
    tipo TEXT NOT NULL CHECK (tipo IN ('rg', 'cpf', 'conselho', 'diploma', 'contrato', 'outro')),
    titulo TEXT NOT NULL,
    formato TEXT NOT NULL CHECK (formato IN ('pdf', 'jpg', 'png')),
    tamanho INTEGER NOT NULL CHECK (tamanho > 0),
    sha256 TEXT NOT NULL,
    conteudo BLOB NOT NULL,
    enviado_em TEXT NOT NULL,
    enviado_por TEXT NOT NULL,
    removido_em TEXT,
    removido_por TEXT
);
CREATE INDEX idx_colaboradores_documentos ON colaboradores_documentos(colaborador_id, id);
CREATE TRIGGER colaboradores_documentos_nao_apaga BEFORE DELETE ON colaboradores_documentos
BEGIN SELECT RAISE(ABORT, 'Documentos não podem ser apagados: remova o documento da ficha.'); END;
CREATE TRIGGER colaboradores_documentos_so_remove BEFORE UPDATE ON colaboradores_documentos
WHEN NEW.colaborador_id IS NOT OLD.colaborador_id OR NEW.tipo IS NOT OLD.tipo OR NEW.titulo IS NOT OLD.titulo
  OR NEW.formato IS NOT OLD.formato OR NEW.tamanho IS NOT OLD.tamanho OR NEW.sha256 IS NOT OLD.sha256
  OR NEW.conteudo IS NOT OLD.conteudo OR NEW.enviado_em IS NOT OLD.enviado_em OR NEW.enviado_por IS NOT OLD.enviado_por
  OR OLD.removido_em IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'Um documento só pode ser removido: tipo, título e conteúdo não mudam.'); END;

CREATE TABLE colaboradores_salarios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    colaborador_id INTEGER NOT NULL REFERENCES colaboradores(id),
    valor_centavos INTEGER NOT NULL CHECK (valor_centavos > 0),
    vigente_desde TEXT NOT NULL,
    motivo TEXT,
    registrado_em TEXT NOT NULL,
    registrado_por TEXT NOT NULL,
    cancelado_em TEXT,
    cancelado_por TEXT,
    motivo_cancelamento TEXT
);
CREATE INDEX idx_colaboradores_salarios ON colaboradores_salarios(colaborador_id, vigente_desde);
CREATE TRIGGER colaboradores_salarios_nao_apaga BEFORE DELETE ON colaboradores_salarios
BEGIN SELECT RAISE(ABORT, 'Salários não podem ser apagados: cancele o lançamento.'); END;
CREATE TRIGGER colaboradores_salarios_so_cancela BEFORE UPDATE ON colaboradores_salarios
WHEN NEW.colaborador_id IS NOT OLD.colaborador_id OR NEW.valor_centavos IS NOT OLD.valor_centavos
  OR NEW.vigente_desde IS NOT OLD.vigente_desde OR NEW.motivo IS NOT OLD.motivo
  OR NEW.registrado_em IS NOT OLD.registrado_em OR NEW.registrado_por IS NOT OLD.registrado_por
  OR OLD.cancelado_em IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'Um salário só pode ser cancelado: valor e data não mudam.'); END;

"""

# Versão 14 -> 15 (passo 18): o que retomar na próxima sessão, valor da sessão do paciente e lista de espera.
# - relatorios.retomar: lembrete curto que o autor deixa para si; aparece ao lado do nome no dia da sessão.
#   Entra no histórico de edição: o gatilho que guarda as versões é recriado com o campo novo.
# - pacientes.valor_sessao_centavos: usado só pelo fechamento do mês (particular). Mudar o valor não mexe no que já
#   foi cobrado: as cobranças continuam imutáveis.
# - lista_espera: quem ainda não é paciente. Só o essencial para ligar de volta, sem dado clínico.
#
# Esta migração olha o banco antes de agir: em campo existem bancos que passaram por outra 0.15.0 e chegam aqui SEM o
# histórico de edição das evoluções (relatorios_versoes), ou já com parte dos campos desta versão. O que falta é criado;
# o que já existe fica como está.
_GATILHO_GUARDA_VERSAO_15 = """
CREATE TRIGGER relatorios_guarda_versao AFTER UPDATE ON relatorios
WHEN NEW.data IS NOT OLD.data OR NEW.tipo IS NOT OLD.tipo OR NEW.objetivos IS NOT OLD.objetivos
  OR NEW.desempenho IS NOT OLD.desempenho OR NEW.observacoes IS NOT OLD.observacoes
  OR NEW.orientacao_familia IS NOT OLD.orientacao_familia OR NEW.retomar IS NOT OLD.retomar
BEGIN
  INSERT INTO relatorios_versoes (relatorio_id, versao, data, tipo, objetivos, desempenho, observacoes,
      orientacao_familia, retomar, escrita_em, escrita_por, substituida_em, substituida_por)
  VALUES (OLD.id, (SELECT COALESCE(MAX(versao), 0) + 1 FROM relatorios_versoes WHERE relatorio_id = OLD.id),
      OLD.data, OLD.tipo, OLD.objetivos, OLD.desempenho, OLD.observacoes, OLD.orientacao_familia, OLD.retomar,
      COALESCE(OLD.editado_em, datetime(OLD.criado, 'localtime')), COALESCE(OLD.editado_por, OLD.autor_id),
      COALESCE(NEW.editado_em, datetime('now', 'localtime')), NEW.editado_por);
END;
"""
_LISTA_DE_ESPERA_15 = """
CREATE TABLE IF NOT EXISTS lista_espera (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL,
    telefone TEXT,
    servico TEXT,
    melhor_horario TEXT,
    origem TEXT,
    situacao TEXT NOT NULL DEFAULT 'esperando' CHECK (situacao IN ('esperando', 'chamado', 'encerrado')),
    criado_em TEXT NOT NULL,
    criado_por TEXT NOT NULL,
    atualizado_em TEXT
);
CREATE INDEX IF NOT EXISTS idx_lista_espera_situacao ON lista_espera(situacao, id);
"""


def _colunas(conn, tabela):
    """Nomes das colunas (conjunto vazio se a tabela não existe). `tabela` vem sempre do próprio banco ou do código."""
    return {r[1] for r in conn.execute('PRAGMA table_info("%s")' % tabela.replace('"', '""'))}


def _migracao_14_para_15(conn):
    relatorios, partes = _colunas(conn, "relatorios"), []
    if "editado_por" not in relatorios:
        partes.append("ALTER TABLE relatorios ADD COLUMN editado_por INTEGER REFERENCES usuarios(id);")
    if not _colunas(conn, "relatorios_versoes"):
        log.warning("O banco veio sem o histórico de edição das evoluções: criando agora")
        partes += ["DROP TRIGGER IF EXISTS %s;" % g for g in (
            "relatorios_nao_apaga", "relatorios_dono_fixo", "relatorios_guarda_versao",
            "relatorios_versoes_nao_altera", "relatorios_versoes_nao_apaga")]
        partes.append(MIGRACAO_11_PARA_12.replace(
            "ALTER TABLE relatorios ADD COLUMN editado_por INTEGER REFERENCES usuarios(id);", ""))
    if "retomar" not in relatorios:
        partes.append("ALTER TABLE relatorios ADD COLUMN retomar TEXT;")
    if "retomar" not in _colunas(conn, "relatorios_versoes"):
        partes.append("ALTER TABLE relatorios_versoes ADD COLUMN retomar TEXT;")
    if "valor_sessao_centavos" not in _colunas(conn, "pacientes"):
        partes.append("ALTER TABLE pacientes ADD COLUMN valor_sessao_centavos INTEGER "
                      "CHECK (valor_sessao_centavos IS NULL OR valor_sessao_centavos > 0);")
    partes += ["DROP TRIGGER IF EXISTS relatorios_guarda_versao;", _GATILHO_GUARDA_VERSAO_15, _LISTA_DE_ESPERA_15]
    return "\n".join(partes)


MIGRACOES = {1: MIGRACAO_1_PARA_2, 2: MIGRACAO_2_PARA_3, 3: MIGRACAO_3_PARA_4, 4: MIGRACAO_4_PARA_5,
             5: MIGRACAO_5_PARA_6, 6: MIGRACAO_6_PARA_7, 7: MIGRACAO_7_PARA_8, 8: MIGRACAO_8_PARA_9,
             9: MIGRACAO_9_PARA_10, 10: MIGRACAO_10_PARA_11, 11: MIGRACAO_11_PARA_12, 12: MIGRACAO_12_PARA_13,
             13: MIGRACAO_13_PARA_14, 14: _migracao_14_para_15}


class BancoMaisNovoError(Exception):
    """O banco foi criado por uma versão mais nova do programa."""


def _copia_de_seguranca(conn, caminho, versao):
    pasta = Path(caminho).parent / "backups"
    pasta.mkdir(exist_ok=True)
    nome = "antes-da-migracao-v%d-para-v%d-%s.db" % (
        versao, VERSAO_ESQUEMA, datetime.now().strftime("%Y%m%d-%H%M%S"))
    destino = sqlite3.connect(pasta / nome)
    try:
        conn.backup(destino)
    finally:
        destino.close()


def _migrar(conn, versao):
    migracao = MIGRACOES[versao]
    if callable(migracao):                 # depende do que o banco já tem
        migracao = migracao(conn)
    script = "BEGIN;\n%s\nPRAGMA user_version = %d;\nCOMMIT;" % (migracao, versao + 1)
    try:
        conn.executescript(script)
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise


def _estrutura(conn):
    return {t: _colunas(conn, t) for (t,) in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall()}


def _banco_modelo():
    """Banco vazio, só na memória, com a estrutura exata desta versão."""
    modelo = sqlite3.connect(":memory:")
    modelo.create_function("chave_nome", 1, cadastro.chave_nome, deterministic=True)
    modelo.executescript(ESQUEMA_V1)
    for versao in range(1, VERSAO_ESQUEMA):
        _migrar(modelo, versao)
    return modelo


def _criar_tabelas_que_faltam(conn, modelo):
    """Cria, vazias, as tabelas desta versão que o banco não tem (com seus índices e gatilhos).
    Não toca em nenhuma tabela que já exista. Ou cria tudo, ou não cria nada."""
    faltam = sorted(set(_estrutura(modelo)) - set(_estrutura(conn)))
    if not faltam:
        return
    comandos = []
    for tipo in ("table", "index", "trigger"):
        for tabela, sql in modelo.execute(
                "SELECT tbl_name, sql FROM sqlite_master WHERE type = ? AND sql IS NOT NULL ORDER BY rowid", (tipo,)):
            if tabela in faltam:
                comandos.append(sql + ";")
    try:
        conn.executescript("BEGIN;\n%s\nCOMMIT;" % "\n".join(comandos))
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    log.warning("Tabelas que faltavam no banco foram criadas: %s", ", ".join(faltam))


def diferencas_de_estrutura(conn, modelo):
    """Compara as tabelas e colunas do banco com as do modelo. Devolve textos só com NOMES de tabelas e colunas,
    nunca o que está guardado nelas. Serve para o registro técnico, depois de uma atualização."""
    esperado, atual, textos = _estrutura(modelo), _estrutura(conn), []
    for t in sorted(set(esperado) | set(atual)):
        if t not in atual:
            textos.append("falta a tabela %s" % t)
        elif t not in esperado:
            textos.append("tabela a mais: %s (%s)" % (t, ", ".join(sorted(atual[t]))))
        else:
            textos += ["falta a coluna %s.%s" % (t, c) for c in sorted(esperado[t] - atual[t])]
            textos += ["coluna a mais: %s.%s" % (t, c) for c in sorted(atual[t] - esperado[t])]
    return textos


def preparar_banco(caminho):
    """Cria o banco na primeira vez, ou migra um banco antigo com cópia de segurança."""
    conn = sqlite3.connect(caminho)
    conn.create_function("chave_nome", 1, cadastro.chave_nome, deterministic=True)   # usada pela migração 4 -> 5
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
            if versao_inicial >= 1:
                log.info("Banco atualizado da versão %d para a %d", versao_inicial, versao)
                modelo = _banco_modelo()
                try:
                    _criar_tabelas_que_faltam(conn, modelo)
                    for texto in diferencas_de_estrutura(conn, modelo):
                        log.warning("Estrutura do banco: %s", texto)
                finally:
                    modelo.close()
    finally:
        conn.close()


def conexao():
    if "db" not in g:
        conn = sqlite3.connect(current_app.config["DB_CAMINHO"])
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


def fechar_conexao():
    """Fecha a conexão desta requisição (usado antes de trocar o conteúdo do banco ao restaurar)."""
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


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
    "SELECT u.id, u.usuario, u.nome, u.senha_hash, u.ativo, u.perfil, u.especialidade_id, u.acesso_financeiro, "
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


def criar_usuario(login, nome, senha_hash, perfil, especialidade_id=None, acesso_financeiro=False):
    """Cria o usuário e devolve o número (id) dele."""
    conn = conexao()
    with conn:
        cur = conn.execute(
            "INSERT INTO usuarios (usuario, nome, senha_hash, perfil, especialidade_id, acesso_financeiro) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (login, nome, senha_hash, perfil, especialidade_id, 1 if acesso_financeiro else 0))
    return cur.lastrowid


def criar_primeiro_administrador(login, nome, senha_hash):
    """Cria o administrador SÓ se ainda não existe nenhum usuário. Devolve o id, ou None se já havia usuários.

    É um único comando no banco (INSERT ... WHERE NOT EXISTS): mesmo que duas janelas tentem ao mesmo tempo,
    só uma consegue.
    """
    conn = conexao()
    with conn:
        cur = conn.execute(
            "INSERT INTO usuarios (usuario, nome, senha_hash, perfil) "
            "SELECT ?, ?, ?, 'administrador' WHERE NOT EXISTS (SELECT 1 FROM usuarios)",
            (login, nome, senha_hash))
    return cur.lastrowid if cur.rowcount == 1 else None


# ---------- Horários de atendimento ----------
def obter_disponibilidade(uid):
    return _linhas(conexao().execute(
        "SELECT dia_semana, inicio, fim FROM disponibilidade WHERE usuario_id = ? "
        "ORDER BY dia_semana, inicio", (uid,)))


def listar_disponibilidades():
    """{id do usuário: [faixas]} de todos os profissionais."""
    por_usuario = {}
    for r in conexao().execute(
            "SELECT usuario_id, dia_semana, inicio, fim FROM disponibilidade ORDER BY dia_semana, inicio"):
        por_usuario.setdefault(r["usuario_id"], []).append(
            {"dia_semana": r["dia_semana"], "inicio": r["inicio"], "fim": r["fim"]})
    return por_usuario


def salvar_disponibilidade(uid, faixas):
    """Troca todas as faixas do usuário. 'faixas' = [(dia_semana, 'HH:MM', 'HH:MM'), ...]."""
    conn = conexao()
    with conn:
        conn.execute("DELETE FROM disponibilidade WHERE usuario_id = ?", (uid,))
        for dia, inicio, fim in faixas:
            conn.execute("INSERT INTO disponibilidade (usuario_id, dia_semana, inicio, fim) VALUES (?, ?, ?, ?)",
                         (uid, dia, inicio, fim))


def contar_disponibilidades():
    return conexao().execute("SELECT COUNT(*) FROM disponibilidade").fetchone()[0]


def atualizar_usuario(uid, nome, perfil, especialidade_id, ativo, acesso_financeiro=None):
    """Atualiza o usuário. `acesso_financeiro=None` deixa a permissão como está."""
    conn = conexao()
    with conn:
        conn.execute(
            "UPDATE usuarios SET nome = ?, perfil = ?, especialidade_id = ?, ativo = ? WHERE id = ?",
            (nome, perfil, especialidade_id, 1 if ativo else 0, uid))
        if acesso_financeiro is not None:
            conn.execute("UPDATE usuarios SET acesso_financeiro = ? WHERE id = ?",
                         (1 if acesso_financeiro else 0, uid))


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


# ---------- Registro de acessos (auditoria) e bloqueio de login ----------
def registrar_acesso(usuario, evento, detalhe=None, paciente_id=None):
    """Grava um evento no registro de auditoria, já com o selo encadeado (veja auditoria.py).

    Nunca receba aqui conteúdo clínico, senhas ou texto livre do cadastro: só quem, o quê e qual paciente.
    """
    conn = conexao()
    quando = datetime.now().isoformat(sep=" ", timespec="seconds")
    propria = not conn.in_transaction
    if propria:
        conn.execute("BEGIN IMMEDIATE")           # ninguém grava entre ler o último selo e inserir o novo
    try:
        ultimo = conn.execute("SELECT hash FROM registro_acessos WHERE hash IS NOT NULL "
                              "ORDER BY id DESC LIMIT 1").fetchone()
        selo = auditoria.calcular_selo(ultimo["hash"] if ultimo else None, quando, usuario, evento, detalhe,
                                       paciente_id)
        conn.execute(
            "INSERT INTO registro_acessos (quando, usuario, evento, detalhe, paciente_id, hash_anterior, hash) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (quando, usuario, evento, detalhe, paciente_id, ultimo["hash"] if ultimo else None, selo))
        if propria:
            conn.commit()
    except Exception:
        if propria:
            conn.rollback()
        raise


def listar_acessos(limite=200):
    return _linhas(conexao().execute(
        "SELECT id, quando, usuario, evento, detalhe, paciente_id FROM registro_acessos "
        "ORDER BY id DESC LIMIT ?", (limite,)))


def buscar_acessos(usuario=None, eventos=None, paciente_id=None, de=None, ate=None, limite=100, deslocamento=0):
    """Eventos do registro com filtros (todos opcionais). Devolve (linhas, total que bate com os filtros).

    `de` e `ate` são datas ISO (AAAA-MM-DD), inclusive. Os valores sempre vão como parâmetros do SQL.
    """
    onde, params = [], []
    if usuario:
        onde.append("usuario = ?")
        params.append(usuario)
    if eventos:
        onde.append("evento IN (%s)" % ", ".join("?" * len(eventos)))
        params.extend(eventos)
    if paciente_id:
        onde.append("paciente_id = ?")
        params.append(paciente_id)
    if de:
        onde.append("quando >= ?")
        params.append(de + " 00:00:00")
    if ate:
        onde.append("quando <= ?")
        params.append(ate + " 23:59:59")
    filtro = (" WHERE " + " AND ".join(onde)) if onde else ""
    conn = conexao()
    total = conn.execute("SELECT COUNT(*) FROM registro_acessos" + filtro, params).fetchone()[0]
    linhas = _linhas(conn.execute(
        "SELECT id, quando, usuario, evento, detalhe, paciente_id FROM registro_acessos" + filtro +
        " ORDER BY id DESC LIMIT ? OFFSET ?", params + [limite, deslocamento]))
    return linhas, total


def listar_usuarios_do_registro():
    return [r[0] for r in conexao().execute(
        "SELECT DISTINCT usuario FROM registro_acessos WHERE usuario IS NOT NULL ORDER BY usuario")]


def verificar_cadeia_acessos():
    """Confere os selos do registro de acessos (veja auditoria.conferir_cadeia)."""
    return auditoria.conferir_cadeia(conexao().execute(
        "SELECT id, quando, usuario, evento, detalhe, paciente_id, hash_anterior, hash "
        "FROM registro_acessos ORDER BY id"))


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
class CadastroDuplicadoError(Exception):
    """O banco recusou o cadastro por duplicidade. `motivo` é "cpf" ou "nome"."""

    def __init__(self, motivo):
        super().__init__(motivo)
        self.motivo = motivo


COLUNAS_CADASTRO = (
    "nome", "data_nascimento", "servico", "cpf", "rg", "cid", "telefone", "cep", "logradouro", "numero",
    "complemento", "bairro", "cidade", "uf", "escola", "serie", "emerg_nome", "emerg_telefone",
    "forma_pagamento", "convenio_id", "carteirinha", "obs_adm", "termo_data", "termo_versao")


def _com_idade(p):
    """A idade vem da data de nascimento; cadastros antigos, sem a data, mantêm a idade que já tinham."""
    if p and p.get("data_nascimento"):
        p["idade"] = cadastro.calcular_idade(p["data_nascimento"])
    return p


# ---------- Saúde do sistema (só tamanhos, datas e contagens: nada de pacientes) ----------
def versao_do_banco():
    return conexao().execute("PRAGMA user_version").fetchone()[0]


def tamanho_dos_documentos():
    """Bytes dos relatórios enviados como arquivo (inclusive os removidos da ficha, que continuam guardados)."""
    return conexao().execute("SELECT COALESCE(SUM(tamanho), 0) FROM documentos").fetchone()[0]


def ultima_verificacao_de_backup():
    """Quando um backup foi aberto com sucesso pela última vez (verificado ou restaurado), ou None."""
    r = conexao().execute("SELECT MAX(quando) FROM registro_acessos "
                          "WHERE evento IN ('backup_verificado', 'backup_restaurado')").fetchone()[0]
    try:
        return datetime.fromisoformat(r) if r else None
    except ValueError:
        return None


def conferir_integridade():
    """"ok" ou a primeira mensagem de problema do SQLite (quick_check: rápido, sem travar o programa)."""
    try:
        return conexao().execute("PRAGMA quick_check").fetchone()[0]
    except sqlite3.DatabaseError as e:
        return str(e) or "erro"


def contar_pacientes(apenas_ativos=True):
    sql = "SELECT COUNT(*) FROM pacientes"
    if apenas_ativos:
        sql += " WHERE ativo = 1"
    return conexao().execute(sql).fetchone()[0]


def listar_pacientes(incluir_arquivados=False):
    sql = "SELECT id, nome, idade, data_nascimento, servico, ativo FROM pacientes"
    if not incluir_arquivados:
        sql += " WHERE ativo = 1"
    return [_com_idade(p) for p in _linhas(conexao().execute(sql + " ORDER BY nome COLLATE NOCASE, id"))]


def inserir_paciente(nome, idade, servico):
    """Cadastro mínimo (nome, idade, atendimento). Usado pela demonstração e por testes; a tela usa criar_paciente."""
    conn = conexao()
    with conn:
        cur = conn.execute("INSERT INTO pacientes (nome, nome_chave, idade, servico) VALUES (?, ?, ?, ?)",
                           (nome, cadastro.chave_nome(nome), idade, servico))
    return cur.lastrowid


def obter_paciente(pid):
    """Todos os dados do paciente. Quem mostra isso na tela precisa antes filtrar pelo perfil (permissoes.filtrar_paciente)."""
    return _com_idade(_uma(conexao().execute("SELECT * FROM pacientes WHERE id = ?", (pid,))))


def paciente_existe(pid):
    return conexao().execute("SELECT 1 FROM pacientes WHERE id = ?", (pid,)).fetchone() is not None


def paciente_ativo(pid):
    r = conexao().execute("SELECT ativo FROM pacientes WHERE id = ?", (pid,)).fetchone()
    return bool(r and r["ativo"])


def _motivo_da_duplicidade(erro):
    return "cpf" if "cpf" in str(erro).lower() else "nome"


def _gravar_responsaveis(conn, pid, responsaveis):
    """Atualiza os responsáveis "no lugar": o 1º da lista fica no 1º registro, e assim por diante."""
    atuais = [r["id"] for r in conn.execute("SELECT id FROM responsaveis WHERE paciente_id = ? ORDER BY id", (pid,))]
    for i, r in enumerate(responsaveis):
        valores = (r["nome"], r["cpf"], r["parentesco"], r["telefone"], r["email"], r["financeiro"])
        if i < len(atuais):
            conn.execute("UPDATE responsaveis SET nome = ?, cpf = ?, parentesco = ?, telefone = ?, email = ?, "
                         "financeiro = ? WHERE id = ?", valores + (atuais[i],))
        else:
            conn.execute("INSERT INTO responsaveis (nome, cpf, parentesco, telefone, email, financeiro, paciente_id) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?)", valores + (pid,))
    for rid in atuais[len(responsaveis):]:
        conn.execute("DELETE FROM responsaveis WHERE id = ?", (rid,))


def criar_paciente(dados):
    """Grava o cadastro completo (paciente + responsáveis) numa transação só. Devolve o id.

    Levanta CadastroDuplicadoError se o banco recusar por duplicidade (mesmo CPF, ou mesmo nome e nascimento).
    """
    conn = conexao()
    colunas = list(COLUNAS_CADASTRO) + ["nome_chave", "atualizado_em"]
    valores = [dados[c] for c in COLUNAS_CADASTRO] + [cadastro.chave_nome(dados["nome"]), None]
    try:
        with conn:
            cur = conn.execute("INSERT INTO pacientes (%s) VALUES (%s)" % (", ".join(colunas), ", ".join("?" * len(colunas))),
                               valores)
            _gravar_responsaveis(conn, cur.lastrowid, dados["responsaveis"])
    except sqlite3.IntegrityError as e:
        raise CadastroDuplicadoError(_motivo_da_duplicidade(e)) from None
    return cur.lastrowid


def atualizar_paciente_completo(pid, dados):
    conn = conexao()
    sets = ", ".join("%s = ?" % c for c in COLUNAS_CADASTRO)
    valores = [dados[c] for c in COLUNAS_CADASTRO] + [cadastro.chave_nome(dados["nome"]), pid]
    try:
        with conn:
            conn.execute("UPDATE pacientes SET %s, nome_chave = ?, atualizado_em = datetime('now','localtime') "
                         "WHERE id = ?" % sets, valores)
            _gravar_responsaveis(conn, pid, dados["responsaveis"])
    except sqlite3.IntegrityError as e:
        raise CadastroDuplicadoError(_motivo_da_duplicidade(e)) from None


def atualizar_paciente(pid, nome, idade, servico):
    """Edição mínima (nome, idade, atendimento), mantida para quem ainda usa só estes três dados."""
    conn = conexao()
    with conn:
        conn.execute("UPDATE pacientes SET nome = ?, nome_chave = ?, idade = ?, servico = ? WHERE id = ?",
                     (nome, cadastro.chave_nome(nome), idade, servico, pid))


def listar_responsaveis(pid):
    return _linhas(conexao().execute(
        "SELECT id, nome, cpf, parentesco, telefone, email, financeiro FROM responsaveis "
        "WHERE paciente_id = ? ORDER BY id", (pid,)))


def achar_duplicata_exata(nome, nascimento, cpf, excluir_id=None):
    """Cadastro que o banco recusaria: mesmo nome + nascimento, ou mesmo CPF. Devolve (paciente, motivo) ou (None, None)."""
    excluir = excluir_id or 0
    if nascimento:
        p = _uma(conexao().execute(
            "SELECT id, nome, ativo FROM pacientes WHERE nome_chave = ? AND data_nascimento = ? AND id != ?",
            (cadastro.chave_nome(nome), nascimento, excluir)))
        if p:
            return p, "nome"
    if cpf:
        p = _uma(conexao().execute("SELECT id, nome, ativo FROM pacientes WHERE cpf = ? AND id != ?", (cpf, excluir)))
        if p:
            return p, "cpf"
    return None, None


def achar_homonimos(nome, excluir_id=None):
    """Pacientes com o mesmo nome (ignorando acento e maiúsculas), de outra data de nascimento ou sem data."""
    return _linhas(conexao().execute(
        "SELECT id, nome, data_nascimento, ativo FROM pacientes WHERE nome_chave = ? AND id != ? ORDER BY id",
        (cadastro.chave_nome(nome), excluir_id or 0)))


def listar_grupos_duplicados():
    """Grupos de pacientes com o mesmo nome (ignorando acento e maiúsculas), para o administrador conferir."""
    chaves = [r[0] for r in conexao().execute(
        "SELECT nome_chave FROM pacientes WHERE nome_chave IS NOT NULL AND nome_chave != '' "
        "GROUP BY nome_chave HAVING COUNT(*) > 1 ORDER BY nome_chave")]
    grupos = []
    for chave in chaves:
        membros = [_com_idade(m) for m in _linhas(conexao().execute(
            "SELECT id, nome, idade, data_nascimento, servico, ativo, criado FROM pacientes WHERE nome_chave = ? ORDER BY id",
            (chave,)))]
        grupos.append(membros)
    return grupos


def contar_grupos_duplicados():
    return conexao().execute(
        "SELECT COUNT(*) FROM (SELECT 1 FROM pacientes WHERE nome_chave IS NOT NULL AND nome_chave != '' "
        "GROUP BY nome_chave HAVING COUNT(*) > 1)").fetchone()[0]


def definir_paciente_ativo(pid, ativo):
    """Arquivar (ativo=False) esconde o paciente das listas sem apagar nada."""
    conn = conexao()
    with conn:
        conn.execute("UPDATE pacientes SET ativo = ? WHERE id = ?", (1 if ativo else 0, pid))


# ---------- Convênios ----------
class ConvenioDuplicadoError(Exception):
    pass


def listar_convenios(apenas_ativos=False):
    sql = "SELECT c.id, c.nome, c.ativo, (SELECT COUNT(*) FROM pacientes p WHERE p.convenio_id = c.id) AS pacientes FROM convenios c"
    if apenas_ativos:
        sql += " WHERE c.ativo = 1"
    return _linhas(conexao().execute(sql + " ORDER BY c.nome COLLATE NOCASE"))


def obter_convenio(cid):
    return _uma(conexao().execute("SELECT id, nome, ativo FROM convenios WHERE id = ?", (cid,)))


def criar_convenio(nome):
    conn = conexao()
    try:
        with conn:
            cur = conn.execute("INSERT INTO convenios (nome, nome_chave) VALUES (?, ?)", (nome, cadastro.chave_nome(nome)))
    except sqlite3.IntegrityError:
        raise ConvenioDuplicadoError() from None
    return cur.lastrowid


def atualizar_convenio(cid, nome, ativo):
    conn = conexao()
    try:
        with conn:
            conn.execute("UPDATE convenios SET nome = ?, nome_chave = ?, ativo = ? WHERE id = ?",
                         (nome, cadastro.chave_nome(nome), 1 if ativo else 0, cid))
    except sqlite3.IntegrityError:
        raise ConvenioDuplicadoError() from None


# ---------- Configurações do sistema (texto do termo etc.) ----------
def obter_config(chave, padrao=None):
    r = conexao().execute("SELECT valor FROM configuracoes WHERE chave = ?", (chave,)).fetchone()
    return r["valor"] if r else padrao


def salvar_config(chave, valor):
    conn = conexao()
    with conn:
        conn.execute("INSERT INTO configuracoes (chave, valor, atualizado) VALUES (?, ?, datetime('now','localtime')) "
                     "ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor, atualizado = excluded.atualizado",
                     (chave, valor))


# ---------- Banco de termos (além do termo de consentimento LGPD, que fica nas configurações) ----------
class TermoDuplicadoError(Exception):
    """Já existe um modelo de termo com esse nome (ignorando acentos e maiúsculas)."""


# Cada modelo com a versão mais recente do texto.
_TERMO_SQL = (
    "SELECT m.id, m.nome, m.ativo, m.criado_em, m.criado_por, v.versao, v.texto, v.criado_em AS versao_em, "
    "v.criado_por AS versao_por FROM termos_modelos m JOIN termos_versoes v ON v.modelo_id = m.id "
    "AND v.versao = (SELECT MAX(versao) FROM termos_versoes WHERE modelo_id = m.id) "
)


def listar_termos_modelos(apenas_ativos=False):
    sql = _TERMO_SQL + ("WHERE m.ativo = 1 " if apenas_ativos else "")
    return _linhas(conexao().execute(sql + "ORDER BY m.ativo DESC, m.nome COLLATE NOCASE, m.id"))


def obter_termo_modelo(mid):
    return _uma(conexao().execute(_TERMO_SQL + "WHERE m.id = ?", (mid,)))


def listar_versoes_do_termo(mid):
    """Versões do modelo, da mais nova para a mais antiga (sem o texto)."""
    return _linhas(conexao().execute(
        "SELECT versao, criado_em, criado_por, length(texto) AS tamanho FROM termos_versoes WHERE modelo_id = ? "
        "ORDER BY versao DESC", (mid,)))


def criar_termo_modelo(nome, texto, por, quando):
    """Cria o modelo com a versão 1 do texto e devolve o id. Levanta TermoDuplicadoError se o nome já existe."""
    conn = conexao()
    try:
        with conn:
            cur = conn.execute(
                "INSERT INTO termos_modelos (nome, nome_chave, criado_em, criado_por) VALUES (?, ?, ?, ?)",
                (nome, cadastro.chave_nome(nome), quando, por))
            mid = cur.lastrowid
            conn.execute("INSERT INTO termos_versoes (modelo_id, versao, texto, criado_em, criado_por) "
                         "VALUES (?, 1, ?, ?, ?)", (mid, texto, quando, por))
    except sqlite3.IntegrityError:
        raise TermoDuplicadoError() from None
    return mid


def salvar_termo_modelo(mid, nome, ativo, texto, por, quando):
    """Muda nome e situação e, se o texto mudou, grava a versão seguinte (tudo numa transação só).
    Devolve o número da versão nova, ou None se o texto ficou igual."""
    conn = conexao()
    try:
        with conn:
            conn.execute("UPDATE termos_modelos SET nome = ?, nome_chave = ?, ativo = ? WHERE id = ?",
                         (nome, cadastro.chave_nome(nome), 1 if ativo else 0, mid))
            atual = conn.execute(
                "SELECT versao, texto FROM termos_versoes WHERE modelo_id = ? ORDER BY versao DESC LIMIT 1",
                (mid,)).fetchone()
            if atual is not None and atual["texto"] == texto:
                return None
            nova = (atual["versao"] if atual else 0) + 1
            conn.execute("INSERT INTO termos_versoes (modelo_id, versao, texto, criado_em, criado_por) "
                         "VALUES (?, ?, ?, ?, ?)", (mid, nova, texto, quando, por))
    except sqlite3.IntegrityError:
        raise TermoDuplicadoError() from None
    return nova


# ---------- Agenda ----------
_AGENDA_SQL = (
    "SELECT a.id, a.data, a.hora, a.duracao_min, a.tipo, a.status, a.paciente_id, a.profissional_id, p.nome, "
    "a.confirmado_em, a.confirmado_por, a.confirmado_com, a.confirmado_meio, "
    "u.nome AS profissional_nome, e.nome AS profissional_especialidade "
    "FROM agendamentos a JOIN pacientes p ON p.id = a.paciente_id "
    "LEFT JOIN usuarios u ON u.id = a.profissional_id "
    "LEFT JOIN especialidades e ON e.id = u.especialidade_id "
)


def _consulta_agenda(onde, params, ordem, limite=None):
    # "onde" e "ordem" são sempre textos fixos escritos aqui no código; os valores vão em "params".
    sql = _AGENDA_SQL + "WHERE " + onde + " ORDER BY " + ordem
    if limite:
        sql += " LIMIT %d" % int(limite)
    return _linhas(conexao().execute(sql, params))


def _com_profissional(onde, params, prof_id):
    if prof_id:
        return onde + " AND a.profissional_id = ?", params + [prof_id]
    return onde, params


def contar_agendamentos():
    return conexao().execute("SELECT COUNT(*) FROM agendamentos").fetchone()[0]


def listar_agenda(a_partir_de, ate=None, prof_id=None):
    onde, params = "a.data >= ?", [a_partir_de]
    if ate:
        onde, params = onde + " AND a.data <= ?", params + [ate]
    onde, params = _com_profissional(onde, params, prof_id)
    return _consulta_agenda(onde, params, "a.data, a.hora")


def listar_dia(data, prof_id=None):
    onde, params = _com_profissional("a.data = ?", [data], prof_id)
    return _consulta_agenda(onde, params, "a.hora")


def listar_apos(data, limite, prof_id=None):
    """Próximos atendimentos agendados depois da data informada."""
    onde, params = _com_profissional("a.status = 'agendado' AND a.data > ?", [data], prof_id)
    return _consulta_agenda(onde, params, "a.data, a.hora", limite)


def listar_atrasados(hoje, prof_id=None, limite=None):
    """Atendimentos de dias anteriores que continuam 'agendado' (sem baixa)."""
    onde, params = _com_profissional("a.status = 'agendado' AND a.data < ?", [hoje], prof_id)
    return _consulta_agenda(onde, params, "a.data, a.hora", limite)


def contar_atrasados(hoje, prof_id=None):
    onde, params = _com_profissional("status = 'agendado' AND data < ?", [hoje], prof_id)
    onde = onde.replace("a.profissional_id", "profissional_id")
    return conexao().execute("SELECT COUNT(*) FROM agendamentos WHERE " + onde, params).fetchone()[0]


def resumo_agenda(data, prof_id=None):
    """Quantidade de atendimentos do dia por status."""
    onde, params = _com_profissional("data = ?", [data], prof_id)
    onde = onde.replace("a.profissional_id", "profissional_id")
    resumo = {"agendado": 0, "realizado": 0, "cancelado": 0, "faltou": 0}
    for linha in conexao().execute(
            "SELECT status, COUNT(*) AS n FROM agendamentos WHERE " + onde + " GROUP BY status", params):
        resumo[linha["status"]] = linha["n"]
    return resumo


def listar_agenda_paciente(pid, prof_id=None):
    onde, params = _com_profissional("a.paciente_id = ?", [pid], prof_id)
    return _consulta_agenda(onde, params, "a.data DESC, a.hora DESC")


def listar_agenda_intervalo(inicio, fim):
    """Todos os atendimentos (de qualquer situação) entre duas datas, inclusive."""
    return _consulta_agenda("a.data >= ? AND a.data <= ?", [inicio, fim], "a.data, a.hora")


def datas_com_atendimento(inicio, fim, prof_id=None):
    """Dias do período que têm atendimento não cancelado (para os pontinhos do mini calendário)."""
    sql = "SELECT DISTINCT data FROM agendamentos WHERE data >= ? AND data <= ? AND status != 'cancelado'"
    params = [inicio, fim]
    if prof_id:
        sql += " AND profissional_id = ?"
        params.append(prof_id)
    return {r["data"] for r in conexao().execute(sql, params)}


def _ha_sobreposicao(coluna, valor, data, hora, duracao, excluir_id=None):
    # "coluna" é sempre um dos dois nomes fixos abaixo; os valores vão como parâmetros.
    assert coluna in ("paciente_id", "profissional_id")
    ini = minutos(hora)
    fim = ini + duracao
    linhas = conexao().execute(
        "SELECT hora, duracao_min FROM agendamentos WHERE " + coluna + " = ? AND data = ? "
        "AND status IN ('agendado', 'realizado') AND id != ?", (valor, data, excluir_id or 0))
    for r in linhas:
        ini2 = minutos(r["hora"])
        if ini < ini2 + r["duracao_min"] and ini2 < fim:
            return True
    return False


def ha_conflito(pid, data, hora, duracao=60, excluir_id=None):
    """O paciente já tem atendimento que se sobrepõe a este horário? (`excluir_id`: ignora o próprio atendimento
    ao reagendar.)"""
    return _ha_sobreposicao("paciente_id", pid, data, hora, duracao, excluir_id)


def ha_conflito_profissional(prof_id, data, hora, duracao=60, excluir_id=None):
    return _ha_sobreposicao("profissional_id", prof_id, data, hora, duracao, excluir_id)


def criar_agendamento(pid, data, hora, tipo, profissional_id=None, duracao_min=60):
    """Cria o agendamento e devolve o número (id) dele."""
    conn = conexao()
    with conn:
        cur = conn.execute(
            "INSERT INTO agendamentos (paciente_id, data, hora, tipo, profissional_id, duracao_min) "
            "VALUES (?, ?, ?, ?, ?, ?)", (pid, data, hora, tipo, profissional_id, duracao_min))
    return cur.lastrowid


def obter_agendamento(aid):
    return _uma(conexao().execute(
        "SELECT id, paciente_id, profissional_id, data, hora, duracao_min, tipo, status "
        "FROM agendamentos WHERE id = ?",
        (aid,)))


def obter_atendimento(aid):
    """Atendimento com nome do paciente e do profissional, e dados de confirmação (tela do atendimento)."""
    return _uma(conexao().execute(_AGENDA_SQL + "WHERE a.id = ?", (aid,)))


def confirmar_agendamento(aid, quando, por, com, meio):
    """Registra a confirmação de presença. Só vale para atendimento ainda 'agendado'."""
    conn = conexao()
    with conn:
        cur = conn.execute(
            "UPDATE agendamentos SET confirmado_em = ?, confirmado_por = ?, confirmado_com = ?, confirmado_meio = ? "
            "WHERE id = ? AND status = 'agendado'", (quando, por, com, meio, aid))
    return cur.rowcount


def desfazer_confirmacao(aid):
    conn = conexao()
    with conn:
        cur = conn.execute(
            "UPDATE agendamentos SET confirmado_em = NULL, confirmado_por = NULL, confirmado_com = NULL, "
            "confirmado_meio = NULL WHERE id = ? AND status = 'agendado' AND confirmado_em IS NOT NULL", (aid,))
    return cur.rowcount


def reagendar(aid, data, hora, duracao, profissional_id, motivo, por_usuario, quando):
    """Muda data, horário, duração e/ou profissional de um atendimento ainda 'agendado', na mesma transação em
    que grava o histórico. A confirmação anterior deixa de valer (a data mudou). Devolve quantos foram alterados."""
    conn = conexao()
    with conn:
        antes = conn.execute(
            "SELECT data, hora, duracao_min, profissional_id FROM agendamentos WHERE id = ? AND status = 'agendado'",
            (aid,)).fetchone()
        if antes is None:
            return 0
        conn.execute(
            "UPDATE agendamentos SET data = ?, hora = ?, duracao_min = ?, profissional_id = ?, confirmado_em = NULL, "
            "confirmado_por = NULL, confirmado_com = NULL, confirmado_meio = NULL WHERE id = ?",
            (data, hora, duracao, profissional_id, aid))
        conn.execute(
            "INSERT INTO reagendamentos (agendamento_id, de_data, de_hora, de_duracao, de_profissional_id, "
            "para_data, para_hora, para_duracao, para_profissional_id, motivo, por_usuario, quando) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (aid, antes["data"], antes["hora"], antes["duracao_min"], antes["profissional_id"],
             data, hora, duracao, profissional_id, motivo, por_usuario, quando))
    return 1


def listar_reagendamentos(aid):
    """Histórico de remarcações do atendimento, da mais antiga para a mais recente."""
    return _linhas(conexao().execute(
        "SELECT r.id, r.de_data, r.de_hora, r.para_data, r.para_hora, r.motivo, r.por_usuario, r.quando, "
        "ud.nome AS de_profissional, up.nome AS para_profissional "
        "FROM reagendamentos r LEFT JOIN usuarios ud ON ud.id = r.de_profissional_id "
        "LEFT JOIN usuarios up ON up.id = r.para_profissional_id "
        "WHERE r.agendamento_id = ? ORDER BY r.id", (aid,)))


def listar_a_confirmar(de, ate, prof_id=None):
    """Atendimentos ainda 'agendado', sem confirmação, entre duas datas (inclusive)."""
    onde, params = _com_profissional(
        "a.status = 'agendado' AND a.data >= ? AND a.data <= ? AND a.confirmado_em IS NULL", [de, ate], prof_id)
    return _consulta_agenda(onde, params, "a.data, a.hora")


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
        "SELECT r.id, r.agendamento_id, r.data, r.tipo, r.objetivos, r.desempenho, r.observacoes, "
        "r.orientacao_familia, r.retomar, r.editado_em, r.autor_id, r.autor_especialidade_id, u.nome AS autor_nome, "
        "e.nome AS autor_especialidade, "
        "(SELECT COUNT(*) FROM relatorios_versoes v WHERE v.relatorio_id = r.id) AS versoes_anteriores "
        "FROM relatorios r LEFT JOIN usuarios u ON u.id = r.autor_id "
        "LEFT JOIN especialidades e ON e.id = r.autor_especialidade_id "
        "WHERE r.paciente_id = ? ORDER BY r.data DESC, r.id DESC", (pid,)))


def obter_relatorio(rid):
    return _uma(conexao().execute(
        "SELECT r.id, r.paciente_id, r.agendamento_id, r.data, r.tipo, r.objetivos, r.desempenho, r.observacoes, "
        "r.orientacao_familia, r.retomar, r.autor_id, r.autor_especialidade_id, r.editado_em, r.editado_por, "
        "datetime(r.criado, 'localtime') AS criado_em, u.nome AS autor_nome, e.nome AS autor_especialidade, "
        "ed.nome AS editado_por_nome "
        "FROM relatorios r LEFT JOIN usuarios u ON u.id = r.autor_id "
        "LEFT JOIN usuarios ed ON ed.id = r.editado_por "
        "LEFT JOIN especialidades e ON e.id = r.autor_especialidade_id WHERE r.id = ?", (rid,)))


CAMPOS_DA_EVOLUCAO = ("data", "tipo", "objetivos", "desempenho", "observacoes", "orientacao_familia", "retomar")


def atualizar_relatorio(rid, data, tipo, objetivos, desempenho, observacoes, orientacao_familia=None, editor_id=None,
                        retomar=None):
    """Edita o conteúdo. Autor e especialidade originais não mudam; a data e quem editou ficam gravados, e o banco
    guarda sozinho a versão anterior (gatilho relatorios_guarda_versao).
    Devolve o número da versão que passou a valer, ou None se nada mudou (aí nada é gravado)."""
    novo = dict(zip(CAMPOS_DA_EVOLUCAO, (data, tipo, objetivos, desempenho, observacoes, orientacao_familia, retomar)))
    conn = conexao()
    with conn:
        atual = conn.execute("SELECT %s FROM relatorios WHERE id = ?" % ", ".join(CAMPOS_DA_EVOLUCAO),
                             (rid,)).fetchone()
        if atual is None or all((atual[c] or "") == (novo[c] or "") for c in CAMPOS_DA_EVOLUCAO):
            return None
        conn.execute(
            "UPDATE relatorios SET data = ?, tipo = ?, objetivos = ?, desempenho = ?, observacoes = ?, "
            "orientacao_familia = ?, retomar = ?, editado_em = datetime('now','localtime'), editado_por = ? WHERE id = ?",
            (data, tipo, objetivos, desempenho, observacoes, orientacao_familia, retomar, editor_id, rid))
        anteriores = conn.execute("SELECT COUNT(*) FROM relatorios_versoes WHERE relatorio_id = ?",
                                  (rid,)).fetchone()[0]
    return anteriores + 1


def listar_versoes_relatorio(rid):
    """Versões anteriores de uma evolução, da mais recente para a mais antiga, com o nome de quem escreveu."""
    return _linhas(conexao().execute(
        "SELECT v.versao, v.data, v.tipo, v.objetivos, v.desempenho, v.observacoes, v.orientacao_familia, v.retomar, "
        "v.escrita_em, v.substituida_em, ue.nome AS escrita_por_nome, us.nome AS substituida_por_nome "
        "FROM relatorios_versoes v LEFT JOIN usuarios ue ON ue.id = v.escrita_por "
        "LEFT JOIN usuarios us ON us.id = v.substituida_por "
        "WHERE v.relatorio_id = ? ORDER BY v.versao DESC", (rid,)))


def listar_retomar(autor_id, pids):
    """{id do paciente: texto} do que este autor deixou para retomar. Vale só a última evolução DELE com cada paciente:
    se ela não tem lembrete, não aparece nada (um lembrete antigo já foi tratado)."""
    achados = {}
    for pid in set(pids):
        r = conexao().execute("SELECT retomar FROM relatorios WHERE paciente_id = ? AND autor_id = ? "
                              "ORDER BY data DESC, id DESC LIMIT 1", (pid, autor_id)).fetchone()
        if r and r["retomar"]:
            achados[pid] = r["retomar"]
    return achados


def obter_evolucao_do_atendimento(aid):
    """A evolução ligada a um atendimento (id, autor, data), ou None. Só os dados de identificação: nunca o conteúdo."""
    return _uma(conexao().execute(
        "SELECT id, paciente_id, autor_id, data FROM relatorios WHERE agendamento_id = ? ORDER BY id LIMIT 1", (aid,)))


_SEM_EVOLUCAO = ("a.status = 'realizado' AND a.data >= ? AND a.profissional_id = ? "
                 "AND NOT EXISTS (SELECT 1 FROM relatorios r WHERE r.agendamento_id = a.id)")


def listar_sem_evolucao(prof_id, desde, limite=10):
    """Atendimentos já realizados do profissional, de `desde` em diante, que ainda não têm evolução."""
    return _consulta_agenda(_SEM_EVOLUCAO, [desde, prof_id], "a.data DESC, a.hora DESC", limite)


def contar_sem_evolucao(prof_id, desde):
    return conexao().execute(
        "SELECT COUNT(*) FROM agendamentos a WHERE " + _SEM_EVOLUCAO, (desde, prof_id)).fetchone()[0]


def criar_relatorio(pid, aid, data, tipo, objetivos, desempenho, observacoes,
                    autor_id=None, autor_especialidade_id=None, orientacao_familia=None, retomar=None):
    """Grava o relatório e, se veio de um agendamento, marca-o como realizado.
    As duas operações acontecem juntas: ou as duas valem, ou nenhuma.
    A especialidade do autor fica gravada no relatório (a trava segue o relatório,
    mesmo que o profissional mude de especialidade depois)."""
    conn = conexao()
    with conn:
        conn.execute(
            "INSERT INTO relatorios (paciente_id, agendamento_id, data, tipo, objetivos, "
            "desempenho, observacoes, autor_id, autor_especialidade_id, orientacao_familia, retomar) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (pid, aid, data, tipo, objetivos, desempenho, observacoes,
             autor_id, autor_especialidade_id, orientacao_familia, retomar))
        if aid:
            conn.execute(
                "UPDATE agendamentos SET status = 'realizado' WHERE id = ? AND status = 'agendado'",
                (aid,))


# ---------- Relatórios enviados como arquivo (documentos) ----------
_DOCUMENTO_SEM_CONTEUDO = (
    "SELECT d.id, d.paciente_id, d.titulo, d.tipo, d.data, d.formato, d.tamanho, d.sha256, d.autor_id, "
    "d.autor_especialidade_id, d.enviado_em, d.removido_em, u.nome AS autor_nome, e.nome AS autor_especialidade "
    "FROM documentos d LEFT JOIN usuarios u ON u.id = d.autor_id "
    "LEFT JOIN especialidades e ON e.id = d.autor_especialidade_id ")


def listar_documentos(pid):
    """Documentos do paciente que não foram removidos, do mais recente para o mais antigo. Sem o conteúdo do arquivo."""
    return _linhas(conexao().execute(
        _DOCUMENTO_SEM_CONTEUDO + "WHERE d.paciente_id = ? AND d.removido_em IS NULL "
        "ORDER BY d.data DESC, d.id DESC", (pid,)))


def contar_documentos(pid):
    return conexao().execute(
        "SELECT COUNT(*) FROM documentos WHERE paciente_id = ? AND removido_em IS NULL", (pid,)).fetchone()[0]


def obter_documento(did):
    """Os dados do documento, sem o conteúdo do arquivo (ou None)."""
    return _uma(conexao().execute(_DOCUMENTO_SEM_CONTEUDO + "WHERE d.id = ?", (did,)))


def obter_conteudo_do_documento(did):
    """Os bytes do arquivo. Só chame depois de conferir a permissão."""
    linha = conexao().execute("SELECT conteudo FROM documentos WHERE id = ?", (did,)).fetchone()
    return bytes(linha["conteudo"]) if linha else None


def criar_documento(pid, titulo, tipo, data, formato, dados, sha256, autor_id, autor_especialidade_id, quando):
    conn = conexao()
    with conn:
        cur = conn.execute(
            "INSERT INTO documentos (paciente_id, titulo, tipo, data, formato, tamanho, sha256, conteudo, "
            "autor_id, autor_especialidade_id, enviado_em) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (pid, titulo, tipo, data, formato, len(dados), sha256, dados, autor_id, autor_especialidade_id, quando))
        return cur.lastrowid


def remover_documento(did, por, quando):
    """Tira o documento da ficha (o arquivo continua guardado). Devolve False se já estava removido."""
    conn = conexao()
    with conn:
        cur = conn.execute(
            "UPDATE documentos SET removido_em = ?, removido_por = ? WHERE id = ? AND removido_em IS NULL",
            (quando, por, did))
        return cur.rowcount == 1


# ---------- Financeiro: cobranças, pagamentos e recibos ----------
_PAGO ="COALESCE(s.pago, 0)"
_COBRANCA_SQL = (
    "SELECT c.id, c.paciente_id, c.agendamento_id, c.descricao, c.valor_centavos, c.vencimento, c.status, "
    "c.criado_em, c.criado_por, c.cancelada_em, c.cancelada_por, c.motivo_cancelamento, "
    "p.nome AS paciente_nome, a.profissional_id AS atend_profissional_id, a.data AS atend_data, "
    + _PAGO + " AS pago "
    "FROM cobrancas c JOIN pacientes p ON p.id = c.paciente_id "
    "LEFT JOIN agendamentos a ON a.id = c.agendamento_id "
    "LEFT JOIN (SELECT cobranca_id, SUM(valor_centavos) AS pago FROM pagamentos "
    "WHERE estornado_em IS NULL GROUP BY cobranca_id) s ON s.cobranca_id = c.id "
)

# situação -> condição fixa (os valores vão sempre como parâmetros)
_FILTROS_COBRANCA = {
    "abertas": "c.status = 'ativa' AND c.valor_centavos > " + _PAGO,
    "vencidas": "c.status = 'ativa' AND c.valor_centavos > " + _PAGO + " AND c.vencimento < ?",
    "pagas": "c.status = 'ativa' AND c.valor_centavos <= " + _PAGO,
    "canceladas": "c.status = 'cancelada'",
}


def _onde_cobrancas(situacao, hoje, busca, de, ate, pid, prof_id):
    condicoes, params = ["1 = 1"], []
    if situacao in _FILTROS_COBRANCA:
        condicoes.append(_FILTROS_COBRANCA[situacao])
        if situacao == "vencidas":
            params.append(hoje)
    if busca:
        condicoes.append("p.nome_chave LIKE ? ESCAPE '\\'")
        params.append("%" + busca.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
    if de:
        condicoes.append("c.vencimento >= ?")
        params.append(de)
    if ate:
        condicoes.append("c.vencimento <= ?")
        params.append(ate)
    if pid:
        condicoes.append("c.paciente_id = ?")
        params.append(pid)
    if prof_id:
        condicoes.append("a.profissional_id = ?")
        params.append(prof_id)
    return " AND ".join(condicoes), params


def listar_cobrancas(situacao="todas", hoje="", busca="", de=None, ate=None, pid=None, prof_id=None,
                     limite=50, deslocamento=0):
    """Cobranças com o total já pago. `prof_id` limita às cobranças de atendimentos daquele profissional."""
    onde, params = _onde_cobrancas(situacao, hoje, busca, de, ate, pid, prof_id)
    ordem = "c.vencimento, c.id" if situacao in ("abertas", "vencidas") else "c.vencimento DESC, c.id DESC"
    return _linhas(conexao().execute(
        _COBRANCA_SQL + "WHERE " + onde + " ORDER BY " + ordem + " LIMIT ? OFFSET ?",
        params + [int(limite), int(deslocamento)]))


def contar_cobrancas(situacao="todas", hoje="", busca="", de=None, ate=None, pid=None, prof_id=None):
    onde, params = _onde_cobrancas(situacao, hoje, busca, de, ate, pid, prof_id)
    return conexao().execute(
        "SELECT COUNT(*) FROM (" + _COBRANCA_SQL + "WHERE " + onde + ")", params).fetchone()[0]


def obter_cobranca(cid):
    return _uma(conexao().execute(_COBRANCA_SQL + "WHERE c.id = ?", (cid,)))


def obter_cobranca_do_atendimento(aid):
    """A cobrança ativa (não cancelada) ligada a um atendimento, ou None."""
    return _uma(conexao().execute(
        _COBRANCA_SQL + "WHERE c.agendamento_id = ? AND c.status = 'ativa' ORDER BY c.id LIMIT 1", (aid,)))


def resumo_financeiro(hoje, mes, prof_id=None):
    """{a_receber, vencido, recebido_no_mes} em centavos. `mes` = 'AAAA-MM'. Cobrança cancelada não conta."""
    escopo, params_escopo = ("", [])
    if prof_id:
        escopo, params_escopo = " AND a.profissional_id = ?", [prof_id]
    base = ("FROM cobrancas c LEFT JOIN agendamentos a ON a.id = c.agendamento_id "
            "LEFT JOIN (SELECT cobranca_id, SUM(valor_centavos) AS pago FROM pagamentos "
            "WHERE estornado_em IS NULL GROUP BY cobranca_id) s ON s.cobranca_id = c.id "
            "WHERE c.status = 'ativa' AND c.valor_centavos > " + _PAGO)
    conn = conexao()
    a_receber = conn.execute("SELECT COALESCE(SUM(c.valor_centavos - " + _PAGO + "), 0) " + base + escopo,
                             params_escopo).fetchone()[0]
    vencido = conn.execute("SELECT COALESCE(SUM(c.valor_centavos - " + _PAGO + "), 0) " + base +
                           " AND c.vencimento < ?" + escopo, [hoje] + params_escopo).fetchone()[0]
    n_vencidas = conn.execute("SELECT COUNT(*) " + base + " AND c.vencimento < ?" + escopo,
                              [hoje] + params_escopo).fetchone()[0]
    recebido = conn.execute(
        "SELECT COALESCE(SUM(pg.valor_centavos), 0) FROM pagamentos pg JOIN cobrancas c ON c.id = pg.cobranca_id "
        "LEFT JOIN agendamentos a ON a.id = c.agendamento_id "
        "WHERE pg.estornado_em IS NULL AND c.status = 'ativa' AND substr(pg.pago_em, 1, 7) = ?" + escopo,
        [mes] + params_escopo).fetchone()[0]
    return {"a_receber": a_receber, "vencido": vencido, "vencidas": n_vencidas, "recebido_no_mes": recebido}


def criar_cobranca(pid, aid, descricao, valor_centavos, vencimento, por, quando):
    conn = conexao()
    with conn:
        cur = conn.execute(
            "INSERT INTO cobrancas (paciente_id, agendamento_id, descricao, valor_centavos, vencimento, criado_em, criado_por) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)", (pid, aid, descricao, valor_centavos, vencimento, quando, por))
    return cur.lastrowid


def cancelar_cobranca(cid, motivo, por, quando):
    """Cancela a cobrança. Só vale se ela está ativa e SEM pagamento ativo (estorne os pagamentos antes).
    Devolve True se cancelou."""
    conn = conexao()
    with conn:
        cur = conn.execute(
            "UPDATE cobrancas SET status = 'cancelada', cancelada_em = ?, cancelada_por = ?, motivo_cancelamento = ? "
            "WHERE id = ? AND status = 'ativa' "
            "AND NOT EXISTS (SELECT 1 FROM pagamentos WHERE cobranca_id = ? AND estornado_em IS NULL)",
            (quando, por, motivo, cid, cid))
    return cur.rowcount == 1


def listar_pagamentos(cid):
    return _linhas(conexao().execute(
        "SELECT id, cobranca_id, valor_centavos, forma, pago_em, recebido_por, criado_em, estornado_em, estornado_por, "
        "motivo_estorno FROM pagamentos WHERE cobranca_id = ? ORDER BY pago_em, id", (cid,)))


def obter_pagamento(pgid):
    return _uma(conexao().execute(
        "SELECT id, cobranca_id, valor_centavos, forma, pago_em, recebido_por, criado_em, estornado_em, estornado_por, "
        "motivo_estorno FROM pagamentos WHERE id = ?", (pgid,)))


def registrar_pagamento(cid, valor_centavos, forma, pago_em, por, quando):
    """Registra um pagamento (total ou parcial). Devolve (id, None) ou (None, motivo) com motivo em
    'cobranca_inexistente', 'cobranca_cancelada', 'ja_paga', 'acima_do_saldo'.
    A conferência do saldo e a gravação acontecem juntas, sem espaço para dois pagamentos ultrapassarem o valor."""
    conn = conexao()
    conn.execute("BEGIN IMMEDIATE")
    try:
        c = conn.execute(
            "SELECT c.status, c.valor_centavos, COALESCE((SELECT SUM(valor_centavos) FROM pagamentos "
            "WHERE cobranca_id = c.id AND estornado_em IS NULL), 0) AS pago FROM cobrancas c WHERE c.id = ?",
            (cid,)).fetchone()
        erro = None
        if c is None:
            erro = "cobranca_inexistente"
        elif c["status"] == "cancelada":
            erro = "cobranca_cancelada"
        elif c["pago"] >= c["valor_centavos"]:
            erro = "ja_paga"
        elif valor_centavos > c["valor_centavos"] - c["pago"]:
            erro = "acima_do_saldo"
        if erro:
            conn.rollback()
            return None, erro
        cur = conn.execute(
            "INSERT INTO pagamentos (cobranca_id, valor_centavos, forma, pago_em, recebido_por, criado_em) "
            "VALUES (?, ?, ?, ?, ?, ?)", (cid, valor_centavos, forma, pago_em, por, quando))
        conn.commit()
        return cur.lastrowid, None
    except Exception:
        conn.rollback()
        raise


def estornar_pagamento(pgid, motivo, por, quando):
    conn = conexao()
    with conn:
        cur = conn.execute(
            "UPDATE pagamentos SET estornado_em = ?, estornado_por = ?, motivo_estorno = ? "
            "WHERE id = ? AND estornado_em IS NULL", (quando, por, motivo, pgid))
    return cur.rowcount == 1


def contar_vias_do_recibo(pgid):
    """Quantas vezes o recibo deste pagamento já foi aberto (registro de acessos)."""
    return conexao().execute(
        "SELECT COUNT(*) FROM registro_acessos WHERE evento = 'recibo_aberto' AND detalhe LIKE ?",
        ("pagamento %d,%%" % pgid,)).fetchone()[0]


def obter_responsavel_financeiro(pid):
    """O responsável marcado como financeiro (ou o primeiro cadastrado), para o recibo. None se não houver."""
    return _uma(conexao().execute(
        "SELECT id, nome, cpf, parentesco, telefone, email, financeiro FROM responsaveis WHERE paciente_id = ? "
        "ORDER BY financeiro DESC, id LIMIT 1", (pid,)))


# ---------- Registro de treino de habilidade (passo 17) ----------
class HabilidadeDuplicadaError(Exception):
    pass


def listar_habilidades(apenas_ativas=False):
    sql = ("SELECT h.id, h.nome, h.criterio, h.tentativas, h.ativo, "
           "(SELECT COUNT(*) FROM registros_habilidade r WHERE r.habilidade_id = h.id) AS registros FROM habilidades h")
    if apenas_ativas:
        sql += " WHERE h.ativo = 1"
    return _linhas(conexao().execute(sql + " ORDER BY h.nome COLLATE NOCASE"))


def obter_habilidade(hid):
    return _uma(conexao().execute(
        "SELECT id, nome, criterio, tentativas, ativo FROM habilidades WHERE id = ?", (hid,)))


def criar_habilidade(nome, criterio, tentativas, por, quando):
    conn = conexao()
    try:
        with conn:
            cur = conn.execute(
                "INSERT INTO habilidades (nome, nome_chave, criterio, tentativas, criado_em, criado_por) "
                "VALUES (?, ?, ?, ?, ?, ?)", (nome, cadastro.chave_nome(nome), criterio, tentativas, quando, por))
    except sqlite3.IntegrityError:
        raise HabilidadeDuplicadaError() from None
    return cur.lastrowid


def atualizar_habilidade(hid, nome, criterio, tentativas, ativo):
    """Muda só o catálogo: os registros já criados guardaram as próprias tentativas e o próprio critério."""
    conn = conexao()
    try:
        with conn:
            conn.execute("UPDATE habilidades SET nome = ?, nome_chave = ?, criterio = ?, tentativas = ?, ativo = ? "
                         "WHERE id = ?", (nome, cadastro.chave_nome(nome), criterio, tentativas, 1 if ativo else 0, hid))
    except sqlite3.IntegrityError:
        raise HabilidadeDuplicadaError() from None


CAMPOS_DO_REGISTRO = ("objetivo", "criterio", "dominio_pct", "dominio_sessoes",
                      "passo1_criterio", "passo1_descricao", "passo2_criterio", "passo2_descricao",
                      "passo3_criterio", "passo3_descricao", "passo4_criterio", "passo4_descricao",
                      "passo5_criterio", "passo5_descricao", "observacoes")

_REGISTRO_SQL = (
    "SELECT r.*, h.nome AS habilidade_nome, u.nome AS autor_nome, e.nome AS autor_especialidade, "
    "ed.nome AS editado_por_nome, en.nome AS encerrado_por_nome, "
    "(SELECT COUNT(*) FROM registros_habilidade_versoes v WHERE v.registro_id = r.id) AS versoes_anteriores "
    "FROM registros_habilidade r JOIN habilidades h ON h.id = r.habilidade_id "
    "LEFT JOIN usuarios u ON u.id = r.autor_id LEFT JOIN especialidades e ON e.id = r.autor_especialidade_id "
    "LEFT JOIN usuarios ed ON ed.id = r.editado_por LEFT JOIN usuarios en ON en.id = r.encerrado_por ")


def listar_registros_habilidade(pid):
    """Registros do paciente: os em andamento primeiro, depois os encerrados; os mais novos antes."""
    return _linhas(conexao().execute(
        _REGISTRO_SQL + "WHERE r.paciente_id = ? ORDER BY (r.encerrado_em IS NOT NULL), r.id DESC", (pid,)))


def obter_registro_habilidade(rid):
    return _uma(conexao().execute(_REGISTRO_SQL + "WHERE r.id = ?", (rid,)))


def criar_registro_habilidade(pid, habilidade_id, tentativas, campos, autor_id, autor_especialidade_id, quando):
    conn = conexao()
    with conn:
        cur = conn.execute(
            "INSERT INTO registros_habilidade (paciente_id, habilidade_id, tentativas, %s, autor_id, "
            "autor_especialidade_id, criado_em) VALUES (?, ?, ?, %s, ?, ?, ?)" % (
                ", ".join(CAMPOS_DO_REGISTRO), ", ".join("?" * len(CAMPOS_DO_REGISTRO))),
            (pid, habilidade_id, tentativas) + tuple(campos[c] for c in CAMPOS_DO_REGISTRO)
            + (autor_id, autor_especialidade_id, quando))
    return cur.lastrowid


def atualizar_registro_habilidade(rid, campos, editor_id, quando):
    """Edita o registro; o banco guarda sozinho a versão anterior. Devolve o número da versão que passou a valer,
    ou None se nada mudou (aí nada é gravado)."""
    conn = conexao()
    with conn:
        atual = conn.execute("SELECT %s FROM registros_habilidade WHERE id = ?" % ", ".join(CAMPOS_DO_REGISTRO),
                             (rid,)).fetchone()
        if atual is None or all(atual[c] == campos[c] for c in CAMPOS_DO_REGISTRO):
            return None
        conn.execute(
            "UPDATE registros_habilidade SET %s, editado_em = ?, editado_por = ? WHERE id = ?" % ", ".join(
                "%s = ?" % c for c in CAMPOS_DO_REGISTRO),
            tuple(campos[c] for c in CAMPOS_DO_REGISTRO) + (quando, editor_id, rid))
        anteriores = conn.execute("SELECT COUNT(*) FROM registros_habilidade_versoes WHERE registro_id = ?",
                                  (rid,)).fetchone()[0]
    return anteriores + 1


def encerrar_registro_habilidade(rid, por_id, quando):
    conn = conexao()
    with conn:
        cur = conn.execute("UPDATE registros_habilidade SET encerrado_em = ?, encerrado_por = ? "
                           "WHERE id = ? AND encerrado_em IS NULL", (quando, por_id, rid))
    return cur.rowcount == 1


def reabrir_registro_habilidade(rid):
    conn = conexao()
    with conn:
        cur = conn.execute("UPDATE registros_habilidade SET encerrado_em = NULL, encerrado_por = NULL "
                           "WHERE id = ? AND encerrado_em IS NOT NULL", (rid,))
    return cur.rowcount == 1


def listar_versoes_registro_habilidade(rid):
    return _linhas(conexao().execute(
        "SELECT v.*, ue.nome AS escrita_por_nome, us.nome AS substituida_por_nome "
        "FROM registros_habilidade_versoes v LEFT JOIN usuarios ue ON ue.id = v.escrita_por "
        "LEFT JOIN usuarios us ON us.id = v.substituida_por WHERE v.registro_id = ? ORDER BY v.versao DESC", (rid,)))


_SESSAO_SQL = (
    "SELECT s.id, s.registro_id, s.agendamento_id, s.data, s.linha_de_base, s.passo, s.acertos, s.observacao, "
    "s.autor_id, s.criado_em, s.editado_em, u.nome AS autor_nome, "
    "(SELECT COUNT(*) FROM registros_sessoes_versoes v WHERE v.sessao_id = s.id) AS versoes_anteriores "
    "FROM registros_sessoes s LEFT JOIN usuarios u ON u.id = s.autor_id ")


def listar_sessoes_registro(rid):
    """Sessões na ordem do gráfico: linha de base primeiro, depois por data."""
    return _linhas(conexao().execute(
        _SESSAO_SQL + "WHERE s.registro_id = ? ORDER BY s.linha_de_base DESC, s.data, s.id", (rid,)))


def obter_sessao_registro(sid):
    return _uma(conexao().execute(_SESSAO_SQL + "WHERE s.id = ?", (sid,)))


def obter_sessao_do_atendimento(rid, aid):
    return _uma(conexao().execute(_SESSAO_SQL + "WHERE s.registro_id = ? AND s.agendamento_id = ?", (rid, aid)))


def listar_sessoes_dos_atendimentos(aids):
    """Sessões ligadas a uma lista de atendimentos, com o registro (para a aba Evoluções)."""
    aids = [a for a in aids if a]
    if not aids:
        return []
    return _linhas(conexao().execute(
        "SELECT s.agendamento_id, s.acertos, s.linha_de_base, s.passo, r.id AS registro_id, r.tentativas, "
        "r.autor_id, r.autor_especialidade_id, h.nome AS habilidade_nome "
        "FROM registros_sessoes s JOIN registros_habilidade r ON r.id = s.registro_id "
        "JOIN habilidades h ON h.id = r.habilidade_id WHERE s.agendamento_id IN (%s) ORDER BY s.id"
        % ", ".join("?" * len(aids)), aids))


def criar_sessao_registro(rid, aid, data, linha_de_base, passo, acertos, observacao, autor_id, quando):
    conn = conexao()
    with conn:
        cur = conn.execute(
            "INSERT INTO registros_sessoes (registro_id, agendamento_id, data, linha_de_base, passo, acertos, "
            "observacao, autor_id, criado_em) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (rid, aid, data, 1 if linha_de_base else 0, passo, acertos, observacao, autor_id, quando))
    return cur.lastrowid


def atualizar_sessao_registro(sid, data, linha_de_base, passo, acertos, observacao, editor_id, quando):
    """Devolve o número da versão que passou a valer, ou None se nada mudou."""
    novo = {"data": data, "linha_de_base": 1 if linha_de_base else 0, "passo": passo, "acertos": acertos,
            "observacao": observacao}
    conn = conexao()
    with conn:
        atual = conn.execute("SELECT data, linha_de_base, passo, acertos, observacao FROM registros_sessoes "
                             "WHERE id = ?", (sid,)).fetchone()
        if atual is None or all(atual[c] == novo[c] for c in novo):
            return None
        conn.execute("UPDATE registros_sessoes SET data = ?, linha_de_base = ?, passo = ?, acertos = ?, observacao = ?, "
                     "editado_em = ?, editado_por = ? WHERE id = ?",
                     (data, novo["linha_de_base"], passo, acertos, observacao, quando, editor_id, sid))
        anteriores = conn.execute("SELECT COUNT(*) FROM registros_sessoes_versoes WHERE sessao_id = ?",
                                  (sid,)).fetchone()[0]
    return anteriores + 1


def listar_versoes_sessao_registro(sid):
    return _linhas(conexao().execute(
        "SELECT v.*, ue.nome AS escrita_por_nome FROM registros_sessoes_versoes v "
        "LEFT JOIN usuarios ue ON ue.id = v.escrita_por WHERE v.sessao_id = ? ORDER BY v.versao DESC", (sid,)))


# ---------- RH: colaboradores (só o administrador; veja permissoes.pode_gerir_rh) ----------
class ColaboradorDuplicadoError(Exception):
    """Já existe um colaborador com este CPF."""


_CAMPOS_COLABORADOR = ("nome", "cpf", "rg", "nascimento", "profissao", "conselho_sigla", "conselho_numero",
                       "conselho_uf", "cargo", "telefone", "email", "admissao", "desligamento", "ativo")


def listar_colaboradores(incluir_inativos=False):
    onde = "" if incluir_inativos else "WHERE ativo = 1 "
    return _linhas(conexao().execute(
        "SELECT id, nome, profissao, cargo, conselho_sigla, conselho_numero, conselho_uf, admissao, ativo "
        "FROM colaboradores " + onde + "ORDER BY ativo DESC, nome COLLATE NOCASE"))


def contar_colaboradores(apenas_ativos=True):
    sql = "SELECT COUNT(*) FROM colaboradores" + (" WHERE ativo = 1" if apenas_ativos else "")
    return conexao().execute(sql).fetchone()[0]


def obter_colaborador(cid):
    return _uma(conexao().execute("SELECT * FROM colaboradores WHERE id = ?", (cid,)))


def criar_colaborador(dados, por, quando):
    valores = [dados.get(c) for c in _CAMPOS_COLABORADOR]
    valores[_CAMPOS_COLABORADOR.index("ativo")] = 1 if dados.get("ativo", True) else 0
    conn = conexao()
    try:
        with conn:
            cur = conn.execute(
                "INSERT INTO colaboradores (%s, criado_em, criado_por) VALUES (%s)"
                % (", ".join(_CAMPOS_COLABORADOR), ", ".join("?" * (len(_CAMPOS_COLABORADOR) + 2))),
                valores + [quando, por])
    except sqlite3.IntegrityError:
        raise ColaboradorDuplicadoError() from None
    return cur.lastrowid


def atualizar_colaborador(cid, dados, por, quando):
    valores = [dados.get(c) for c in _CAMPOS_COLABORADOR]
    valores[_CAMPOS_COLABORADOR.index("ativo")] = 1 if dados.get("ativo") else 0
    conn = conexao()
    try:
        with conn:
            conn.execute(
                "UPDATE colaboradores SET %s, atualizado_em = ?, atualizado_por = ? WHERE id = ?"
                % ", ".join("%s = ?" % c for c in _CAMPOS_COLABORADOR),
                valores + [quando, por, cid])
    except sqlite3.IntegrityError:
        raise ColaboradorDuplicadoError() from None


def colaborador_com_cpf(cpf, excluir_id=None):
    """O colaborador que já usa este CPF (para mostrar o link na mensagem de erro), ou None."""
    return _uma(conexao().execute("SELECT id, nome, ativo FROM colaboradores WHERE cpf = ? AND id IS NOT ?",
                                  (cpf, excluir_id)))


# ---------- Fechamento do mês ----------
def listar_sessoes_do_mes(mes, prof_id=None, pid=None):
    """Atendimentos realizados e faltas do mês ('AAAA-MM'), com o valor da sessão do paciente e a cobrança ativa, se houver."""
    onde, params = "a.status IN ('realizado', 'faltou') AND substr(a.data, 1, 7) = ?", [mes]
    onde, params = _com_profissional(onde, params, prof_id)
    if pid:
        onde, params = onde + " AND a.paciente_id = ?", params + [pid]
    return _linhas(conexao().execute(
        "SELECT a.id, a.data, a.hora, a.tipo, a.status, a.paciente_id, p.nome, p.ativo, p.forma_pagamento, "
        "p.valor_sessao_centavos AS valor_sessao, c.id AS cobranca_id, c.valor_centavos, "
        "COALESCE((SELECT SUM(valor_centavos) FROM pagamentos WHERE cobranca_id = c.id AND estornado_em IS NULL), 0) AS pago "
        "FROM agendamentos a JOIN pacientes p ON p.id = a.paciente_id "
        "LEFT JOIN cobrancas c ON c.id = (SELECT MIN(id) FROM cobrancas WHERE agendamento_id = a.id AND status = 'ativa') "
        "WHERE " + onde + " ORDER BY p.nome COLLATE NOCASE, p.id, a.data, a.hora", params))


def contar_pacientes_a_fechar(mes):
    """Pacientes particulares com valor definido e sessão realizada no mês ainda sem cobrança."""
    return conexao().execute(
        "SELECT COUNT(DISTINCT a.paciente_id) FROM agendamentos a JOIN pacientes p ON p.id = a.paciente_id "
        "WHERE a.status = 'realizado' AND substr(a.data, 1, 7) = ? AND p.forma_pagamento = 'particular' "
        "AND p.valor_sessao_centavos IS NOT NULL "
        "AND NOT EXISTS (SELECT 1 FROM cobrancas c WHERE c.agendamento_id = a.id AND c.status = 'ativa')",
        (mes,)).fetchone()[0]


def definir_valor_sessao(pid, centavos):
    conn = conexao()
    with conn:
        conn.execute("UPDATE pacientes SET valor_sessao_centavos = ? WHERE id = ?", (centavos, pid))


def criar_cobrancas_do_fechamento(itens, vencimento, por, quando):
    """Cria uma cobrança por sessão, tudo ou nada. `itens` = [(pid, aid, descricao, centavos)]. Uma sessão que já ganhou
    cobrança ativa nesse meio-tempo é pulada. Devolve [(id da cobrança, pid, centavos)]."""
    conn = conexao()
    criadas = []
    conn.execute("BEGIN IMMEDIATE")
    try:
        for pid, aid, descricao, centavos in itens:
            cur = conn.execute(
                "INSERT INTO cobrancas (paciente_id, agendamento_id, descricao, valor_centavos, vencimento, criado_em, "
                "criado_por) SELECT ?, ?, ?, ?, ?, ?, ? WHERE NOT EXISTS "
                "(SELECT 1 FROM cobrancas WHERE agendamento_id = ? AND status = 'ativa')",
                (pid, aid, descricao, centavos, vencimento, quando, por, aid))
            if cur.rowcount == 1:
                criadas.append((cur.lastrowid, pid, centavos))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return criadas


def quitar_cobrancas(cids, esperado, forma, pago_em, por, quando):
    """Paga o saldo de todas as cobranças, tudo ou nada. Só vale se a soma dos saldos for o `esperado` que estava na tela
    (alguém pode ter registrado um pagamento antes). Devolve [(id do pagamento, id da cobrança, centavos)] ou None."""
    conn = conexao()
    feitos, total = [], 0
    conn.execute("BEGIN IMMEDIATE")
    try:
        for cid in cids:
            c = conn.execute(
                "SELECT c.status, c.valor_centavos - COALESCE((SELECT SUM(valor_centavos) FROM pagamentos "
                "WHERE cobranca_id = c.id AND estornado_em IS NULL), 0) AS saldo FROM cobrancas c WHERE c.id = ?",
                (cid,)).fetchone()
            if c is None or c["status"] != "ativa" or c["saldo"] <= 0:
                continue
            cur = conn.execute("INSERT INTO pagamentos (cobranca_id, valor_centavos, forma, pago_em, recebido_por, criado_em) "
                               "VALUES (?, ?, ?, ?, ?, ?)", (cid, c["saldo"], forma, pago_em, por, quando))
            feitos.append((cur.lastrowid, cid, c["saldo"]))
            total += c["saldo"]
        if not feitos or total != esperado:
            conn.rollback()
            return None
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return feitos


# ---------- Lista de espera ----------
def listar_espera():
    """Quem espera e quem já foi chamado (os encerrados ficam guardados, mas não aparecem)."""
    return _linhas(conexao().execute("SELECT * FROM lista_espera WHERE situacao != 'encerrado' ORDER BY id"))


def contar_espera():
    return conexao().execute("SELECT COUNT(*) FROM lista_espera WHERE situacao = 'esperando'").fetchone()[0]


def criar_espera(nome, telefone, servico, melhor_horario, origem, por, quando):
    conn = conexao()
    with conn:
        cur = conn.execute(
            "INSERT INTO lista_espera (nome, telefone, servico, melhor_horario, origem, criado_em, criado_por) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)", (nome, telefone, servico, melhor_horario, origem, quando, por))
    return cur.lastrowid


def mudar_espera(eid, situacao, quando):
    conn = conexao()
    with conn:
        cur = conn.execute("UPDATE lista_espera SET situacao = ?, atualizado_em = ? WHERE id = ? AND situacao != 'encerrado' "
                           "AND situacao != ?", (situacao, quando, eid, situacao))
    return cur.rowcount == 1
