"""Registro técnico em arquivo (pasta de dados > logs). Nunca grava dados de pacientes."""
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path


def configurar(pasta):
    """Liga o registro em arquivo e devolve o handler (para ser fechado ao encerrar)."""
    pasta_logs = Path(pasta) / "logs"
    pasta_logs.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(pasta_logs / "espacoluz.log", maxBytes=1_000_000,
                                  backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    raiz = logging.getLogger()
    raiz.addHandler(handler)
    # O servidor registraria cada endereço acessado, inclusive o da entrada da janela
    # (que carrega um código temporário) e os números das fichas. Só avisos e erros.
    for nome in ("werkzeug", "waitress", "waitress.queue"):
        logging.getLogger(nome).setLevel(logging.WARNING)
    if raiz.level == logging.NOTSET or raiz.level > logging.INFO:
        raiz.setLevel(logging.INFO)
    return handler


def encerrar(handler):
    logging.getLogger().removeHandler(handler)
    handler.close()
