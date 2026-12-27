"""Passo 13: banco de termos (escolher vários e imprimir já preenchidos) e importação do texto de um .docx.
Somente dados fictícios."""
import io
import re
import shutil
import sqlite3
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path
from unittest import mock

from app import auditoria, create_app, db, permissoes, termo
from tests.test_cadastro import BaseCadastro

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def fazer_docx(corpo, extras=None):
    """Um .docx mínimo, de verdade (ZIP com [Content_Types].xml e word/document.xml)."""
    xml = '<?xml version="1.0" encoding="UTF-8"?><w:document %s><w:body>%s</w:body></w:document>' % (W, corpo)
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", xml)
        for nome, conteudo in (extras or {}).items():
            z.writestr(nome, conteudo)
    return saida.getvalue()


def par(*trechos):
    return "<w:p>%s</w:p>" % "".join("<w:r><w:t xml:space=\"preserve\">%s</w:t></w:r>" % t for t in trechos)


DOCX_IMAGEM = fazer_docx(par("TERMO DE USO DE IMAGEM") + par("Eu, ", "[RESPONSAVEL]", ", autorizo.") + "<w:p/>"
                         + par("Paciente: [PACIENTE]"))
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


# ======================================================================
class TesteMigracaoParaAVersao11(unittest.TestCase):
    """Um banco da versão 10 (passo 11) é migrado sem perder nada e com cópia de segurança."""

    def setUp(self):
        self.pasta = tempfile.mkdtemp()
        self.caminho = Path(self.pasta) / "espacoluz.db"
        with mock.patch.object(db, "VERSAO_ESQUEMA", 10):
            db.preparar_banco(str(self.caminho))
        conn = sqlite3.connect(self.caminho)
        conn.execute("INSERT INTO pacientes (nome, servico, nome_chave, termo_data, termo_versao) "
                     "VALUES ('Ana', 'ABA', 'ana', '2026-01-10', 1)")
        conn.execute("INSERT INTO configuracoes (chave, valor) VALUES ('termo_versao', '3')")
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

    def test_o_banco_de_antes_e_da_versao_10_sem_as_tabelas(self):
        self.assertEqual(self.consultar("PRAGMA user_version")[0][0], 10)
        self.assertEqual(self.consultar("SELECT name FROM sqlite_master WHERE name LIKE 'termos_%'"), [])

    def test_a_versao_atual_do_banco_ja_tem_os_termos(self):
        self.assertGreaterEqual(db.VERSAO_ESQUEMA, 11)

    def test_migra_criando_as_tabelas_e_preservando_pacientes_e_o_termo_lgpd(self):
        db.preparar_banco(str(self.caminho))
        self.assertEqual(self.consultar("PRAGMA user_version")[0][0], db.VERSAO_ESQUEMA)
        self.assertEqual(self.consultar("SELECT nome, termo_data, termo_versao FROM pacientes"), [("Ana", "2026-01-10", 1)])
        self.assertEqual(self.consultar("SELECT valor FROM configuracoes WHERE chave = 'termo_versao'"), [("3",)])
        self.assertEqual(self.consultar("SELECT COUNT(*) FROM termos_modelos"), [(0,)])
        self.assertEqual(self.consultar("SELECT COUNT(*) FROM termos_versoes"), [(0,)])
        gatilhos = {r[0] for r in self.consultar("SELECT name FROM sqlite_master WHERE type = 'trigger'")}
        self.assertTrue({"termos_modelos_nao_apaga", "termos_versoes_nao_altera", "termos_versoes_nao_apaga"} <= gatilhos)

    def test_faz_copia_antes_de_migrar(self):
        db.preparar_banco(str(self.caminho))
        copias = list((Path(self.pasta) / "backups").glob("antes-da-migracao-v10-para-v%d-*.db" % db.VERSAO_ESQUEMA))
        self.assertEqual(len(copias), 1)
        self.assertEqual(self.consultar("PRAGMA user_version", copias[0])[0][0], 10)
        self.assertEqual(self.consultar("SELECT nome FROM pacientes", copias[0]), [("Ana",)])

    def test_migrar_duas_vezes_nao_estraga_nada(self):
        db.preparar_banco(str(self.caminho))
        db.preparar_banco(str(self.caminho))
        self.assertEqual(self.consultar("PRAGMA user_version")[0][0], db.VERSAO_ESQUEMA)
        self.assertEqual(len(list((Path(self.pasta) / "backups").glob("antes-da-migracao-*.db"))), 1)

    def test_o_banco_novo_ja_nasce_com_as_tabelas(self):
        pasta = tempfile.mkdtemp()
        try:
            create_app(pasta_dados=pasta)
            conn = sqlite3.connect(Path(pasta) / "espacoluz.db")
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], db.VERSAO_ESQUEMA)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM termos_modelos").fetchone()[0], 0)
            conn.close()
        finally:
            shutil.rmtree(pasta, ignore_errors=True)


