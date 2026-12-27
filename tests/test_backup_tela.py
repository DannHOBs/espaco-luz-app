"""Backup e restauração pela tela do administrador."""
import io
import os
import re
import shutil
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from app import backup, create_app, db
from tests.test_app import HASH_TESTE, SENHA, cadastro
from tests.test_backup_cripto import banco_em_bytes, com_scrypt_rapido, pacote_com
from tests.test_visual import BaseVisual

SENHA_BKP = "senha-do-backup-123"


class BaseBackup(BaseVisual):
    def setUp(self):
        com_scrypt_rapido(self)
        super().setUp()
        self.admin = self.logar("admin")
        self.pasta_backups = Path(self.pasta) / "backups"
        self.banco = Path(self.pasta) / "espacoluz.db"

    # --- auxiliares ---
    def criar(self, senha=SENHA_BKP, repita=None, copia="", cliente=None):
        return self.post("/admin/backup/criar", {"senha": senha, "repita": senha if repita is None else repita, "copia_em": copia},
                         cliente=cliente or self.admin)

    def pagina(self, resposta=None, cliente=None):
        """Texto da tela depois de uma ação: segue o redirecionamento, ou usa a própria resposta (verificação)."""
        cliente = cliente or self.admin
        if resposta is None:
            return self.html(cliente, "/admin/backup")
        if resposta.status_code in (301, 302, 303):
            return self.html(cliente, resposta.headers["Location"])
        return resposta.get_data(as_text=True)

    def fotografia(self):
        """Conteúdo dos dados (sem o registro de acessos, que anota até as tentativas recusadas)."""
        conn = sqlite3.connect(self.banco)
        try:
            return {t: conn.execute("SELECT * FROM %s ORDER BY 1" % t).fetchall()
                    for t in ("usuarios", "pacientes", "agendamentos", "relatorios", "especialidades",
                              "regras_relatorio", "regras_relatorio_leitores", "disponibilidade")}
        finally:
            conn.close()

    def arquivos(self, sufixo=".eluzbak"):
        return sorted(p.name for p in self.pasta_backups.glob("*" + sufixo)) if self.pasta_backups.exists() else []

    def criar_e_nome(self, **kw):
        self.criar(**kw)
        return self.arquivos()[-1]

    def pacientes(self):
        with self.app.app_context():
            return [p["nome"] for p in db.listar_pacientes(True)]

    def sem_sobras(self):
        sobras = [p.name for p in Path(self.pasta).iterdir() if p.suffix in (".parcial", ".tmp") or (p.suffix == ".db" and p.name != "espacoluz.db")]
        self.assertEqual(sobras, [])

    def restaurar(self, nome, senha=SENHA_BKP, confirmar="RESTAURAR", cliente=None):
        dados = {"arquivo": nome, "confirmar": confirmar}
        if senha is not None:
            dados["senha"] = senha
        return self.post("/admin/backup/restaurar", dados, cliente=cliente or self.admin)

    def verificar(self, nome, senha=SENHA_BKP, cliente=None):
        return self.post("/admin/backup/verificar", {"arquivo": nome, "senha": senha}, cliente=cliente or self.admin)

    def backup_de_banco(self, dados_do_banco, meta=None, nome="espacoluz-externo.eluzbak"):
        """Coloca na pasta um backup cifrado com o banco informado (para testar backups "estranhos")."""
        self.pasta_backups.mkdir(exist_ok=True)
        (self.pasta_backups / nome).write_bytes(backup.cifrar(pacote_com(dados_do_banco, meta), SENHA_BKP))
        return nome


