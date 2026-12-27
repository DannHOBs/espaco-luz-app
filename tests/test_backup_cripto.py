"""Backup: criptografia, pacote, conferência do banco e arquivos da pasta."""
import io
import json
import os
import shutil
import sqlite3
import tempfile
import time
import unittest
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from app import backup, create_app, db
from tests.test_app import HASH_TESTE

SENHA = "uma-senha-de-backup-123"


def com_scrypt_rapido(caso):
    """Os testes usam um scrypt barato (o formato guarda o custo no cabeçalho, então abre igual)."""
    parar = mock.patch.object(backup, "LOG2_N", 10)
    parar.start()
    caso.addCleanup(parar.stop)


class TesteCriptografia(unittest.TestCase):
    def setUp(self):
        com_scrypt_rapido(self)

    def test_ida_e_volta_com_varios_tamanhos(self):
        for n in (0, 1, 15, 1000, 1024 * 1024):
            dados = os.urandom(n)
            self.assertEqual(backup.decifrar(backup.cifrar(dados, SENHA), SENHA), dados, n)

    def test_cada_backup_usa_sal_e_nonce_novos(self):
        a, b = backup.cifrar(b"mesmo conteudo", SENHA), backup.cifrar(b"mesmo conteudo", SENHA)
        self.assertNotEqual(a, b)
        self.assertNotEqual(a[backup.TAMANHO_CABECALHO - 28:backup.TAMANHO_CABECALHO - 12], b[backup.TAMANHO_CABECALHO - 28:backup.TAMANHO_CABECALHO - 12])   # sal
        self.assertNotEqual(a[-40:], b[-40:])

    def test_senha_errada_e_recusada(self):
        blob = backup.cifrar(b"segredo", SENHA)
        for errada in ("outra-senha-qualquer", SENHA + "x", SENHA[:-1], SENHA.upper(), ""):
            with self.assertRaises(backup.SenhaIncorretaError, msg=errada):
                backup.decifrar(blob, errada)

    def test_senha_com_acentos_e_simbolos(self):
        senha = "Sênha-ção-💡-ñ-12345"
        self.assertEqual(backup.decifrar(backup.cifrar(b"x", senha), senha), b"x")

    def test_formato_do_cabecalho(self):
        blob = backup.cifrar(b"x", SENHA)
        self.assertEqual(backup.TAMANHO_CABECALHO, 40)
        self.assertTrue(blob.startswith(b"ELUZBAK\x01"))
        self.assertEqual(blob[8:12], bytes([1, 10, backup.R, backup.P]))
        self.assertEqual(len(blob), 40 + 1 + 16)               # cabeçalho + dados + etiqueta de autenticação

    def test_arquivo_nao_mostra_o_conteudo_nem_a_senha(self):
        conteudo = b"Maria da Silva diagnostico confidencial SQLite format 3"
        blob = backup.cifrar(conteudo * 20, SENHA)
        for trecho in (b"Maria", b"diagnostico", b"SQLite", SENHA.encode()):
            self.assertNotIn(trecho, blob)

    def test_qualquer_byte_do_cabecalho_alterado_faz_a_abertura_falhar(self):
        blob = bytearray(backup.cifrar(b"dados importantes", SENHA))
        for i in range(backup.TAMANHO_CABECALHO):
            ruim = bytearray(blob)
            ruim[i] ^= 0x01
            with self.assertRaises((backup.ArquivoInvalidoError, backup.SenhaIncorretaError), msg="byte %d" % i):
                backup.decifrar(bytes(ruim), SENHA)

    def test_alterar_o_conteudo_cifrado_ou_a_etiqueta_falha(self):
        blob = bytearray(backup.cifrar(b"dados importantes" * 10, SENHA))
        for i in (backup.TAMANHO_CABECALHO, backup.TAMANHO_CABECALHO + 5, len(blob) // 2, len(blob) - 17, len(blob) - 1):
            ruim = bytearray(blob)
            ruim[i] ^= 0x80
            with self.assertRaises(backup.SenhaIncorretaError, msg="byte %d" % i):
                backup.decifrar(bytes(ruim), SENHA)

    def test_arquivo_cortado_ou_com_sobra_falha(self):
        blob = backup.cifrar(b"dados importantes" * 10, SENHA)
        for tamanho in (0, 5, 39, 40, 55, len(blob) - 1, len(blob) // 2):
            with self.assertRaises(backup.BackupErro, msg=str(tamanho)):
                backup.decifrar(blob[:tamanho], SENHA)
        with self.assertRaises(backup.BackupErro):
            backup.decifrar(blob + b"\x00", SENHA)

    def test_arquivo_que_nao_e_backup(self):
        for lixo in (b"", b"texto qualquer " * 20, os.urandom(200), b"PK\x03\x04" + os.urandom(100), b"ELUZBAK" + b"\x02" * 100):
            with self.assertRaises(backup.ArquivoInvalidoError):
                backup.decifrar(lixo, SENHA)

    def test_cabecalho_de_duas_copias_nao_pode_ser_trocado(self):
        a, b = backup.cifrar(b"A" * 100, SENHA), backup.cifrar(b"B" * 100, SENHA)
        misturado = a[:backup.TAMANHO_CABECALHO] + b[backup.TAMANHO_CABECALHO:]
        with self.assertRaises(backup.SenhaIncorretaError):
            backup.decifrar(misturado, SENHA)

    def test_parametros_absurdos_no_cabecalho_sao_recusados_sem_travar(self):
        blob = bytearray(backup.cifrar(b"x" * 50, SENHA))
        casos = {"log2n 30 (gastaria muita memória)": (9, 30), "log2n 5": (9, 5), "r 200": (10, 200), "p 200": (11, 200), "p 0": (11, 0), "r 0": (10, 0)}
        for nome, (pos, valor) in casos.items():
            ruim = bytearray(blob)
            ruim[pos] = valor
            t = time.time()
            with self.assertRaises(backup.ArquivoInvalidoError, msg=nome):
                backup.decifrar(bytes(ruim), SENHA)
            self.assertLess(time.time() - t, 1.0, nome)
        ruim = bytearray(blob)
        ruim[8] = 9                                          # método de derivação desconhecido
        with self.assertRaises(backup.ArquivoInvalidoError):
            backup.decifrar(bytes(ruim), SENHA)

    def test_abre_pelo_custo_gravado_no_arquivo_e_nao_pelo_atual_do_programa(self):
        blob = backup.cifrar(b"dados", SENHA)               # gravado com custo 10
        with mock.patch.object(backup, "LOG2_N", 14):       # o programa "evoluiu" para um custo maior
            self.assertEqual(backup.decifrar(blob, SENHA), b"dados")
            self.assertEqual(backup.cifrar(b"x", SENHA)[9], 14)

    def test_senha_vazia_ou_curta_nao_passa_na_regra_do_programa(self):
        v = backup.validar_senha_do_backup
        self.assertEqual(v("", ""), "senha_curta")
        self.assertEqual(v("a" * 11, "a" * 11), "senha_curta")
        self.assertEqual(v("a" * 12, "a" * 12), None)
        self.assertEqual(v("a" * 12, "a" * 13), "senha_diferente")
        self.assertEqual(v("a" * 300, "a" * 300), "senha_longa")


class TesteCustoDaSenha(unittest.TestCase):
    """Sem o scrypt barato: confere o custo de verdade."""
    def test_custo_padrao_e_alto_e_demora_um_pouco(self):
        self.assertGreaterEqual(backup.LOG2_N, 15)
        self.assertGreaterEqual(backup.SENHA_MINIMA, 12)
        t = time.time()
        blob = backup.cifrar(b"x", SENHA)
        self.assertEqual(blob[9], backup.LOG2_N)
        self.assertGreater(time.time() - t, 0.03)            # lento de propósito
        self.assertEqual(backup.decifrar(blob, SENHA), b"x")


# ======================================================================
class BaseComBanco(unittest.TestCase):
    def setUp(self):
        com_scrypt_rapido(self)
        self.pasta = tempfile.mkdtemp()
        self.app = create_app(pasta_dados=self.pasta, demo=True)
        self.banco = Path(self.pasta) / "espacoluz.db"
        self.backups = Path(self.pasta) / "backups"

    def tearDown(self):
        shutil.rmtree(self.pasta, ignore_errors=True)

    def sobras(self):
        """Arquivos temporários esquecidos na pasta de dados."""
        return sorted(p.name for p in Path(self.pasta).iterdir() if p.suffix in (".db", ".parcial", ".tmp") and p.name != "espacoluz.db")


def banco_em_bytes(preparar=None, versao=None):
    """Um banco SQLite novo (com o esquema atual) como bytes, para montar backups de teste."""
    pasta = tempfile.mkdtemp()
    try:
        caminho = Path(pasta) / "x.db"
        db.preparar_banco(str(caminho))
        conn = sqlite3.connect(caminho)
        conn.execute("INSERT INTO usuarios (usuario, nome, senha_hash, perfil) VALUES ('adm', 'Adm', ?, 'administrador')", (HASH_TESTE,))
        if preparar:
            preparar(conn)
        if versao is not None:
            conn.execute("PRAGMA user_version = %d" % versao)
        conn.commit()
        conn.close()
        return caminho.read_bytes()
    finally:
        shutil.rmtree(pasta, ignore_errors=True)


def pacote_com(dados_do_banco, meta=None, extra=None):
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, "w") as z:
        z.writestr("metadata.json", json.dumps(meta or {"formato": 1}))
        z.writestr("espacoluz.db", dados_do_banco)
        for nome, conteudo in (extra or {}).items():
            z.writestr(nome, conteudo)
    return saida.getvalue()


class TestePacote(BaseComBanco):
    def test_pacote_tem_metadados_e_um_banco_valido(self):
        meta, dados = backup.abrir_pacote(backup.criar_pacote(self.banco, datetime(2030, 1, 2, 3, 4, 5)))
        self.assertEqual(meta["criado_em"], "2030-01-02T03:04:05")
        self.assertEqual(meta["esquema_do_banco"], db.VERSAO_ESQUEMA)
        self.assertEqual(meta["programa"], "Espaço Luz")
        self.assertTrue(dados.startswith(b"SQLite format 3\x00"))
        self.assertEqual(self.sobras(), [])

    def test_banco_dentro_do_pacote_tem_os_mesmos_dados(self):
        _, dados = backup.abrir_pacote(backup.criar_pacote(self.banco))
        fd, tmp = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            Path(tmp).write_bytes(dados)
            conn = sqlite3.connect(tmp)
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM pacientes").fetchone()[0], 2)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM usuarios").fetchone()[0], 4)
            conn.close()
        finally:
            os.unlink(tmp)

    def test_pacote_nao_leva_a_chave_da_sessao_nem_outros_arquivos(self):
        with zipfile.ZipFile(io.BytesIO(backup.criar_pacote(self.banco))) as z:
            self.assertEqual(sorted(z.namelist()), ["espacoluz.db", "metadata.json"])

    def test_pacotes_estranhos_sao_recusados(self):
        banco = banco_em_bytes()
        ruins = {
            "arquivo a mais": pacote_com(banco, extra={"outro.txt": "x"}),
            "caminho com pasta": pacote_com(banco, extra={"../fora.db": "x"}),
            "não é zip": b"isto nao e um zip",
            "vazio": b"",
        }
        for nome, dados in ruins.items():
            with self.assertRaises(backup.ArquivoInvalidoError, msg=nome):
                backup.abrir_pacote(dados)
        sem_meta = io.BytesIO()
        with zipfile.ZipFile(sem_meta, "w") as z:
            z.writestr("espacoluz.db", banco)
        with self.assertRaises(backup.ArquivoInvalidoError):
            backup.abrir_pacote(sem_meta.getvalue())
        with self.assertRaises(backup.ArquivoInvalidoError):
            backup.abrir_pacote(pacote_com(banco, meta=None).replace(b'{"formato": 1}', b'{"formato": '))   # JSON quebrado

    def test_banco_grande_demais_para_ser_valido_e_recusado(self):
        with mock.patch.object(backup, "LIMITE_BANCO", 1000):
            with self.assertRaises(backup.ArquivoInvalidoError):
                backup.abrir_pacote(pacote_com(banco_em_bytes()))


