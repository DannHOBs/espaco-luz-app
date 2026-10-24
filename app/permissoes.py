"""Quem pode fazer o quê. Todas as regras de permissão ficam neste arquivo."""

PERFIS = {
    "administrador": "Administrador",
    "profissional": "Profissional",
    "recepcao": "Recepção",
}


def eh_admin(usuario):
    return usuario["perfil"] == "administrador"


def pode_ver_conteudo_clinico(usuario):
    """Recepção nunca vê o conteúdo clínico dos relatórios."""
    return usuario["perfil"] in ("administrador", "profissional")


def pode_registrar_relatorio(usuario):
    """Só profissional com especialidade definida escreve relatórios."""
    return usuario["perfil"] == "profissional" and usuario["especialidade_id"] is not None


def pode_ler_relatorio(usuario, relatorio, regras):
    """Aplica a trava de relatórios configurada pelo administrador.

    - Recepção: nunca.
    - Autor do relatório: sempre.
    - Relatório sem regra de restrição para a especialidade do autor: profissionais e admin.
    - Relatório restrito: só profissionais da mesma especialidade, das especialidades
      liberadas pelo administrador e, se a regra permitir, o administrador.
    - Relatório antigo, sem autor/especialidade registrados: profissionais e admin.
    """
    if not pode_ver_conteudo_clinico(usuario):
        return False
    if relatorio.get("autor_id") is not None and relatorio["autor_id"] == usuario["id"]:
        return True
    esp_autor = relatorio.get("autor_especialidade_id")
    if esp_autor is None:
        return True
    regra = regras.get(esp_autor)
    if not regra or not regra["restrito"]:
        return True
    if eh_admin(usuario):
        return regra["admin_le"]
    esp_leitor = usuario["especialidade_id"]
    return esp_leitor is not None and (esp_leitor == esp_autor or esp_leitor in regra["leitores"])
