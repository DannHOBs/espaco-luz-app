"""Backup e restauração do banco de dados, com criptografia.

Formato 2 do arquivo de backup (.eluzbak), usado a partir da versão 0.16:

    cabeçalho (36 bytes)   "ELUZBAK" + 0x02, parâmetros do scrypt (4), sal (16), prefixo do nonce (7), tamanho do bloco (1)
    blocos cifrados        o ZIP (metadata.json + espacoluz.db) dividido em blocos de 1 MB, cada um cifrado com
                           AES-256-GCM. O nonce de cada bloco é prefixo + número do bloco + marca de "último bloco",
                           e o cabeçalho entra na autenticação de todos.

O backup é gravado e lido AOS POUCOS, bloco por bloco: o banco nunca precisa caber inteiro na memória. Trocar, tirar,
repetir ou cortar blocos (ou acrescentar algo no fim) faz a abertura falhar, igual a uma senha errada.

Formato 1 (até a versão 0.15): o mesmo ZIP cifrado de uma vez só (cabeçalho de 40 bytes). Continua sendo LIDO, para que
os backups antigos possam ser verificados e restaurados; o programa não grava mais nesse formato.

A chave de 256 bits vem da senha escolhida na hora do backup, passando pelo scrypt (lento de propósito, para dificultar
adivinhar a senha). O sistema NÃO guarda a senha.

As cópias automáticas (antes de atualizar o banco e antes de restaurar) são arquivos .db SEM senha, na mesma pasta:
servem para desfazer um erro, não para guardar fora do computador. Elas são apagadas sozinhas depois do prazo escolhido
pelo administrador, mas só quando já existe um backup criptografado mais novo que elas (veja limpar_copias_automaticas).
"""
import io
import json
import os
import re
import shutil
import sqlite3
import tempfile
import time
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from .versao import VERSAO

EXTENSAO = ".eluzbak"
ASSINATURA = b"ELUZBAK"
MAGICO = ASSINATURA + b"\x01"           # formato 1 (só leitura)
MAGICO_V2 = ASSINATURA + b"\x02"        # formato 2 (em blocos)
TAMANHO_CABECALHO = len(MAGICO) + 4 + 16 + 12
TAMANHO_CABECALHO_V2 = len(MAGICO_V2) + 4 + 16 + 7 + 1
KDF_SCRYPT = 1
LOG2_N, R, P = 16, 8, 1                 # ~64 MB e ~0,3 s por tentativa de senha
LIMITES_KDF = {"log2n": (10, 18), "r": (1, 16), "p": (1, 4)}
LOG2_BLOCO = 20                         # blocos de 1 MB
LIMITES_LOG2_BLOCO = (12, 24)
TAG = 16                                # autenticação do AES-GCM em cada bloco
SENHA_MINIMA = 12

# Limites alinhados: o maior banco que o programa aceita copiar num backup é o mesmo que ele aceita restaurar, e a
# importação aceita o arquivo de backup desse banco (ZIP de conteúdo que não comprime + autenticação dos blocos).
LIMITE_BANCO = 2 * 1024 ** 3            # 2 GB (também protege contra um ZIP malicioso que "explode" ao abrir)
LIMITE_ARQUIVO = LIMITE_BANCO + 64 * 1024 ** 2
LIMITE_FORMATO_1 = 512 * 1024 ** 2      # o formato antigo precisa caber na memória: o programa antigo também exigia isso
FOLGA_DISCO = 100 * 1024 ** 2           # espaço livre que sobra no disco depois de um backup
LIMITE_METADADOS = 65536

PADRAO_NOME = re.compile(r"^[A-Za-z0-9._-]{1,100}\.(eluzbak|db)$")
TABELAS_OBRIGATORIAS = ("usuarios", "pacientes", "agendamentos", "relatorios")
PREFIXOS_COPIA_AUTOMATICA = ("antes-da-migracao-", "antes-da-restauracao-")
DIAS_COPIAS_PADRAO = 30
OPCOES_DIAS_COPIAS = (7, 15, 30, 60, 90)
PREFIXO_TEMPORARIO = "eluz-tmp-"
MINUTOS_RESTO = 10                      # temporário mais velho que isso é resto de uma operação interrompida
_PEDACO = 1024 * 1024


class BackupErro(Exception):
    """Erro com mensagem pronta para mostrar ao usuário."""


class ArquivoInvalidoError(BackupErro):
    pass


