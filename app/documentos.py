"""Relatórios enviados como arquivo (passo 11): o que se aceita e como se confere.

O profissional envia um documento (por exemplo, um relatório em PDF) para a pasta do paciente. O arquivo fica
guardado DENTRO do banco de dados, na tabela "documentos". Assim ele acompanha o backup criptografado e a
restauração sem nenhum passo a mais, e nunca fica solto numa pasta do Windows.

Regras de segurança deste arquivo:
  - só PDF, Word (.docx), JPG e PNG, até 15 MB;
  - o formato é decidido pelo CONTEÚDO do arquivo, nunca só pelo nome: um programa renomeado para .pdf é recusado;
  - o nome do arquivo enviado não é guardado nem usado (só o título que a pessoa digitou);
  - o arquivo nunca é aberto, executado nem exibido dentro do programa: só é entregue para baixar.
"""
import hashlib
import io
import re
import unicodedata
import zipfile
from datetime import date

LIMITE_BYTES = 15 * 1024 * 1024
LIMITE_PEDIDO = LIMITE_BYTES + 512 * 1024        # o arquivo mais os outros campos do formulário
TAMANHO_TITULO = (3, 120)

TIPOS = {
    "relatorio": "Relatório",
    "laudo": "Laudo",
    "avaliacao": "Avaliação",
    "encaminhamento": "Encaminhamento",
    "outro": "Outro",
}

# formato -> (nome legível, tipo de arquivo para o navegador, extensões aceitas no nome)
FORMATOS = {
    "pdf": ("PDF", "application/pdf", ("pdf",)),
    "docx": ("Word", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", ("docx",)),
    "jpg": ("Imagem JPG", "image/jpeg", ("jpg", "jpeg")),
    "png": ("Imagem PNG", "image/png", ("png",)),
}
EXTENSOES_ACEITAS = ".pdf,.docx,.jpg,.jpeg,.png"

_ASSINATURA_PNG = b"\x89PNG\r\n\x1a\n"
_MAX_ITENS_DO_DOCX = 10000
_MAX_DESCOMPACTADO_DOCX = 500 * 1024 * 1024     # proteção contra arquivo ZIP malicioso


def nome_do_formato(formato):
    return FORMATOS.get(formato, (formato,))[0]


def tipo_para_o_navegador(formato):
    return FORMATOS[formato][1]


def detectar_formato(dados):
    """Formato pelo conteúdo ('pdf', 'docx', 'jpg', 'png') ou None se não for um deles."""
    if dados.startswith(b"%PDF-"):
        return "pdf"
    if dados.startswith(_ASSINATURA_PNG):
        return "png"
    if dados.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if dados.startswith(b"PK\x03\x04") and _parece_docx(dados):
        return "docx"
    return None


def _parece_docx(dados):
    """Um .docx é um ZIP com [Content_Types].xml e uma pasta word/. Só confere os nomes: nada é extraído."""
    try:
        with zipfile.ZipFile(io.BytesIO(dados)) as z:
            itens = z.infolist()
            if len(itens) > _MAX_ITENS_DO_DOCX or sum(i.file_size for i in itens) > _MAX_DESCOMPACTADO_DOCX:
                return False
            nomes = {i.filename for i in itens}
    except (zipfile.BadZipFile, ValueError, RuntimeError):
        return False
    return "[Content_Types].xml" in nomes and any(n.startswith("word/") for n in nomes)


def validar_arquivo(nome_enviado, dados):
    """(formato, erro). 'erro' é um texto pronto para mostrar, ou None quando o arquivo é aceito."""
    if not dados:
        return None, "Escolha um arquivo para enviar."
    if len(dados) > LIMITE_BYTES:
        return None, "O arquivo é maior que %d MB. Escolha um arquivo menor." % (LIMITE_BYTES // 1024 // 1024)
    extensao = (nome_enviado or "").rsplit(".", 1)[-1].lower() if "." in (nome_enviado or "") else ""
    formato = detectar_formato(dados)
    if formato is None or extensao not in FORMATOS[formato][2]:
        return None, "Este arquivo não é aceito. Envie um PDF, um documento do Word (.docx) ou uma imagem JPG ou PNG."
    return formato, None


def ler_titulo(texto):
    """Título limpo (sem quebras de linha nem caracteres de controle) ou None se for inválido."""
    limpo = re.sub(r"\s+", " ", "".join(c for c in (texto or "") if c.isprintable() or c.isspace())).strip()
    minimo, maximo = TAMANHO_TITULO
    return limpo if minimo <= len(limpo) <= maximo else None


def ler_data(texto, hoje=None):
    """Data ISO válida, de 2000 até hoje, ou None."""
    hoje = hoje or date.today()
    try:
        d = date.fromisoformat((texto or "").strip())
    except ValueError:
        return None
    return d.isoformat() if 2000 <= d.year and d <= hoje else None


def impressao_digital(dados):
    return hashlib.sha256(dados).hexdigest()


def nome_para_baixar(titulo, formato, data=None):
    """Nome do arquivo que o navegador vai gravar: o título (sem acentos nem símbolos) e a extensão certa.
    Nunca leva o nome do paciente."""
    sem_acento = unicodedata.normalize("NFD", titulo or "").encode("ascii", "ignore").decode()
    base = re.sub(r"[^A-Za-z0-9]+", "-", sem_acento).strip("-").lower()[:60] or "documento"
    if data:
        base = "%s-%s" % (base, data)
    return "%s.%s" % (base, FORMATOS[formato][2][0])
