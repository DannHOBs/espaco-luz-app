"""RH, passo 1: tabelas novas (migração 13 -> 14) e regra de permissão. Somente dados fictícios.

Confere que a migração não perde nada e faz a cópia antes, e que o próprio banco protege o RH:
colaborador não se apaga, documento só se remove da ficha, salário só se cancela (nunca muda de valor)."""
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import db, permissoes

CPF_FICTICIO = "00000000191"          # CPF de teste, válido no cálculo, que não pertence a ninguém
AGORA = "2026-12-03T10:00:00"
PDF_FICTICIO = b"%PDF-1.4 documento ficticio de teste"


def consultar(caminho, sql, params=()):
    conn = sqlite3.connect(caminho)
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


class TesteMigracaoParaAVersao14(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.mkdtemp()
        self.caminho = str(Path(self.pasta) / "espacoluz.db")
        with mock.patch.object(db, "VERSAO_ESQUEMA", 13):
            db.preparar_banco(self.caminho)
        conn = sqlite3.connect(self.caminho)
        conn.execute("INSERT INTO pacientes (nome, servico, nome_chave) VALUES ('Ana Ficticia', 'ABA', 'ana ficticia')")
        conn.commit()
        conn.close()

    def tearDown(self):
        shutil.rmtree(self.pasta, ignore_errors=True)

    def test_migra_sem_perder_nada_e_com_copia_antes(self):
        self.assertEqual(consultar(self.caminho, "PRAGMA user_version")[0][0], 13)
        db.preparar_banco(self.caminho)
        self.assertGreaterEqual(db.VERSAO_ESQUEMA, 14)
        self.assertEqual(consultar(self.caminho, "PRAGMA user_version")[0][0], db.VERSAO_ESQUEMA)
        self.assertEqual(consultar(self.caminho, "SELECT nome FROM pacientes"), [("Ana Ficticia",)])
        tabelas = {r[0] for r in consultar(self.caminho, "SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertTrue({"colaboradores", "colaboradores_documentos", "colaboradores_salarios"} <= tabelas)
        copias = list((Path(self.pasta) / "backups").glob("antes-da-migracao-v13-para-v15-*.db"))
        self.assertEqual(len(copias), 1)
        self.assertEqual(consultar(str(copias[0]), "PRAGMA user_version")[0][0], 13)

    def test_banco_novo_ja_nasce_com_o_rh(self):
        outro = str(Path(self.pasta) / "novo.db")
        db.preparar_banco(outro)
        self.assertEqual(consultar(outro, "PRAGMA user_version")[0][0], db.VERSAO_ESQUEMA)
        self.assertEqual(consultar(outro, "SELECT COUNT(*) FROM colaboradores")[0][0], 0)


class TesteProtecoesDoBanco(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.mkdtemp()
        self.caminho = str(Path(self.pasta) / "espacoluz.db")
        db.preparar_banco(self.caminho)
        self.conn = sqlite3.connect(self.caminho)
        self.conn.execute(
            "INSERT INTO colaboradores (nome, cpf, profissao, conselho_sigla, conselho_numero, conselho_uf, criado_em, "
            "criado_por) VALUES ('Bia Ficticia', ?, 'Psicóloga', 'CRP', '06/00000', 'SP', ?, 'admin')",
            (CPF_FICTICIO, AGORA))
        self.conn.execute(
            "INSERT INTO colaboradores_documentos (colaborador_id, tipo, titulo, formato, tamanho, sha256, conteudo, "
            "enviado_em, enviado_por) VALUES (1, 'rg', 'RG ficticio', 'pdf', ?, 'x', ?, ?, 'admin')",
            (len(PDF_FICTICIO), PDF_FICTICIO, AGORA))
        self.conn.execute(
            "INSERT INTO colaboradores_salarios (colaborador_id, valor_centavos, vigente_desde, registrado_em, "
            "registrado_por) VALUES (1, 350000, '2026-01-01', ?, 'admin')", (AGORA,))
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        shutil.rmtree(self.pasta, ignore_errors=True)

    def recusa(self, sql, params=()):
        with self.assertRaises(sqlite3.DatabaseError):
            self.conn.execute(sql, params)
        self.conn.rollback()

    def test_colaborador_nao_se_apaga_mas_se_desativa(self):
        self.recusa("DELETE FROM colaboradores WHERE id = 1")
        self.conn.execute("UPDATE colaboradores SET ativo = 0, desligamento = '2026-11-30' WHERE id = 1")
        self.assertEqual(self.conn.execute("SELECT ativo FROM colaboradores").fetchone()[0], 0)

    def test_cpf_unico_e_so_com_11_digitos(self):
        base = ("INSERT INTO colaboradores (nome, cpf, profissao, criado_em, criado_por) "
                "VALUES ('Outro Ficticio', ?, 'Recepcionista', ?, 'admin')")
        self.recusa(base, (CPF_FICTICIO, AGORA))              # repetido
        self.recusa(base, ("000.000.001-91", AGORA))          # com pontos
        self.recusa(base, ("123", AGORA))                     # curto

    def test_documento_so_se_remove_da_ficha(self):
        self.recusa("DELETE FROM colaboradores_documentos WHERE id = 1")
        self.recusa("UPDATE colaboradores_documentos SET conteudo = x'00' WHERE id = 1")
        self.recusa("UPDATE colaboradores_documentos SET tipo = 'cpf' WHERE id = 1")
        self.recusa("INSERT INTO colaboradores_documentos (colaborador_id, tipo, titulo, formato, tamanho, sha256, "
                    "conteudo, enviado_em, enviado_por) VALUES (1, 'rg', 'x', 'exe', 1, 'x', x'00', ?, 'admin')",
                    (AGORA,))
        self.conn.execute("UPDATE colaboradores_documentos SET removido_em = ?, removido_por = 'admin' WHERE id = 1",
                          (AGORA,))
        self.recusa("UPDATE colaboradores_documentos SET removido_em = NULL WHERE id = 1")   # não volta

    def test_salario_so_se_cancela_e_nunca_muda_de_valor(self):
        self.recusa("DELETE FROM colaboradores_salarios WHERE id = 1")
        self.recusa("UPDATE colaboradores_salarios SET valor_centavos = 1 WHERE id = 1")
        self.recusa("UPDATE colaboradores_salarios SET vigente_desde = '2025-01-01' WHERE id = 1")
        self.recusa("INSERT INTO colaboradores_salarios (colaborador_id, valor_centavos, vigente_desde, registrado_em, "
                    "registrado_por) VALUES (1, 0, '2026-02-01', ?, 'admin')", (AGORA,))
        self.conn.execute("UPDATE colaboradores_salarios SET cancelado_em = ?, cancelado_por = 'admin', "
                          "motivo_cancelamento = 'Valor digitado errado' WHERE id = 1", (AGORA,))
        self.recusa("UPDATE colaboradores_salarios SET cancelado_em = NULL WHERE id = 1")


class TestePermissaoDoRH(unittest.TestCase):
    def test_so_o_administrador_mexe_no_rh(self):
        admin = {"id": 1, "perfil": "administrador", "especialidade_id": None}
        recep = {"id": 2, "perfil": "recepcao", "especialidade_id": None}
        prof = {"id": 3, "perfil": "profissional", "especialidade_id": 1, "acesso_financeiro": 1}
        self.assertTrue(permissoes.pode_gerir_rh(admin))
        self.assertFalse(permissoes.pode_gerir_rh(recep))
        self.assertFalse(permissoes.pode_gerir_rh(prof))     # nem o profissional com acesso ao financeiro


if __name__ == "__main__":
    unittest.main()
