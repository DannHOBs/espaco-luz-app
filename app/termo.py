"""Termos para imprimir e o responsável assinar: o de consentimento (LGPD) e os do banco de termos.

O texto abaixo é um MODELO inicial. O administrador pode editá-lo em Administração > Termos
(cada alteração gera uma nova versão, e cada paciente guarda a versão que o responsável assinou).
Antes de usar na clínica, o texto deve ser revisado por quem entende de proteção de dados e da área de saúde.

Os outros termos (responsabilidades, uso de imagem, avaliação...) ficam no banco de dados, também com versões.
Todos usam as mesmas marcações entre colchetes, trocadas pelos dados do cadastro na hora de imprimir.
"""
import io
import re
import zipfile
from xml.etree import ElementTree

from .cadastro import formatar_cep, formatar_cpf

VERSAO_INICIAL = 1
LIMITE_TEXTO = 8000
LIMITE_TEXTO_MODELO = 20000                 # termos importados do Word costumam ser mais longos
TAMANHO_NOME_MODELO = (3, 80)
NOME_DA_CLINICA = "Espaço Luz – Neuropsicologia e Autismo"

# Marcações que o administrador pode usar no texto: (marcação, o que entra no lugar).
# O CID nunca entra em termo nenhum (é diagnóstico e não faz parte de autorização).
MARCADORES = (
    ("[PACIENTE]", "Nome do paciente"),
    ("[NASCIMENTO]", "Data de nascimento do paciente"),
    ("[CPF_PACIENTE]", "CPF do paciente"),
    ("[ENDERECO]", "Endereço do paciente"),
    ("[RESPONSAVEL]", "Nome do responsável 1"),
    ("[PARENTESCO]", "Parentesco do responsável 1"),
    ("[CPF_RESPONSAVEL]", "CPF do responsável 1"),
    ("[RESPONSAVEL_2]", "Nome do responsável 2"),
    ("[PARENTESCO_2]", "Parentesco do responsável 2"),
    ("[CPF_RESPONSAVEL_2]", "CPF do responsável 2"),
    ("[CLINICA]", "Nome da clínica"),
    ("[CLINICA_DOCUMENTO]", "CNPJ ou CPF da clínica"),
    ("[CLINICA_ENDERECO]", "Endereço da clínica"),
    ("[ENCARREGADO]", "Responsável pela proteção de dados"),
    ("[CONTATO_ENCARREGADO]", "Contato do responsável pela proteção de dados"),
    ("[DATA]", "Data de hoje"),
)
# Dados da clínica: quem completa é o administrador (Administração > Termos > Dados da clínica).
MARCADORES_DA_CLINICA = ("[CLINICA_DOCUMENTO]", "[CLINICA_ENDERECO]", "[ENCARREGADO]", "[CONTATO_ENCARREGADO]")
_LINHA = "______________________________"
_BRANCOS = {"[NASCIMENTO]": "__/__/____", "[CPF_PACIENTE]": "______________", "[CPF_RESPONSAVEL]": "______________",
            "[CPF_RESPONSAVEL_2]": "______________", "[PARENTESCO]": "__________", "[PARENTESCO_2]": "__________"}

