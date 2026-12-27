"""Espaço Luz Desktop – aplicativo local de gestão clínica."""
import os
from datetime import timedelta
from pathlib import Path

from flask import Flask, request
from werkzeug.exceptions import HTTPException

from . import backup, caminhos, db, seguranca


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


def create_app(pasta_dados=None, demo=False, token_janela=None):
    app = Flask(__name__)
    pasta = Path(pasta_dados) if pasta_dados else caminhos.pasta_dados(demo)
    pasta.mkdir(parents=True, exist_ok=True)

    app.config.update(
        DB_CAMINHO=str(pasta / "espacoluz.db"),
        PASTA_DADOS=str(pasta),
        PASTA_BACKUPS=str(pasta / "backups"),
        SECRET_KEY=carregar_chave(pasta),
        DEMO=demo,
        TOKEN_JANELA=token_janela,
        HOSTS_PERMITIDOS=None,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        # Em http://127.0.0.1 o cookie "Secure" não funcionaria; o servidor só
        # aceita conexões deste próprio computador.
        SESSION_COOKIE_SECURE=False,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        # Teto geral. Só a importação de backup chega perto dele; os outros pedidos têm limites menores (seguranca.py).
        MAX_CONTENT_LENGTH=seguranca.LIMITE_PEDIDO_BACKUP,
    )

    db.preparar_banco(app.config["DB_CAMINHO"])
    db.init_app(app)
    seguranca.init_app(app)

    from .rotas import bp
    from .rotas_admin import bp as bp_admin
    from .rotas_documentos import bp as bp_documentos
    from .rotas_espera import bp as bp_espera
    from .rotas_fechamento import bp as bp_fechamento
    from .rotas_financeiro import bp as bp_financeiro, init_filtros
    from .rotas_registros import bp as bp_registros
    from .rotas_rh import bp as bp_rh
    app.register_blueprint(bp)
    app.register_blueprint(bp_admin)
    app.register_blueprint(bp_financeiro)
    app.register_blueprint(bp_documentos)
    app.register_blueprint(bp_registros)
    app.register_blueprint(bp_rh)
    app.register_blueprint(bp_fechamento)
    app.register_blueprint(bp_espera)
    init_filtros(app)

    @app.errorhandler(413)
    def grande_demais(e):
        if request.endpoint == "admin.backup_importar":
            return ("O arquivo é maior que o maior backup possível (%d GB). Volte e confira o arquivo escolhido."
                    % (backup.LIMITE_BANCO // 1024 ** 3)), 413
        return "O arquivo ou o pedido é grande demais. Volte e escolha um arquivo menor (até 15 MB).", 413

    @app.errorhandler(Exception)
    def erro(e):
        if isinstance(e, HTTPException):
            return e
        app.logger.exception("Erro inesperado")  # só no registro técnico, nunca na tela
        return "Ocorreu um erro. Tente novamente em instantes.", 500

    # Ao abrir: apaga restos de operações interrompidas e as cópias automáticas .db que já passaram do prazo
    # (só as que já têm um backup criptografado mais novo). Nunca impede o programa de abrir.
    from .rotas_admin import manutencao_dos_backups
    with app.app_context():
        try:
            manutencao_dos_backups("sistema")
        except Exception:
            app.logger.exception("Falha na manutenção da pasta de backups")

    if demo:
        from .demo import (popular_agenda_demo, popular_demo, popular_disponibilidade_demo, popular_fechamento_demo,
                           popular_registros_demo, popular_rh_demo)
        with app.app_context():
            popular_demo()
            popular_agenda_demo()
            popular_disponibilidade_demo()
            popular_registros_demo()
            popular_rh_demo()
            popular_fechamento_demo()
    return app
