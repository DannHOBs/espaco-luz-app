"""Abre o Espaço Luz em uma janela própria (sem navegador).

Ordem: confere se já está aberto -> prepara o banco -> sobe o servidor local ->
abre a janela -> quando a janela fecha, encerra tudo em ordem.
"""
import argparse
import logging
import secrets
import sys
import time
from pathlib import Path

from . import caminhos, db, icone, mensagens, registro
from .instancia import InstanciaUnica
from .servidor import Servidor, ServidorNaoIniciouError
from .versao import VERSAO

TITULO = "Espaço Luz"
log = logging.getLogger("espacoluz.janela")


def abrir_janela_webview(url):
    """Abre a janela do aplicativo (pywebview) e só volta quando ela for fechada."""
    import webview  # só é carregado aqui, para o resto do programa funcionar sem ele
    webview.create_window(TITULO, url, width=1280, height=800, min_size=(1000, 650))
    icone.definir_icone_em_segundo_plano()      # logo da clínica no canto da janela e na barra de tarefas
    webview.start(private_mode=True)


def abrir_no_navegador(url):
    """Modo de diagnóstico: usa o navegador padrão e espera Ctrl+C."""
    import webbrowser
    print("Espaço Luz aberto no navegador. Feche com Ctrl+C neste terminal.")
    try:
        webbrowser.open(url)
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass


def _argumentos(argv):
    ap = argparse.ArgumentParser(description=TITULO)
    ap.add_argument("--demo", action="store_true", help="usa dados fictícios")
    ap.add_argument("--navegador", action="store_true",
                    help="abre no navegador padrão em vez da janela (diagnóstico)")
    ap.add_argument("--autoteste", action="store_true",
                    help="confere se o programa instalado está completo (sem abrir janela; dados fictícios)")
    ap.add_argument("--saida", help="pasta onde gravar o resultado do autoteste")
    return ap.parse_args(argv)


def main(argv=None, abrir_janela=None, pasta=None):
    """Retorna 0 se tudo certo, 1 se não foi possível abrir."""
    args = _argumentos(argv)
    if args.autoteste:
        from . import autoteste
        return autoteste.main(args.saida)
    pasta = pasta or caminhos.pasta_dados(args.demo)
    if abrir_janela is None:
        abrir_janela = abrir_no_navegador if args.navegador else abrir_janela_webview

    trava = InstanciaUnica(pasta)
    if not trava.adquirir():
        mensagens.mostrar(
            TITULO, "O Espaço Luz já está aberto neste computador.\n\n"
            "Procure a janela na barra de tarefas. Se ela não aparecer, aguarde alguns "
            "segundos ou reinicie o computador.")
        return 1

    handler = registro.configurar(pasta)
    servidor = None
    try:
        log.info("Iniciando Espaço Luz %s (demonstração=%s)", VERSAO, args.demo)
        from . import create_app
        token = secrets.token_urlsafe(32)
        try:
            app = create_app(pasta_dados=pasta, demo=args.demo, token_janela=token)
        except db.BancoMaisNovoError as e:
            log.error("Banco mais novo que o programa")
            mensagens.mostrar(TITULO, str(e), erro=True)
            return 1
        except Exception:
            log.exception("Falha ao preparar o banco de dados")
            mensagens.mostrar(
                TITULO, "Não foi possível abrir o banco de dados.\n\n"
                "Seus dados NÃO foram apagados. Não tente reinstalar o programa. "
                "Chame o suporte e informe esta pasta:\n%s" % pasta, erro=True)
            return 1

        servidor = Servidor(app)
        try:
            porta = servidor.iniciar()
        except (ServidorNaoIniciouError, OSError):
            log.exception("Falha ao iniciar o servidor local")
            mensagens.mostrar(TITULO, "Não foi possível iniciar o programa. "
                              "Feche-o e tente de novo. Se continuar, chame o suporte.", erro=True)
            return 1
        app.config["HOSTS_PERMITIDOS"] = {"127.0.0.1:%d" % porta, "localhost:%d" % porta}
        log.info("Servidor (%s) na porta %d", servidor.motor, porta)

        url = "%s/__iniciar?t=%s" % (servidor.url_base, token)
        try:
            abrir_janela(url)
        except ImportError:
            log.exception("pywebview não instalado")
            mensagens.mostrar(
                TITULO, "A janela do programa não pôde ser aberta (componente ausente).\n\n"
                "Chame o suporte. Enquanto isso, é possível abrir pelo navegador com:\n"
                "desktop.py --navegador", erro=True)
            return 1
        except Exception:
            log.exception("Falha ao abrir a janela")
            mensagens.mostrar(
                TITULO, "A janela do programa não pôde ser aberta.\n\n"
                "Verifique se o Microsoft Edge WebView2 está instalado "
                "(vem com o Windows 10/11 atualizado) e tente de novo.", erro=True)
            return 1
        return 0
    except Exception:
        log.exception("Erro inesperado")
        mensagens.mostrar(
            TITULO, "Ocorreu um erro inesperado e o programa foi encerrado.\n\n"
            "Chame o suporte e informe este arquivo de registro:\n%s"
            % (Path(pasta) / "logs" / "espacoluz.log"), erro=True)
        return 1
    finally:
        if servidor is not None:
            servidor.parar()
        log.info("Espaço Luz encerrado")
        registro.encerrar(handler)
        trava.liberar()


if __name__ == "__main__":
    sys.exit(main())
