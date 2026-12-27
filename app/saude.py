"""Saúde do sistema: um resumo para o administrador do que precisa de atenção (versão, banco, disco, backups).

Nada aqui mostra dados de pacientes: só tamanhos, datas e contagens.
Cada item é {"titulo", "valor", "situacao" ("ok", "aviso" ou "problema"), "dica"}.
"""
import platform
import sys
from datetime import datetime
from pathlib import Path

from . import backup

DIAS_BACKUP_OK = 7              # o mesmo lembrete do painel do início
DIAS_BACKUP_PROBLEMA = 30
DIAS_VERIFICACAO = 30           # recomendamos abrir (verificar) um backup pelo menos uma vez por mês
FRACAO_AVISO_TAMANHO = 0.75
FOLGA_AVISO_DISCO = 2 * 1024 ** 3

ROTULOS = {"ok": "Tudo certo", "aviso": "Atenção", "problema": "Resolver"}


def tamanho_legivel(n):
    if n is None:
        return "não foi possível saber"
    for unidade, base in (("GB", 1024 ** 3), ("MB", 1024 ** 2), ("KB", 1024)):
        if n >= base:
            return ("%.1f %s" % (n / base, unidade)).replace(".", ",")
    return "%d bytes" % n


def _quando(dt):
    return dt.strftime("%d/%m/%Y às %H:%M")


def _item(titulo, valor, situacao="ok", dica=None):
    return {"titulo": titulo, "valor": valor, "situacao": situacao, "rotulo": ROTULOS[situacao], "dica": dica}


def item_versao(versao_programa, esquema_banco, esquema_esperado):
    if esquema_banco != esquema_esperado:
        return _item("Versão", "Programa %s, banco na versão %d (esperada %d)" % (versao_programa, esquema_banco,
                                                                                esquema_esperado),
                     "problema", "Feche e abra o programa de novo. Se continuar, fale com o suporte.")
    return _item("Versão", "Programa %s, banco na versão %d" % (versao_programa, esquema_banco))


def item_tamanho_banco(tamanho, tamanho_documentos):
    limite = backup.LIMITE_BANCO
    valor = "%s (dos quais %s são relatórios enviados como arquivo)" % (
        tamanho_legivel(tamanho), tamanho_legivel(tamanho_documentos))
    if tamanho > limite:
        return _item("Tamanho do banco de dados", valor, "problema",
                     "O banco passou de %s, o maior tamanho que o backup consegue guardar. Fale com o suporte."
                     % tamanho_legivel(limite))
    if tamanho > limite * FRACAO_AVISO_TAMANHO:
        return _item("Tamanho do banco de dados", valor, "aviso",
                     "Está chegando perto de %s, o maior tamanho que o backup consegue guardar. Avise o suporte."
                     % tamanho_legivel(limite))
    return _item("Tamanho do banco de dados", valor)


def item_disco(livre, necessario):
    if livre is None:
        return _item("Espaço livre no disco", "não foi possível saber", "aviso",
                     "Confira no Explorador de Arquivos se o disco tem espaço livre.")
    valor = "%s livres (um backup precisa de cerca de %s)" % (tamanho_legivel(livre), tamanho_legivel(necessario))
    if livre < necessario:
        return _item("Espaço livre no disco", valor, "problema",
                     "Não há espaço para fazer um backup. Libere espaço no disco (apague arquivos que não usa).")
    if livre < necessario + FOLGA_AVISO_DISCO:
        return _item("Espaço livre no disco", valor, "aviso", "O disco está quase cheio. Libere espaço em breve.")
    return _item("Espaço livre no disco", valor)


def item_ultimo_backup(ultimo, agora):
    if ultimo is None:
        return _item("Último backup criptografado", "nenhum", "problema",
                     "Faça um backup agora em Administração > Backup e guarde uma cópia fora deste computador.")
    dias = (agora - ultimo).days
    valor = "%s (há %d dia%s)" % (_quando(ultimo), dias, "" if dias == 1 else "s")
    if dias > DIAS_BACKUP_PROBLEMA:
        return _item("Último backup criptografado", valor, "problema", "Faça um backup novo hoje.")
    if dias >= DIAS_BACKUP_OK:
        return _item("Último backup criptografado", valor, "aviso", "Recomendamos um backup por semana.")
    return _item("Último backup criptografado", valor)


