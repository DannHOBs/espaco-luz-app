"""Servidor local do aplicativo: escuta só neste computador, em uma porta livre escolhida na hora."""
import socket
import threading
import time

HOST = "127.0.0.1"


class ServidorNaoIniciouError(Exception):
    pass


class Servidor:
    def __init__(self, app, forcar_werkzeug=False):
        self.app = app
        self.forcar_werkzeug = forcar_werkzeug
        self.porta = None
        self.motor = None  # "waitress" ou "werkzeug"
        self._srv = None
        self._thread = None
        self._parar = None

    def iniciar(self, porta=0):
        """Sobe o servidor em segundo plano e devolve a porta. porta=0 escolhe uma livre."""
        waitress = None
        if not self.forcar_werkzeug:
            try:
                import waitress
            except ImportError:
                waitress = None
        if waitress is not None:
            self.motor = "waitress"
            self._srv = waitress.create_server(self.app, host=HOST, port=porta, threads=4)
            # O waitress informa a porta como texto ("8080"); aqui ela vira sempre número.
            self.porta = int(getattr(self._srv, "effective_port", None) or self._srv.socket.getsockname()[1])
            alvo, self._parar = self._srv.run, self._srv.close
        else:
            from werkzeug.serving import make_server
            self.motor = "werkzeug"
            self._srv = make_server(HOST, porta, self.app, threaded=True)
            self.porta = self._srv.server_port
            alvo, self._parar = self._srv.serve_forever, self._parar_werkzeug
        self._thread = threading.Thread(target=alvo, name="servidor-espacoluz", daemon=True)
        self._thread.start()
        self._esperar_pronto()
        return self.porta

    def _parar_werkzeug(self):
        self._srv.shutdown()
        self._srv.server_close()

    def _esperar_pronto(self, limite=10.0):
        fim = time.time() + limite
        while time.time() < fim:
            try:
                with socket.create_connection((HOST, self.porta), timeout=0.5):
                    return
            except OSError:
                time.sleep(0.05)
        raise ServidorNaoIniciouError("O servidor local não respondeu a tempo.")

    def parar(self):
        if self._parar is not None:
            try:
                self._parar()
            finally:
                self._parar = None
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    @property
    def url_base(self):
        return "http://%s:%d" % (HOST, self.porta)