class TesteCriarBackup(BaseBackup):
    def test_cria_arquivo_com_nome_padrao_e_avisa(self):
        r = self.criar()
        self.assertTrue(r.headers["Location"].endswith("/admin/backup"))
        nomes = self.arquivos()
        self.assertEqual(len(nomes), 1)
        self.assertRegex(nomes[0], r"^espacoluz-\d{8}-\d{6}\.eluzbak$")
        html = self.pagina(r)
        self.assertIn("Backup criado: %s" % nomes[0], html)
        self.assertIn("Guarde a senha", html)

    def test_arquivo_e_cifrado_e_nao_mostra_nenhum_dado(self):
        nome = self.criar_e_nome()
        conteudo = (self.pasta_backups / nome).read_bytes()
        self.assertTrue(conteudo.startswith(backup.MAGICO_V2))          # formato 2 (em blocos), desde a 0.16
        for trecho in (b"Paciente Teste", b"Segundo Paciente", b"Admin Teste", b"scrypt$", b"SQLite", SENHA_BKP.encode(), b"fono", b"Psi Teste"):
            self.assertNotIn(trecho, conteudo, trecho)

    def test_conteudo_confere_com_o_banco_no_momento_do_backup(self):
        nome = self.criar_e_nome()
        meta, dados = backup.abrir_pacote(backup.decifrar_blocos((self.pasta_backups / nome).read_bytes(), SENHA_BKP))
        self.assertEqual(meta["esquema_do_banco"], db.VERSAO_ESQUEMA)
        fd, tmp = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            Path(tmp).write_bytes(dados)
            conn = sqlite3.connect(tmp)
            self.assertEqual([r[0] for r in conn.execute("SELECT nome FROM pacientes ORDER BY id")], ["Paciente Teste", "Segundo Paciente"])
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM usuarios").fetchone()[0], 5)
            conn.close()
        finally:
            os.unlink(tmp)

    def test_regras_da_senha_do_backup(self):
        casos = {"curta": ("curta", None, "pelo menos %d caracteres" % backup.SENHA_MINIMA),
                 "vazia": ("", None, "pelo menos"), "diferente": (SENHA_BKP, "outra-coisa-bem-longa", "diferentes"),
                 "longa demais": ("a" * 300, None, "longa demais")}
        for nome, (senha, repita, trecho) in casos.items():
            r = self.criar(senha=senha, repita=repita)
            self.assertIn(trecho, self.pagina(r), nome)
        self.assertEqual(self.arquivos(), [])

    def test_so_administrador_cria_e_ve_a_tela(self):
        for login in ("recep", "fono", "psi"):
            c = self.logar(login)
            self.assertEqual(c.get("/admin/backup").status_code, 403, login)
            self.assertEqual(self.criar(cliente=c).status_code, 403, login)
        self.assertEqual(self.arquivos(), [])
        self.assertIn("/login", self.c.get("/admin/backup").headers["Location"])
        self.assertIn("/login", self.post("/admin/backup/criar", {"senha": SENHA_BKP, "repita": SENHA_BKP}).headers["Location"])

    def test_sem_token_csrf_e_recusado_em_todas_as_acoes(self):
        for acao in ("criar", "verificar", "restaurar", "importar", "excluir", "abrir-pasta"):
            r = self.admin.post("/admin/backup/" + acao, data={"senha": SENHA_BKP, "repita": SENHA_BKP, "arquivo": "x.eluzbak", "confirmar": "RESTAURAR"})
            self.assertEqual(r.status_code, 400, acao)
        self.assertEqual(self.arquivos(), [])

    def test_copia_em_outra_pasta(self):
        extra = tempfile.mkdtemp()
        try:
            html = self.pagina(self.criar(copia=extra))
            copias = list(Path(extra).glob("*.eluzbak"))
            self.assertEqual(len(copias), 1)
            self.assertEqual(copias[0].read_bytes(), (self.pasta_backups / self.arquivos()[0]).read_bytes())
            self.assertIn("Uma cópia também foi salva em", html)
        finally:
            shutil.rmtree(extra, ignore_errors=True)

    def test_copia_em_pasta_inexistente_avisa_mas_mantem_o_backup(self):
        html = self.pagina(self.criar(copia=str(Path(self.pasta) / "nao_existe")))
        self.assertEqual(len(self.arquivos()), 1)
        self.assertIn("O backup foi criado, mas", html)
        self.assertIn("não foi possível copiar", html)

    def test_falha_ao_criar_nao_deixa_arquivo_pela_metade_nem_vaza_detalhes(self):
        with mock.patch("app.backup._gravar_pacote", side_effect=OSError("disco cheio: C:\\segredo\\caminho")):
            html = self.pagina(self.criar())
        self.assertIn("Não foi possível criar o backup", html)
        self.assertNotIn("segredo", html)
        self.assertEqual(self.arquivos(), [])
        self.assertEqual(list(self.pasta_backups.glob("*.parcial")), [])

    def test_criar_fica_no_registro_de_acessos_sem_a_senha(self):
        nome = self.criar_e_nome()
        with self.app.app_context():
            registros = str(db.listar_acessos())
        self.assertIn("backup_criado", registros)
        self.assertIn(nome, registros)
        self.assertNotIn(SENHA_BKP, registros)

    def test_senha_nao_aparece_em_nenhuma_tela_nem_no_registro_tecnico(self):
        with self.assertNoLogs(level="INFO") if hasattr(self, "assertNoLogs") else mock.patch("builtins.id", id):
            r = self.criar()
        for url in ("/admin/backup", "/admin/acessos", "/"):
            self.assertNotIn(SENHA_BKP, self.html(self.admin, url), url)
        self.sem_sobras()

    def test_tela_lista_os_arquivos_com_tipo_tamanho_e_pasta(self):
        nome = self.criar_e_nome()
        html = self.html(self.admin, "/admin/backup")
        self.assertIn(nome, html)
        self.assertIn("Criptografado", html)
        self.assertRegex(html, r"\d+\.\d KB")
        self.assertIn(str(self.pasta_backups), html)
        self.assertRegex(html, r"Último backup criptografado: \d\d/\d\d/\d{4} às \d\d:\d\d")

    def test_tela_sem_backups(self):
        html = self.html(self.admin, "/admin/backup")
        self.assertIn("Nenhum backup criptografado ainda", html)
        self.assertIn("Nenhum backup guardado ainda", html)

    def test_dois_backups_seguidos_ficam_os_dois(self):
        self.criar()
        self.criar()
        self.assertEqual(len(self.arquivos()), 2)

    def test_backup_inclui_os_horarios_de_atendimento(self):
        with self.app.app_context():
            db.salvar_disponibilidade(self.uid("fono"), [(1, "09:00", "12:00")])
        nome = self.criar_e_nome()
        _, dados = backup.abrir_pacote(backup.decifrar_blocos((self.pasta_backups / nome).read_bytes(), SENHA_BKP))
        fd, tmp = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            Path(tmp).write_bytes(dados)
            conn = sqlite3.connect(tmp)
            self.assertEqual(conn.execute("SELECT dia_semana, inicio, fim FROM disponibilidade").fetchall(), [(1, "09:00", "12:00")])
            conn.close()
        finally:
            os.unlink(tmp)