# ======================================================================
class BaseTermos(BaseCadastro):
    """Paciente 'Paciente Termo' com cadastro completo (CPF, endereço, 1 responsável) e o administrador logado."""

    def setUp(self):
        super().setUp()
        self.criar(nome="Paciente Termo")
        self.pid = self.paciente_por_nome("Paciente Termo")

    def novo_modelo(self, nome="Termo de uso de imagem", texto="TERMO DE IMAGEM\n\nEu, [RESPONSAVEL], autorizo.",
                    cliente=None):
        return self.post("/admin/termos/novo", {"nome": nome, "texto": texto, "ativo": "1"}, cliente=cliente or self.admin)

    def modelo_criado(self, **extra):
        r = self.novo_modelo(**extra)
        self.assertEqual(r.status_code, 302, r.get_data(as_text=True)[:300])
        return int(re.search(r"/admin/termos/(\d+)", r.headers["Location"]).group(1))

    def salvar_modelo(self, mid, nome, texto, ativo=True, cliente=None):
        dados = {"nome": nome, "texto": texto}
        if ativo:
            dados["ativo"] = "1"
        return self.post("/admin/termos/%d" % mid, dados, cliente=cliente or self.admin)

    def importar(self, dados, nome="Termo_de_imagem.docx", mid=None, cliente=None):
        cliente = cliente or self.admin
        self.html(cliente, "/admin/termos")
        with cliente.session_transaction() as s:
            token = s.setdefault("csrf", "token-teste")
        campos = {"csrf": token, "arquivo": (io.BytesIO(dados), nome)}
        if mid:
            campos["mid"] = str(mid)
        return cliente.post("/admin/termos/importar", data=campos, content_type="multipart/form-data")

    def linhas(self, sql, params=()):
        with self.app.app_context():
            return [dict(r) for r in db.conexao().execute(sql, params)]

    def eventos(self, evento):
        return self.linhas("SELECT * FROM registro_acessos WHERE evento = ? ORDER BY id", (evento,))

    def imprimir(self, *chaves, cliente=None):
        consulta = "&".join("m=%s" % c for c in chaves)
        return (cliente or self.recep).get("/paciente/%d/termos/imprimir?%s" % (self.pid, consulta))


# ======================================================================
class TestePermissoes(BaseTermos):
    def test_regras_por_perfil(self):
        with self.app.app_context():
            perfis = {login: db.obter_usuario(login) for login in ("admin", "recep", "psi", "fono")}
        self.assertTrue(permissoes.pode_gerir_termos(perfis["admin"]))
        for login in ("recep", "psi", "fono"):
            self.assertFalse(permissoes.pode_gerir_termos(perfis[login]), login)
        for login in ("admin", "recep"):
            self.assertTrue(permissoes.pode_imprimir_termos(perfis[login]), login)
        for login in ("psi", "fono"):
            self.assertFalse(permissoes.pode_imprimir_termos(perfis[login]), login)

    def test_so_o_administrador_mexe_no_banco_de_termos(self):
        mid = self.modelo_criado()
        for c in (self.recep, self.fono, self.logar("psi")):
            for url in ("/admin/termos", "/admin/termos/novo", "/admin/termos/%d" % mid):
                self.assertEqual(c.get(url).status_code, 403, url)
            self.assertEqual(self.novo_modelo(nome="Termo invasor", cliente=c).status_code, 403)
            self.assertEqual(self.salvar_modelo(mid, "Outro nome", "Texto invasor", cliente=c).status_code, 403)
            self.assertEqual(self.importar(DOCX_IMAGEM, cliente=c).status_code, 403)
        self.assertEqual(self.contar("termos_modelos"), 1)
        self.assertEqual(self.contar("termos_versoes"), 1)

    def test_profissional_nao_escolhe_nem_imprime_termos(self):
        mid = self.modelo_criado()
        for login in ("fono", "psi"):
            c = self.logar(login)
            self.assertEqual(c.get("/paciente/%d/termos" % self.pid).status_code, 403)
            self.assertEqual(self.imprimir("lgpd", str(mid), cliente=c).status_code, 403)
            self.assertNotIn("/paciente/%d/termos" % self.pid, self.html(c, "/paciente/%d" % self.pid))

    def test_sem_login_vai_para_a_entrada(self):
        anonimo = self.app.test_client()
        for url in ("/admin/termos", "/paciente/%d/termos" % self.pid, "/paciente/%d/termos/imprimir?m=lgpd" % self.pid):
            self.assertIn("/login", anonimo.get(url).headers["Location"], url)


