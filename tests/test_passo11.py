"""Passo 11: relatórios enviados como arquivo (PDF, Word, JPG, PNG). Somente dados fictícios."""
import io
import re
import shutil
import sqlite3
import tempfile
import unittest
import zipfile
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from app import auditoria, backup, create_app, db, documentos, permissoes
from tests.test_app import HASH_TESTE, SENHA, BaseTeste

HOJE = date.today().isoformat()
AMANHA = (date.today() + timedelta(days=1)).isoformat()

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n" + b"conteudo ficticio"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 40


def fazer_docx(com_word=True, extras=()):
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        if com_word:
            z.writestr("word/document.xml", "<w:document/>")
        for nome in extras:
            z.writestr(nome, "x")
    return saida.getvalue()


DOCX = fazer_docx()


class BaseDoc(BaseTeste):
    """Usuários: admin, psi (Psicólogo), fono, neuro e recep. Paciente 1: 'Paciente Teste'."""

    def enviar(self, cliente, pid=1, titulo="Relatório de teste", tipo="relatorio", data=HOJE, dados=PDF,
               nome="relatorio.pdf", csrf=True, **extra):
        self.html(cliente, "/paciente/%d" % pid)                    # garante o token da sessão
        with cliente.session_transaction() as s:
            token = s.setdefault("csrf", "token-teste")
        campos = {"titulo": titulo, "tipo": tipo, "data": data}
        if csrf:
            campos["csrf"] = token
        campos.update(extra)
        if dados is not None:
            campos["arquivo"] = (io.BytesIO(dados), nome)
        return cliente.post("/paciente/%d/documentos" % pid, data=campos, content_type="multipart/form-data")

    def enviado(self, login="psi", **extra):
        """Envia e devolve o número do documento criado (o envio precisa ter dado certo)."""
        r = self.enviar(self.logar(login), **extra)
        self.assertEqual(r.status_code, 302, r.get_data(as_text=True)[:300])
        return self.linhas("SELECT MAX(id) AS i FROM documentos")[0]["i"]

    def linhas(self, sql, params=()):
        with self.app.app_context():
            return [dict(r) for r in db.conexao().execute(sql, params)]

    def total(self):
        return self.contar("documentos")

    def eventos(self, evento):
        return self.linhas("SELECT * FROM registro_acessos WHERE evento = ? ORDER BY id", (evento,))

    def arquivar_paciente(self, pid=1):
        with self.app.app_context():
            db.definir_paciente_ativo(pid, False)


# ======================================================================
class TesteFormatos(unittest.TestCase):
    def test_reconhece_cada_formato_pelo_conteudo(self):
        self.assertEqual(documentos.detectar_formato(PDF), "pdf")
        self.assertEqual(documentos.detectar_formato(PNG), "png")
        self.assertEqual(documentos.detectar_formato(JPG), "jpg")
        self.assertEqual(documentos.detectar_formato(DOCX), "docx")

    def test_recusa_o_que_nao_e_um_dos_formatos(self):
        casos = {"programa": b"MZ\x90\x00" + b"\x00" * 50, "texto": b"ola, isto e um texto",
                 "html": b"<html><script>alert(1)</script></html>", "vazio": b"",
                 "zip_sem_word": fazer_docx(com_word=False), "zip_qualquer": fazer_docx(extras=("a.txt",))[:30],
                 "xlsx": self._zip_sem_pasta_word()}
        for nome, dados in casos.items():
            self.assertIsNone(documentos.detectar_formato(dados), nome)

    def _zip_sem_pasta_word(self):
        saida = io.BytesIO()
        with zipfile.ZipFile(saida, "w") as z:
            z.writestr("[Content_Types].xml", "<Types/>")
            z.writestr("xl/workbook.xml", "<workbook/>")
        return saida.getvalue()

    def test_a_extensao_precisa_combinar_com_o_conteudo(self):
        self.assertEqual(documentos.validar_arquivo("a.pdf", PDF), ("pdf", None))
        self.assertEqual(documentos.validar_arquivo("A.PDF", PDF), ("pdf", None))
        self.assertEqual(documentos.validar_arquivo("foto.jpeg", JPG), ("jpg", None))
        self.assertEqual(documentos.validar_arquivo("foto.jpg", JPG), ("jpg", None))
        self.assertEqual(documentos.validar_arquivo("x.png", PNG), ("png", None))
        self.assertEqual(documentos.validar_arquivo("x.docx", DOCX), ("docx", None))
        for nome, dados in (("x.png", PDF), ("x.pdf", PNG), ("x.exe", PDF), ("semextensao", PDF),
                            ("x.docx", PDF), ("x.pdf", DOCX), ("x.jpg", PNG), ("x.pdf.exe", PDF)):
            formato, erro = documentos.validar_arquivo(nome, dados)
            self.assertIsNone(formato, nome)
            self.assertTrue(erro, nome)

    def test_arquivo_vazio_e_arquivo_grande_demais(self):
        self.assertTrue(documentos.validar_arquivo("a.pdf", b"")[1])
        with mock.patch.object(documentos, "LIMITE_BYTES", 100):
            formato, erro = documentos.validar_arquivo("a.pdf", PDF + b"x" * 100)
        self.assertIsNone(formato)
        self.assertIn("MB", erro)

    def test_docx_com_itens_demais_e_recusado(self):
        with mock.patch.object(documentos, "_MAX_ITENS_DO_DOCX", 2):
            self.assertIsNone(documentos.detectar_formato(fazer_docx(extras=("a", "b", "c"))))

    def test_titulo(self):
        self.assertEqual(documentos.ler_titulo("  Relatório   de  ABA \n"), "Relatório de ABA")
        self.assertEqual(documentos.ler_titulo("Rel\x00\x07atório"), "Relatório")
        for ruim in ("", "  ", "ab", "x" * 121, None):
            self.assertIsNone(documentos.ler_titulo(ruim), repr(ruim))
        self.assertEqual(len(documentos.ler_titulo("x" * 120)), 120)

    def test_data(self):
        self.assertEqual(documentos.ler_data(HOJE), HOJE)
        for ruim in (AMANHA, "1999-12-31", "2026-13-40", "", None, "ontem"):
            self.assertIsNone(documentos.ler_data(ruim), repr(ruim))

    def test_nome_para_baixar_nao_leva_acento_nem_simbolo_nem_caminho(self):
        self.assertEqual(documentos.nome_para_baixar("Relatório de Avaliação Neuropsicológica", "pdf", "2026-10-01"),
                         "relatorio-de-avaliacao-neuropsicologica-2026-10-01.pdf")
        nome = documentos.nome_para_baixar("../../etc/passwd\r\n", "docx")
        self.assertEqual(nome, "etc-passwd.docx")
        self.assertEqual(documentos.nome_para_baixar("???", "jpg"), "documento.jpg")
        self.assertEqual(documentos.nome_para_baixar("x", "png"), "x.png")