class TesteVerificarBackup(BaseBackup):
    def test_backup_bom_mostra_o_resumo_e_nao_altera_nada(self):
        nome = self.criar_e_nome()
        antes = self.fotografia()
        html = self.pagina(self.verificar(nome))
        self.assertIn("está íntegro e pode ser restaurado", html)
        self.assertIn("2 pacientes", html)
        self.assertIn("5 usuários", html)
        self.assertRegex(html, r"programa \d+\.\d+\.\d+")
        self.assertEqual(self.pacientes(), ["Paciente Teste", "Segundo Paciente"])
        self.sem_sobras()

    def test_senha_errada(self):
        nome = self.criar_e_nome()
        html = self.pagina(self.verificar(nome, senha="senha errada 123456"))
        self.assertIn("Senha incorreta", html)
        self.assertNotIn("está íntegro", html)

    def test_arquivo_adulterado_e_detectado(self):
        nome = self.criar_e_nome()
        arq = self.pasta_backups / nome
        dados = bytearray(arq.read_bytes())
        dados[len(dados) // 2] ^= 0xFF
        arq.write_bytes(bytes(dados))
        self.assertIn("foi alterado ou está danificado", self.pagina(self.verificar(nome)))

    def test_nomes_invalidos_nao_encontram_nada(self):
        for nome in ("../espacoluz.db", "nao_existe.eluzbak", "", "x/y.db"):
            self.assertIn("não encontrado", self.pagina(self.verificar(nome)), nome)

    def test_verificacao_fica_registrada(self):
        nome = self.criar_e_nome()
        self.verificar(nome)
        with self.app.app_context():
            self.assertIn("backup_verificado", str(db.listar_acessos()))

    def test_so_administrador_verifica(self):
        nome = self.criar_e_nome()
        self.assertEqual(self.verificar(nome, cliente=self.logar("fono")).status_code, 403)

    def test_backup_de_versao_mais_nova_e_apontado_na_verificacao(self):
        nome = self.backup_de_banco(banco_em_bytes(versao=db.VERSAO_ESQUEMA + 1))
        self.assertIn("versão mais nova", self.pagina(self.verificar(nome)))


class TesteRestaurarBackup(BaseBackup):
    def depois_de_mudar(self):
        """Muda dados depois do backup: novo paciente, senha trocada, outro usuário."""
        self.post("/novo", cadastro("Paciente Depois Do Backup", 5), cliente=self.logar("recep"))
        self.post("/admin/usuarios/%d/senha" % self.uid("fono"), {"nova": "senha-nova-depois-123"}, cliente=self.admin)
        with self.app.app_context():
            db.criar_usuario("novato", "Novato", HASH_TESTE, "recepcao")

    def test_restaura_os_dados_do_momento_do_backup(self):
        nome = self.criar_e_nome()
        self.depois_de_mudar()
        self.assertIn("Paciente Depois Do Backup", self.pacientes())
        r = self.restaurar(nome)
        self.assertTrue(r.headers["Location"].endswith("/login"))
        self.assertEqual(self.pacientes(), ["Paciente Teste", "Segundo Paciente"])
        with self.app.app_context():
            self.assertIsNone(db.obter_usuario("novato"))
        self.sem_sobras()

    def test_credenciais_voltam_ao_que_eram(self):
        nome = self.criar_e_nome()
        self.depois_de_mudar()
        self.restaurar(nome)
        novo = self.app.test_client()
        self.assertEqual(self.post("/login", {"u": "fono", "s": "senha-nova-depois-123"}, cliente=novo).status_code, 200)   # senha trocada não vale mais
        self.assertEqual(self.post("/login", {"u": "fono", "s": SENHA}, cliente=novo).status_code, 302)

    def test_guarda_copia_dos_dados_de_antes_e_avisa_na_tela_de_entrada(self):
        nome = self.criar_e_nome()
        self.depois_de_mudar()
        r = self.restaurar(nome)
        copias = self.arquivos(".db")
        self.assertEqual(len([c for c in copias if c.startswith("antes-da-restauracao-")]), 1)
        html = self.html(self.admin, r.headers["Location"])
        self.assertIn("Backup restaurado", html)
        self.assertIn(copias[0], html)
        conn = sqlite3.connect(self.pasta_backups / [c for c in copias if c.startswith("antes-da-restauracao-")][0])
        self.assertIn("Paciente Depois Do Backup", [x[0] for x in conn.execute("SELECT nome FROM pacientes")])   # os dados "de antes" estão lá
        conn.close()

    def test_quem_restaurou_precisa_entrar_de_novo(self):
        nome = self.criar_e_nome()
        self.restaurar(nome)
        self.assertIn("/login", self.admin.get("/").headers["Location"])

    def test_outras_sessoes_abertas_tambem_deixam_de_valer(self):
        nome = self.criar_e_nome()
        recep, fono = self.logar("recep"), self.logar("fono")
        self.assertEqual(recep.get("/").status_code, 200)
        self.restaurar(nome)
        for c in (recep, fono):
            self.assertIn("/login", c.get("/").headers["Location"])
        novo = self.logar("recep")                       # login depois da restauração funciona normalmente
        self.assertEqual(novo.get("/").status_code, 200)

    def test_restauracao_fica_no_registro_de_acessos(self):
        nome = self.criar_e_nome()
        self.restaurar(nome)
        c = self.logar("admin")
        html = self.html(c, "/admin/acessos")
        self.assertIn("backup_restaurado", html)
        self.assertIn(nome, html)
        self.assertNotIn(SENHA_BKP, html)

    def test_senha_errada_nao_mexe_em_nada(self):
        nome = self.criar_e_nome()
        self.depois_de_mudar()
        antes = self.fotografia()
        html = self.pagina(self.restaurar(nome, senha="senha errada 123456"))
        self.assertIn("Senha incorreta", html)
        self.assertIn("Nada foi alterado", html)
        self.assertEqual(self.fotografia(), antes)
        self.assertEqual(self.arquivos(".db"), [])                    # nem cópia de segurança foi criada
        self.assertEqual(self.admin.get("/").status_code, 200)        # e continua logado

    def test_sem_a_palavra_de_confirmacao_nao_restaura(self):
        nome = self.criar_e_nome()
        self.depois_de_mudar()
        for texto in ("", "restaura", "SIM", "RESTAURAR!", " "):
            html = self.pagina(self.restaurar(nome, confirmar=texto))
            self.assertIn("digite RESTAURAR", html, repr(texto))
        self.assertIn("Paciente Depois Do Backup", self.pacientes())

    def test_palavra_de_confirmacao_aceita_minusculas_e_espacos(self):
        nome = self.criar_e_nome()
        self.depois_de_mudar()
        self.restaurar(nome, confirmar="  restaurar ")
        self.assertNotIn("Paciente Depois Do Backup", self.pacientes())

    def test_nomes_invalidos_nao_restauram(self):
        for nome in ("../espacoluz.db", "..\\espacoluz.db", "nao_existe.eluzbak", "", "/etc/passwd"):
            self.assertIn("não encontrado", self.pagina(self.restaurar(nome)), nome)
        self.assertEqual(len(self.pacientes()), 2)

    def test_arquivo_adulterado_nao_restaura(self):
        nome = self.criar_e_nome()
        self.depois_de_mudar()
        arq = self.pasta_backups / nome
        d = bytearray(arq.read_bytes())
        d[-5] ^= 1
        arq.write_bytes(bytes(d))
        html = self.pagina(self.restaurar(nome))
        self.assertIn("Nada foi alterado", html)
        self.assertIn("Paciente Depois Do Backup", self.pacientes())

    def test_arquivo_que_nao_e_backup_nao_restaura(self):
        self.pasta_backups.mkdir()
        (self.pasta_backups / "falso.eluzbak").write_bytes(b"isto nao e um backup" * 10)
        self.assertIn("não é um backup do Espaço Luz", self.pagina(self.restaurar("falso.eluzbak")))

    def test_backup_de_versao_mais_nova_e_recusado_e_nada_muda(self):
        nome = self.backup_de_banco(banco_em_bytes(versao=db.VERSAO_ESQUEMA + 1))
        antes = self.fotografia()
        html = self.pagina(self.restaurar(nome))
        self.assertIn("versão mais nova", html)
        self.assertEqual(self.fotografia(), antes)
        self.assertEqual(self.arquivos(".db"), [])

    def test_backup_sem_administrador_e_recusado(self):
        def sem_admin(conn):
            conn.execute("UPDATE usuarios SET ativo = 0")
        nome = self.backup_de_banco(banco_em_bytes(sem_admin))
        antes = self.fotografia()
        self.assertIn("nenhum administrador ativo", self.pagina(self.restaurar(nome)))
        self.assertEqual(self.fotografia(), antes)

    def test_banco_danificado_dentro_do_backup_e_recusado(self):
        bom = banco_em_bytes()
        nome = self.backup_de_banco(bom[:4096] + os.urandom(8192))
        antes = self.fotografia()
        self.assertIn("danificado", self.pagina(self.restaurar(nome)))
        self.assertEqual(self.fotografia(), antes)

    def test_backup_de_versao_anterior_e_atualizado_ao_restaurar(self):
        def preparar(conn):
            conn.execute("INSERT INTO pacientes (nome, idade, servico) VALUES ('Paciente De Outra Epoca', 9, 'ABA')")
        # um banco na versão 3 (sem a tabela de horários)
        pasta = tempfile.mkdtemp()
        try:
            caminho = Path(pasta) / "v3.db"
            conn = sqlite3.connect(caminho)
            conn.executescript(db.ESQUEMA_V1)
            conn.executescript(db.MIGRACAO_1_PARA_2)
            conn.executescript(db.MIGRACAO_2_PARA_3)
            conn.execute("INSERT INTO usuarios (usuario, nome, senha_hash, perfil) VALUES ('antigo', 'Antigo', ?, 'administrador')", (HASH_TESTE,))
            conn.execute("INSERT INTO pacientes (nome, idade, servico) VALUES ('Paciente De Outra Epoca', 9, 'ABA')")
            conn.execute("PRAGMA user_version = 3")
            conn.commit()
            conn.close()
            nome = self.backup_de_banco(caminho.read_bytes())
        finally:
            shutil.rmtree(pasta, ignore_errors=True)
        self.restaurar(nome)
        conn = sqlite3.connect(self.banco)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], db.VERSAO_ESQUEMA)
        self.assertEqual([r[0] for r in conn.execute("SELECT nome FROM pacientes")], ["Paciente De Outra Epoca"])
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM disponibilidade").fetchone()[0], 0)
        conn.close()
        self.assertTrue(any(c.startswith("antes-da-migracao-v3-para-v%d-" % db.VERSAO_ESQUEMA) for c in self.arquivos(".db")))
        self.assertEqual(self.post("/login", {"u": "antigo", "s": SENHA}, cliente=self.app.test_client()).status_code, 302)

    def test_backup_da_versao_1_tambem_volta_a_funcionar(self):
        pasta = tempfile.mkdtemp()
        try:
            caminho = Path(pasta) / "v1.db"
            conn = sqlite3.connect(caminho)
            conn.executescript(db.ESQUEMA_V1)
            conn.execute("INSERT INTO usuarios (usuario, senha_hash) VALUES ('Antigo', ?)", (HASH_TESTE,))
            conn.execute("INSERT INTO pacientes (nome, idade, servico) VALUES ('Paciente V1', 8, 'ABA')")
            conn.execute("PRAGMA user_version = 1")
            conn.commit()
            conn.close()
            nome = self.backup_de_banco(caminho.read_bytes())
        finally:
            shutil.rmtree(pasta, ignore_errors=True)
        self.restaurar(nome)
        self.assertEqual(self.pacientes(), ["Paciente V1"])
        self.assertEqual(self.post("/login", {"u": "antigo", "s": SENHA}, cliente=self.app.test_client()).status_code, 302)

    def test_desfazer_a_restauracao_pela_copia_automatica_sem_senha(self):
        nome = self.criar_e_nome()
        self.depois_de_mudar()
        self.restaurar(nome)
        copia = [c for c in self.arquivos(".db") if c.startswith("antes-da-restauracao-")][0]
        self.restaurar(copia, senha=None, cliente=self.logar("admin"))
        self.assertIn("Paciente Depois Do Backup", self.pacientes())
        with self.app.app_context():
            self.assertIsNotNone(db.obter_usuario("novato"))

    def test_copia_automatica_que_nao_e_banco_e_recusada(self):
        self.pasta_backups.mkdir()
        (self.pasta_backups / "antes-da-restauracao-falsa.db").write_bytes(b"nao e banco")
        self.assertIn("não é uma cópia válida", self.pagina(self.restaurar("antes-da-restauracao-falsa.db", senha=None)))

    def test_restaurar_duas_vezes_o_mesmo_backup_funciona(self):
        nome = self.criar_e_nome()
        self.restaurar(nome)
        self.restaurar(nome, cliente=self.logar("admin"))
        self.assertEqual(self.pacientes(), ["Paciente Teste", "Segundo Paciente"])
        self.assertEqual(len([c for c in self.arquivos(".db") if c.startswith("antes-da-restauracao-")]), 2)

    def test_falha_no_meio_da_troca_nao_estraga_o_banco(self):
        nome = self.criar_e_nome()
        self.depois_de_mudar()
        chamadas = []
        real = backup._copiar_banco

        def quebra_na_troca(origem, destino):
            chamadas.append(str(destino))
            if len(chamadas) == 2:                      # 1ª chamada: cópia de segurança; 2ª: a troca
                raise sqlite3.OperationalError("disco falhou")
            return real(origem, destino)

        with mock.patch.object(backup, "_copiar_banco", side_effect=quebra_na_troca):
            html = self.pagina(self.restaurar(nome))
        self.assertIn("Nada foi alterado", html)
        self.assertIn("Paciente Depois Do Backup", self.pacientes())          # os dados atuais estão intactos
        self.assertEqual(self.admin.get("/").status_code, 200)
        self.sem_sobras()

    def test_so_administrador_restaura(self):
        nome = self.criar_e_nome()
        clientes = {login: self.logar(login) for login in ("recep", "fono")}      # antes de mudar a senha do fono
        self.depois_de_mudar()
        self.assertEqual(self.restaurar(nome, cliente=clientes["recep"]).status_code, 403)
        # A senha do fono foi redefinida: a sessão antiga dele já não vale (passo 14) e vai para a entrada.
        r = self.restaurar(nome, cliente=clientes["fono"])
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/login"))
        self.assertEqual(self.restaurar(nome, cliente=self.logar("psi")).status_code, 403)   # profissional conectado
        self.assertIn("Paciente Depois Do Backup", self.pacientes())

    def test_restaurar_sem_nenhum_usuario_logado_vai_para_a_entrada(self):
        nome = self.criar_e_nome()
        self.assertIn("/login", self.restaurar(nome, cliente=self.c).headers["Location"])
        self.assertEqual(len(self.pacientes()), 2)

    def test_tela_de_restauracao_avisa_do_risco_e_pede_a_palavra(self):
        self.criar()
        html = self.html(self.admin, "/admin/backup")
        self.assertIn("substitui todos os dados atuais", html)
        self.assertIn("Para confirmar, digite RESTAURAR", html)
        self.assertRegex(html, r'<dialog id="dlg-rest-1"')
        self.assertRegex(html, r'<dialog id="dlg-ver-1"')


