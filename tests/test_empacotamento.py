"""Passo 7: empacotamento (.exe), instalador, publicação no GitHub e autoteste."""
import ast
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


from app import autoteste, janela
from app.versao import VERSAO
from scripts import conferir_versao, verificar_segredos
from tests.test_visual import BaseVisual

RAIZ = Path(__file__).resolve().parent.parent
SPEC = (RAIZ / "espacoluz.spec").read_text(encoding="utf-8")
ISS = (RAIZ / "installer" / "espacoluz.iss").read_text(encoding="utf-8")
PUBLICAR = (RAIZ / ".github" / "workflows" / "publicar.yml").read_text(encoding="utf-8")
TESTES = (RAIZ / ".github" / "workflows" / "testes.yml").read_text(encoding="utf-8")


def secao_iss(nome):
    achou = re.search(r"^\[%s\]\s*\n(.*?)(?=^\[|\Z)" % nome, ISS, re.M | re.S)
    return achou.group(1) if achou else ""


# ======================================================================
class TesteReceitaDoExecutavel(unittest.TestCase):
    def test_receita_e_um_python_valido(self):
        ast.parse(SPEC)

    def test_leva_telas_e_arquivos_visuais(self):
        self.assertIn('"app" / "templates"', SPEC)
        self.assertIn('"app" / "static"', SPEC)
        self.assertTrue((RAIZ / "app" / "templates" / "base.html").is_file())
        self.assertTrue((RAIZ / "app" / "static" / "estilo.css").is_file())

    def test_ponto_de_entrada_nome_e_icone_da_clinica(self):
        self.assertIn('"desktop.py"', SPEC)
        self.assertIn('name="EspacoLuz"', SPEC)
        self.assertIn('"logo.ico"', SPEC)
        self.assertTrue((RAIZ / "app" / "static" / "logo.ico").is_file())

    def test_sem_janela_de_terminal_e_sem_upx(self):
        self.assertIn("console=False", SPEC)
        self.assertEqual(SPEC.count("upx=False"), 2)

    def test_inclui_a_criptografia_do_backup_e_recusa_ambiente_incompleto(self):
        self.assertIn('collect_submodules("cryptography")', SPEC)
        self.assertIn("importlib.util.find_spec", SPEC)
        self.assertIn("raise SystemExit", SPEC)
        for modulo in ('"flask"', '"waitress"', '"webview"', '"cryptography"'):
            self.assertIn(modulo, SPEC.split("_faltando = ")[1].split("\n")[0])

    def test_nunca_empacota_dados(self):
        codigo = re.sub(r'""".*?"""', "", SPEC, flags=re.S)
        for proibido in (".db", ".key", ".eluzbak", "backups", "LOCALAPPDATA", "logs"):
            self.assertNotIn(proibido, codigo, proibido)

    def test_programa_so_importa_o_que_esta_nos_requisitos(self):
        """Se o código importar algo que não está em requirements.txt, o .exe sairia sem esse componente."""
        permitidos = {"flask", "werkzeug", "jinja2", "waitress", "webview", "cryptography", "markupsafe", "itsdangerous", "click"}
        padrao = set(sys.stdlib_module_names) | {"app", "scripts"}
        usados = set()
        for arquivo in list((RAIZ / "app").glob("*.py")) + [RAIZ / "desktop.py"]:
            for no in ast.walk(ast.parse(arquivo.read_text(encoding="utf-8"))):
                if isinstance(no, ast.Import):
                    usados |= {n.name.split(".")[0] for n in no.names}
                elif isinstance(no, ast.ImportFrom) and no.level == 0 and no.module:
                    usados.add(no.module.split(".")[0])
        estranhos = usados - padrao - permitidos
        self.assertEqual(estranhos, set())
        requisitos = (RAIZ / "requirements.txt").read_text(encoding="utf-8").lower()
        for pacote in ("flask", "waitress", "pywebview", "cryptography"):
            self.assertIn(pacote, requisitos)