# Trechos entre colchetes são trocados pelos dados do paciente na hora de imprimir.
TEXTO_PADRAO = """TERMO DE CONSENTIMENTO PARA TRATAMENTO DE DADOS PESSOAIS

Eu, [RESPONSAVEL], responsável legal por [PACIENTE], nascido(a) em [NASCIMENTO], autorizo o [CLINICA] a tratar os dados pessoais e os dados de saúde do(a) paciente, nos termos abaixo.

1. Para que usamos os dados. Para realizar o atendimento (avaliação, reabilitação e acompanhamento), organizar a agenda, registrar a evolução e os relatórios, entrar em contato com a família e fazer a cobrança dos atendimentos particulares ou de convênio.

2. Quais dados são tratados. Dados de identificação e contato do(a) paciente e dos responsáveis, endereço, escola, diagnóstico (CID) e informações clínicas produzidas durante o atendimento. Os dados de saúde de crianças e adolescentes são dados sensíveis e recebem cuidado reforçado.

3. Quem pode ver. Somente profissionais e funcionários da clínica, e cada um apenas na medida do que precisa para a sua função. Os dados não são vendidos nem usados para propaganda. Só serão compartilhados com outras pessoas ou instituições (escola, convênio, outros profissionais de saúde) com a sua autorização ou quando a lei exigir.

4. Como protegemos. O acesso ao sistema exige usuário e senha, cada perfil vê apenas o que lhe cabe, as ações importantes ficam registradas e as cópias de segurança são criptografadas.

5. Por quanto tempo guardamos. Pelo tempo exigido pela legislação e pelas normas dos conselhos profissionais para registros de saúde, e depois disso os dados são eliminados ou anonimizados.

6. Seus direitos. Você pode, a qualquer momento, pedir a confirmação de que tratamos os dados, o acesso a eles, a correção de dados incorretos, informações sobre o compartilhamento e a revogação deste consentimento. A revogação não afeta o que já foi tratado antes dela, e alguns registros precisam ser mantidos por obrigação legal. Para exercer seus direitos, procure a recepção da clínica.

7. Contato para assuntos de proteção de dados. Responsável: [ENCARREGADO]. Contato: [CONTATO_ENCARREGADO].

Declaro que li e entendi este termo e que concordo com o tratamento dos dados nas condições descritas."""


LIMITE_DADO_DA_CLINICA = 120


def dados_da_clinica(obter_config):
    """Nome da clínica e contato de proteção de dados, cadastrados uma vez pelo administrador.
    `obter_config(chave, padrao)` lê da tabela de configurações."""
    def ler(chave, padrao=""):
        return (obter_config(chave, padrao) or "").strip()
    return {"nome": ler("clinica_nome", NOME_DA_CLINICA) or NOME_DA_CLINICA,
            "encarregado": ler("dpo_nome"), "contato": ler("dpo_contato"),
            "documento": ler("clinica_documento"), "endereco": ler("clinica_endereco")}


def contato_completo(clinica):
    return bool(clinica and clinica.get("encarregado") and clinica.get("contato"))


def endereco_do_paciente(p):
    """Endereço numa linha só ("Rua X, 10 - apto 2, Bairro, Cidade/UF, CEP 00000-000"), ou "" se não houver."""
    if not (p.get("logradouro") or p.get("cidade")):
        return ""
    rua = ", ".join(x for x in (p.get("logradouro"), p.get("numero")) if x)
    if p.get("complemento"):
        rua += " - " + p["complemento"]
    cidade = "/".join(x for x in (p.get("cidade"), p.get("uf")) if x)
    partes = [rua, p.get("bairro"), cidade, ("CEP " + formatar_cep(p["cep"])) if p.get("cep") else ""]
    return ", ".join(x for x in partes if x)


def _valores(paciente, responsaveis, hoje, clinica):
    """{marcação: valor}. None quando o cadastro não tem o dado (na impressão vira linha em branco)."""
    clinica = clinica or {"nome": NOME_DA_CLINICA}
    r1 = responsaveis[0] if responsaveis else {}
    r2 = responsaveis[1] if len(responsaveis) > 1 else {}
    nasc = paciente.get("data_nascimento")

    def cpf(d):
        return formatar_cpf(d) if d else None
    return {
        "[PACIENTE]": paciente["nome"],
        "[NASCIMENTO]": "%s/%s/%s" % (nasc[8:10], nasc[5:7], nasc[0:4]) if nasc else None,
        "[CPF_PACIENTE]": cpf(paciente.get("cpf")),
        "[ENDERECO]": endereco_do_paciente(paciente) or None,
        "[RESPONSAVEL]": r1.get("nome") or None, "[PARENTESCO]": r1.get("parentesco") or None,
        "[CPF_RESPONSAVEL]": cpf(r1.get("cpf")),
        "[RESPONSAVEL_2]": r2.get("nome") or None, "[PARENTESCO_2]": r2.get("parentesco") or None,
        "[CPF_RESPONSAVEL_2]": cpf(r2.get("cpf")),
        "[CLINICA]": clinica.get("nome") or NOME_DA_CLINICA,
        "[CLINICA_DOCUMENTO]": clinica.get("documento") or None,
        "[CLINICA_ENDERECO]": clinica.get("endereco") or None,
        "[ENCARREGADO]": clinica.get("encarregado") or None,
        "[CONTATO_ENCARREGADO]": clinica.get("contato") or None,
        "[DATA]": hoje.strftime("%d/%m/%Y"),
    }