class TesteImportarBackup(BaseBackup):
    def enviar(self, conteudo, nome_do_arquivo="meu-backup.eluzbak", cliente=None, csrf=True):
        cliente = cliente or self.admin
        with cliente.session_transaction() as s:
            s.setdefault("csrf", "token-teste")
            token = s["csrf"]
        dados = {"arquivo": (io.BytesIO(conteudo), nome_do_arquivo)}
        if csrf:
            dados["csrf"] = token
        return cliente.post("/admin/backup/importar", data=dados, content_type="multipart/form-data")

    def test_importa_um_backup_valido(self):
        nome = self.criar_e_nome()
        conteudo = (self.pasta_backups / nome).read_bytes()
        r = self.enviar(conteudo, "Backup da Clínica.eluzbak")
        html = self.pagina(r)
        self.assertIn("Backup importado como Backup_da_Cl_nica.eluzbak", html)
        self.assertEqual((self.pasta_backups / "Backup_da_Cl_nica.eluzbak").read_bytes(), conteudo)

    def test_nome_repetido_ganha_numero_e_nao_sobrescreve(self):
        conteudo = backup.MAGICO + b"x" * 100
        self.enviar(conteudo, "igual.eluzbak")
        self.enviar(conteudo + b"y", "igual.eluzbak")
        self.assertEqual(self.arquivos(), ["igual-2.eluzbak", "igual.eluzbak"])
        self.assertNotEqual((self.pasta_backups / "igual.eluzbak").read_bytes(), (self.pasta_backups / "igual-2.eluzbak").read_bytes())

    def test_so_aceita_arquivo_do_programa_com_extensao_certa(self):
        self.assertIn("Só é possível importar", self.pagina(self.enviar(backup.MAGICO + b"x", "backup.zip")))
        self.assertIn("não é um backup do Espaço Luz", self.pagina(self.enviar(b"texto qualquer", "falso.eluzbak")))
        self.assertIn("não é um backup do Espaço Luz", self.pagina(self.enviar(b"", "vazio.eluzbak")))
        self.assertEqual(self.arquivos(), [])

    def test_sem_arquivo_escolhido(self):
        r = self.post("/admin/backup/importar", {}, cliente=self.admin)
        self.assertIn("Escolha o arquivo", self.pagina(r))

    def test_nome_com_caminho_nao_escapa_da_pasta(self):
        self.enviar(backup.MAGICO + b"x", "../../fora.eluzbak")
        self.assertFalse((Path(self.pasta) / "fora.eluzbak").exists())
        self.assertFalse((Path(self.pasta).parent / "fora.eluzbak").exists())
        self.assertEqual(len(self.arquivos()), 1)

    def test_so_administrador_e_com_token(self):
        self.assertEqual(self.enviar(backup.MAGICO + b"x", cliente=self.logar("fono")).status_code, 403)
        self.assertEqual(self.enviar(backup.MAGICO + b"x", csrf=False).status_code, 400)
        self.assertEqual(self.arquivos(), [])

    def test_aceita_arquivo_grande_nesta_tela_mas_nao_nas_outras(self):
        grande = backup.MAGICO + os.urandom(3 * 1024 * 1024)
        self.assertIn("Backup importado", self.pagina(self.enviar(grande)))
        r = self.admin.post("/novo", data={"csrf": "x", "nome": "a" * (3 * 1024 * 1024), "data_nascimento": "2020-01-01", "servico": "ABA"})
        self.assertEqual(r.status_code, 413)
        r = self.logar("recep").post("/agenda/novo", data={"lixo": "a" * (3 * 1024 * 1024)})
        self.assertEqual(r.status_code, 413)

    def test_backup_de_outro_computador_restaura_aqui(self):
        """Cria um backup em OUTRA instalação, importa e restaura nesta."""
        outra_pasta = tempfile.mkdtemp()
        try:
            outra = create_app(pasta_dados=outra_pasta)
            with outra.app_context():
                db.criar_usuario("chefe", "Chefe Da Outra", HASH_TESTE, "administrador")
                db.inserir_paciente("Paciente Do Outro Computador", 10, "ABA")
            r = backup.criar_backup(Path(outra_pasta) / "espacoluz.db", Path(outra_pasta) / "backups", SENHA_BKP)
            conteudo = r["arquivo"].read_bytes()
        finally:
            shutil.rmtree(outra_pasta, ignore_errors=True)
        self.enviar(conteudo, "do-outro-pc.eluzbak")
        self.assertIn("está íntegro", self.pagina(self.verificar("do-outro-pc.eluzbak")))
        self.restaurar("do-outro-pc.eluzbak")
        self.assertEqual(self.pacientes(), ["Paciente Do Outro Computador"])
        self.assertEqual(self.post("/login", {"u": "chefe", "s": SENHA}, cliente=self.app.test_client()).status_code, 302)
        self.assertEqual(self.post("/login", {"u": "admin", "s": SENHA}, cliente=self.app.test_client()).status_code, 200)   # usuários de antes não existem mais