# ======================================================================
class TesteBancoDeDocumentos(BaseDoc):
    def criar(self, **extra):
        d = dict(pid=1, titulo="Doc", tipo="relatorio", data=HOJE, formato="pdf", dados=PDF,
                 sha256=documentos.impressao_digital(PDF), autor_id=self.uid("psi"),
                 autor_especialidade_id=self.esp["Psicólogo"], quando="2030-01-01 10:00:00")
        d.update(extra)
        with self.app.app_context():
            return db.criar_documento(d["pid"], d["titulo"], d["tipo"], d["data"], d["formato"], d["dados"],
                                      d["sha256"], d["autor_id"], d["autor_especialidade_id"], d["quando"])

    def sql(self, comando, params=()):
        """Executa direto no arquivo do banco, como faria alguém de fora do programa."""
        conn = sqlite3.connect(Path(self.pasta) / "espacoluz.db")
        try:
            with conn:
                conn.execute(comando, params)
        finally:
            conn.close()

    def test_o_banco_recusa_apagar(self):
        did = self.criar()
        with self.assertRaises(sqlite3.DatabaseError) as e:
            self.sql("DELETE FROM documentos WHERE id = ?", (did,))
        self.assertIn("não podem ser apagados", str(e.exception))
        self.assertEqual(self.total(), 1)

    def test_o_banco_recusa_mudar_titulo_data_tipo_e_conteudo(self):
        did = self.criar()
        for coluna, valor in (("titulo", "Outro"), ("tipo", "laudo"), ("data", "2020-01-01"), ("conteudo", b"x"),
                              ("sha256", "abc"), ("formato", "png"), ("paciente_id", 2), ("autor_id", 1),
                              ("enviado_em", "2000-01-01 00:00:00"), ("tamanho", 1)):
            with self.assertRaises(sqlite3.DatabaseError, msg=coluna):
                self.sql("UPDATE documentos SET %s = ? WHERE id = ?" % coluna, (valor, did))
        linha = self.linhas("SELECT titulo, conteudo FROM documentos WHERE id = ?", (did,))[0]
        self.assertEqual((linha["titulo"], bytes(linha["conteudo"])), ("Doc", PDF))

    def test_remover_marca_quem_e_quando_e_guarda_o_arquivo(self):
        did = self.criar()
        with self.app.app_context():
            self.assertTrue(db.remover_documento(did, "psi", "2030-02-02 09:00:00"))
            self.assertFalse(db.remover_documento(did, "outro", "2030-03-03 09:00:00"))     # já removido
            self.assertEqual(db.listar_documentos(1), [])
            self.assertEqual(db.contar_documentos(1), 0)
            self.assertEqual(db.obter_conteudo_do_documento(did), PDF)
        linha = self.linhas("SELECT removido_em, removido_por FROM documentos")[0]
        self.assertEqual((linha["removido_em"], linha["removido_por"]), ("2030-02-02 09:00:00", "psi"))

    def test_documento_removido_nao_volta_nem_muda(self):
        did = self.criar()
        with self.app.app_context():
            db.remover_documento(did, "psi", "2030-02-02 09:00:00")
        with self.assertRaises(sqlite3.DatabaseError):
            self.sql("UPDATE documentos SET removido_em = NULL WHERE id = ?", (did,))

    def test_formato_invalido_e_recusado_pelo_banco(self):
        with self.assertRaises(sqlite3.DatabaseError):
            self.criar(formato="exe")

    def test_a_lista_vem_sem_o_conteudo_do_arquivo(self):
        self.criar(titulo="A", data="2030-01-01")
        self.criar(titulo="B", data="2030-06-01")
        with self.app.app_context():
            lista = db.listar_documentos(1)
        self.assertEqual([d["titulo"] for d in lista], ["B", "A"])
        for d in lista:
            self.assertNotIn("conteudo", d)
        self.assertEqual(lista[0]["autor_nome"], "Psi Teste")
        self.assertEqual(lista[0]["autor_especialidade"], "Psicólogo")