def item_ultima_verificacao(ultima, agora):
    dica = ("Em Administração > Backup, clique em \"Verificar\" num backup recente: assim você confirma que ele abre "
            "e que a senha guardada está certa.")
    if ultima is None:
        return _item("Última verificação de um backup", "nenhuma", "aviso", dica)
    dias = (agora - ultima).days
    valor = "%s (há %d dia%s)" % (_quando(ultima), dias, "" if dias == 1 else "s")
    if dias > DIAS_VERIFICACAO:
        return _item("Última verificação de um backup", valor, "aviso", dica)
    return _item("Última verificação de um backup", valor)


def item_copias(situacao, dias):
    n = situacao["quantidade"]
    if n == 0:
        return _item("Cópias automáticas sem senha", "nenhuma")
    valor = "%d cópia%s, %s" % (n, "" if n == 1 else "s", tamanho_legivel(situacao["bytes"]))
    esperando = len(situacao["aguardando_backup"])
    if esperando:
        return _item("Cópias automáticas sem senha", valor, "aviso",
                     "%d já passa%s de %d dias, mas só é apagada depois de um backup criptografado mais novo. "
                     "Faça um backup." % (esperando, "m" if esperando > 1 else "", dias))
    return _item("Cópias automáticas sem senha", valor, "ok",
                 "São apagadas sozinhas depois de %d dias, quando já existe um backup criptografado mais novo." % dias)


def item_integridade(resultado_banco, resultado_registro):
    """Resultado da conferência feita na hora (botão). None quando ainda não foi pedida."""
    if resultado_banco is None:
        return None
    if resultado_banco != "ok":
        return _item("Integridade do banco de dados", "com problemas", "problema",
                     "Não use o sistema até falar com o suporte. Não apague nada da pasta de backups.")
    if not resultado_registro["ok"]:
        return _item("Integridade do banco de dados", "banco íntegro, mas o registro de acessos foi alterado "
                     "(evento %s)" % resultado_registro["falha_em"], "problema",
                     "Alguém mexeu no arquivo do banco por fora do programa. Veja Administração > Acessos e fale com o "
                     "suporte.")
    return _item("Integridade do banco de dados", "banco íntegro e registro de acessos sem alterações")


def informacoes(pasta_dados, pasta_backups):
    """Dados técnicos para passar ao suporte (sem nada de pacientes)."""
    return [("Pasta dos dados", str(pasta_dados)), ("Pasta dos backups", str(pasta_backups)),
            ("Windows", platform.platform(terse=True)), ("Python", sys.version.split()[0])]


def resumo(itens):
    """(situação geral, quantos itens precisam ser resolvidos, quantos pedem atenção)."""
    situacoes = [i["situacao"] for i in itens if i]
    problemas, avisos = situacoes.count("problema"), situacoes.count("aviso")
    geral = "problema" if problemas else "aviso" if avisos else "ok"
    return geral, problemas, avisos


def frase_do_resumo(problemas, avisos):
    partes = []
    if problemas:
        partes.append("%d ponto%s precisa%s ser resolvido%s" % (
            (problemas,) + (("", "", "") if problemas == 1 else ("s", "m", "s"))))
    if avisos:
        partes.append("%d ponto%s pede%s atenção" % ((avisos,) + (("", "") if avisos == 1 else ("s", "m"))))
    return " e ".join(partes) + "." if partes else "Tudo certo."


def montar(*, versao_programa, esquema_banco, esquema_esperado, caminho_banco, tamanho_documentos, pasta_backups,
           dias_copias, ultima_verificacao, agora=None, resultado_banco=None, resultado_registro=None):
    agora = agora or datetime.now()
    try:
        tamanho = Path(caminho_banco).stat().st_size
    except OSError:
        tamanho = 0
    itens = [
        item_versao(versao_programa, esquema_banco, esquema_esperado),
        item_ultimo_backup(backup.ultimo_backup(pasta_backups), agora),
        item_ultima_verificacao(ultima_verificacao, agora),
        item_disco(backup.espaco_livre(pasta_backups if Path(pasta_backups).is_dir() else Path(caminho_banco).parent),
                   backup.espaco_necessario(caminho_banco)),
        item_tamanho_banco(tamanho, tamanho_documentos),
        item_copias(backup.situacao_copias(pasta_backups, dias_copias, agora), dias_copias),
        item_integridade(resultado_banco, resultado_registro),
    ]
    return [i for i in itens if i]