class SenhaIncorretaError(BackupErro):
    pass


class BackupIncompativelError(BackupErro):
    pass


class EspacoInsuficienteError(BackupErro):
    pass


class BancoGrandeDemaisError(BackupErro):
    pass


_MSG_SENHA = "Senha incorreta, ou o arquivo de backup foi alterado ou está danificado."
_MSG_NAO_E_BACKUP = "Este arquivo não é um backup do Espaço Luz (ou está incompleto)."
_MSG_FORMATO = "Este arquivo de backup usa um formato que este programa não reconhece."


# ---------------------------------------------------------------- criptografia
def _derivar_chave(senha, sal, log2n, r, p):
    return Scrypt(salt=sal, length=32, n=2 ** log2n, r=r, p=p).derive(senha.encode("utf-8"))


def _parametros_kdf(cabecalho):
    """(log2n, r, p) do cabeçalho, conferindo se estão dentro do que o programa aceita."""
    kdf, log2n, r, p = cabecalho[8], cabecalho[9], cabecalho[10], cabecalho[11]
    if kdf != KDF_SCRYPT or not (LIMITES_KDF["log2n"][0] <= log2n <= LIMITES_KDF["log2n"][1]
                                 and LIMITES_KDF["r"][0] <= r <= LIMITES_KDF["r"][1]
                                 and LIMITES_KDF["p"][0] <= p <= LIMITES_KDF["p"][1]):
        raise ArquivoInvalidoError(_MSG_FORMATO)
    return log2n, r, p


def cifrar(dados, senha):
    """Formato 1 (de uma vez só). Mantido para o autoteste e para conferir a leitura dos backups antigos."""
    sal, nonce = os.urandom(16), os.urandom(12)
    cabecalho = MAGICO + bytes([KDF_SCRYPT, LOG2_N, R, P]) + sal + nonce
    chave = _derivar_chave(senha, sal, LOG2_N, R, P)
    return cabecalho + AESGCM(chave).encrypt(nonce, dados, cabecalho)


def decifrar(conteudo, senha):
    """Abre um .eluzbak do formato 1. Levanta ArquivoInvalidoError ou SenhaIncorretaError."""
    if len(conteudo) < TAMANHO_CABECALHO + TAG or not conteudo.startswith(MAGICO):
        raise ArquivoInvalidoError(_MSG_NAO_E_BACKUP)
    cabecalho = conteudo[:TAMANHO_CABECALHO]
    log2n, r, p = _parametros_kdf(cabecalho)
    inicio = len(MAGICO) + 4
    sal, nonce = cabecalho[inicio:inicio + 16], cabecalho[inicio + 16:inicio + 28]
    chave = _derivar_chave(senha, sal, log2n, r, p)
    try:
        return AESGCM(chave).decrypt(nonce, conteudo[TAMANHO_CABECALHO:], cabecalho)
    except InvalidTag:
        raise SenhaIncorretaError(_MSG_SENHA) from None


def _nonce(prefixo, numero, ultimo):
    return prefixo + numero.to_bytes(4, "big") + (b"\x01" if ultimo else b"\x00")


class GravadorCifrado:
    """Recebe o conteúdo aos poucos (write) e grava no arquivo `destino` em blocos cifrados (formato 2).
    Chame close() no fim: é ele que grava o último bloco, marcado como último."""

    def __init__(self, destino, senha):
        sal, self._prefixo = os.urandom(16), os.urandom(7)
        self.cabecalho = MAGICO_V2 + bytes([KDF_SCRYPT, LOG2_N, R, P]) + sal + self._prefixo + bytes([LOG2_BLOCO])
        self._aes = AESGCM(_derivar_chave(senha, sal, LOG2_N, R, P))
        self._destino = destino
        self._bloco = 1 << LOG2_BLOCO
        self._pendente = bytearray()
        self._numero = 0
        self._fechado = False
        destino.write(self.cabecalho)

    def _gravar(self, dados, ultimo):
        self._destino.write(self._aes.encrypt(_nonce(self._prefixo, self._numero, ultimo), bytes(dados), self.cabecalho))
        self._numero += 1

    def write(self, dados):
        if self._fechado:
            raise ValueError("gravador já fechado")
        self._pendente += dados
        while len(self._pendente) >= self._bloco:
            self._gravar(self._pendente[:self._bloco], False)
            del self._pendente[:self._bloco]
        return len(dados)

    def flush(self):
        """Nada a fazer: os blocos só são gravados inteiros (exigido pelo zipfile)."""

    def close(self):
        if not self._fechado:
            self._gravar(self._pendente, True)       # o último bloco tem menos que um bloco cheio (pode ser vazio)
            self._pendente = bytearray()
            self._fechado = True


