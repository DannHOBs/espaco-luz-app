"""Espaço Luz Desktop – aplicativo local de gestão clínica."""
import os
from datetime import timedelta
from pathlib import Path

from flask import Flask
from werkzeug.exceptions import HTTPException

from . import caminhos, db, seguranca


def carregar_chave(pasta):
    """Lê a chave secreta da sessão. Na primeira vez, cria uma chave aleatória
    e guarda na pasta de dados (nunca no código, nunca no GitHub)."""
    arquivo = Path(pasta) / "chave_sessao.key"
    if arquivo.exists():
        chave = arquivo.read_text(encoding="utf-8").strip()
        if len(chave) >= 32:
            return chave
    chave = os.urandom(32).hex()
    arquivo.write_text(chave, encoding="utf-8")
    try:
        os.chmod(arquivo, 0o600)
    except OSError:
        pass
    return chave


def create_app(pasta_dados=None, demo=False):
    app = Flask(__name__)
    pasta = Path(pasta_dados) if pasta_dados else caminhos.pasta_dados(demo)
    pasta.mkdir(parents=True, exist_ok=True)

    app.config.update(
        DB_CAMINHO=str(pasta / "espacoluz.db"),
        PASTA_DADOS=str(pasta),
        SECRET_KEY=carregar_chave(pasta),
        DEMO=demo,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        # Em http://127.0.0.1 o cookie "Secure" não funcionaria; o servidor só
        # aceita conexões deste próprio computador.
        SESSION_COOKIE_SECURE=False,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        MAX_CONTENT_LENGTH=1024 * 1024,
    )

    db.preparar_banco(app.config["DB_CAMINHO"])
    db.init_app(app)
    seguranca.init_app(app)

    from .rotas import bp
    from .rotas_admin import bp as bp_admin
    app.register_blueprint(bp)
    app.register_blueprint(bp_admin)

    @app.errorhandler(Exception)
    def erro(e):
        if isinstance(e, HTTPException):
            return e
        app.logger.exception("Erro inesperado")  # só no registro técnico, nunca na tela
        return "Ocorreu um erro. Tente novamente em instantes.", 500

    if demo:
        from .demo import popular_demo
        with app.app_context():
            popular_demo()
    return app