# ======================================================================
class TesteCadastroDeModelos(BaseTermos):
    def test_criar_grava_a_versao_1_e_registra_sem_o_texto(self):
        mid = self.modelo_criado(texto="TERMO SECRETO DE TESTE\n\nTexto [PACIENTE].")
        m = self.linhas("SELECT * FROM termos_modelos WHERE id = ?", (mid,))[0]
        self.assertEqual((m["nome"], m["ativo"], m["criado_por"]), ("Termo de uso de imagem", 1, "admin"))
        self.assertEqual(self.linhas("SELECT versao, texto FROM termos_versoes WHERE modelo_id = ?", (mid,)),
                         [{"versao": 1, "texto": "TERMO SECRETO DE TESTE\n\nTexto [PACIENTE]."}])
        ev = self.eventos("termo_modelo_criado")
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["detalhe"], "modelo %d, versao 1" % mid)
        self.assertNotIn("SECRETO", str(self.linhas("SELECT * FROM registro_acessos")))
        self.assertNotIn("uso de imagem", str(self.linhas("SELECT * FROM registro_acessos")))

    def test_mudar_o_texto_cria_versao_nova_e_guarda_a_anterior(self):
        mid = self.modelo_criado(texto="Versão um do texto.")
        r = self.salvar_modelo(mid, "Termo de uso de imagem", "Versão dois do texto.")
        self.assertIn("msg=nova_versao", r.headers["Location"])
        versoes = self.linhas("SELECT versao, texto FROM termos_versoes WHERE modelo_id = ? ORDER BY versao", (mid,))
        self.assertEqual([(v["versao"], v["texto"]) for v in versoes], [(1, "Versão um do texto."), (2, "Versão dois do texto.")])
        html = self.html(self.admin, "/admin/termos/%d" % mid)
        self.assertIn("Versão atual: 2", html)
        self.assertIn("Versão dois do texto.", html)
        self.assertEqual(self.eventos("termo_modelo_alterado")[-1]["detalhe"], "modelo %d: versao 2" % mid)

    def test_salvar_o_mesmo_texto_nao_cria_versao(self):
        mid = self.modelo_criado(texto="Texto que não muda.")
        r = self.salvar_modelo(mid, "Termo de uso de imagem", "Texto que não muda.\r\n")
        self.assertIn("msg=salvo", r.headers["Location"])
        self.assertEqual(self.contar("termos_versoes"), 1)
        self.assertEqual(self.eventos("termo_modelo_alterado")[-1]["detalhe"], "modelo %d: sem mudanças" % mid)

    def test_renomear_e_desativar_sem_mexer_no_texto(self):
        mid = self.modelo_criado()
        self.salvar_modelo(mid, "Autorização de imagem", "TERMO DE IMAGEM\n\nEu, [RESPONSAVEL], autorizo.", ativo=False)
        m = self.linhas("SELECT nome, ativo FROM termos_modelos WHERE id = ?", (mid,))[0]
        self.assertEqual((m["nome"], m["ativo"]), ("Autorização de imagem", 0))
        self.assertEqual(self.contar("termos_versoes"), 1)
        self.assertEqual(self.eventos("termo_modelo_alterado")[-1]["detalhe"],
                         "modelo %d: nome alterado; modelo desativado" % mid)
        self.assertIn("Desativado", self.html(self.admin, "/admin/termos"))

    def test_campos_invalidos_mostram_o_erro_e_nao_gravam(self):
        for nome, texto, erro in (("ab", "Texto.", "Dê um nome ao termo"), ("Nome bom", "   ", "não pode ficar vazio"),
                                  ("Nome bom", "a" * (termo.LIMITE_TEXTO_MODELO + 1), "passa de")):
            r = self.novo_modelo(nome=nome, texto=texto)
            self.assertEqual(r.status_code, 400, nome)
            self.assertIn(erro, r.get_data(as_text=True))
        self.assertEqual(self.contar("termos_modelos"), 0)

    def test_nome_repetido_e_recusado_mesmo_com_acento_e_caixa(self):
        self.modelo_criado(nome="Termo de Avaliação")
        r = self.novo_modelo(nome="termo de avaliacao")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Já existe um termo com esse nome", r.get_data(as_text=True))
        mid2 = self.modelo_criado(nome="Termo de Responsabilidades")
        r = self.salvar_modelo(mid2, "TERMO DE AVALIAÇÃO", "Texto.")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.contar("termos_modelos"), 2)

    def test_texto_com_html_e_mostrado_como_texto(self):
        mid = self.modelo_criado(texto="Teste <script>alert(1)</script> fim")
        self.assertNotIn("<script>alert(1)", self.html(self.admin, "/admin/termos/%d" % mid))
        self.assertNotIn("<script>alert(1)", self.imprimir(str(mid)).get_data(as_text=True))

    def test_sem_csrf_nada_e_gravado(self):
        self.assertEqual(self.admin.post("/admin/termos/novo", data={"nome": "Termo X", "texto": "Texto"}).status_code, 400)
        self.assertEqual(self.contar("termos_modelos"), 0)

    def test_lista_mostra_o_termo_lgpd_e_os_modelos(self):
        self.modelo_criado(nome="Termo de Responsabilidades")
        html = self.html(self.admin, "/admin/termos")
        self.assertIn("Termo de consentimento (LGPD)", html)
        self.assertIn('href="/admin/termo"', html)
        self.assertIn("Termo de Responsabilidades", html)
        self.assertIn('href="/admin/termos"', html)                 # menu lateral aponta para a lista

    def test_tela_de_edicao_lista_as_marcacoes_para_clicar(self):
        html = self.html(self.admin, "/admin/termos/novo")
        for marca, _ in termo.MARCADORES:
            self.assertIn('data-inserir-marcador="%s" data-campo="texto"' % marca, html)
        self.assertNotIn("[CID]", html)