# ======================================================================
class TesteInstalador(unittest.TestCase):
    def test_atualiza_o_mesmo_programa_com_id_fixo(self):
        achou = re.search(r"^AppId=\{\{([0-9A-F-]{36})\}", ISS, re.M)
        self.assertIsNotNone(achou)
        self.assertIn("{#Versao}", secao_iss("Setup"))

    def test_instala_sem_pedir_administrador(self):
        self.assertIn("PrivilegesRequired=lowest", ISS)

    def test_copia_so_a_pasta_do_programa(self):
        arquivos = secao_iss("Files")
        self.assertIn(r"..\dist\EspacoLuz\*", arquivos)
        self.assertEqual(len([l for l in arquivos.splitlines() if l.strip().startswith("Source:")]), 1)

    def test_nao_apaga_nem_copia_dados(self):
        """A garantia de que atualizar ou desinstalar nunca mexe nos dados da clínica."""
        sem_comentarios = "\n".join(l for l in ISS.splitlines() if not l.lstrip().startswith(";"))
        for secao in ("InstallDelete", "UninstallDelete", "UninstallRun", "InstallRun"):
            self.assertNotIn("[%s]" % secao, sem_comentarios, secao)
        for secao in ("Files", "Icons", "Run", "Tasks", "Setup"):
            texto = secao_iss(secao)
            for proibido in ("localappdata", "EspacoLuz\\demo", ".db", "backups"):
                self.assertNotIn(proibido, texto.replace(r"{app}\EspacoLuz.exe", ""), (secao, proibido))
        codigo = secao_iss("Code")
        for perigoso in ("DeleteFile", "DelTree", "RemoveDir", "DeleteFile(", "RenameFile", "FileCopy"):
            self.assertNotIn(perigoso, codigo, perigoso)

    def test_atalhos_e_icone_da_clinica(self):
        self.assertIn(r"SetupIconFile=..\app\static\logo.ico", ISS)
        self.assertIn("UninstallDisplayIcon={app}\\EspacoLuz.exe", ISS)
        self.assertIn("{autoprograms}", secao_iss("Icons"))
        self.assertIn("brazilianportuguese", ISS)

    def test_nenhuma_linha_comeca_com_cerquilha_alem_dos_comandos_conhecidos(self):
        """No Inno Setup, linha começando com # é comando do pré-processador (um "#13#10" ali aborta a compilação)."""
        permitidos = ("#ifndef", "#ifdef", "#define", "#endif", "#else", "#if ", "#include")
        for n, linha in enumerate(ISS.splitlines(), 1):
            if linha.lstrip().startswith("#"):
                self.assertTrue(linha.lstrip().startswith(permitidos), "linha %d: %s" % (n, linha))

    def test_instalador_leva_a_versao_no_nome(self):
        self.assertIn("OutputBaseFilename=EspacoLuz-Setup-{#Versao}", ISS)

    def test_avisa_que_os_dados_ficam_ao_desinstalar(self):
        self.assertIn("usDone", ISS)
        self.assertIn("DADOS", ISS)


