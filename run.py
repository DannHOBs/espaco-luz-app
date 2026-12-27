"""Ferramenta de desenvolvimento do Espaço Luz (no dia a dia, use o programa instalado ou iniciar.bat).

Uso:
    python run.py --demo            abre no navegador com dados FICTÍCIOS (usuário: teste / senha: luz2026-demo;
                                    também psi, fono e recep)
    python run.py --criar-admin     cria o primeiro usuário administrador

Os dados reais NÃO abrem por aqui: use o programa (iniciar.bat) ou, para diagnóstico, desktop.py --navegador.
Mesmo com dados fictícios, o servidor tem as mesmas proteções da janela: só aceita o endereço 127.0.0.1/localhost
(contra "DNS rebinding"), exige o código de acesso do link mostrado no terminal e não deixa abrir duas cópias.
"""
import argparse
import getpass
import re
import secrets
import sys

from app import caminhos, create_app, db, seguranca
from app.instancia import InstanciaUnica

AVISO_DADOS_REAIS = ("Por segurança, o run.py só abre os dados FICTÍCIOS (python run.py --demo).\n"
                     "Para os dados reais, use o programa (iniciar.bat) ou, para diagnóstico: desktop.py --navegador")


def criar_admin(app):
    with app.app_context():
        login = input("Login do administrador (letras minúsculas, sem espaços): ").strip().lower()
        if not re.fullmatch(r"[a-z0-9._-]{3,40}", login):
            print("Login inválido (3 a 40 caracteres: letras minúsculas, números, ponto, hífen ou sublinhado).")
            return 1
        nome = input("Nome completo: ").strip()[:80] or login
        if db.obter_usuario(login):
            print("Esse usuário já existe.")
            return 1
        senha = getpass.getpass("Senha (mínimo 10 caracteres): ")
        erro = seguranca.validar_senha_nova(senha)
        if erro:
            print(erro)
            return 1
        if senha != getpass.getpass("Repita a senha: "):
            print("As senhas são diferentes. Nada foi criado.")
            return 1
        db.criar_usuario(login, nome, seguranca.criar_hash(senha), "administrador")
        print("Usuário criado.")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Espaço Luz (desenvolvimento)")
    ap.add_argument("--demo", action="store_true", help="usa dados fictícios")
    ap.add_argument("--criar-admin", action="store_true", help="cria o primeiro administrador")
    ap.add_argument("--porta", type=int, default=8787)
    args = ap.parse_args(argv)

    if args.criar_admin:
        return criar_admin(create_app(demo=args.demo))
    if not args.demo:
        print(AVISO_DADOS_REAIS)
        return 1

    trava = InstanciaUnica(caminhos.pasta_dados(True))
    if not trava.adquirir():
        print("O Espaço Luz de demonstração já está aberto neste computador. Feche-o antes.")
        return 1
    try:
        token = secrets.token_urlsafe(32)
        app = create_app(demo=True, token_janela=token)
        app.config["HOSTS_PERMITIDOS"] = {"127.0.0.1:%d" % args.porta, "localhost:%d" % args.porta}
        print("Dados FICTÍCIOS em:", app.config["PASTA_DADOS"])
        print("Abra no navegador (o link já leva o código de acesso; Ctrl+C para encerrar):")
        print("  http://127.0.0.1:%d/__iniciar?t=%s" % (args.porta, token))
        # Servidor de desenvolvimento, só aceita conexões deste computador.
        app.run(host="127.0.0.1", port=args.porta, debug=False)
    finally:
        trava.liberar()
    return 0


if __name__ == "__main__":
    sys.exit(main())