# ======================================================================
class TesteGatilhosDoBanco(BaseTermos):
    def test_o_banco_recusa_apagar_modelo_e_alterar_ou_apagar_versao(self):
        mid = self.modelo_criado()
        with self.app.app_context():
            conn = db.conexao()
            for sql in ("DELETE FROM termos_modelos WHERE id = %d" % mid,
                        "UPDATE termos_versoes SET texto = 'adulterado' WHERE modelo_id = %d" % mid,
                        "DELETE FROM termos_versoes WHERE modelo_id = %d" % mid):
                with self.assertRaises(sqlite3.DatabaseError, msg=sql):
                    with conn:
                        conn.execute(sql)
        self.assertEqual(self.linhas("SELECT texto FROM termos_versoes")[0]["texto"],
                         "TERMO DE IMAGEM\n\nEu, [RESPONSAVEL], autorizo.")


# ======================================================================
class TesteImportarDoWord(BaseTermos):
    def test_texto_do_docx_vem_para_o_formulario_e_nada_e_salvo(self):
        r = self.importar(DOCX_IMAGEM)
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn("TERMO DE USO DE IMAGEM\n\nEu, [RESPONSAVEL], autorizo.\n\nPaciente: [PACIENTE]</textarea>", html)
        self.assertIn('value="Termo de imagem"', html)                 # nome sugerido a partir do arquivo
        self.assertIn("nada foi salvo ainda", html)
        self.assertEqual(self.contar("termos_modelos"), 0)

    def test_importar_num_modelo_existente_so_troca_o_texto_do_formulario(self):
        mid = self.modelo_criado(nome="Termo de imagem antigo", texto="Texto antigo.")
        html = self.importar(DOCX_IMAGEM, mid=mid).get_data(as_text=True)
        self.assertIn('value="Termo de imagem antigo"', html)
        self.assertIn("TERMO DE USO DE IMAGEM", html)
        self.assertIn('action="/admin/termos/%d"' % mid, html)
        self.assertEqual(self.linhas("SELECT texto FROM termos_versoes")[0]["texto"], "Texto antigo.")

    def test_recusa_pdf_imagem_doc_antigo_e_arquivo_disfarcado(self):
        for dados, nome in ((PDF, "termo.pdf"), (PDF, "termo.docx"), (b"\xd0\xcf\x11\xe0" + b"\x00" * 50, "termo.doc"),
                            (b"MZ" + b"\x00" * 50, "termo.docx"), (DOCX_IMAGEM, "termo.pdf"), (b"", "vazio.docx")):
            r = self.importar(dados, nome=nome)
            self.assertEqual(r.status_code, 400, nome)
        self.assertEqual(self.contar("termos_modelos"), 0)

    def test_aceita_documento_maior_que_um_pedido_comum(self):
        grande = fazer_docx(par("Termo com imagem pesada"), {"word/media/imagem.bin": b"\x00" * (3 * 1024 * 1024)})
        self.assertGreater(len(grande), 2 * 1024 * 1024)
        r = self.importar(grande)
        self.assertEqual(r.status_code, 200)
        self.assertIn("Termo com imagem pesada", r.get_data(as_text=True))