def dados_faltando(texto, paciente, responsaveis, hoje, clinica=None):
    """O que o texto pede e o cadastro (ou os dados da clínica) não tem: [(marcação, descrição)], na ordem da lista."""
    valores = _valores(paciente, responsaveis, hoje, clinica)
    return [(m, desc) for m, desc in MARCADORES if m in texto and valores[m] is None]


def montar_termo(texto, paciente, responsaveis, hoje, clinica=None):
    """Devolve (parágrafos, assinantes) prontos para a tela de impressão.

    Os parágrafos são texto puro (o HTML é escapado na tela, então nada do que foi digitado vira código).
    """
    for chave, valor in _valores(paciente, responsaveis, hoje, clinica).items():
        texto = texto.replace(chave, valor if valor is not None else _BRANCOS.get(chave, _LINHA))
    paragrafos = [p.strip() for p in texto.replace("\r\n", "\n").split("\n\n") if p.strip()]
    assinantes = [{"nome": r["nome"], "cpf": formatar_cpf(r["cpf"]) if r.get("cpf") else None,
                   "parentesco": r.get("parentesco")} for r in responsaveis] or [
        {"nome": None, "cpf": None, "parentesco": None}]
    return paragrafos, assinantes


# ---------- Importar o texto de um documento do Word (.docx) ----------
# Só o TEXTO é aproveitado (parágrafo por parágrafo); o arquivo não é guardado em lugar nenhum.
# Negrito, tabelas, imagens, cabeçalho e rodapé do Word não vêm: o administrador confere e ajusta antes de salvar.
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_LIMITE_DOCUMENTO_XML = 20 * 1024 * 1024


def _texto_do_paragrafo(p):
    """Texto de um parágrafo, sem descer nos parágrafos de dentro dele (caixas de texto do Word são lidas à parte,
    senão o texto delas sairia repetido)."""
    partes = []

    def andar(el):
        for filho in el:
            if filho.tag == _W + "p":
                continue
            if filho.tag == _W + "t" and filho.text:
                partes.append(filho.text)
            elif filho.tag in (_W + "tab", _W + "br", _W + "cr"):
                partes.append(" ")
            andar(filho)
    andar(p)
    return "".join(partes)


def extrair_texto_docx(dados):
    """(texto, erro). Os parágrafos saem separados por uma linha em branco, como o editor do termo espera."""
    erro_formato = "Não foi possível ler este arquivo. Envie um documento do Word salvo como .docx."
    try:
        with zipfile.ZipFile(io.BytesIO(dados)) as z:
            info = z.getinfo("word/document.xml")
            if info.file_size > _LIMITE_DOCUMENTO_XML:
                return None, "O documento é grande demais para ser importado."
            xml = z.read(info)
    except (zipfile.BadZipFile, KeyError, ValueError, RuntimeError, OSError):
        return None, erro_formato
    if b"<!DOCTYPE" in xml or b"<!ENTITY" in xml:        # um .docx de verdade nunca tem isso
        return None, erro_formato
    try:
        raiz = ElementTree.fromstring(xml)
    except ElementTree.ParseError:
        return None, erro_formato
    paragrafos = []
    for p in raiz.iter(_W + "p"):
        linha = re.sub(r"\s+", " ", _texto_do_paragrafo(p)).strip()
        if linha:
            paragrafos.append(linha)
    if not paragrafos:
        return None, "O documento não tem texto para importar."
    texto = "\n\n".join(paragrafos)
    if len(texto) > LIMITE_TEXTO_MODELO:
        return None, "O texto do documento passa de %d caracteres. Divida em termos menores." % LIMITE_TEXTO_MODELO
    return texto, None