def decifrar_para(origem, destino, senha, limite=LIMITE_ARQUIVO):
    """Lê um backup do formato 2 de `origem` (arquivo aberto) e grava o conteúdo aberto em `destino`, bloco por bloco.
    Levanta ArquivoInvalidoError ou SenhaIncorretaError. Devolve quantos bytes foram gravados."""
    cabecalho = origem.read(TAMANHO_CABECALHO_V2)
    if len(cabecalho) < TAMANHO_CABECALHO_V2 or not cabecalho.startswith(MAGICO_V2):
        raise ArquivoInvalidoError(_MSG_NAO_E_BACKUP)
    log2n, r, p = _parametros_kdf(cabecalho)
    log2_bloco = cabecalho[-1]
    if not LIMITES_LOG2_BLOCO[0] <= log2_bloco <= LIMITES_LOG2_BLOCO[1]:
        raise ArquivoInvalidoError(_MSG_FORMATO)
    sal, prefixo = cabecalho[12:28], cabecalho[28:35]
    aes = AESGCM(_derivar_chave(senha, sal, log2n, r, p))
    tamanho_cifrado = (1 << log2_bloco) + TAG
    numero, total = 0, 0
    while True:
        pedaco = origem.read(tamanho_cifrado)
        ultimo = len(pedaco) < tamanho_cifrado       # o último bloco é sempre menor que um bloco cheio
        if len(pedaco) < TAG:
            raise SenhaIncorretaError(_MSG_SENHA)    # arquivo cortado
        try:
            aberto = aes.decrypt(_nonce(prefixo, numero, ultimo), pedaco, cabecalho)
        except InvalidTag:
            raise SenhaIncorretaError(_MSG_SENHA) from None
        total += len(aberto)
        if total > limite:
            raise ArquivoInvalidoError("O conteúdo do backup é grande demais para ser válido.")
        destino.write(aberto)
        numero += 1
        if ultimo:
            if origem.read(1):                       # sobrou algo depois do último bloco
                raise SenhaIncorretaError(_MSG_SENHA)
            return total


def cifrar_blocos(dados, senha):
    """Formato 2 de um conteúdo em memória (usado nos testes e no autoteste)."""
    saida = io.BytesIO()
    g = GravadorCifrado(saida, senha)
    g.write(dados)
    g.close()
    return saida.getvalue()


def decifrar_blocos(conteudo, senha):
    saida = io.BytesIO()
    decifrar_para(io.BytesIO(conteudo), saida, senha)
    return saida.getvalue()


def validar_senha_do_backup(senha, repeticao):
    """Retorna um código de erro ("senha_curta", "senha_longa", "senha_diferente") ou None se estiver certo."""
    if len(senha) < SENHA_MINIMA:
        return "senha_curta"
    if len(senha) > 256:
        return "senha_longa"
    if senha != repeticao:
        return "senha_diferente"
    return None


# ---------------------------------------------------------------- pacote (zip com o banco)
def _copiar_banco(origem, destino):
    """Cópia consistente do banco (mesmo com o programa aberto), pela API de backup do SQLite."""
    src, dst = sqlite3.connect(str(origem)), sqlite3.connect(str(destino))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def _versao_do_esquema(caminho):
    conn = sqlite3.connect(str(caminho))
    try:
        return conn.execute("PRAGMA user_version").fetchone()[0]
    finally:
        conn.close()


def _temporario(pasta, sufixo):
    fd, caminho = tempfile.mkstemp(prefix=PREFIXO_TEMPORARIO, suffix=sufixo, dir=str(pasta))
    os.close(fd)
    return caminho


def _metadados(caminho_db, agora):
    return {"formato": 1, "programa": "Espaço Luz", "versao_programa": VERSAO,
            "esquema_do_banco": _versao_do_esquema(caminho_db), "criado_em": agora.isoformat(timespec="seconds")}