class TesteLeituraDoDocx(unittest.TestCase):
    def test_paragrafos_tabulacao_quebra_e_paragrafo_vazio(self):
        corpo = (par("Título") + "<w:p/>" + "<w:p><w:r><w:t>A</w:t><w:tab/><w:t>B</w:t><w:br/><w:t>C</w:t></w:r></w:p>"
                 + par("  muitos    espaços  "))
        texto, erro = termo.extrair_texto_docx(fazer_docx(corpo))
        self.assertIsNone(erro)
        self.assertEqual(texto, "Título\n\nA B C\n\nmuitos espaços")

    def test_tabela_e_caixa_de_texto_sem_repetir(self):
        tabela = "<w:tbl><w:tr><w:tc>%s</w:tc><w:tc>%s</w:tc></w:tr></w:tbl>" % (par("Célula 1"), par("Célula 2"))
        caixa = ('<w:p><w:r><w:t>Fora</w:t></w:r><w:r><w:pict><w:txbxContent>%s</w:txbxContent></w:pict></w:r></w:p>'
                 % par("Dentro da caixa"))
        texto, erro = termo.extrair_texto_docx(fazer_docx(tabela + caixa))
        self.assertIsNone(erro)
        self.assertEqual(texto.split("\n\n"), ["Célula 1", "Célula 2", "Fora", "Dentro da caixa"])

    def test_recusa_declaracoes_de_entidade_e_arquivos_estragados(self):
        malicioso = io.BytesIO()
        with zipfile.ZipFile(malicioso, "w") as z:
            z.writestr("[Content_Types].xml", "<Types/>")
            z.writestr("word/document.xml", '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]>'
                                            '<w:document %s><w:body>%s</w:body></w:document>' % (W, par("&a;")))
        for dados in (malicioso.getvalue(), b"isto nao e zip", fazer_docx("<w:p><w:r><w:t>sem fechar")):
            texto, erro = termo.extrair_texto_docx(dados)
            self.assertIsNone(texto)
            self.assertIn("Não foi possível ler", erro)
        sem_document = io.BytesIO()
        with zipfile.ZipFile(sem_document, "w") as z:
            z.writestr("[Content_Types].xml", "<Types/>")
        self.assertIsNone(termo.extrair_texto_docx(sem_document.getvalue())[0])

    def test_documento_sem_texto_ou_longo_demais(self):
        self.assertIn("não tem texto", termo.extrair_texto_docx(fazer_docx("<w:p/>"))[1])
        longo = fazer_docx(par("a" * (termo.LIMITE_TEXTO_MODELO + 10)))
        self.assertIn("passa de", termo.extrair_texto_docx(longo)[1])