# ======================================================================
class TesteEnvio(BaseDoc):
    def test_profissional_com_especialidade_envia_e_o_arquivo_fica_igual(self):
        did = self.enviado("psi", titulo="Relatório de ABA", tipo="laudo", data="2026-10-01")
        d = self.linhas("SELECT * FROM documentos WHERE id = ?", (did,))[0]
        self.assertEqual((d["paciente_id"], d["titulo"], d["tipo"], d["data"], d["formato"], d["tamanho"]),
                         (1, "Relatório de ABA", "laudo", "2026-10-01", "pdf", len(PDF)))
        self.assertEqual(bytes(d["conteudo"]), PDF)
        self.assertEqual(d["sha256"], documentos.impressao_digital(PDF))
        self.assertEqual((d["autor_id"], d["autor_especialidade_id"]), (self.uid("psi"), self.esp["Psicólogo"]))
        self.assertIsNone(d["removido_em"])

    def test_o_envio_leva_para_a_aba_com_aviso(self):
        r = self.enviar(self.logar("psi"))
        self.assertEqual(r.status_code, 302)
        self.assertIn("/paciente/1?aba=documentos", r.headers["Location"])
        self.assertIn("msg=documento_enviado", r.headers["Location"])
        html = self.html(self.logar("psi"), "/paciente/1?aba=documentos&msg=documento_enviado")
        self.assertIn("Relatório enviado.", html)

    def test_aceita_os_quatro_formatos(self):
        for dados, nome, formato in ((PDF, "a.pdf", "pdf"), (DOCX, "a.docx", "docx"), (JPG, "a.jpg", "jpg"),
                                     (PNG, "a.png", "png")):
            self.enviado("psi", dados=dados, nome=nome)
            self.assertEqual(self.linhas("SELECT formato FROM documentos ORDER BY id DESC LIMIT 1")[0]["formato"],
                             formato)

    def test_o_nome_do_arquivo_enviado_nao_e_guardado(self):
        self.enviado("psi", nome="JOAO-DA-SILVA-laudo-secreto.pdf")
        tudo = str(self.linhas("SELECT * FROM documentos")[0]).replace(str(PDF), "")
        self.assertNotIn("SILVA", tudo)
        self.assertNotIn("secreto", tudo)

    def test_administrador_recepcao_e_profissional_sem_especialidade_nao_enviam(self):
        with self.app.app_context():
            db.criar_usuario("semesp", "Sem Especialidade", HASH_TESTE, "profissional", None)
        for login in ("admin", "recep", "semesp"):
            c = self.logar(login)
            self.assertEqual(c.get("/paciente/1/documentos/novo").status_code, 403, login)
            self.assertEqual(self.enviar(c).status_code, 403, login)
        self.assertEqual(self.total(), 0)
        self.assertEqual(len(self.eventos("acesso_negado")), 6)

    def test_sem_login_vai_para_a_entrada(self):
        c = self.app.test_client()
        r = c.post("/paciente/1/documentos", data={"titulo": "x"}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login", r.headers["Location"])
        self.assertEqual(c.get("/paciente/1/documentos/novo").status_code, 302)
        self.assertEqual(self.total(), 0)

    def test_sem_token_de_seguranca_e_recusado(self):
        self.assertEqual(self.enviar(self.logar("psi"), csrf=False).status_code, 400)
        self.assertEqual(self.total(), 0)

    def test_arquivo_que_nao_e_aceito_nao_grava_nada(self):
        c = self.logar("psi")
        for dados, nome in ((b"MZ\x90\x00" + b"\x00" * 60, "programa.pdf"), (PDF, "relatorio.exe"),
                            (PNG, "relatorio.pdf"), (b"texto simples", "a.txt"), (b"", "vazio.pdf")):
            r = self.enviar(c, dados=dados, nome=nome)
            self.assertEqual(r.status_code, 400, nome)
            self.assertIn("não é aceito" if dados else "Escolha um arquivo", r.get_data(as_text=True), nome)
        self.assertEqual(self.total(), 0)

    def test_sem_arquivo_escolhido(self):
        r = self.enviar(self.logar("psi"), dados=None)
        self.assertEqual(r.status_code, 400)
        self.assertIn("Escolha um arquivo", r.get_data(as_text=True))
        self.assertEqual(self.total(), 0)

    def test_campos_invalidos_nao_gravam_e_o_formulario_volta_preenchido(self):
        c = self.logar("psi")
        for extra in ({"titulo": "ab"}, {"titulo": ""}, {"tipo": "invento"}, {"data": AMANHA}, {"data": "x"}):
            r = self.enviar(c, **extra)
            self.assertEqual(r.status_code, 400, extra)
            self.assertIn("Confira os campos", r.get_data(as_text=True))
        r = self.enviar(c, titulo="ab")
        self.assertIn('value="ab"', r.get_data(as_text=True))
        self.assertEqual(self.total(), 0)

    def test_paciente_arquivado_ou_inexistente_nao_recebe(self):
        c = self.logar("psi")
        self.arquivar_paciente()
        self.assertEqual(self.enviar(c).status_code, 302)
        self.assertEqual(c.get("/paciente/1/documentos/novo").status_code, 302)
        self.assertEqual(self.enviar(c, pid=999).status_code, 302)
        self.assertEqual(self.total(), 0)

    def test_arquivo_maior_que_o_limite_e_recusado_sem_gravar(self):
        c = self.logar("psi")
        with mock.patch.object(documentos, "LIMITE_BYTES", 200), mock.patch.object(documentos, "LIMITE_PEDIDO", 2000):
            r = self.enviar(c, dados=PDF + b"x" * 5000)
            self.assertEqual(r.status_code, 413)
            r = self.enviar(c, dados=PDF + b"x" * 300)      # cabe no pedido, mas passa do limite do arquivo
            self.assertEqual(r.status_code, 400)
            self.assertIn("MB", r.get_data(as_text=True))
        self.assertEqual(self.total(), 0)

    def test_arquivo_no_limite_passa(self):
        c = self.logar("psi")
        with mock.patch.object(documentos, "LIMITE_BYTES", len(PDF) + 50):
            self.assertEqual(self.enviar(c, dados=PDF + b"x" * 50).status_code, 302)
        self.assertEqual(self.total(), 1)

    def test_os_outros_envios_continuam_limitados_a_2_mb(self):
        c = self.logar("psi")
        self.html(c, "/paciente/1")
        r = c.post("/relatorio/novo", data={"csrf": "x", "objetivos": "a" * (3 * 1024 * 1024)})
        self.assertEqual(r.status_code, 413)

    def test_formulario_mostra_os_limites_e_as_extensoes(self):
        html = self.html(self.logar("psi"), "/paciente/1/documentos/novo")
        self.assertIn('enctype="multipart/form-data"', html)
        self.assertIn('accept=".pdf,.docx,.jpg,.jpeg,.png"', html)
        self.assertIn("até 15 MB", html)
        self.assertIn("Paciente Teste", html)

    def test_o_titulo_com_html_e_escapado_na_ficha(self):
        self.enviado("psi", titulo="<script>alert(1)</script> laudo")
        html = self.html(self.logar("psi"), "/paciente/1?aba=documentos")
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;", html)


# ======================================================================
class TesteFichaEAba(BaseDoc):
    def test_a_aba_aparece_para_quem_ve_conteudo_clinico(self):
        for login in ("admin", "psi", "fono"):
            html = self.html(self.logar(login), "/paciente/1")
            self.assertIn("aba=documentos", html, login)
        self.assertNotIn("aba=documentos", self.html(self.logar("recep"), "/paciente/1"))

    def test_recepcao_nao_abre_a_aba_nem_ve_a_lista(self):
        self.enviado("psi", titulo="Titulo-Reservado")
        html = self.html(self.logar("recep"), "/paciente/1?aba=documentos")
        self.assertNotIn("Titulo-Reservado", html)
        self.assertNotIn("Relatórios enviados", html)

    def test_botao_de_enviar_so_para_quem_pode_enviar(self):
        for login, deve in (("psi", True), ("fono", True), ("admin", False)):
            html = self.html(self.logar(login), "/paciente/1?aba=documentos")
            self.assertEqual("/documentos/novo" in html or "documentos/novo" in html, deve, login)

    def test_paciente_arquivado_nao_oferece_envio_nem_remocao_mas_deixa_baixar(self):
        did = self.enviado("psi")
        self.arquivar_paciente()
        html = self.html(self.logar("psi"), "/paciente/1?aba=documentos")
        self.assertNotIn("documentos/novo", html)
        self.assertNotIn("/remover", html)
        self.assertIn("/documentos/%d/baixar" % did, html)

    def test_lista_vazia(self):
        self.assertIn("Nenhum relatório enviado", self.html(self.logar("psi"), "/paciente/1?aba=documentos"))

    def test_a_lista_mostra_titulo_tipo_autor_formato_e_tamanho(self):
        self.enviado("fono", titulo="Avaliação inicial", tipo="avaliacao", data="2026-09-30", dados=DOCX, nome="a.docx")
        html = self.html(self.logar("psi"), "/paciente/1?aba=documentos")
        for esperado in ("Avaliação inicial", "30/09/2026", "Fono Teste", "Fonoaudiólogo", "Word", "Avaliação"):
            self.assertIn(esperado, html, esperado)

    def test_so_aparecem_os_documentos_do_proprio_paciente(self):
        with self.app.app_context():
            db.inserir_paciente("Outro Paciente", 9, "ABA")
        self.enviado("psi", titulo="Doc-do-um", pid=1)
        self.enviado("psi", titulo="Doc-do-dois", pid=2)
        html = self.html(self.logar("psi"), "/paciente/1?aba=documentos")
        self.assertIn("Doc-do-um", html)
        self.assertNotIn("Doc-do-dois", html)

    def test_a_ficha_continua_abrindo_as_outras_abas(self):
        c = self.logar("psi")
        for aba in ("dados", "atendimentos", "evolucoes", "documentos"):
            self.assertEqual(c.get("/paciente/1?aba=%s" % aba).status_code, 200, aba)


# ======================================================================
class TesteTravaDeRelatorios(BaseDoc):
    """A trava de relatórios do administrador vale também para os arquivos enviados."""

    def test_a_psicologia_ja_vem_restrita_tambem_para_os_arquivos(self):
        did = self.enviado("psi", titulo="Titulo-Do-Psicologo")
        self.assertEqual(self.logar("psi").get("/documentos/%d/baixar" % did).status_code, 200)
        for login in ("fono", "neuro", "admin", "recep"):
            self.assertEqual(self.logar(login).get("/documentos/%d/baixar" % did).status_code, 403, login)
        self.assertNotIn("Titulo-Do-Psicologo", self.html(self.logar("fono"), "/paciente/1?aba=documentos"))

    def test_sem_trava_profissionais_e_administrador_leem(self):
        did = self.enviado("fono", titulo="Doc-aberto")
        for login in ("psi", "fono", "neuro", "admin"):
            r = self.logar(login).get("/documentos/%d/baixar" % did)
            self.assertEqual(r.status_code, 200, login)
            r.close()

    def test_recepcao_nunca_baixa(self):
        did = self.enviado("psi")
        r = self.logar("recep").get("/documentos/%d/baixar" % did)
        self.assertEqual(r.status_code, 403)
        self.assertNotIn(b"conteudo ficticio", r.data)

    def test_com_trava_so_a_mesma_especialidade_le(self):
        did = self.enviado("psi", titulo="Titulo-Do-Psicologo")
        self.regra(self.logar("admin"), "Psicólogo", restrito=True)
        self.assertEqual(self.logar("psi").get("/documentos/%d/baixar" % did).status_code, 200)
        for login in ("fono", "neuro", "admin", "recep"):
            r = self.logar(login).get("/documentos/%d/baixar" % did)
            self.assertEqual(r.status_code, 403, login)
            self.assertNotIn(b"conteudo ficticio", r.data, login)

    def test_com_trava_o_titulo_nem_chega_para_quem_nao_pode_ler(self):
        self.enviado("psi", titulo="Titulo-Do-Psicologo", data="2026-09-30")
        self.regra(self.logar("admin"), "Psicólogo", restrito=True)
        html = self.html(self.logar("fono"), "/paciente/1?aba=documentos")
        self.assertNotIn("Titulo-Do-Psicologo", html)
        self.assertNotIn("/baixar", html)
        self.assertIn("Restrito", html)
        self.assertIn("30/09/2026", html)
        self.assertIn("Titulo-Do-Psicologo", self.html(self.logar("psi"), "/paciente/1?aba=documentos"))

    def test_leitores_liberados_e_administrador_quando_a_regra_permite(self):
        did = self.enviado("psi")
        self.regra(self.logar("admin"), "Psicólogo", restrito=True, leitores=("Neuropsicólogo",), admin_le=True)
        for login in ("psi", "neuro", "admin"):
            r = self.logar(login).get("/documentos/%d/baixar" % did)
            self.assertEqual(r.status_code, 200, login)
            r.close()
        self.assertEqual(self.logar("fono").get("/documentos/%d/baixar" % did).status_code, 403)

    def test_a_trava_segue_o_documento_mesmo_se_o_profissional_mudar_de_especialidade(self):
        did = self.enviado("psi")
        self.regra(self.logar("admin"), "Psicólogo", restrito=True)
        with self.app.app_context():
            conn = db.conexao()
            with conn:
                conn.execute("UPDATE usuarios SET especialidade_id = ? WHERE usuario = 'psi'", (self.esp["Fonoaudiólogo"],))
        # o autor continua lendo o que enviou; a trava continua sendo a da especialidade de quando enviou
        self.assertEqual(self.logar("psi").get("/documentos/%d/baixar" % did).status_code, 200)
        self.assertEqual(self.logar("fono").get("/documentos/%d/baixar" % did).status_code, 403)

    def test_a_regra_de_leitura_fica_em_permissoes(self):
        regras = {1: {"restrito": True, "admin_le": False, "leitores": set()}}
        doc = {"autor_id": 10, "autor_especialidade_id": 1}
        profissional = {"perfil": "profissional", "id": 11, "especialidade_id": 2}
        self.assertFalse(permissoes.pode_ler_documento(profissional, doc, regras))
        self.assertTrue(permissoes.pode_ler_documento(dict(profissional, id=10), doc, regras))
        self.assertFalse(permissoes.pode_ler_documento({"perfil": "recepcao", "id": 1, "especialidade_id": None}, doc, {}))


# ======================================================================
class TesteBaixar(BaseDoc):
    def test_entrega_o_mesmo_arquivo_como_download(self):
        did = self.enviado("fono", titulo="Relatório de Avaliação", data="2026-10-01", dados=DOCX, nome="a.docx")
        r = self.logar("psi").get("/documentos/%d/baixar" % did)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data, DOCX)
        self.assertEqual(r.mimetype, documentos.tipo_para_o_navegador("docx"))
        self.assertEqual(r.headers["Content-Disposition"],
                         "attachment; filename=relatorio-de-avaliacao-2026-10-01.docx")
        self.assertEqual(r.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(r.headers["Cache-Control"], "no-store")

    def test_o_nome_do_download_nao_leva_o_nome_do_paciente(self):
        did = self.enviado("psi", titulo="Relatório")
        r = self.logar("psi").get("/documentos/%d/baixar" % did)
        self.assertNotIn("Paciente", r.headers["Content-Disposition"])
        self.assertNotIn("Teste", r.headers["Content-Disposition"])

    def test_cada_formato_sai_com_o_seu_tipo(self):
        for dados, nome, mime in ((PDF, "a.pdf", "application/pdf"), (JPG, "a.jpg", "image/jpeg"),
                                  (PNG, "a.png", "image/png")):
            did = self.enviado("psi", dados=dados, nome=nome)
            r = self.logar("psi").get("/documentos/%d/baixar" % did)
            self.assertEqual((r.mimetype, r.data), (mime, dados))

    def test_documento_inexistente_ou_removido_nao_e_entregue(self):
        c = self.logar("psi")
        self.assertEqual(c.get("/documentos/999/baixar").status_code, 302)
        did = self.enviado("psi")
        with self.app.app_context():
            db.remover_documento(did, "psi", "2030-01-01 10:00:00")
        r = c.get("/documentos/%d/baixar" % did)
        self.assertEqual(r.status_code, 302)
        self.assertNotIn(b"conteudo ficticio", r.data)

    def test_sem_login_vai_para_a_entrada(self):
        did = self.enviado("psi")
        r = self.app.test_client().get("/documentos/%d/baixar" % did)
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login", r.headers["Location"])

    def test_arquivo_adulterado_por_fora_nao_e_entregue(self):
        did = self.enviado("psi")
        conn = sqlite3.connect(Path(self.pasta) / "espacoluz.db")
        with conn:
            conn.execute("DROP TRIGGER documentos_so_remove")          # alguém de fora do programa, de propósito
            conn.execute("UPDATE documentos SET conteudo = ? WHERE id = ?", (b"%PDF-1.4 adulterado", did))
        conn.close()
        r = self.logar("psi").get("/documentos/%d/baixar" % did)
        self.assertEqual(r.status_code, 500)
        self.assertNotIn(b"adulterado", r.data)
        self.assertIn("integridade", r.get_data(as_text=True))
        [e] = self.eventos("documento_corrompido")
        self.assertEqual(e["usuario"], "psi")
        self.assertEqual(self.eventos("documento_baixado"), [])


# ======================================================================
class TesteRemover(BaseDoc):
    def remover(self, cliente, did, csrf=True):
        self.html(cliente, "/paciente/1")
        with cliente.session_transaction() as s:
            token = s.setdefault("csrf", "token-teste")
        return cliente.post("/documentos/%d/remover" % did, data={"csrf": token} if csrf else {})

    def test_o_autor_remove_e_o_arquivo_continua_guardado(self):
        did = self.enviado("psi", titulo="Doc-a-remover")
        r = self.remover(self.logar("psi"), did)
        self.assertEqual(r.status_code, 302)
        self.assertIn("msg=removido", r.headers["Location"])
        html = self.html(self.logar("psi"), "/paciente/1?aba=documentos")
        self.assertNotIn("Doc-a-remover", html)
        self.assertEqual(self.total(), 1)                                  # nada foi apagado
        linha = self.linhas("SELECT removido_por, conteudo FROM documentos")[0]
        self.assertEqual((linha["removido_por"], bytes(linha["conteudo"])), ("psi", PDF))

    def test_so_o_autor_remove(self):
        did = self.enviado("psi")
        for login in ("fono", "admin", "recep"):
            self.assertEqual(self.remover(self.logar(login), did).status_code, 403, login)
        self.assertIsNone(self.linhas("SELECT removido_em FROM documentos")[0]["removido_em"])

    def test_sem_token_de_seguranca_e_recusado(self):
        did = self.enviado("psi")
        self.assertEqual(self.remover(self.logar("psi"), did, csrf=False).status_code, 400)
        self.assertIsNone(self.linhas("SELECT removido_em FROM documentos")[0]["removido_em"])

    def test_remover_de_novo_ou_documento_inexistente_nao_quebra(self):
        did = self.enviado("psi")
        c = self.logar("psi")
        self.remover(c, did)
        self.assertEqual(self.remover(c, did).status_code, 403)             # já removido: já não é "removível"
        self.assertEqual(self.remover(c, 999).status_code, 302)
        self.assertEqual(len(self.eventos("documento_removido")), 1)

    def test_paciente_arquivado_nao_tem_documento_removido(self):
        did = self.enviado("psi")
        self.arquivar_paciente()
        r = self.remover(self.logar("psi"), did)
        self.assertEqual(r.status_code, 302)
        self.assertIsNone(self.linhas("SELECT removido_em FROM documentos")[0]["removido_em"])

    def test_botao_de_remover_so_aparece_para_o_autor(self):
        did = self.enviado("psi")
        self.assertIn("/documentos/%d/remover" % did, self.html(self.logar("psi"), "/paciente/1?aba=documentos"))
        for login in ("fono", "admin"):
            self.assertNotIn("/remover", self.html(self.logar(login), "/paciente/1?aba=documentos"), login)


# ======================================================================
class TesteAuditoria(BaseDoc):
    def test_envio_download_e_remocao_ficam_no_registro_sem_dados_do_documento(self):
        did = self.enviado("fono", titulo="Titulo-Que-Nao-Pode-Vazar", nome="Nome-Que-Nao-Pode-Vazar.pdf")
        self.logar("psi").get("/documentos/%d/baixar" % did).close()
        TesteRemover.remover(self, self.logar("fono"), did)
        self.html(self.logar("psi"), "/paciente/1?aba=documentos")
        [env] = self.eventos("documento_enviado")
        [baixou] = self.eventos("documento_baixado")
        [removeu] = self.eventos("documento_removido")
        self.assertEqual((env["usuario"], env["paciente_id"], env["detalhe"]), ("fono", 1, "paciente 1, documento %d (pdf)" % did))
        self.assertEqual((baixou["usuario"], baixou["paciente_id"]), ("psi", 1))
        self.assertEqual((removeu["usuario"], removeu["paciente_id"]), ("fono", 1))
        self.assertTrue(self.eventos("documentos_abertos"))
        tudo = str(self.linhas("SELECT * FROM registro_acessos"))
        self.assertNotIn("Nao-Pode-Vazar", tudo)
        self.assertNotIn("Paciente Teste", tudo)

    def test_acesso_negado_fica_no_registro(self):
        did = self.enviado("psi")
        self.logar("recep").get("/documentos/%d/baixar" % did)
        [e] = self.eventos("acesso_negado")
        self.assertEqual(e["usuario"], "recep")
        self.assertEqual(self.eventos("documento_baixado"), [])

    def test_rotulos_e_categoria(self):
        self.assertEqual(auditoria.rotulo("documento_enviado"), "Enviou um relatório (arquivo)")
        for evento in ("documentos_abertos", "documento_enviado", "documento_baixado", "documento_removido",
                       "documento_corrompido"):
            self.assertEqual(auditoria.categoria(evento), "clinico", evento)
        self.assertTrue(auditoria.eh_sensivel("documento_removido"))
        self.assertTrue(auditoria.eh_sensivel("documento_corrompido"))
        self.assertFalse(auditoria.eh_sensivel("documento_baixado"))

    def test_a_cadeia_de_selos_continua_integra(self):
        did = self.enviado("fono")
        self.logar("psi").get("/documentos/%d/baixar" % did).close()
        TesteRemover.remover(self, self.logar("fono"), did)
        with self.app.app_context():
            self.assertTrue(db.verificar_cadeia_acessos()["ok"])


# ======================================================================
class TesteMigracaoParaAVersao10(unittest.TestCase):
    """Um banco da versão 9 (passo 12) é migrado sem perder nada e com cópia de segurança."""

    def setUp(self):
        self.pasta = tempfile.mkdtemp()
        self.caminho = Path(self.pasta) / "espacoluz.db"
        with mock.patch.object(db, "VERSAO_ESQUEMA", 9):
            db.preparar_banco(str(self.caminho))
        conn = sqlite3.connect(self.caminho)
        conn.execute("INSERT INTO pacientes (nome, servico, nome_chave) VALUES ('Ana', 'ABA', 'ana')")
        conn.commit()
        conn.close()

    def tearDown(self):
        shutil.rmtree(self.pasta, ignore_errors=True)

    def consultar(self, sql, caminho=None):
        conn = sqlite3.connect(caminho or self.caminho)
        try:
            return conn.execute(sql).fetchall()
        finally:
            conn.close()

    def test_o_banco_de_antes_e_da_versao_9_sem_a_tabela(self):
        self.assertEqual(self.consultar("PRAGMA user_version")[0][0], 9)
        self.assertEqual(self.consultar("SELECT name FROM sqlite_master WHERE name = 'documentos'"), [])

    def test_a_versao_atual_do_banco_e_a_10_ou_mais_nova(self):
        self.assertGreaterEqual(db.VERSAO_ESQUEMA, 10)

    def test_migra_criando_a_tabela_e_preservando_os_pacientes(self):
        db.preparar_banco(str(self.caminho))
        self.assertEqual(self.consultar("PRAGMA user_version")[0][0], db.VERSAO_ESQUEMA)
        self.assertEqual(self.consultar("SELECT nome FROM pacientes"), [("Ana",)])
        self.assertEqual(self.consultar("SELECT COUNT(*) FROM documentos"), [(0,)])
        gatilhos = {r[0] for r in self.consultar("SELECT name FROM sqlite_master WHERE type = 'trigger'")}
        self.assertTrue({"documentos_nao_apaga", "documentos_so_remove"} <= gatilhos)

    def test_faz_copia_antes_de_migrar(self):
        db.preparar_banco(str(self.caminho))
        copias = list((Path(self.pasta) / "backups").glob("antes-da-migracao-v9-para-v%d-*.db" % db.VERSAO_ESQUEMA))
        self.assertEqual(len(copias), 1)
        self.assertEqual(self.consultar("PRAGMA user_version", copias[0])[0][0], 9)
        self.assertEqual(self.consultar("SELECT nome FROM pacientes", copias[0]), [("Ana",)])

    def test_migrar_duas_vezes_nao_estraga_nada(self):
        db.preparar_banco(str(self.caminho))
        db.preparar_banco(str(self.caminho))
        self.assertEqual(self.consultar("PRAGMA user_version")[0][0], db.VERSAO_ESQUEMA)
        self.assertEqual(len(list((Path(self.pasta) / "backups").glob("antes-da-migracao-*.db"))), 1)

    def test_o_banco_novo_ja_nasce_com_a_tabela(self):
        pasta = tempfile.mkdtemp()
        try:
            create_app(pasta_dados=pasta)
            conn = sqlite3.connect(Path(pasta) / "espacoluz.db")
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], db.VERSAO_ESQUEMA)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM documentos").fetchone()[0], 0)
            conn.close()
        finally:
            shutil.rmtree(pasta, ignore_errors=True)