class TesteConferenciaDoBanco(BaseComBanco):
    def conferir(self, dados, versao_maxima=None):
        fd, tmp = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            Path(tmp).write_bytes(dados)
            return backup.conferir_banco(tmp, versao_maxima or db.VERSAO_ESQUEMA)
        finally:
            os.unlink(tmp)

    def test_banco_bom_devolve_resumo(self):
        info = self.conferir(banco_em_bytes())
        self.assertEqual(info["esquema_do_banco"], db.VERSAO_ESQUEMA)
        self.assertEqual(info["contagens"], {"pacientes": 0, "usuarios": 1, "atendimentos": 0, "relatorios": 0})

    def test_versao_mais_nova_que_o_programa(self):
        with self.assertRaisesRegex(backup.BackupIncompativelError, "versão mais nova"):
            self.conferir(banco_em_bytes(versao=db.VERSAO_ESQUEMA + 1))

    def test_versao_mais_antiga_e_aceita(self):
        self.assertEqual(self.conferir(banco_em_bytes(versao=2))["esquema_do_banco"], 2)

    def test_sem_administrador_ativo_nao_pode_ser_restaurado(self):
        def sem_admin(conn):
            conn.execute("UPDATE usuarios SET ativo = 0")
        with self.assertRaisesRegex(backup.BackupIncompativelError, "nenhum administrador ativo"):
            self.conferir(banco_em_bytes(sem_admin))
        def so_recepcao(conn):
            conn.execute("UPDATE usuarios SET perfil = 'recepcao'")
        with self.assertRaisesRegex(backup.BackupIncompativelError, "nenhum administrador ativo"):
            self.conferir(banco_em_bytes(so_recepcao))

    def test_banco_da_versao_1_conta_qualquer_usuario_ativo(self):
        pasta = tempfile.mkdtemp()
        try:
            caminho = Path(pasta) / "v1.db"
            conn = sqlite3.connect(caminho)
            conn.executescript(db.ESQUEMA_V1)
            conn.execute("INSERT INTO usuarios (usuario, senha_hash) VALUES ('u', 'h')")
            conn.execute("PRAGMA user_version = 1")
            conn.commit()
            conn.close()
            self.assertEqual(backup.conferir_banco(caminho, db.VERSAO_ESQUEMA)["esquema_do_banco"], 1)
        finally:
            shutil.rmtree(pasta, ignore_errors=True)

    def test_tabela_faltando(self):
        def sem_pacientes(conn):
            conn.execute("DROP TABLE relatorios")
        with self.assertRaisesRegex(backup.BackupIncompativelError, "incompleto"):
            self.conferir(banco_em_bytes(sem_pacientes))

    def test_arquivo_que_nao_e_banco_ou_esta_danificado(self):
        bom = banco_em_bytes()
        for nome, dados in {"lixo": b"isto nao e um banco" * 100, "vazio": b"", "cortado": bom[: len(bom) // 2],
                            "miolo corrompido": bom[:4096] + os.urandom(4096) + bom[8192:]}.items():
            with self.assertRaises(backup.BackupIncompativelError, msg=nome):
                self.conferir(dados)

    def test_conferir_nao_altera_o_arquivo(self):
        fd, tmp = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            Path(tmp).write_bytes(banco_em_bytes())
            antes = Path(tmp).read_bytes()
            backup.conferir_banco(tmp, db.VERSAO_ESQUEMA)
            self.assertEqual(Path(tmp).read_bytes(), antes)
        finally:
            os.unlink(tmp)


class TesteArquivosDaPasta(BaseComBanco):
    def test_criar_backup_gera_arquivo_com_nome_padrao_e_so_apos_completo(self):
        agora = datetime(2030, 5, 6, 7, 8, 9)
        r = backup.criar_backup(self.banco, self.backups, SENHA, agora=agora)
        self.assertEqual(r["arquivo"].name, "espacoluz-20300506-070809.eluzbak")
        self.assertTrue(r["arquivo"].read_bytes().startswith(backup.MAGICO_V2))
        self.assertEqual([p.name for p in self.backups.iterdir()], [r["arquivo"].name])     # nada de .parcial sobrando
        self.assertEqual(self.sobras(), [])

    def test_dois_backups_no_mesmo_segundo_nao_se_sobrescrevem(self):
        agora = datetime(2030, 5, 6, 7, 8, 9)
        a = backup.criar_backup(self.banco, self.backups, SENHA, agora=agora)["arquivo"]
        b = backup.criar_backup(self.banco, self.backups, SENHA, agora=agora)["arquivo"]
        c = backup.criar_backup(self.banco, self.backups, SENHA, agora=agora)["arquivo"]
        self.assertEqual([a.name, b.name, c.name],
                         ["espacoluz-20300506-070809.eluzbak", "espacoluz-20300506-070809-2.eluzbak", "espacoluz-20300506-070809-3.eluzbak"])

    def test_copia_extra_em_outra_pasta(self):
        extra = tempfile.mkdtemp()
        try:
            r = backup.criar_backup(self.banco, self.backups, SENHA, copia_extra=extra)
            self.assertIsNone(r["erro_copia"])
            self.assertEqual(r["copia_extra"].read_bytes(), r["arquivo"].read_bytes())
        finally:
            shutil.rmtree(extra, ignore_errors=True)

    def test_copia_extra_que_nao_existe_nao_perde_o_backup(self):
        r = backup.criar_backup(self.banco, self.backups, SENHA, copia_extra=str(Path(self.pasta) / "nao_existe"))
        self.assertTrue(r["arquivo"].exists())
        self.assertIsNone(r["copia_extra"])
        self.assertIn("Não foi possível copiar", r["erro_copia"])

    def test_copia_extra_apontando_para_arquivo_tambem_falha_sem_quebrar(self):
        arq = Path(self.pasta) / "arquivo.txt"
        arq.write_text("x")
        r = backup.criar_backup(self.banco, self.backups, SENHA, copia_extra=str(arq))
        self.assertTrue(r["arquivo"].exists())
        self.assertIsNotNone(r["erro_copia"])

    def test_backup_pode_ser_aberto_e_confere(self):
        r = backup.criar_backup(self.banco, self.backups, SENHA)
        info = backup.verificar_backup(r["arquivo"], SENHA, db.VERSAO_ESQUEMA)
        self.assertEqual(info["contagens"]["pacientes"], 2)
        self.assertEqual(info["contagens"]["atendimentos"], 19)
        self.assertEqual(info["versao_programa"], backup.VERSAO)
        with self.assertRaises(backup.SenhaIncorretaError):
            backup.verificar_backup(r["arquivo"], "senha errada 123456", db.VERSAO_ESQUEMA)
        self.assertEqual(self.sobras(), [])

    def test_listar_ignora_o_que_nao_e_backup_e_ordena_do_mais_novo(self):
        self.backups.mkdir()
        for nome, dias in (("espacoluz-a.eluzbak", 5), ("espacoluz-b.eluzbak", 1), ("antes-da-restauracao-x.db", 3)):
            arq = self.backups / nome
            arq.write_bytes(b"x" * 10)
            t = (datetime.now() - timedelta(days=dias)).timestamp()
            os.utime(arq, (t, t))
        for ruido in ("notas.txt", "espacoluz.parcial", "sem extensao", "espaco no nome.eluzbak"):
            (self.backups / ruido).write_bytes(b"x")
        (self.backups / "pasta.eluzbak").mkdir()
        itens = backup.listar_backups(self.backups)
        self.assertEqual([i["nome"] for i in itens], ["espacoluz-b.eluzbak", "antes-da-restauracao-x.db", "espacoluz-a.eluzbak"])
        self.assertEqual([i["criptografado"] for i in itens], [True, False, True])
        self.assertEqual(backup.listar_backups(Path(self.pasta) / "nao_existe"), [])

    def test_ultimo_backup_so_conta_os_criptografados(self):
        self.assertIsNone(backup.ultimo_backup(self.backups))
        self.backups.mkdir()
        (self.backups / "antes-da-restauracao-x.db").write_bytes(b"x")
        self.assertIsNone(backup.ultimo_backup(self.backups))
        antigo = self.backups / "espacoluz-antigo.eluzbak"
        antigo.write_bytes(b"x")
        t = (datetime.now() - timedelta(days=20)).timestamp()
        os.utime(antigo, (t, t))
        self.assertLess(backup.ultimo_backup(self.backups), datetime.now() - timedelta(days=19))
        (self.backups / "espacoluz-novo.eluzbak").write_bytes(b"x")
        self.assertGreater(backup.ultimo_backup(self.backups), datetime.now() - timedelta(minutes=1))


class TesteCaminhoSeguro(BaseComBanco):
    def setUp(self):
        super().setUp()
        self.backups.mkdir()
        (self.backups / "bom.eluzbak").write_bytes(b"x")
        (self.backups / "copia.db").write_bytes(b"x")
        (Path(self.pasta) / "fora.db").write_bytes(b"x")

    def test_arquivos_da_pasta_sao_aceitos(self):
        for nome in ("bom.eluzbak", "copia.db"):
            self.assertEqual(backup.caminho_seguro(self.backups, nome), self.backups / nome)

    def test_nomes_suspeitos_sao_recusados(self):
        for nome in ("../fora.db", "..\\fora.db", "..", "../../etc/passwd", "sub/bom.eluzbak", "sub\\bom.eluzbak",
                     "/etc/passwd", "C:\\Windows\\win.ini", "bom.eluzbak\x00.txt", "bom.eluzbak ", " bom.eluzbak",
                     "bom.txt", "", "a..b.db", "nao_existe.eluzbak", "x" * 200 + ".db", None, 123, ["bom.eluzbak"], b"bom.eluzbak"):
            self.assertIsNone(backup.caminho_seguro(self.backups, nome), repr(nome))

    def test_nome_de_pasta_nao_vale(self):
        (self.backups / "pasta.db").mkdir()
        self.assertIsNone(backup.caminho_seguro(self.backups, "pasta.db"))

    @unittest.skipIf(os.name == "nt", "atalhos simbólicos precisam de permissão especial no Windows")
    def test_atalho_que_aponta_para_fora_e_recusado(self):
        os.symlink(Path(self.pasta) / "fora.db", self.backups / "atalho.db")
        self.assertIsNone(backup.caminho_seguro(self.backups, "atalho.db"))

    def test_apagar_so_apaga_dentro_da_pasta(self):
        self.assertFalse(backup.apagar_backup(self.backups, "../fora.db"))
        self.assertTrue((Path(self.pasta) / "fora.db").exists())
        self.assertTrue(backup.apagar_backup(self.backups, "bom.eluzbak"))
        self.assertFalse((self.backups / "bom.eluzbak").exists())
        self.assertFalse(backup.apagar_backup(self.backups, "bom.eluzbak"))

    def test_importar_aceita_so_backup_do_programa_e_limpa_o_nome(self):
        arq = backup.importar_backup(self.backups, "Meu Backup (1) çã.eluzbak", backup.MAGICO + b"qualquer")
        self.assertEqual(arq.name, "Meu_Backup__1.eluzbak")
        self.assertEqual(backup.importar_backup(self.backups, "Meu Backup (1) çã.eluzbak", backup.MAGICO + b"y").name, "Meu_Backup__1-2.eluzbak")
        self.assertEqual(backup.importar_backup(self.backups, "../../x.eluzbak", backup.MAGICO).parent, self.backups)
        self.assertEqual(backup.importar_backup(self.backups, "..", backup.MAGICO).name, "backup-importado.eluzbak")
        for lixo in (b"", b"PK\x03\x04", b"SQLite format 3\x00", b"texto"):
            with self.assertRaises(backup.ArquivoInvalidoError):
                backup.importar_backup(self.backups, "x.eluzbak", lixo)


if __name__ == "__main__":
    unittest.main()