# ======================================================================
class TesteFluxosDoGitHub(unittest.TestCase):
    """Os fluxos são lidos como texto (sem biblioteca de YAML, que não existe para todo Python)."""

    @staticmethod
    def passos(texto):
        """{nome do passo: texto do passo}"""
        partes = re.split(r"^      - ", texto, flags=re.M)[1:]
        resultado = {}
        for parte in partes:
            nome = re.search(r"(?:name:\s*(.+)|uses:\s*(\S+))", parte)
            resultado[(nome.group(1) or nome.group(2)).strip()] = parte
        return resultado

    def test_estrutura_basica(self):
        for texto in (PUBLICAR, TESTES):
            self.assertRegex(texto, r"(?m)^name: .+")
            self.assertRegex(texto, r"(?m)^on:")
            self.assertRegex(texto, r"(?m)^jobs:")
            self.assertRegex(texto, r"(?m)^    runs-on: windows-latest$")
            self.assertNotIn("\t", texto)                               # YAML não aceita tabulação

    def test_publicar_dispara_por_rotulo_de_versao(self):
        self.assertRegex(PUBLICAR, r'(?m)^    tags: \["v\*"\]$')
        self.assertIn("workflow_dispatch:", PUBLICAR)

    def test_so_a_publicacao_pode_escrever_e_so_com_token_do_proprio_github(self):
        self.assertRegex(TESTES, r"(?m)^permissions:\n  contents: read$")
        self.assertRegex(PUBLICAR, r"(?m)^permissions:\n  contents: write\b")
        for texto in (PUBLICAR, TESTES):
            segredos = set(re.findall(r"secrets\.([A-Za-z0-9_]+)", texto))
            self.assertLessEqual(segredos, {"GITHUB_TOKEN"})

    def test_so_publica_quando_e_rotulo(self):
        passo = [t for n, t in self.passos(PUBLICAR).items() if "Publicar na página" in n]
        self.assertEqual(len(passo), 1)
        self.assertIn("if: github.ref_type == 'tag'", passo[0])
        self.assertIn("gh release create", passo[0])
        self.assertEqual(PUBLICAR.count("gh release create"), 1)

    def test_etapas_obrigatorias_antes_de_publicar(self):
        nomes = list(self.passos(PUBLICAR))
        ordem = ["Conferir a versão", "Procurar dados", "Testes automáticos", "Gerar o programa", "Autoteste do programa",
                 "Gerar o instalador", "Testar o instalador", "Publicar na página"]
        posicoes = [next(i for i, n in enumerate(nomes) if o in n) for o in ordem]
        self.assertEqual(posicoes, sorted(posicoes))

    def test_teste_do_instalador_prova_que_os_dados_sobrevivem(self):
        for trecho in ("marca-de-teste.txt", "A atualização apagou os dados", "A desinstalação apagou os dados",
                       "unins000.exe", "--autoteste"):
            self.assertIn(trecho, PUBLICAR)
        self.assertEqual(PUBLICAR.count("Start-Process $setup -ArgumentList $args1 -Wait"), 2)   # instala e atualiza

    def test_acoes_de_terceiros_com_versao_fixa(self):
        for texto in (PUBLICAR, TESTES):
            usos = re.findall(r"uses:\s*(\S+)", texto)
            self.assertTrue(usos)
            for usa in usos:
                self.assertRegex(usa, r"@v\d+$", usa)

    def test_falha_de_autoteste_ou_de_instalador_interrompe_a_publicacao(self):
        self.assertEqual(PUBLICAR.count("if ($p.ExitCode -ne 0) { throw"), 2)           # no .exe e no programa instalado
        self.assertIn("if ($LASTEXITCODE -ne 0) { throw \"Falha ao gerar o instalador.\" }", PUBLICAR)
        self.assertIn("if ($LASTEXITCODE -ne 0) { exit 1 }", PUBLICAR)
        self.assertNotIn("continue-on-error", PUBLICAR)

    def test_instalacao_nao_depende_de_pacotes_que_exigem_compilador(self):
        """Só o que está em requirements.txt (todos com versão pronta para Windows). Nada de YAML ou compilação."""
        for texto in (PUBLICAR, TESTES, (RAIZ / "instalar.bat").read_text(encoding="utf-8")):
            self.assertNotIn("requirements-dev", texto)
        self.assertFalse((RAIZ / "requirements-dev.txt").exists())
        for arquivo in (RAIZ / "tests").glob("*.py"):
            self.assertNotRegex(arquivo.read_text(encoding="utf-8"), r"(?m)^\s*(import|from) yaml\b", arquivo.name)

    def test_publicar_gera_impressao_digital(self):
        self.assertIn("SHA256", PUBLICAR)