# ======================================================================
class TesteBackupLevaOsDocumentos(BaseDoc):
    SENHA_BACKUP = "senha-do-backup-123"

    def test_o_documento_volta_igual_depois_de_restaurar_o_backup(self):
        self.enviado("psi", titulo="Doc-no-backup", dados=DOCX, nome="a.docx")
        pasta_backups = Path(self.pasta) / "backups"
        r = backup.criar_backup(Path(self.pasta) / "espacoluz.db", pasta_backups, self.SENHA_BACKUP)
        self.assertNotIn(b"conteudo ficticio", r["arquivo"].read_bytes())          # o arquivo do backup é cifrado

        outra = tempfile.mkdtemp()
        try:
            novo_banco = Path(outra) / "espacoluz.db"
            db.preparar_banco(str(novo_banco))
            info = backup.restaurar(novo_banco, Path(outra) / "backups", r["arquivo"], self.SENHA_BACKUP, db.VERSAO_ESQUEMA)
            self.assertEqual(info["esquema_do_banco"], db.VERSAO_ESQUEMA)
            conn = sqlite3.connect(novo_banco)
            titulo, conteudo, sha = conn.execute("SELECT titulo, conteudo, sha256 FROM documentos").fetchone()
            conn.close()
        finally:
            shutil.rmtree(outra, ignore_errors=True)
        self.assertEqual((titulo, bytes(conteudo)), ("Doc-no-backup", DOCX))
        self.assertEqual(sha, documentos.impressao_digital(DOCX))

    def test_backup_de_antes_do_passo_11_restaura_e_o_banco_e_atualizado(self):
        antigo = tempfile.mkdtemp()
        try:
            caminho = Path(antigo) / "espacoluz.db"
            with mock.patch.object(db, "VERSAO_ESQUEMA", 9):
                db.preparar_banco(str(caminho))
            conn = sqlite3.connect(caminho)
            conn.execute("INSERT INTO usuarios (usuario, nome, senha_hash, perfil) VALUES ('adm', 'Adm', 'x', 'administrador')")
            conn.commit()
            conn.close()
            r = backup.criar_backup(caminho, Path(antigo) / "backups", self.SENHA_BACKUP)
            alvo = Path(self.pasta) / "espacoluz.db"
            backup.restaurar(alvo, Path(self.pasta) / "backups", r["arquivo"], self.SENHA_BACKUP, db.VERSAO_ESQUEMA)
            db.preparar_banco(str(alvo))                                                # o que o programa faz depois
            conn = sqlite3.connect(alvo)
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], db.VERSAO_ESQUEMA)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM documentos").fetchone()[0], 0)
            conn.close()
        finally:
            shutil.rmtree(antigo, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