def _gravar_pacote(caminho_db, saida, agora):
    """Escreve em `saida` o ZIP com metadata.json e o banco. `saida` pode ser um arquivo comum ou o GravadorCifrado."""
    with zipfile.ZipFile(saida, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
        z.writestr("metadata.json", json.dumps(_metadados(caminho_db, agora), ensure_ascii=False))
        z.write(caminho_db, "espacoluz.db")


def criar_pacote(caminho_banco, agora=None):
    """Zip em memória com metadata.json e uma cópia consistente do banco (para os testes e bancos pequenos)."""
    agora = agora or datetime.now()
    tmp = _temporario(Path(caminho_banco).parent, ".db")
    try:
        _copiar_banco(caminho_banco, tmp)
        saida = io.BytesIO()
        _gravar_pacote(tmp, saida, agora)
        return saida.getvalue()
    finally:
        _remover(tmp)


def _validar_zip(z):
    """Confere os nomes e tamanhos declarados do ZIP e devolve os metadados."""
    nomes = {i.filename: i for i in z.infolist()}
    if set(nomes) != {"metadata.json", "espacoluz.db"}:
        raise ArquivoInvalidoError("O conteúdo do backup não é o esperado.")
    if nomes["espacoluz.db"].file_size > LIMITE_BANCO or nomes["metadata.json"].file_size > LIMITE_METADADOS:
        raise ArquivoInvalidoError("O conteúdo do backup é grande demais para ser válido.")
    meta = json.loads(z.read("metadata.json").decode("utf-8"))
    if not isinstance(meta, dict):
        raise ArquivoInvalidoError("O conteúdo do backup está danificado.")
    return meta


def abrir_pacote(dados):
    """Devolve (metadados, bytes do banco) de um pacote em memória. Levanta ArquivoInvalidoError."""
    try:
        with zipfile.ZipFile(io.BytesIO(dados)) as z:
            meta = _validar_zip(z)
            return meta, z.read("espacoluz.db")
    except (zipfile.BadZipFile, ValueError, KeyError, UnicodeDecodeError, EOFError):
        raise ArquivoInvalidoError("O conteúdo do backup está danificado.") from None


def _extrair_do_zip(caminho_zip, destino_db):
    """Tira o banco do ZIP aos poucos, contando os bytes (o tamanho declarado no ZIP pode mentir)."""
    try:
        with zipfile.ZipFile(caminho_zip) as z:
            meta = _validar_zip(z)
            with z.open("espacoluz.db") as src, open(destino_db, "wb") as dst:
                total = 0
                while True:
                    pedaco = src.read(_PEDACO)
                    if not pedaco:
                        break
                    total += len(pedaco)
                    if total > LIMITE_BANCO:
                        raise ArquivoInvalidoError("O conteúdo do backup é grande demais para ser válido.")
                    dst.write(pedaco)
            return meta
    except (zipfile.BadZipFile, ValueError, KeyError, UnicodeDecodeError, EOFError):
        raise ArquivoInvalidoError("O conteúdo do backup está danificado.") from None


def _remover(caminho):
    try:
        Path(caminho).unlink()
    except OSError:
        pass


def abrir_backup(caminho, senha, pasta_tmp):
    """Abre um backup (formato 1 ou 2) ou uma cópia automática .db e devolve (metadados ou None, caminho de um .db
    TEMPORÁRIO em `pasta_tmp`). Quem chama apaga o temporário. Nada é lido inteiro para a memória no formato 2."""
    caminho = Path(caminho)
    with open(caminho, "rb") as f:
        inicio = f.read(16)
    tmp_db = _temporario(pasta_tmp, ".db")
    try:
        if caminho.suffix == EXTENSAO:
            if inicio.startswith(MAGICO_V2):
                tmp_zip = _temporario(pasta_tmp, ".zip")
                try:
                    with open(caminho, "rb") as origem, open(tmp_zip, "wb") as destino:
                        decifrar_para(origem, destino, senha)
                    meta = _extrair_do_zip(tmp_zip, tmp_db)
                finally:
                    _remover(tmp_zip)
                return meta, tmp_db
            if inicio.startswith(MAGICO):
                if caminho.stat().st_size > LIMITE_FORMATO_1:
                    raise ArquivoInvalidoError("Este backup antigo é grande demais para ser aberto.")
                meta, dados = abrir_pacote(decifrar(caminho.read_bytes(), senha))
                Path(tmp_db).write_bytes(dados)
                return meta, tmp_db
            if inicio.startswith(ASSINATURA):
                raise ArquivoInvalidoError(_MSG_FORMATO)
            raise ArquivoInvalidoError(_MSG_NAO_E_BACKUP)
        if not inicio.startswith(b"SQLite format 3\x00"):
            raise ArquivoInvalidoError("Este arquivo não é uma cópia válida do banco de dados.")
        if caminho.stat().st_size > LIMITE_BANCO:
            raise ArquivoInvalidoError("Esta cópia do banco é grande demais para ser restaurada.")
        shutil.copyfile(caminho, tmp_db)
        return None, tmp_db
    except BaseException:
        _remover(tmp_db)
        raise


# ---------------------------------------------------------------- conferência do banco recebido
def conferir_banco(caminho, versao_maxima):
    """Confere um banco antes de usá-lo. Levanta BackupIncompativelError ou devolve um resumo."""
    try:
        conn = sqlite3.connect("file:%s?mode=ro" % Path(caminho).as_posix(), uri=True)
    except sqlite3.Error:
        raise BackupIncompativelError("O banco de dados dentro do backup não pôde ser aberto.") from None
    try:
        try:
            if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise BackupIncompativelError("O banco de dados dentro do backup está danificado.")
            versao = conn.execute("PRAGMA user_version").fetchone()[0]
            tabelas = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        except sqlite3.Error:
            raise BackupIncompativelError("O banco de dados dentro do backup está danificado.") from None
        if versao > versao_maxima:
            raise BackupIncompativelError(
                "Este backup foi feito por uma versão mais nova do Espaço Luz. Atualize o programa antes de restaurá-lo.")
        faltando = [t for t in TABELAS_OBRIGATORIAS if t not in tabelas]
        if faltando or versao < 1:
            raise BackupIncompativelError("O banco de dados dentro do backup está incompleto.")
        filtro = "ativo = 1 AND perfil = 'administrador'" if versao >= 2 else "ativo = 1"
        if conn.execute("SELECT COUNT(*) FROM usuarios WHERE " + filtro).fetchone()[0] == 0:
            raise BackupIncompativelError(
                "Este backup não tem nenhum administrador ativo. Restaurá-lo deixaria o sistema sem acesso.")
        contagens = {n: conn.execute("SELECT COUNT(*) FROM " + t).fetchone()[0] for n, t in
                     (("pacientes", "pacientes"), ("usuarios", "usuarios"),
                      ("atendimentos", "agendamentos"), ("relatorios", "relatorios"))}
        return {"esquema_do_banco": versao, "contagens": contagens}
    finally:
        conn.close()


# ---------------------------------------------------------------- espaço em disco
def espaco_livre(pasta):
    """Bytes livres no disco da pasta (ou None se não der para saber)."""
    try:
        return shutil.disk_usage(str(pasta)).free
    except OSError:
        return None


def espaco_necessario(caminho_banco):
    """Quanto um backup precisa de espaço livre: a cópia temporária do banco, o arquivo cifrado e uma folga."""
    try:
        tamanho = Path(caminho_banco).stat().st_size
    except OSError:
        tamanho = 0
    return 2 * tamanho + FOLGA_DISCO


def _exigir_espaco(caminho_banco, pasta):
    livre, preciso = espaco_livre(pasta), espaco_necessario(caminho_banco)
    if livre is not None and livre < preciso:
        raise EspacoInsuficienteError(
            "Não há espaço livre suficiente no disco para o backup (são precisos cerca de %d MB e há %d MB). "
            "Libere espaço e tente de novo." % (preciso // 1024 ** 2 + 1, livre // 1024 ** 2))


# ---------------------------------------------------------------- arquivos na pasta de backups
def _carimbo(agora):
    return agora.strftime("%Y%m%d-%H%M%S")


def _nome_livre(pasta, base, extensao):
    nome, n = base + extensao, 2
    while (Path(pasta) / nome).exists():
        nome, n = "%s-%d%s" % (base, n, extensao), n + 1
    return nome


def caminho_seguro(pasta, nome):
    """Caminho de um arquivo DA pasta de backups, ou None se o nome for suspeito ou o arquivo não existir."""
    if not isinstance(nome, str) or not PADRAO_NOME.fullmatch(nome) or ".." in nome:
        return None
    caminho = Path(pasta) / nome
    # resolve() segue atalhos (links simbólicos): o arquivo de verdade também precisa estar nesta pasta
    if caminho.resolve().parent != Path(pasta).resolve() or not caminho.is_file():
        return None
    return caminho


def eh_copia_automatica(nome):
    return nome.endswith(".db") and nome.startswith(PREFIXOS_COPIA_AUTOMATICA)


def listar_backups(pasta):
    """Arquivos de backup da pasta, do mais novo para o mais antigo."""
    itens = []
    pasta = Path(pasta)
    if pasta.is_dir():
        for arq in pasta.iterdir():
            if arq.is_file() and PADRAO_NOME.fullmatch(arq.name):
                st = arq.stat()
                itens.append({"nome": arq.name, "criptografado": arq.suffix == EXTENSAO, "tamanho": st.st_size,
                              "quando": datetime.fromtimestamp(st.st_mtime),
                              "automatica": eh_copia_automatica(arq.name)})
    return sorted(itens, key=lambda i: (i["quando"], i["nome"]), reverse=True)


def ultimo_backup(pasta):
    """Data do backup criptografado mais recente, ou None."""
    datas = [i["quando"] for i in listar_backups(pasta) if i["criptografado"]]
    return max(datas) if datas else None


def criar_backup(caminho_banco, pasta, senha, copia_extra=None, agora=None):
    """Cria o backup criptografado (formato 2, gravado aos poucos).
    Retorna {"arquivo": Path, "copia_extra": Path|None, "erro_copia": texto|None}."""
    agora = agora or datetime.now()
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    if Path(caminho_banco).stat().st_size > LIMITE_BANCO:
        raise BancoGrandeDemaisError(
            "O banco de dados passou de %d GB, o maior tamanho que o backup consegue guardar e restaurar. "
            "Fale com o suporte antes de continuar." % (LIMITE_BANCO // 1024 ** 3))
    _exigir_espaco(caminho_banco, pasta)
    destino = pasta / _nome_livre(pasta, "espacoluz-" + _carimbo(agora), EXTENSAO)
    tmp = destino.with_suffix(".parcial")
    tmp_db = _temporario(Path(caminho_banco).parent, ".db")
    try:
        _copiar_banco(caminho_banco, tmp_db)
        with open(tmp, "wb") as f:
            gravador = GravadorCifrado(f, senha)
            _gravar_pacote(tmp_db, gravador, agora)
            gravador.close()
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, destino)                    # o arquivo só "existe" depois de completo
    finally:
        _remover(tmp)
        _remover(tmp_db)
    resultado = {"arquivo": destino, "copia_extra": None, "erro_copia": None}
    if copia_extra:
        try:
            pasta_extra = Path(copia_extra)
            if not pasta_extra.is_dir():
                raise OSError("não é uma pasta")
            copia = pasta_extra / destino.name
            shutil.copy2(destino, copia)
            resultado["copia_extra"] = copia
        except OSError as e:
            resultado["erro_copia"] = "Não foi possível copiar para %s (%s)." % (copia_extra, e.strerror or e)
    return resultado


def importar_backup(pasta, nome_original, conteudo):
    """Guarda na pasta um backup vindo de outro computador. Só aceita arquivos .eluzbak do Espaço Luz.
    `conteudo` pode ser bytes ou um arquivo aberto (é copiado aos poucos, sem carregar tudo na memória)."""
    origem = io.BytesIO(conteudo) if isinstance(conteudo, (bytes, bytearray)) else conteudo
    inicio = origem.read(len(MAGICO))
    if inicio not in (MAGICO, MAGICO_V2):
        raise ArquivoInvalidoError("Este arquivo não é um backup do Espaço Luz.")
    base = re.sub(r"[^A-Za-z0-9._-]", "_", Path(nome_original or "").stem)[:80].strip("._") or "backup-importado"
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / _nome_livre(pasta, base, EXTENSAO)
    tmp = destino.with_suffix(".parcial")
    try:
        with open(tmp, "wb") as f:
            f.write(inicio)
            total = len(inicio)
            while True:
                pedaco = origem.read(_PEDACO)
                if not pedaco:
                    break
                total += len(pedaco)
                if total > LIMITE_ARQUIVO:
                    raise ArquivoInvalidoError("O arquivo é maior que o maior backup possível (%d GB)."
                                               % (LIMITE_BANCO // 1024 ** 3))
                f.write(pedaco)
        os.replace(tmp, destino)
    finally:
        _remover(tmp)
    return destino


def apagar_backup(pasta, nome):
    caminho = caminho_seguro(pasta, nome)
    if caminho is None:
        return False
    caminho.unlink()
    return True


def verificar_backup(caminho, senha, versao_maxima):
    """Abre e confere o backup sem mexer em nada. Devolve um resumo para mostrar ao administrador."""
    meta, tmp = abrir_backup(caminho, senha, Path(caminho).parent)
    try:
        info = conferir_banco(tmp, versao_maxima)
    finally:
        _remover(tmp)
    info["criado_em"] = (meta or {}).get("criado_em")
    info["versao_programa"] = (meta or {}).get("versao_programa")
    return info


def restaurar(caminho_banco, pasta, origem, senha, versao_maxima, agora=None):
    """Troca o conteúdo do banco pelo do backup, com uma cópia de segurança do banco atual antes.

    Confere tudo ANTES de mexer no banco atual. Se algo estiver errado, o banco atual não é tocado.
    """
    agora = agora or datetime.now()
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    meta, tmp = abrir_backup(origem, senha, Path(caminho_banco).parent)
    try:
        info = conferir_banco(tmp, versao_maxima)
        copia = pasta / _nome_livre(pasta, "antes-da-restauracao-" + _carimbo(agora), ".db")
        _copiar_banco(caminho_banco, copia)             # desfaz-tudo: o banco de antes fica guardado
        _copiar_banco(tmp, caminho_banco)               # troca atômica do conteúdo
    finally:
        _remover(tmp)
    info["copia_de_seguranca"] = copia.name
    info["criado_em"] = (meta or {}).get("criado_em")
    return info


# ---------------------------------------------------------------- cópias automáticas (.db sem senha)
def situacao_copias(pasta, dias, agora=None):
    """Resumo das cópias automáticas .db: quantas, quanto ocupam, quais já passaram do prazo e, destas, quais ainda
    esperam um backup criptografado mais novo para poderem ser apagadas."""
    agora = agora or datetime.now()
    itens = listar_backups(pasta)
    ultimo = max((i["quando"] for i in itens if i["criptografado"]), default=None)
    copias = [i for i in itens if i["automatica"]]
    vencidas = [i for i in copias if agora - i["quando"] > timedelta(days=dias)]
    return {"copias": copias, "quantidade": len(copias), "bytes": sum(i["tamanho"] for i in copias),
            "apagaveis": [i for i in vencidas if ultimo is not None and ultimo > i["quando"]],
            "aguardando_backup": [i for i in vencidas if ultimo is None or ultimo <= i["quando"]]}


def limpar_copias_automaticas(pasta, dias, agora=None):
    """Apaga as cópias automáticas .db com mais de `dias` dias, desde que já exista um backup criptografado MAIS NOVO
    que elas (assim os dados daquele momento continuam guardados, só que com senha). Devolve os nomes apagados."""
    apagadas = []
    for i in situacao_copias(pasta, dias, agora)["apagaveis"]:
        try:
            (Path(pasta) / i["nome"]).unlink()
            apagadas.append(i["nome"])
        except OSError:
            pass                                        # em uso ou sem permissão: tenta de novo na próxima vez
    return sorted(apagadas)


def limpar_temporarios(*pastas, agora=None):
    """Apaga restos de operações interrompidas (queda de energia no meio de um backup, por exemplo): arquivos
    temporários do programa e backups .parcial com mais de MINUTOS_RESTO minutos. Eles podem conter dados SEM senha."""
    limite = (agora or time.time()) - MINUTOS_RESTO * 60
    apagados = 0
    for pasta in pastas:
        pasta = Path(pasta)
        if not pasta.is_dir():
            continue
        for arq in pasta.iterdir():
            nome = arq.name
            resto = (nome.startswith(PREFIXO_TEMPORARIO) or nome.endswith(".parcial")
                     or (nome.startswith("tmp") and nome.endswith(".db")))       # temporários da versão 0.15 e antes
            try:
                if resto and arq.is_file() and arq.stat().st_mtime < limite:
                    arq.unlink()
                    apagados += 1
            except OSError:
                pass
    return apagados


def abrir_pasta(pasta):
    """Abre a pasta no Explorador de Arquivos do Windows. Retorna False fora do Windows ou se falhar."""
    try:
        if os.name == "nt":
            os.startfile(str(pasta))                    # noqa: S606 (programa local, caminho nosso)
            return True
    except OSError:
        pass
    return False