class TesteExcluirEAbrirPasta(BaseBackup):
    def test_exclui_o_arquivo_escolhido(self):
        a = self.criar_e_nome()
        (self.pasta_backups / "outro.eluzbak").write_bytes(backup.MAGICO)
        r = self.post("/admin/backup/excluir", {"arquivo": a}, cliente=self.admin)
        self.assertIn("Arquivo %s excluído" % a, self.pagina(r))
        self.assertEqual(self.arquivos(), ["outro.eluzbak"])
        with self.app.app_context():
            self.assertIn("backup_excluido", str(db.listar_acessos()))

    def test_nomes_suspeitos_nao_apagam_nada(self):
        self.criar()
        (Path(self.pasta) / "fora.db").write_bytes(b"x")
        for nome in ("../fora.db", "..\\fora.db", "../espacoluz.db", "/etc/passwd", "", "nao_existe.eluzbak"):
            self.assertIn("não encontrado", self.pagina(self.post("/admin/backup/excluir", {"arquivo": nome}, cliente=self.admin)), nome)
        self.assertTrue((Path(self.pasta) / "fora.db").exists())
        self.assertTrue(self.banco.exists())
        self.assertEqual(len(self.arquivos()), 1)

    def test_botao_de_excluir_pede_confirmacao(self):
        nome = self.criar_e_nome()
        self.assertIn('data-confirmar="Excluir o arquivo %s?' % nome, self.html(self.admin, "/admin/backup"))

    def test_so_administrador_exclui(self):
        nome = self.criar_e_nome()
        r = self.post("/admin/backup/excluir", {"arquivo": nome}, cliente=self.logar("recep"))
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.arquivos(), [nome])

    def test_abrir_a_pasta(self):
        with mock.patch("app.backup.abrir_pasta", return_value=True) as abrir:
            r = self.post("/admin/backup/abrir-pasta", {}, cliente=self.admin)
        abrir.assert_called_once_with(self.pasta_backups)
        self.assertNotIn("Não foi possível abrir", self.pagina(r))
        self.assertTrue(self.pasta_backups.is_dir())

    def test_se_nao_conseguir_abrir_mostra_onde_fica(self):
        with mock.patch("app.backup.abrir_pasta", return_value=False):
            html = self.pagina(self.post("/admin/backup/abrir-pasta", {}, cliente=self.admin))
        self.assertIn("Não foi possível abrir a pasta automaticamente", html)
        self.assertIn(str(self.pasta_backups), html)

    @unittest.skipIf(os.name == "nt", "no Windows o programa realmente abre a pasta")
    def test_fora_do_windows_abrir_pasta_devolve_falso(self):
        self.assertFalse(backup.abrir_pasta(self.pasta_backups))

    def test_no_windows_usa_o_explorador(self):
        with mock.patch("app.backup.os.name", "nt"), mock.patch("app.backup.os.startfile", create=True) as start:
            self.assertTrue(backup.abrir_pasta(self.pasta_backups))
        start.assert_called_once_with(str(self.pasta_backups))
        with mock.patch("app.backup.os.name", "nt"), mock.patch("app.backup.os.startfile", create=True, side_effect=OSError("x")):
            self.assertFalse(backup.abrir_pasta(self.pasta_backups))


