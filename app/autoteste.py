"""Autoteste do programa instalado: confere se tudo o que o aplicativo precisa veio junto no pacote.

Uso (sem abrir janela e sem tocar nos dados reais):
    EspacoLuz.exe --autoteste

Usa uma pasta temporária com dados FICTÍCIOS e é apagada no fim. Devolve 0 se tudo certo.
O resultado também fica gravado em autoteste.txt dentro da pasta indicada por --saida (se houver),
porque o programa instalado não tem janela de terminal para mostrar texto.
"""
import importlib
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

PAGINAS_PUBLICAS = ("/login",)
ARQUIVOS_ESTATICOS = ("nunito.woff2", "nunito-LICENCA.txt", "estilo.css", "app.js", "logo.png", "logo-pequeno.png", "favicon.png", "logo.ico")
PAGINAS_LOGADAS = ("/", "/pacientes", "/agenda", "/agenda?visao=dia", "/agenda?visao=lista",
                   "/admin/usuarios", "/admin/especialidades", "/admin/acessos", "/admin/backup",
                   "/paciente/novo", "/paciente/1/editar", "/paciente/1/termo", "/admin/convenios", "/admin/termo",
                   "/admin/duplicados", "/cobrancas", "/cobrancas/nova", "/admin/saude", "/admin/habilidades",
                   "/paciente/1?aba=registros")


def _modulos(linhas):
    ok = True
    exigidos = ["flask", "jinja2", "cryptography.hazmat.primitives.ciphers.aead",
                "cryptography.hazmat.primitives.kdf.scrypt", "sqlite3", "hashlib", "zipfile"]
    if sys.platform == "win32":
        exigidos += ["webview", "waitress"]      # janela e servidor do programa instalado (Windows)
    for nome in exigidos:
        try:
            importlib.import_module(nome)
            linhas.append("ok   módulo %s" % nome)
        except Exception as e:
            ok = False
            linhas.append("ERRO módulo %s: %s" % (nome, e))
    return ok


def _sessao_de_administrador(cliente, app):
    from . import db, seguranca
    with app.app_context():
        admin = db.conexao().execute(
            "SELECT id FROM usuarios WHERE usuario = 'teste' AND perfil = 'administrador' AND ativo = 1").fetchone()
        if admin is None:
            return False
        marca = seguranca.marca_da_senha(db.obter_usuario_por_id(admin["id"]))
    with cliente.session_transaction() as s:
        s["ok"] = True
        s["uid"] = admin["id"]
        s["t"] = s["ult"] = time.time()
        s["sh"] = marca
    return True


def executar():
    """Roda as conferências. Devolve (ok, linhas_de_texto)."""
    from . import backup, create_app, db
    from .versao import VERSAO
    linhas = ["Espaço Luz %s - autoteste" % VERSAO, "Python %s" % sys.version.split()[0]]
    ok = _modulos(linhas)
    pasta = Path(tempfile.mkdtemp(prefix="espacoluz-autoteste-"))
    try:
        app = create_app(pasta_dados=pasta, demo=True, token_janela=None)
        linhas.append("ok   banco criado e migrado (versão %d)" % db.VERSAO_ESQUEMA)

        # todas as telas existem e compilam dentro do pacote
        nomes = app.jinja_env.list_templates()
        for nome in nomes:
            app.jinja_env.get_template(nome)
        linhas.append("ok   %d telas (templates) compilam" % len(nomes))

        cliente = app.test_client()
        for caminho in PAGINAS_PUBLICAS:
            r = cliente.get(caminho)
            if r.status_code != 200:
                ok = False
                linhas.append("ERRO página %s respondeu %d" % (caminho, r.status_code))
        for nome in ARQUIVOS_ESTATICOS:
            r = cliente.get("/static/" + nome)
            if r.status_code != 200 or not r.data:
                ok = False
                linhas.append("ERRO arquivo %s respondeu %d" % (nome, r.status_code))
            r.close()
        linhas.append("ok   página de entrada e arquivos visuais (logo, estilo, ícone)")

        if _sessao_de_administrador(cliente, app):
            for caminho in PAGINAS_LOGADAS:
                r = cliente.get(caminho)
                if r.status_code != 200:
                    ok = False
                    linhas.append("ERRO tela %s respondeu %d" % (caminho, r.status_code))
            linhas.append("ok   telas do administrador abrem")
        else:
            ok = False
            linhas.append("ERRO usuário de demonstração não encontrado")

        # criptografia do backup funcionando (com os parâmetros reais, é rápido o bastante)
        segredo = b"dados ficticios do autoteste"
        pacote = backup.cifrar_blocos(segredo, "senha-do-autoteste-123")          # formato 2 (o que é gravado hoje)
        if segredo in pacote or backup.decifrar_blocos(pacote, "senha-do-autoteste-123") != segredo:
            ok = False
            linhas.append("ERRO criptografia do backup")
        else:
            linhas.append("ok   criptografia do backup")
    except Exception as e:
        ok = False
        linhas.append("ERRO inesperado: %s: %s" % (type(e).__name__, e))
    finally:
        shutil.rmtree(pasta, ignore_errors=True)
    linhas.append("RESULTADO: " + ("TUDO CERTO" if ok else "FALHOU"))
    return ok, linhas


def main(saida=None):
    ok, linhas = executar()
    texto = "\n".join(linhas) + "\n"
    if saida:
        try:
            pasta = Path(saida)
            pasta.mkdir(parents=True, exist_ok=True)
            (pasta / "autoteste.txt").write_text(texto, encoding="utf-8")
        except OSError:
            pass
    if sys.stdout is not None:
        try:
            sys.stdout.write(texto)
        except Exception:
            pass
    return 0 if ok else 1