# ======================================================================
class TesteMarcacoes(unittest.TestCase):
    PACIENTE = {"nome": "Paciente X", "data_nascimento": "2018-05-10", "cpf": "52998224725",
                "logradouro": "Rua Fictícia", "numero": "10", "complemento": "casa 2", "bairro": "Centro",
                "cidade": "Taubaté", "uf": "SP", "cep": "12000000", "cid": "F84.0"}
    RESPONSAVEIS = [{"nome": "Mãe Fictícia", "cpf": "39053344705", "parentesco": "Mãe"},
                    {"nome": "Pai Fictício", "cpf": None, "parentesco": "Pai"}]
    CLINICA = {"nome": "Clínica Fictícia", "documento": "12.345.678/0001-90", "endereco": "Av. Fictícia, 1",
               "encarregado": "", "contato": ""}

    def montar(self, texto, responsaveis=None, paciente=None):
        paragrafos, _ = termo.montar_termo(texto, paciente or self.PACIENTE,
                                           self.RESPONSAVEIS if responsaveis is None else responsaveis,
                                           date(2026, 10, 31), self.CLINICA)
        return "\n\n".join(paragrafos)

    def test_todas_as_marcacoes_novas_viram_dados(self):
        texto = self.montar("[PACIENTE] [NASCIMENTO] [CPF_PACIENTE] | [ENDERECO] | [RESPONSAVEL] [PARENTESCO] "
                            "[CPF_RESPONSAVEL] | [RESPONSAVEL_2] [PARENTESCO_2] | [CLINICA] [CLINICA_DOCUMENTO] "
                            "[CLINICA_ENDERECO] | [DATA]")
        self.assertEqual(texto, "Paciente X 10/05/2018 529.982.247-25 | Rua Fictícia, 10 - casa 2, Centro, Taubaté/SP, "
                                "CEP 12000-000 | Mãe Fictícia Mãe 390.533.447-05 | Pai Fictício Pai | Clínica Fictícia "
                                "12.345.678/0001-90 Av. Fictícia, 1 | 31/10/2026")

    def test_dado_que_falta_vira_linha_em_branco_e_e_avisado(self):
        texto = "[CPF_RESPONSAVEL_2] [ENCARREGADO] [PACIENTE]"
        self.assertEqual(self.montar(texto), "______________ ______________________________ Paciente X")
        faltando = termo.dados_faltando(texto, self.PACIENTE, self.RESPONSAVEIS, date(2026, 10, 31), self.CLINICA)
        self.assertEqual([m for m, _ in faltando], ["[CPF_RESPONSAVEL_2]", "[ENCARREGADO]"])
        self.assertEqual(termo.dados_faltando("Só texto, sem marcação.", self.PACIENTE, [], date(2026, 10, 31)), [])

    def test_sem_segundo_responsavel_e_sem_endereco(self):
        texto = self.montar("[RESPONSAVEL_2] / [ENDERECO]", responsaveis=self.RESPONSAVEIS[:1],
                            paciente={"nome": "Paciente Y"})
        self.assertEqual(texto, "______________________________ / ______________________________")

    def test_o_cid_nunca_entra_no_termo(self):
        self.assertNotIn("[CID]", [m for m, _ in termo.MARCADORES])
        self.assertNotIn("F84.0", self.montar(" ".join(m for m, _ in termo.MARCADORES)))

    def test_o_termo_lgpd_continua_montando_igual(self):
        paragrafos, assinantes = termo.montar_termo(termo.TEXTO_PADRAO, self.PACIENTE, self.RESPONSAVEIS[:1],
                                                    date(2026, 10, 31), {"nome": "Clínica Fictícia",
                                                                         "encarregado": "Dra. Fictícia", "contato": "x@exemplo.invalid"})
        texto = " ".join(paragrafos)
        self.assertNotIn("[", texto)
        self.assertIn("Mãe Fictícia", texto)
        self.assertIn("x@exemplo.invalid", texto)
        self.assertEqual(len(assinantes), 1)