class TesteLembreteDeBackup(BaseBackup):
    def aviso(self, cliente=None):
        html = self.html(cliente or self.admin, "/")
        m = re.search(r'<div class="alerta aviso"[^>]*>\s*<svg[^>]*>.*?</svg>\s*<div><strong>([^<]*backup[^<]*)</strong>', html, re.S)
        return m.group(1) if m else None

    def envelhecer(self, nome, dias):
        t = (datetime.now() - timedelta(days=dias)).timestamp()
        os.utime(self.pasta_backups / nome, (t, t))

    def test_sem_nenhum_backup_o_administrador_e_avisado(self):
        self.assertEqual(self.aviso(), "Ainda não foi feito nenhum backup criptografado dos dados.")
        self.assertIn("Abrir Backup", self.html(self.admin, "/"))

    def test_depois_de_um_backup_o_aviso_some(self):
        self.criar()
        self.assertIsNone(self.aviso())

    def test_backup_antigo_volta_a_avisar_com_os_dias(self):
        nome = self.criar_e_nome()
        self.envelhecer(nome, 10)
        self.assertRegex(self.aviso(), r"O último backup foi feito há 10 dias \(\d\d/\d\d/\d{4}\)\.")

    def test_limite_de_sete_dias(self):
        nome = self.criar_e_nome()
        self.envelhecer(nome, 6)
        self.assertIsNone(self.aviso())
        self.envelhecer(nome, 7)
        self.assertIsNotNone(self.aviso())

    def test_copia_automatica_nao_conta_como_backup(self):
        self.pasta_backups.mkdir()
        (self.pasta_backups / "antes-da-restauracao-x.db").write_bytes(b"x")
        self.assertIsNotNone(self.aviso())

    def test_outros_perfis_nunca_veem_o_lembrete(self):
        for login in ("recep", "fono", "psi"):
            html = self.html(self.logar(login), "/")
            self.assertNotIn("backup", html.lower().replace("/admin/backup", ""), login)

    def test_menu_de_backup_so_para_administrador_e_marca_o_item_ativo(self):
        html = self.html(self.admin, "/admin/backup")
        ativos = re.findall(r'class="item ativo"[^>]*>.*?<span class="rotulo">([^<]*)</span>', html, re.S)
        self.assertEqual(ativos, ["Backup"])
        for login in ("recep", "fono"):
            self.assertNotIn("/admin/backup", self.html(self.logar(login), "/"))


