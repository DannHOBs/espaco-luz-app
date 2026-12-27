"""Procura arquivos que NUNCA podem ir para o GitHub (dados de pacientes, chaves, backups).

Uso:
    python scripts/verificar_segredos.py          confere os arquivos que o Git acompanharia
Roda também automaticamente no GitHub a cada envio. Sai com erro se achar algo suspeito.

O que procura:
  - bancos de dados (.db, .sqlite), backups do programa (.eluzbak), chaves (.key, .pem), arquivos .env;
  - documentos, planilhas e fotos (.pdf, .docx, .xlsx, .csv, .jpg, .png...), que podem ser um laudo, um termo
    assinado ou uma lista de pacientes; só as imagens da própria tela (app/static) passam;
  - pastas de dados (backups, documentos, dados, logs);
  - dentro dos arquivos de texto: senhas/tokens óbvios (ex.: ghp_..., "BEGIN PRIVATE KEY").
"""
import os
import re
import subprocess
import sys
from pathlib import Path

EXTENSOES_PROIBIDAS = {".db", ".db-journal", ".sqlite", ".sqlite3", ".eluzbak", ".key", ".pem", ".pfx", ".bak", ".lock", ".log"}
EXTENSOES_DE_DOCUMENTO = {".pdf", ".doc", ".docx", ".odt", ".rtf", ".xls", ".xlsx", ".xlsm", ".ods", ".csv",
                          ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tif", ".tiff", ".heic", ".webp", ".msg", ".eml"}
PASTA_DAS_IMAGENS_DA_TELA = ("app", "static")       # logo e ícone do programa
IMAGENS_DA_TELA = {".png"}
NOMES_PROIBIDOS = {".env"}
PASTAS_PROIBIDAS = {"backups", "documentos", "dados", "dados-local", "logs"}
IGNORAR = {".git", ".venv", "venv", "__pycache__", "node_modules", "build", "dist", "dist-instalador"}
PADROES_SEGREDO = [
    re.compile(r"ghp_[A-Za-z0-9]{30,}"), re.compile(r"github_pat_[A-Za-z0-9_]{30,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), re.compile(r"AKIA[0-9A-Z]{16}"),
]
# Os próprios testes e este script citam esses padrões como exemplo.
ARQUIVOS_COM_EXEMPLOS = {"scripts/verificar_segredos.py", "tests/test_empacotamento.py"}


def arquivos(raiz):
    """Arquivos acompanhados pelo Git (se houver Git); senão, todos, menos as pastas ignoradas."""
    raiz = Path(raiz)
    try:
        saida = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                               cwd=raiz, capture_output=True, check=True).stdout.decode("utf-8")
        achados = [Path(p) for p in saida.split("\0") if p]
        if achados:
            return [p for p in achados if (raiz / p).is_file()]
    except (OSError, subprocess.CalledProcessError):
        pass
    todos = []
    for pasta, subs, nomes in os.walk(raiz):
        subs[:] = [s for s in subs if s not in IGNORAR]
        for n in nomes:
            todos.append((Path(pasta) / n).relative_to(raiz))
    return todos


def procurar(raiz):
    problemas = []
    for rel in arquivos(raiz):
        partes = set(rel.parts[:-1])
        if partes & IGNORAR:
            continue
        nome = rel.name.lower()
        if nome in NOMES_PROIBIDOS or rel.suffix.lower() in EXTENSOES_PROIBIDAS or nome.endswith(".db-journal"):
            problemas.append("%s: tipo de arquivo que não pode ir para o GitHub" % rel.as_posix())
            continue
        sufixo = rel.suffix.lower()
        imagem_da_tela = rel.parts[:-1] == PASTA_DAS_IMAGENS_DA_TELA and sufixo in IMAGENS_DA_TELA
        if sufixo in EXTENSOES_DE_DOCUMENTO and not imagem_da_tela:
            problemas.append("%s: documento, planilha ou foto (pode ter dados de paciente)" % rel.as_posix())
            continue
        if partes & PASTAS_PROIBIDAS:
            problemas.append("%s: dentro de uma pasta de dados" % rel.as_posix())
            continue
        if rel.as_posix() in ARQUIVOS_COM_EXEMPLOS:
            continue
        if rel.suffix.lower() in {".py", ".md", ".txt", ".yml", ".yaml", ".json", ".bat", ".iss", ".spec", ".html", ".js", ".css", ".cfg", ".toml", ".ini"}:
            try:
                texto = (Path(raiz) / rel).read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for padrao in PADROES_SEGREDO:
                if padrao.search(texto):
                    problemas.append("%s: parece conter uma senha/chave" % rel.as_posix())
                    break
    return problemas


def main(raiz=None):
    raiz = Path(raiz or Path(__file__).resolve().parent.parent)
    problemas = procurar(raiz)
    if problemas:
        print("PARE! Estes arquivos não podem ir para o GitHub:")
        for p in problemas:
            print("  -", p)
        return 1
    print("Nada suspeito encontrado.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
