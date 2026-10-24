"""Dados FICTÍCIOS para testar o programa. Só é usado com: python run.py --demo"""
from datetime import date

from . import db, seguranca

SENHA_DEMO = "luz2026-demo"
USUARIOS_DEMO = (
    # login, nome, perfil, especialidade
    ("teste", "Administração (demo)", "administrador", None),
    ("psi", "Ana Psicóloga (demo)", "profissional", "Psicólogo"),
    ("fono", "Bruno Fono (demo)", "profissional", "Fonoaudiólogo"),
    ("recep", "Carla Recepção (demo)", "recepcao", None),
)


def popular_demo():
    if db.contar_usuarios() == 0:
        hash_demo = seguranca.criar_hash(SENHA_DEMO)
        especialidades = {e["nome"]: e["id"] for e in db.listar_especialidades()}
        for login, nome, perfil, esp in USUARIOS_DEMO:
            db.criar_usuario(login, nome, hash_demo, perfil, especialidades.get(esp))
    if db.contar_pacientes() == 0:
        db.inserir_paciente("Lucas Almeida", 6, "ABA")
        db.inserir_paciente("Helena Costa", 9, "Avaliação")
        psi, fono = db.obter_usuario("psi"), db.obter_usuario("fono")
        hoje = date.today().isoformat()
        db.criar_relatorio(1, None, hoje, "Avaliação", "[Psicologia – restrito] Observação fictícia.",
                           "Com ajuda parcial", "", psi["id"], psi["especialidade_id"])
        db.criar_relatorio(1, None, hoje, "ABA", "[Fonoaudiologia] Pedidos com apoio visual (fictício).",
                           "Com ajuda parcial", "", fono["id"], fono["especialidade_id"])