class TesteBackupDeTodosOsPerfisDeDados(BaseBackup):
    """Ciclo completo com dados de todas as áreas: cria, bagunça tudo, restaura e confere."""
    def test_ciclo_completo(self):
        fono = self.logar("fono")
        self.relatorio(fono, objetivos="RELATORIO-ANTES-DO-BACKUP")
        self.post("/agenda/novo", {"pid": "1", "data": (datetime.now() + timedelta(days=3)).date().isoformat(), "hora": "10:00", "tipo": "ABA", "duracao": "60"}, cliente=self.logar("recep"))
        with self.app.app_context():
            db.salvar_disponibilidade(self.uid("fono"), [(0, "08:00", "12:00")])
            db.definir_paciente_ativo(2, False)
        nome = self.criar_e_nome()

        # bagunça tudo
        with self.app.app_context():
            conn = db.conexao()
            with conn:
                # O programa não apaga evoluções (passo 15): aqui alguém "por fora" tira a trava e apaga tudo.
                conn.execute("DROP TRIGGER relatorios_nao_apaga")
                conn.execute("DELETE FROM relatorios")
                conn.execute("DELETE FROM agendamentos")
                conn.execute("DELETE FROM disponibilidade")
                conn.execute("UPDATE pacientes SET nome = 'Apagado', ativo = 1")
                conn.execute("UPDATE regras_relatorio SET restrito = 0")

        self.restaurar(nome)
        c = self.logar("fono")
        html = self.html(c, "/paciente/1?aba=evolucoes")
        self.assertIn("RELATORIO-ANTES-DO-BACKUP", html)
        self.assertEqual(self.contar("agendamentos"), 1)
        with self.app.app_context():                                               # a trava voltou com o backup
            self.assertEqual(db.conexao().execute("SELECT COUNT(*) FROM sqlite_master WHERE type = 'trigger' "
                                                  "AND name = 'relatorios_nao_apaga'").fetchone()[0], 1)
        with self.app.app_context():
            self.assertEqual([p["nome"] for p in db.listar_pacientes(True)], ["Paciente Teste", "Segundo Paciente"])
            self.assertEqual(db.obter_paciente(2)["ativo"], 0)                     # o arquivamento voltou
            self.assertTrue(db.obter_regras()[self.esp["Psicólogo"]]["restrito"])  # a trava de relatórios voltou
            self.assertEqual(len(db.obter_disponibilidade(self.uid("fono"))), 1)


if __name__ == "__main__":
    unittest.main()
