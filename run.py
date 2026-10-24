"""Ponto de entrada do Espaço Luz (passo 1: roda no navegador, só neste computador).

Uso:
    python run.py --demo            abre com dados FICTÍCIOS (usuário: teste / senha: luz2026-demo; também psi, fono e recep)
    python run.py --criar-admin     cria o primeiro usuário administrador
    python run.py                   abre com os dados reais
"""
import argparse
import getpass
import re
import sys

from app import create_app, db, seguranca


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


def main():
    ap = argparse.ArgumentParser(description="Espaço Luz")
    ap.add_argument("--demo", action="store_true", help="usa dados fictícios")
    ap.add_argument("--criar-admin", action="store_true", help="cria o primeiro administrador")
    ap.add_argument("--porta", type=int, default=8787)
    args = ap.parse_args()

    app = create_app(demo=args.demo)
    if args.criar_admin:
        return criar_admin(app)

    print("Dados gravados em:", app.config["PASTA_DADOS"])
    print("Abra no navegador: http://127.0.0.1:%d   (Ctrl+C para encerrar)" % args.porta)
    # Servidor de desenvolvimento, só aceita conexões deste computador.
    # No passo 3 ele será trocado por um servidor próprio dentro da janela do app.
    app.run(host="127.0.0.1", port=args.porta, debug=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
