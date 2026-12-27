"""Passo 16 (Lote C): backup gravado e lido aos poucos (formato 2, em blocos), limites alinhados, cópias automáticas
.db apagadas com segurança e a tela de saúde do sistema. Somente dados fictícios."""
import io
import os
import shutil
import sqlite3
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from app import auditoria, backup, create_app, db, saude, seguranca
from tests.test_backup_cripto import BaseComBanco, banco_em_bytes, com_scrypt_rapido, pacote_com
from tests.test_backup_tela import SENHA_BKP, BaseBackup

SENHA = "senha-ficticia-do-passo-16"
DIA = 24 * 3600


def com_blocos_pequenos(caso, log2=12):
    """Blocos de 4 KB, para testar vários blocos sem arquivos grandes (o tamanho do bloco vai no cabeçalho)."""
    p = mock.patch.object(backup, "LOG2_BLOCO", log2)
    p.start()
    caso.addCleanup(p.stop)
    return 1 << log2


def envelhecer(caminho, dias):
    t = time.time() - dias * DIA
    os.utime(caminho, (t, t))


# ======================================================================
class TesteFormato2(unittest.TestCase):
    def setUp(self):
        com_scrypt_rapido(self)
        self.bloco = com_blocos_pequenos(self)

    def blocos(self, blob):
        """Lista dos blocos cifrados (sem o cabeçalho)."""
        corpo, tam = blob[backup.TAMANHO_CABECALHO_V2:], self.bloco + backup.TAG
        return [corpo[i:i + tam] for i in range(0, len(corpo), tam)]

    def test_ida_e_volta_com_tamanhos_nas_bordas_dos_blocos(self):
        b = self.bloco
        for n in (0, 1, b - 1, b, b + 1, 3 * b, 3 * b + 5):
            with self.subTest(n=n):
                dados = os.urandom(n)
                blob = backup.cifrar_blocos(dados, SENHA)
                self.assertEqual(backup.decifrar_blocos(blob, SENHA), dados)
                self.assertEqual(len(self.blocos(blob)), n // b + 1)       # sempre um último bloco, mesmo vazio

    def test_cabecalho(self):
        blob = backup.cifrar_blocos(b"x", SENHA)
        self.assertTrue(blob.startswith(backup.MAGICO_V2))
        self.assertEqual(backup.TAMANHO_CABECALHO_V2, 36)
        self.assertEqual(blob[8:12], bytes([1, 10, backup.R, backup.P]))
        self.assertEqual(blob[35], 12)
        outro = backup.cifrar_blocos(b"x", SENHA)
        self.assertNotEqual(blob[12:35], outro[12:35])                    # sal e prefixo aleatórios

    def test_conteudo_nao_aparece_no_arquivo(self):
        segredo = b"Paciente Ficticio SEGREDO-123 " * 500
        self.assertNotIn(b"SEGREDO-123", backup.cifrar_blocos(segredo, SENHA))

    def test_senha_errada(self):
        blob = backup.cifrar_blocos(b"dados" * 3000, SENHA)
        with self.assertRaises(backup.SenhaIncorretaError):
            backup.decifrar_blocos(blob, "outra-senha-ficticia")

    def test_qualquer_byte_alterado_e_recusado(self):
        blob = backup.cifrar_blocos(os.urandom(3 * self.bloco + 100), SENHA)
        for i in (0, 9, 20, 34, 35, 36, 40, self.bloco, len(blob) // 2, len(blob) - 1):
            with self.subTest(posicao=i):
                ruim = bytearray(blob)
                ruim[i] ^= 0x01
                with self.assertRaises(backup.BackupErro):
                    backup.decifrar_blocos(bytes(ruim), SENHA)

    def test_cortar_trocar_tirar_repetir_ou_acrescentar_blocos_e_recusado(self):
        blob = backup.cifrar_blocos(os.urandom(3 * self.bloco + 100), SENHA)
        cab, bl = blob[:backup.TAMANHO_CABECALHO_V2], self.blocos(blob)
        casos = {
            "cortado na borda de um bloco": cab + b"".join(bl[:3]),
            "cortado no meio do último": blob[:-5],
            "sem o último bloco e o penúltimo vira último": cab + b"".join(bl[:2]) + bl[2][:100 + backup.TAG],
            "blocos trocados": cab + bl[1] + bl[0] + bl[2] + bl[3],
            "bloco do meio tirado": cab + bl[0] + bl[2] + bl[3],
            "bloco repetido": cab + bl[0] + bl[0] + bl[1] + bl[2] + bl[3],
            "algo acrescentado no fim": blob + b"\x00",
            "só o cabeçalho": cab,
        }
        for nome, ruim in casos.items():
            with self.subTest(nome):
                with self.assertRaises(backup.BackupErro):
                    backup.decifrar_blocos(ruim, SENHA)

    def test_blocos_de_outro_backup_com_a_mesma_senha_sao_recusados(self):
        a = backup.cifrar_blocos(os.urandom(2 * self.bloco), SENHA)
        b = backup.cifrar_blocos(os.urandom(2 * self.bloco), SENHA)
        with self.assertRaises(backup.SenhaIncorretaError):
            backup.decifrar_blocos(a[:backup.TAMANHO_CABECALHO_V2] + b[backup.TAMANHO_CABECALHO_V2:], SENHA)

    def test_tamanho_de_bloco_fora_do_permitido(self):
        blob = bytearray(backup.cifrar_blocos(b"x", SENHA))
        for valor in (0, 11, 25, 255):
            blob[35] = valor
            with self.assertRaises(backup.ArquivoInvalidoError):
                backup.decifrar_blocos(bytes(blob), SENHA)

    def test_limite_do_conteudo_aberto(self):
        blob = backup.cifrar_blocos(os.urandom(3 * self.bloco), SENHA)
        with self.assertRaises(backup.ArquivoInvalidoError):
            backup.decifrar_para(io.BytesIO(blob), io.BytesIO(), SENHA, limite=2 * self.bloco)

    def test_memoria_fica_presa_a_um_bloco_ao_gravar_e_ao_ler(self):
        class Medidor:
            maior = 0

            def write(self, d):
                Medidor.maior = max(Medidor.maior, len(d))
        saida = io.BytesIO()
        g = backup.GravadorCifrado(saida, SENHA)
        for _ in range(200):                                   # 200 × 8 KB = 1,6 MB = 400 blocos de 4 KB
            g.write(os.urandom(8192))
            self.assertLess(len(g._pendente), self.bloco)
        g.close()
        backup.decifrar_para(io.BytesIO(saida.getvalue()), Medidor(), SENHA)
        self.assertLessEqual(Medidor.maior, self.bloco)

    def test_gravador_fechado_nao_aceita_mais_nada(self):
        g = backup.GravadorCifrado(io.BytesIO(), SENHA)
        g.close()
        g.close()                                              # fechar duas vezes não grava dois finais
        with self.assertRaises(ValueError):
            g.write(b"x")


# ======================================================================
class TesteBackupEmBlocos(BaseComBanco):
    def test_criar_backup_nao_monta_nada_inteiro_na_memoria(self):
        with mock.patch.object(backup, "criar_pacote", side_effect=AssertionError("pacote em memória")), \
                mock.patch.object(backup, "cifrar", side_effect=AssertionError("cifrado de uma vez")):
            r = backup.criar_backup(self.banco, self.backups, SENHA)
        self.assertTrue(r["arquivo"].read_bytes().startswith(backup.MAGICO_V2))
        with mock.patch.object(backup, "decifrar", side_effect=AssertionError("aberto de uma vez")):
            info = backup.verificar_backup(r["arquivo"], SENHA, db.VERSAO_ESQUEMA)
        self.assertEqual(info["esquema_do_banco"], db.VERSAO_ESQUEMA)
        self.assertGreaterEqual(info["contagens"]["pacientes"], 1)
        self.assertEqual(self.sobras(), [])

    def test_backup_com_varios_blocos_restaura_identico(self):
        com_blocos_pequenos(self)
        with self.app.app_context():
            for i in range(300):
                db.inserir_paciente("Paciente Ficticio %03d" % i, 5, "ABA")
        r = backup.criar_backup(self.banco, self.backups, SENHA)
        self.assertGreater(r["arquivo"].stat().st_size, 3 * (4096 + backup.TAG))         # vários blocos de verdade
        conn = sqlite3.connect(self.banco)
        esperado = conn.execute("SELECT id, nome FROM pacientes ORDER BY id").fetchall()
        conn.execute("UPDATE pacientes SET nome = 'Apagado'")
        conn.commit()
        conn.close()
        backup.restaurar(str(self.banco), self.backups, r["arquivo"], SENHA, db.VERSAO_ESQUEMA)
        conn = sqlite3.connect(self.banco)
        self.assertEqual(conn.execute("SELECT id, nome FROM pacientes ORDER BY id").fetchall(), esperado)
        conn.close()
        self.assertEqual(self.sobras(), [])

    def test_senha_errada_nao_deixa_temporario_sem_senha(self):
        r = backup.criar_backup(self.banco, self.backups, SENHA)
        with self.assertRaises(backup.SenhaIncorretaError):
            backup.restaurar(str(self.banco), self.backups, r["arquivo"], "senha-errada-ficticia", db.VERSAO_ESQUEMA)
        self.assertEqual(self.sobras(), [])
        self.assertEqual([p.name for p in self.backups.iterdir() if p.name.startswith(backup.PREFIXO_TEMPORARIO)], [])

    def test_backup_antigo_do_formato_1_continua_abrindo(self):
        self.backups.mkdir(exist_ok=True)
        antigo = self.backups / "espacoluz-20260101-080000.eluzbak"
        antigo.write_bytes(backup.cifrar(backup.criar_pacote(self.banco), SENHA))
        self.assertTrue(antigo.read_bytes().startswith(backup.MAGICO))
        info = backup.verificar_backup(antigo, SENHA, db.VERSAO_ESQUEMA)
        self.assertEqual(info["esquema_do_banco"], db.VERSAO_ESQUEMA)
        backup.restaurar(str(self.banco), self.backups, antigo, SENHA, db.VERSAO_ESQUEMA)
        self.assertEqual(self.sobras(), [])

    def test_formato_desconhecido_e_arquivo_estranho(self):
        self.backups.mkdir(exist_ok=True)
        futuro = self.backups / "futuro.eluzbak"
        futuro.write_bytes(backup.ASSINATURA + b"\x07" + os.urandom(100))
        with self.assertRaisesRegex(backup.ArquivoInvalidoError, "formato que este programa não reconhece"):
            backup.verificar_backup(futuro, SENHA, db.VERSAO_ESQUEMA)
        lixo = self.backups / "lixo.eluzbak"
        lixo.write_bytes(b"isto nao e um backup")
        with self.assertRaisesRegex(backup.ArquivoInvalidoError, "não é um backup"):
            backup.verificar_backup(lixo, SENHA, db.VERSAO_ESQUEMA)

    def test_formato_1_grande_demais_nao_e_lido_para_a_memoria(self):
        self.backups.mkdir(exist_ok=True)
        antigo = self.backups / "antigo.eluzbak"
        antigo.write_bytes(backup.cifrar(backup.criar_pacote(self.banco), SENHA))
        with mock.patch.object(backup, "LIMITE_FORMATO_1", 100):
            with self.assertRaisesRegex(backup.ArquivoInvalidoError, "grande demais"):
                backup.verificar_backup(antigo, SENHA, db.VERSAO_ESQUEMA)

    def test_banco_dentro_do_zip_maior_que_o_limite_e_recusado_ao_extrair(self):
        r = backup.criar_backup(self.banco, self.backups, SENHA)
        with mock.patch.object(backup, "LIMITE_BANCO", 2048):
            with self.assertRaisesRegex(backup.ArquivoInvalidoError, "grande demais"):
                backup.verificar_backup(r["arquivo"], SENHA, db.VERSAO_ESQUEMA)
        self.assertEqual(self.sobras(), [])

    def test_zip_que_mente_o_tamanho_e_recusado(self):
        """O tamanho declarado no ZIP diz 1 KB, mas o banco tem mais: a extração conta os bytes de verdade."""
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        caminho = tmp / "p.zip"
        caminho.write_bytes(pacote_com(banco_em_bytes()))
        # a conferência do tamanho declarado "deixa passar" (como se o ZIP mentisse): a contagem real ainda barra
        with mock.patch.object(backup, "_validar_zip", return_value={}), mock.patch.object(backup, "LIMITE_BANCO", 4096):
            with self.assertRaisesRegex(backup.ArquivoInvalidoError, "grande demais"):
                backup._extrair_do_zip(caminho, tmp / "saida.db")


# ======================================================================
class TesteLimitesAlinhados(BaseBackup):
    def test_limites_conversam_entre_si(self):
        self.assertGreater(backup.LIMITE_ARQUIVO, backup.LIMITE_BANCO)
        self.assertGreater(seguranca.LIMITE_PEDIDO_BACKUP, backup.LIMITE_ARQUIVO)
        self.assertEqual(self.app.config["MAX_CONTENT_LENGTH"], seguranca.LIMITE_PEDIDO_BACKUP)

    def test_banco_maior_que_o_limite_nao_gera_backup_que_nao_restauraria(self):
        with mock.patch.object(backup, "LIMITE_BANCO", 1024):
            html = self.pagina(self.criar())
        self.assertIn("o maior tamanho que o backup consegue guardar e restaurar", html)
        self.assertEqual(self.arquivos(), [])

    def test_sem_espaco_no_disco_avisa_e_nao_cria(self):
        with mock.patch.object(backup, "espaco_livre", return_value=10 * 1024 ** 2):
            html = self.pagina(self.criar())
        self.assertIn("Não há espaço livre suficiente no disco", html)
        self.assertEqual(self.arquivos(), [])
        self.assertEqual(list(self.pasta_backups.glob("*.parcial")) if self.pasta_backups.exists() else [], [])

    def test_importar_aceita_os_dois_formatos_e_copia_aos_poucos(self):
        for magico in (backup.MAGICO, backup.MAGICO_V2):
            with self.subTest(magico=magico):
                r = self.admin.post("/admin/backup/importar", data={
                    "csrf": self.token(), "arquivo": (io.BytesIO(magico + os.urandom(3 * 1024 * 1024)), "de-fora.eluzbak")},
                    content_type="multipart/form-data")
                self.assertIn("Backup importado", self.pagina(r))
        self.assertEqual(list(self.pasta_backups.glob("*.parcial")), [])

    def test_importar_maior_que_o_maior_backup_possivel(self):
        with mock.patch.object(backup, "LIMITE_ARQUIVO", 1000):
            r = self.admin.post("/admin/backup/importar", data={
                "csrf": self.token(), "arquivo": (io.BytesIO(backup.MAGICO_V2 + os.urandom(5000)), "grande.eluzbak")},
                content_type="multipart/form-data")
            self.assertIn("maior que o maior backup possível", self.pagina(r))
        self.assertEqual(self.arquivos(), [])
        self.assertEqual(list(self.pasta_backups.glob("*.parcial")), [])

    def test_pedido_de_importacao_acima_do_teto_tem_mensagem_propria(self):
        with mock.patch.object(seguranca, "LIMITE_PEDIDO_BACKUP", 2000):
            r = self.admin.post("/admin/backup/importar", data={
                "csrf": self.token(), "arquivo": (io.BytesIO(backup.MAGICO_V2 + os.urandom(5000)), "grande.eluzbak")},
                content_type="multipart/form-data")
        self.assertEqual(r.status_code, 413)
        self.assertIn("maior backup possível (2 GB)", r.get_data(as_text=True))

    def test_pedido_comum_grande_continua_recusado(self):
        r = self.post("/admin/convenios/novo", {"nome": "x" * (3 * 1024 * 1024)}, cliente=self.admin)
        self.assertEqual(r.status_code, 413)
        self.assertIn("até 15 MB", r.get_data(as_text=True))

    def token(self):
        with self.admin.session_transaction() as s:
            s.setdefault("csrf", "token-teste")
            return s["csrf"]


# ======================================================================
class TesteCopiasAutomaticas(unittest.TestCase):
    def setUp(self):
        self.pasta = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.pasta, True)

    def arquivo(self, nome, dias):
        p = self.pasta / nome
        p.write_bytes(b"SQLite format 3\x00ficticio")
        envelhecer(p, dias)
        return p

    def nomes(self):
        return sorted(p.name for p in self.pasta.iterdir())

    def test_apaga_so_as_automaticas_vencidas_com_backup_mais_novo(self):
        self.arquivo("antes-da-migracao-v11-para-v12-20260901-080000.db", 40)
        self.arquivo("antes-da-restauracao-20260902-080000.db", 35)
        self.arquivo("antes-da-restauracao-20261101-080000.db", 2)           # dentro do prazo
        self.arquivo("copia-que-o-usuario-guardou.db", 40)                   # não é automática
        self.arquivo("espacoluz-20261020-080000.eluzbak", 10)                # backup mais novo que as vencidas
        apagadas = backup.limpar_copias_automaticas(self.pasta, 30)
        self.assertEqual(apagadas, ["antes-da-migracao-v11-para-v12-20260901-080000.db",
                                    "antes-da-restauracao-20260902-080000.db"])
        self.assertEqual(self.nomes(), ["antes-da-restauracao-20261101-080000.db", "copia-que-o-usuario-guardou.db",
                                        "espacoluz-20261020-080000.eluzbak"])

    def test_sem_backup_criptografado_mais_novo_nada_e_apagado(self):
        self.arquivo("antes-da-migracao-v11-para-v12-x.db", 40)
        self.arquivo("espacoluz-antigo.eluzbak", 50)                         # backup mais VELHO que a cópia
        self.assertEqual(backup.limpar_copias_automaticas(self.pasta, 30), [])
        s = backup.situacao_copias(self.pasta, 30)
        self.assertEqual([i["nome"] for i in s["aguardando_backup"]], ["antes-da-migracao-v11-para-v12-x.db"])
        self.assertEqual(s["quantidade"], 1)

    def test_pasta_inexistente(self):
        self.assertEqual(backup.limpar_copias_automaticas(self.pasta / "nao-existe", 30), [])

    def test_restos_de_operacoes_interrompidas(self):
        velhos = [self.arquivo(n, 1) for n in ("eluz-tmp-abc.db", "eluz-tmp-abc.zip", "espacoluz-x.parcial", "tmp123.db")]
        novo = self.pasta / "eluz-tmp-agora.db"
        novo.write_bytes(b"x")                                               # pode ser de uma operação em andamento
        self.arquivo("espacoluz.db", 1)
        self.assertEqual(backup.limpar_temporarios(self.pasta), len(velhos))
        self.assertEqual(self.nomes(), ["eluz-tmp-agora.db", "espacoluz.db"])


class TesteCopiasPelaTela(BaseBackup):
    def copia(self, nome, dias):
        self.pasta_backups.mkdir(exist_ok=True)
        p = self.pasta_backups / nome
        shutil.copyfile(self.banco, p)
        envelhecer(p, dias)
        return p

    def eventos(self, evento):
        with self.app.app_context():
            return [dict(r) for r in db.conexao().execute(
                "SELECT usuario, detalhe FROM registro_acessos WHERE evento = ? ORDER BY id", (evento,))]

    def test_criar_backup_apaga_as_copias_vencidas_e_registra(self):
        self.copia("antes-da-migracao-v11-para-v12-20260901-080000.db", 40)
        self.copia("antes-da-restauracao-20261105-080000.db", 1)
        html = self.pagina(self.criar())
        self.assertIn("1 cópia automática antiga (sem senha) foi apagada", html)
        self.assertEqual(self.arquivos(".db"), ["antes-da-restauracao-20261105-080000.db"])
        self.assertEqual(self.eventos("copias_automaticas_apagadas"),
                         [{"usuario": "admin", "detalhe": "prazo de 30 dias: antes-da-migracao-v11-para-v12-20260901-080000.db"}])

    def test_ao_abrir_o_programa_a_limpeza_roda_sozinha(self):
        self.criar()
        envelhecer(self.pasta_backups / self.arquivos()[0], 5)
        self.copia("antes-da-restauracao-20260901-080000.db", 40)
        create_app(pasta_dados=self.pasta)
        self.assertEqual(self.arquivos(".db"), [])
        self.assertEqual(self.eventos("copias_automaticas_apagadas")[-1]["usuario"], "sistema")

    def test_tela_mostra_as_copias_e_avisa_quando_falta_backup(self):
        self.copia("antes-da-migracao-v11-para-v12-x.db", 40)
        html = self.html(self.admin, "/admin/backup")
        self.assertIn("Cópias automáticas (sem senha)", html)
        self.assertIn("1 cópia</strong>", html)
        self.assertIn("só é apagada depois de um <strong>backup criptografado mais novo</strong>", html)
        self.assertIn('<option value="30" selected>30 dias</option>', html)

    def test_administrador_muda_o_prazo(self):
        r = self.post("/admin/backup/prazo-copias", {"dias": "7"}, cliente=self.admin)
        self.assertIn("guardadas por 7 dias", self.pagina(r))
        self.assertIn('<option value="7" selected>', self.html(self.admin, "/admin/backup"))
        self.assertEqual(self.eventos("prazo_copias_alterado"), [{"usuario": "admin", "detalhe": "30 -> 7 dias"}])
        self.copia("antes-da-restauracao-20261025-080000.db", 10)
        self.criar()
        self.assertEqual(self.arquivos(".db"), [])                       # 10 dias > 7: apagada com o backup novo

    def test_prazo_invalido_nao_muda(self):
        for valor in ("5", "abc", "", "-30", "365"):
            with self.subTest(valor):
                self.assertIn("Escolha um dos prazos", self.pagina(self.post("/admin/backup/prazo-copias",
                                                                             {"dias": valor}, cliente=self.admin)))
        self.assertEqual(self.eventos("prazo_copias_alterado"), [])

    def test_so_o_administrador_muda_o_prazo(self):
        for login in ("recep", "fono", "psi"):
            self.assertEqual(self.post("/admin/backup/prazo-copias", {"dias": "7"}, cliente=self.logar(login)).status_code,
                             403, login)
        self.assertEqual(self.admin.post("/admin/backup/prazo-copias", data={"dias": "7"}).status_code, 400)

    def test_eventos_novos_na_auditoria(self):
        for evento in ("copias_automaticas_apagadas", "prazo_copias_alterado"):
            self.assertEqual(auditoria.categoria(evento), "backup")
            self.assertTrue(auditoria.eh_sensivel(evento))
        self.assertEqual(auditoria.rotulo("saude_conferida"), "Conferiu a integridade do sistema")


# ======================================================================
class TesteTelaDeSaude(BaseBackup):
    URL = "/admin/saude"

    def setUp(self):
        super().setUp()
        p = mock.patch.object(backup, "espaco_livre", return_value=500 * 1024 ** 3)   # disco folgado nos testes
        p.start()
        self.addCleanup(p.stop)

    def test_so_o_administrador_ve(self):
        self.assertEqual(self.admin.get(self.URL).status_code, 200)
        for login in ("recep", "fono", "psi"):
            self.assertEqual(self.logar(login).get(self.URL).status_code, 403, login)
            self.assertNotIn("Saúde do sistema", self.html(self.logar(login), "/"))
        self.assertIn("/login", self.c.get(self.URL).headers["Location"])
        self.assertIn('href="/admin/saude"', self.html(self.admin, "/"))

    def test_sem_backup_pede_para_resolver(self):
        html = self.html(self.admin, self.URL)
        self.assertIn("Último backup criptografado", html)
        self.assertIn("Faça um backup agora", html)
        self.assertIn("1 ponto precisa ser resolvido e 1 ponto pede atenção.", html)
        from app.versao import VERSAO
        self.assertIn("Programa %s, banco na versão %d" % (VERSAO, db.VERSAO_ESQUEMA), html)

    def test_com_backup_recente_e_verificado_fica_tudo_certo(self):
        nome = self.criar_e_nome()
        self.verificar(nome)
        html = self.html(self.admin, self.URL)
        self.assertIn("<strong>Tudo certo.</strong>", html)
        self.assertNotIn("saude-problema", html)
        self.assertNotIn("saude-aviso", html)

    def test_disco_cheio(self):
        with mock.patch.object(backup, "espaco_livre", return_value=1024):
            html = self.html(self.admin, self.URL)
        self.assertIn("Não há espaço para fazer um backup", html)

    def test_banco_perto_ou_acima_do_limite(self):
        tamanho = self.banco.stat().st_size
        with mock.patch.object(backup, "LIMITE_BANCO", int(tamanho * 1.2)):
            self.assertIn("Está chegando perto de", self.html(self.admin, self.URL))
        with mock.patch.object(backup, "LIMITE_BANCO", tamanho // 2):
            self.assertIn("O banco passou de", self.html(self.admin, self.URL))

    def test_nao_mostra_dados_de_pacientes(self):
        self.criar()
        html = self.html(self.admin, self.URL)
        for trecho in ("Paciente Teste", "Segundo Paciente", "Responsável"):
            self.assertNotIn(trecho, html)

    def test_conferir_integridade_registra_e_mostra_resultado(self):
        r = self.post(self.URL + "/conferir", cliente=self.admin)
        self.assertEqual(r.status_code, 200)
        self.assertIn("banco íntegro e registro de acessos sem alterações", r.get_data(as_text=True))
        self.assertIn("Conferir de novo", r.get_data(as_text=True))
        with self.app.app_context():
            ultimo = db.conexao().execute("SELECT usuario, detalhe FROM registro_acessos WHERE evento = 'saude_conferida'"
                                          ).fetchall()
        self.assertEqual([tuple(x) for x in ultimo], [("admin", "banco ok, registro ok")])

    def test_conferir_percebe_registro_adulterado(self):
        with self.app.app_context():
            conn = db.conexao()
            with conn:
                conn.execute("DROP TRIGGER registro_acessos_nao_altera")
                conn.execute("UPDATE registro_acessos SET usuario = 'outro' WHERE id = 1")
        html = self.post(self.URL + "/conferir", cliente=self.admin).get_data(as_text=True)
        self.assertIn("o registro de acessos foi alterado", html)

    def test_conferir_exige_administrador_e_csrf(self):
        self.assertEqual(self.post(self.URL + "/conferir", cliente=self.logar("recep")).status_code, 403)
        self.assertEqual(self.admin.post(self.URL + "/conferir").status_code, 400)


class TesteRegrasDaSaude(unittest.TestCase):
    AGORA = datetime(2026, 11, 8, 10, 0)

    def test_ultimo_backup(self):
        f = saude.item_ultimo_backup
        self.assertEqual(f(None, self.AGORA)["situacao"], "problema")
        self.assertEqual(f(self.AGORA - timedelta(days=3), self.AGORA)["situacao"], "ok")
        self.assertEqual(f(self.AGORA - timedelta(days=10), self.AGORA)["situacao"], "aviso")
        self.assertEqual(f(self.AGORA - timedelta(days=40), self.AGORA)["situacao"], "problema")
        self.assertIn("há 3 dias", f(self.AGORA - timedelta(days=3), self.AGORA)["valor"])

    def test_ultima_verificacao(self):
        f = saude.item_ultima_verificacao
        self.assertEqual(f(None, self.AGORA)["situacao"], "aviso")
        self.assertEqual(f(self.AGORA - timedelta(days=5), self.AGORA)["situacao"], "ok")
        self.assertEqual(f(self.AGORA - timedelta(days=45), self.AGORA)["situacao"], "aviso")

    def test_disco(self):
        f = saude.item_disco
        self.assertEqual(f(None, 100)["situacao"], "aviso")
        self.assertEqual(f(50, 100)["situacao"], "problema")
        self.assertEqual(f(100 + 1024 ** 3, 100)["situacao"], "aviso")
        self.assertEqual(f(100 + 3 * 1024 ** 3, 100)["situacao"], "ok")

    def test_resumo(self):
        ok, aviso, prob = ({"situacao": s} for s in ("ok", "aviso", "problema"))
        self.assertEqual(saude.resumo([ok, ok]), ("ok", 0, 0))
        self.assertEqual(saude.resumo([ok, aviso]), ("aviso", 0, 1))
        self.assertEqual(saude.resumo([aviso, prob, ok]), ("problema", 1, 1))
        self.assertEqual(saude.frase_do_resumo(0, 0), "Tudo certo.")
        self.assertEqual(saude.frase_do_resumo(1, 1), "1 ponto precisa ser resolvido e 1 ponto pede atenção.")
        self.assertEqual(saude.frase_do_resumo(2, 0), "2 pontos precisam ser resolvidos.")
        self.assertEqual(saude.frase_do_resumo(0, 3), "3 pontos pedem atenção.")

    def test_tamanho_legivel(self):
        self.assertEqual(saude.tamanho_legivel(512), "512 bytes")
        self.assertEqual(saude.tamanho_legivel(1536), "1,5 KB")
        self.assertEqual(saude.tamanho_legivel(2 * 1024 ** 3), "2,0 GB")


if __name__ == "__main__":
    unittest.main()