# ======================================================================
class TesteConferirVersao(unittest.TestCase):
    def raiz_com(self, conteudo):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        (Path(d.name) / "app").mkdir()
        (Path(d.name) / "app" / "versao.py").write_text(conteudo, encoding="utf-8")
        return d.name

    def rodar(self, argv, raiz):
        with mock.patch("builtins.print"):
            return conferir_versao.main(["x"] + argv, raiz=raiz)

    def test_rotulo_igual_a_versao_passa(self):
        self.assertEqual(self.rodar(["v1.2.3"], self.raiz_com('VERSAO = "1.2.3"\n')), 0)

    def test_sem_rotulo_so_confere_o_formato(self):
        self.assertEqual(self.rodar([], self.raiz_com('VERSAO = "0.7.0"\n')), 0)

    def test_rotulo_diferente_da_versao_barra(self):
        with self.assertRaises(SystemExit) as e:
            self.rodar(["v1.2.4"], self.raiz_com('VERSAO = "1.2.3"\n'))
        self.assertIn("v1.2.4", str(e.exception))

    def test_formatos_invalidos_barram(self):
        for versao in ("1.2", "1.2.x", "v1.2.3", "1.2.3-beta"):
            with self.assertRaises(SystemExit, msg=versao):
                self.rodar([], self.raiz_com('VERSAO = "%s"\n' % versao))
        for rotulo in ("1.2.3", "v1.2", "versao1"):
            with self.assertRaises(SystemExit, msg=rotulo):
                self.rodar([rotulo], self.raiz_com('VERSAO = "1.2.3"\n'))

    def test_a_versao_do_programa_agora_e_valida(self):
        self.assertEqual(conferir_versao.versao_do_programa(RAIZ), VERSAO)
        self.assertRegex(VERSAO, r"^\d+\.\d+\.\d+$")


# ======================================================================
class TesteVerificarSegredos(unittest.TestCase):
    def pasta(self, arquivos):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        for nome, texto in arquivos.items():
            p = Path(d.name) / nome
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(texto, encoding="utf-8")
        return d.name

    def test_o_projeto_esta_limpo(self):
        self.assertEqual(verificar_segredos.procurar(RAIZ), [])

    def test_barra_banco_backup_chave_e_env(self):
        for nome in ("espacoluz.db", "dados/x.txt", "copia.eluzbak", "chave_sessao.key", ".env", "a.sqlite3", "x.db-journal",
                     "backups/qualquer.txt", "logs/espacoluz.log", "certificado.pem"):
            achados = verificar_segredos.procurar(self.pasta({nome: "x"}))
            self.assertEqual(len(achados), 1, nome)

    def test_barra_senha_ou_chave_dentro_de_texto(self):
        for texto in ("TOKEN = 'ghp_" + "a" * 36 + "'", "-----BEGIN RSA PRIVATE KEY-----", "github_pat_" + "B" * 40):
            self.assertEqual(len(verificar_segredos.procurar(self.pasta({"config.py": texto}))), 1, texto)

    def test_arquivo_normal_passa(self):
        self.assertEqual(verificar_segredos.procurar(self.pasta({"app/ola.py": "print('oi')", "README.md": "# oi"})), [])

    def test_codigo_de_saida(self):
        with mock.patch("builtins.print"):
            self.assertEqual(verificar_segredos.main(self.pasta({"a.py": "x=1"})), 0)
            self.assertEqual(verificar_segredos.main(self.pasta({"banco.db": "x"})), 1)

    def test_gitignore_cobre_os_mesmos_perigos(self):
        gi = (RAIZ / ".gitignore").read_text(encoding="utf-8")
        for padrao in ("*.db", "*.key", "*.eluzbak", "backups/", ".env", "dist-instalador/", "dist/", "build/"):
            self.assertIn(padrao, gi, padrao)