# ======================================================================
class TesteEscolherEImprimir(BaseTermos):
    def test_botao_na_ficha_leva_para_a_escolha(self):
        for c in (self.recep, self.admin):
            self.assertIn('href="/paciente/%d/termos"' % self.pid, self.html(c, "/paciente/%d" % self.pid))

    def test_tela_de_escolha_lista_o_lgpd_e_so_os_modelos_ativos(self):
        ativo = self.modelo_criado(nome="Termo de Responsabilidades")
        inativo = self.modelo_criado(nome="Termo Antigo")
        self.salvar_modelo(inativo, "Termo Antigo", "TERMO DE IMAGEM\n\nEu, [RESPONSAVEL], autorizo.", ativo=False)
        html = self.html(self.recep, "/paciente/%d/termos" % self.pid)
        caixas = re.findall(r'<input type="checkbox" name="m" value="([^"]+)">', html)
        self.assertEqual(caixas, ["lgpd", str(ativo)])
        self.assertIn("Termo de Responsabilidades", html)
        self.assertNotIn("Termo Antigo", html)
        self.assertIn('action="/paciente/%d/termos/imprimir"' % self.pid, html)

    def test_so_o_lgpd_sugere_cadastrar_outros(self):
        self.assertIn("Peça ao administrador", self.html(self.recep, "/paciente/%d/termos" % self.pid))
        self.assertNotIn("/admin/termos", self.html(self.recep, "/paciente/%d/termos" % self.pid))
        self.assertIn('href="/admin/termos"', self.html(self.admin, "/paciente/%d/termos" % self.pid).split("<main")[1])

    def test_imprime_varios_de_uma_vez_cada_um_na_sua_folha_e_preenchido(self):
        a = self.modelo_criado(nome="Termo de Responsabilidades",
                               texto="TERMO DE RESPONSABILIDADES\n\nEu, [RESPONSAVEL], CPF [CPF_RESPONSAVEL], pelo(a) [PACIENTE].")
        b = self.modelo_criado(nome="Termo de uso de imagem", texto="TERMO DE IMAGEM\n\nEndereço: [ENDERECO].")
        r = self.imprimir("lgpd", str(a), str(b))
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        folhas = re.findall(r'<article class="(folha-termo[^"]*)">', html)
        self.assertEqual(folhas, ["folha-termo", "folha-termo continua", "folha-termo continua"])
        titulos = re.findall(r"<h1>([^<]+)</h1>", html)
        self.assertEqual(titulos, ["TERMO DE CONSENTIMENTO PARA TRATAMENTO DE DADOS PESSOAIS", "TERMO DE RESPONSABILIDADES",
                                   "TERMO DE IMAGEM"])
        self.assertIn("Eu, Responsável Fictício, CPF 390.533.447-05, pelo(a) Paciente Termo.", html)
        self.assertIn("Endereço: Rua Fictícia, 10, Centro, Taubaté/SP, CEP 12000-000.", html)
        self.assertNotRegex(html.split("<article")[1], r"\[[A-Z_]+\]")
        self.assertIn("Imprimir 3 termos", html)
        self.assertNotIn("F84.0", html)

    def test_a_ordem_segue_a_escolha_e_repetidos_saem_uma_vez(self):
        a = self.modelo_criado(nome="Termo A", texto="TITULO A\n\nTexto.")
        html = self.imprimir(str(a), "lgpd", str(a), "lgpd").get_data(as_text=True)
        self.assertEqual(re.findall(r"<h1>([^<]+)</h1>", html), ["TITULO A", "TERMO DE CONSENTIMENTO PARA TRATAMENTO DE DADOS PESSOAIS"])

    def test_avisa_o_que_falta_antes_de_imprimir(self):
        a = self.modelo_criado(nome="Termo de Responsabilidades", texto="TITULO\n\n[RESPONSAVEL_2], CPF [CPF_RESPONSAVEL_2].")
        html = self.imprimir(str(a)).get_data(as_text=True)
        self.assertIn("Faltam dados no cadastro", html)
        self.assertIn("<strong>Termo de Responsabilidades:</strong> Nome do responsável 2, CPF do responsável 2.", html)
        self.assertIn('href="/paciente/%d/editar"' % self.pid, html)
        self.assertIn("avisos-termo nao-imprime", html)                        # o aviso não sai no papel

    def test_falta_dado_da_clinica_indica_quem_preenche(self):
        a = self.modelo_criado(nome="Termo B", texto="TITULO\n\nContato: [CONTATO_ENCARREGADO].")
        html = self.imprimir(str(a)).get_data(as_text=True)
        self.assertIn("peça ao administrador", html)
        self.assertNotIn("/admin/termo", html)                                  # recepção não recebe link de administrador
        self.assertIn('href="/admin/termo"', self.imprimir(str(a), cliente=self.admin).get_data(as_text=True))

    def test_tudo_completo_nao_mostra_aviso(self):
        a = self.modelo_criado(nome="Termo C", texto="TITULO\n\n[PACIENTE] e [RESPONSAVEL].")
        self.assertNotIn("Faltam dados", self.imprimir(str(a)).get_data(as_text=True))

    def test_nenhum_valido_volta_para_a_escolha_com_aviso(self):
        inativo = self.modelo_criado(nome="Termo D")
        self.salvar_modelo(inativo, "Termo D", "TERMO DE IMAGEM\n\nEu, [RESPONSAVEL], autorizo.", ativo=False)
        for consulta in ((), (str(inativo),), ("9999",), ("abc",), ("1" * 30,)):
            r = self.imprimir(*consulta)
            self.assertEqual(r.status_code, 302, consulta)
            self.assertTrue(r.headers["Location"].endswith("/paciente/%d/termos?msg=nenhum" % self.pid))
        self.assertIn("Marque pelo menos um termo", self.html(self.recep, "/paciente/%d/termos?msg=nenhum" % self.pid))
        self.assertEqual(self.eventos("termos_impressos"), [])

    def test_paciente_inexistente(self):
        self.assertTrue(self.recep.get("/paciente/9999/termos").headers["Location"].endswith("/pacientes"))
        self.assertTrue(self.recep.get("/paciente/9999/termos/imprimir?m=lgpd").headers["Location"].endswith("/pacientes"))

    def test_impressao_fica_no_registro_so_com_numeros(self):
        a = self.modelo_criado(nome="Termo de uso de imagem", texto="TITULO SIGILOSO\n\nTexto.")
        self.imprimir("lgpd", str(a))
        ev = self.eventos("termos_impressos")
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["detalhe"], "paciente %d: consentimento LGPD v1, modelo %d v1" % (self.pid, a))
        self.assertEqual(ev[0]["paciente_id"], self.pid)
        self.assertEqual(ev[0]["usuario"], "recep")
        registro = str(self.linhas("SELECT detalhe FROM registro_acessos"))
        self.assertNotIn("SIGILOSO", registro)
        self.assertNotIn("uso de imagem", registro)
        with self.app.app_context():
            self.assertTrue(db.verificar_cadeia_acessos()["ok"])

    def test_imprime_a_versao_mais_nova(self):
        a = self.modelo_criado(nome="Termo E", texto="VERSAO UM\n\nTexto.")
        self.salvar_modelo(a, "Termo E", "VERSAO DOIS\n\nTexto.")
        html = self.imprimir(str(a)).get_data(as_text=True)
        self.assertIn("VERSAO DOIS", html)
        self.assertNotIn("VERSAO UM", html)
        self.assertTrue(self.eventos("termos_impressos")[-1]["detalhe"].endswith("modelo %d v2" % a))

    def test_o_termo_lgpd_sozinho_continua_funcionando(self):
        self.assertEqual(self.recep.get("/paciente/%d/termo" % self.pid).status_code, 200)
        html = self.imprimir("lgpd").get_data(as_text=True)
        self.assertIn("TERMO DE CONSENTIMENTO", html)
        self.assertIn("Responsável Fictício", html)


class TesteEventosNovosDaAuditoria(unittest.TestCase):
    def test_nomes_e_categorias(self):
        self.assertEqual(auditoria.categoria("termos_impressos"), "paciente")
        for evento in ("termo_modelo_criado", "termo_modelo_alterado"):
            self.assertEqual(auditoria.categoria(evento), "configuracao")
            self.assertTrue(auditoria.eh_sensivel(evento))


class TesteImpressaoNoCss(unittest.TestCase):
    def test_cada_termo_numa_folha_e_texto_longo_nao_e_cortado(self):
        css = (Path(__file__).resolve().parent.parent / "app" / "static" / "estilo.css").read_text(encoding="utf-8")
        impressao = css.split("@media print{", 1)[1].split("\n}\n", 1)[0]
        self.assertIn(".folha-termo+.folha-termo{break-before:page;page-break-before:always}", impressao)
        self.assertIn(".folha-termo.continua{height:auto;min-height:296mm;overflow:visible}", impressao)


if __name__ == "__main__":
    unittest.main()