# ======================================================================
class TesteAutoteste(unittest.TestCase):
    def test_programa_completo_passa(self):
        ok, linhas = autoteste.executar()
        self.assertTrue(ok, "\n".join(linhas))
        self.assertEqual(linhas[-1], "RESULTADO: TUDO CERTO")
        self.assertTrue(any("telas (templates) compilam" in l for l in linhas))

    def test_confere_todos_os_arquivos_visuais_do_programa(self):
        existentes = {p.name for p in (RAIZ / "app" / "static").iterdir() if p.is_file()}
        self.assertEqual(set(autoteste.ARQUIVOS_ESTATICOS), existentes)

    def test_resultado_do_comando_reflete_a_falha(self):
        with tempfile.TemporaryDirectory() as dados:
            with mock.patch.dict(os.environ, {"ESPACOLUZ_DADOS": dados}), mock.patch("sys.stdout"), \
                    mock.patch.object(autoteste, "executar", return_value=(False, ["RESULTADO: FALHOU"])):
                self.assertEqual(janela.main(["--autoteste"]), 1)

    def test_falta_de_arquivo_visual_reprova(self):
        with mock.patch.object(autoteste, "ARQUIVOS_ESTATICOS", autoteste.ARQUIVOS_ESTATICOS + ("nao-existe.png",)):
            ok, linhas = autoteste.executar()
        self.assertFalse(ok)
        self.assertTrue(any("ERRO arquivo nao-existe.png" in l for l in linhas))
        self.assertEqual(linhas[-1], "RESULTADO: FALHOU")

    def test_falta_de_modulo_reprova(self):
        original = autoteste.importlib.import_module

        def sem_cripto(nome, *a, **k):
            if nome.startswith("cryptography"):
                raise ImportError("sumiu")
            return original(nome, *a, **k)
        with mock.patch.object(autoteste.importlib, "import_module", sem_cripto):
            ok, linhas = autoteste.executar()
        self.assertFalse(ok)
        self.assertTrue(any("ERRO módulo cryptography" in l for l in linhas))

    def test_tela_quebrada_reprova(self):
        with mock.patch.object(autoteste, "PAGINAS_LOGADAS", autoteste.PAGINAS_LOGADAS + ("/nao-existe",)):
            ok, linhas = autoteste.executar()
        self.assertFalse(ok)
        self.assertTrue(any("tela /nao-existe respondeu 404" in l for l in linhas))

    def test_erro_inesperado_reprova_sem_derrubar(self):
        with mock.patch("app.create_app", side_effect=RuntimeError("quebrou")):
            ok, linhas = autoteste.executar()
        self.assertFalse(ok)
        self.assertTrue(any("ERRO inesperado: RuntimeError" in l for l in linhas))

    def test_comando_grava_resultado_e_nao_toca_nos_dados_reais(self):
        with tempfile.TemporaryDirectory() as dados, tempfile.TemporaryDirectory() as saida:
            with mock.patch.dict(os.environ, {"ESPACOLUZ_DADOS": dados}), mock.patch("sys.stdout"):
                self.assertEqual(janela.main(["--autoteste", "--saida", saida]), 0)
            self.assertEqual(os.listdir(dados), [])                   # nada criado na pasta de dados
            texto = (Path(saida) / "autoteste.txt").read_text(encoding="utf-8")
            self.assertIn("TUDO CERTO", texto)
            self.assertIn("Espaço Luz " + VERSAO, texto)

    def test_nao_pede_instancia_unica_nem_abre_janela(self):
        with tempfile.TemporaryDirectory() as dados:
            with mock.patch.dict(os.environ, {"ESPACOLUZ_DADOS": dados}), mock.patch("sys.stdout"), \
                    mock.patch.object(janela, "InstanciaUnica", side_effect=AssertionError("não devia")):
                abrir = mock.Mock()
                self.assertEqual(janela.main(["--autoteste"], abrir_janela=abrir), 0)
                abrir.assert_not_called()

    def test_funciona_sem_terminal_como_no_programa_instalado(self):
        """No .exe sem janela preta, sys.stdout e sys.stderr são None."""
        codigo = ("import sys, runpy; sys.stdout = None; sys.stderr = None; sys.argv = ['desktop.py', '--autoteste']\n"
                  "try:\n    runpy.run_path('desktop.py', run_name='__main__')\nexcept SystemExit as e:\n    codigo = e.code\n"
                  "if sys.stdout is None or sys.stderr is None:\n    sys.exit(3)\n"          # o desktop.py precisa ter dado um destino
                  "sys.exit(codigo)")
        r = subprocess.run([sys.executable, "-c", codigo], cwd=RAIZ, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)


# ======================================================================
class TesteVersaoNaTela(BaseVisual):
    def test_versao_aparece_no_menu_da_conta(self):
        html = self.html(self.logar("admin"), "/")
        self.assertIn("versão " + VERSAO, html)

    def test_script_de_gerar_instalador_existe_e_usa_o_autoteste(self):
        bat = (RAIZ / "gerar-instalador.bat").read_text(encoding="utf-8")
        self.assertIn("-r requirements.txt pyinstaller", bat)                       # instala o que o programa precisa
        self.assertIn("import flask, waitress, webview, cryptography", bat)
        for trecho in ("espacoluz.spec", "--autoteste", "TUDO CERTO", "ISCC", "conferir_versao.py"):
            self.assertIn(trecho, bat)


if __name__ == "__main__":
    unittest.main()
