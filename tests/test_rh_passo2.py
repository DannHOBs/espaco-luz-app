"""RH, passo 2: tela de cadastro de colaboradores. Somente dados fictícios.

Só o administrador vê o menu e as telas; recepção e profissionais recebem "acesso negado". O registro de acessos
guarda quem abriu/alterou qual ficha e os NOMES dos campos, nunca o CPF ou o RG."""
import unittest
from datetime import date, timedelta

from app import db, rh
from tests.test_app import BaseTeste

CPF_A = "111.444.777-35"       # CPFs de exemplo, válidos no cálculo, usados em documentação
CPF_B = "123.456.789-09"
RG_FICTICIO = "RG-SECRETO-998877"


def formulario(**extra):
    d = {"nome": "Beatriz Ficticia", "cpf": CPF_A, "profissao": "Psicólogo(a)", "rg": RG_FICTICIO,
         "conselho_sigla": "CRP", "conselho_numero": "06/00000", "conselho_uf": "SP", "admissao": "2025-02-01",
         "telefone": "(12) 91234-5678", "email": "beatriz@exemplo.invalid"}
    d.update(extra)
    return d


class TesteLeituraDoFormulario(unittest.TestCase):
    def test_formulario_valido(self):
        dados, erros = rh.ler_formulario(formulario())
        self.assertEqual(erros, [])
        self.assertEqual(dados["cpf"], "11144477735")
        self.assertEqual(dados["telefone"], "12912345678")
        self.assertTrue(dados["ativo"])
        self.assertIsNone(dados["desligamento"])

    def test_obrigatorios_e_cpf_invalido(self):
        erros = rh.ler_formulario({})[1]
        self.assertIn("Informe o nome completo.", erros)
        self.assertIn("Informe o CPF.", erros)
        self.assertIn("Informe a profissão.", erros)
        self.assertTrue(rh.ler_formulario(formulario(cpf="111.444.777-00"))[1])

    def test_conselho_exige_numero_e_uf(self):
        self.assertTrue(rh.ler_formulario(formulario(conselho_numero=""))[1])
        self.assertTrue(rh.ler_formulario(formulario(conselho_uf=""))[1])
        self.assertTrue(rh.ler_formulario(formulario(conselho_sigla="XYZ"))[1])
        dados, erros = rh.ler_formulario(formulario(conselho_sigla="", conselho_numero="123", conselho_uf="SP"))
        self.assertEqual(erros, [])
        self.assertIsNone(dados["conselho_numero"])         # sem conselho não guarda número solto

    def test_datas(self):
        amanha = (date.today() + timedelta(days=1)).isoformat()
        self.assertTrue(rh.ler_formulario(formulario(nascimento=amanha))[1])
        self.assertEqual(rh.ler_formulario(formulario(admissao=amanha))[1], [])     # admissão marcada pode ser futura
        erros = rh.ler_formulario(formulario(admissao="2025-02-01", desligamento="2024-01-01"), editando=True)[1]
        self.assertIn("A data de desligamento não pode ser antes da admissão.", erros)

    def test_reativar_apaga_a_data_de_desligamento(self):
        dados = rh.ler_formulario(formulario(ativo="1", desligamento="2025-06-01"), editando=True)[0]
        self.assertIsNone(dados["desligamento"])

    def test_campos_alterados_nao_levam_valores(self):
        antes = {"nome": "A", "cpf": "1", "rg": None, "ativo": 1}
        depois = {"nome": "A", "cpf": "2", "rg": "", "ativo": True}
        self.assertEqual(rh.campos_alterados(antes, depois), ["CPF"])


class TesteTelasDoRH(BaseTeste):
    def setUp(self):
        super().setUp()
        self.admin = self.logar("admin")

    def eventos(self, evento):
        with self.app.app_context():
            return [dict(r) for r in db.conexao().execute(
                "SELECT usuario, detalhe FROM registro_acessos WHERE evento = ?", (evento,))]

    def cadastrar(self, **extra):
        r = self.post("/rh/novo", formulario(**extra), cliente=self.admin)
        self.assertEqual(r.status_code, 302, r.get_data(as_text=True)[:500])
        return int(r.headers["Location"].split("/rh/")[1].split("?")[0])

    def test_menu_so_para_o_administrador(self):
        self.assertIn('href="/rh/"', self.html(self.admin, "/"))
        for login in ("recep", "psi"):
            self.assertNotIn('href="/rh/"', self.html(self.logar(login), "/"), login)

    def test_recepcao_e_profissional_recebem_acesso_negado(self):
        cid = self.cadastrar()
        for login in ("recep", "psi"):
            c = self.logar(login)
            for url in ("/rh/", "/rh/novo", "/rh/%d" % cid, "/rh/%d/editar" % cid):
                self.assertEqual(c.get(url).status_code, 403, (login, url))
            self.assertEqual(self.post("/rh/novo", formulario(cpf=CPF_B), cliente=c).status_code, 403)
            self.assertEqual(self.post("/rh/%d/editar" % cid, formulario(nome="Invasor"), cliente=c).status_code, 403)
        self.assertEqual(self.contar("colaboradores"), 1)
        with self.app.app_context():
            self.assertEqual(db.obter_colaborador(cid)["nome"], "Beatriz Ficticia")
        self.assertTrue(self.eventos("acesso_negado"))

    def test_sem_login_vai_para_o_login(self):
        r = self.c.get("/rh/")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login", r.headers["Location"])

    def test_cadastrar_ver_e_listar(self):
        self.assertIn("Nenhum colaborador cadastrado", self.html(self.admin, "/rh/"))
        cid = self.cadastrar()
        ficha = self.html(self.admin, "/rh/%d" % cid)
        self.assertIn("Beatriz Ficticia", ficha)
        self.assertIn("111.444.777-35", ficha)
        self.assertIn("CRP 06/00000 (SP)", ficha)
        self.assertIn("Beatriz Ficticia", self.html(self.admin, "/rh/"))
        criados = self.eventos("colaborador_criado")
        self.assertEqual(criados, [{"usuario": "admin", "detalhe": "colaborador %d" % cid}])
        self.assertTrue(self.eventos("colaborador_aberto"))

    def test_cpf_repetido_e_recusado_com_link_para_o_existente(self):
        cid = self.cadastrar()
        r = self.post("/rh/novo", formulario(nome="Outra Pessoa"), cliente=self.admin)
        self.assertEqual(r.status_code, 422)
        html = r.get_data(as_text=True)
        self.assertIn("Já existe um colaborador com este CPF.", html)
        self.assertIn('href="/rh/%d"' % cid, html)
        self.assertEqual(self.contar("colaboradores"), 1)

    def test_erro_mantem_o_que_foi_digitado(self):
        r = self.post("/rh/novo", formulario(cpf="123"), cliente=self.admin)
        self.assertEqual(r.status_code, 422)
        self.assertIn('value="Beatriz Ficticia"', r.get_data(as_text=True))
        self.assertEqual(self.contar("colaboradores"), 0)

    def test_editar_e_desligar_registra_so_os_nomes_dos_campos(self):
        cid = self.cadastrar()
        self.assertIn('value="111.444.777-35"', self.html(self.admin, "/rh/%d/editar" % cid))
        r = self.post("/rh/%d/editar" % cid, formulario(rg="RG-NOVO-112233", desligamento="2026-11-30"),
                      cliente=self.admin)                       # sem "ativo" = desligado
        self.assertEqual(r.status_code, 302)
        with self.app.app_context():
            c = db.obter_colaborador(cid)
        self.assertEqual((c["rg"], c["ativo"], c["desligamento"]), ("RG-NOVO-112233", 0, "2026-11-30"))
        detalhe = self.eventos("colaborador_editado")[0]["detalhe"]
        self.assertIn("RG", detalhe)
        self.assertIn("situação", detalhe)
        self.assertNotIn("RG-NOVO", detalhe)
        # desligado sai da lista padrão e aparece em "Mostrar desligados"
        self.assertNotIn("Beatriz Ficticia", self.html(self.admin, "/rh/"))
        self.assertIn("Beatriz Ficticia", self.html(self.admin, "/rh/?todos=1"))

    def test_editar_para_cpf_de_outro_e_recusado(self):
        self.cadastrar()
        cid2 = self.cadastrar(nome="Diego Ficticio", cpf=CPF_B)
        r = self.post("/rh/%d/editar" % cid2, formulario(nome="Diego Ficticio", ativo="1"), cliente=self.admin)
        self.assertEqual(r.status_code, 422)
        with self.app.app_context():
            self.assertEqual(db.obter_colaborador(cid2)["cpf"], "12345678909")

    def test_registro_de_acessos_nunca_guarda_cpf_nem_rg(self):
        cid = self.cadastrar()
        self.html(self.admin, "/rh/%d" % cid)
        self.post("/rh/%d/editar" % cid, formulario(ativo="1", rg="RG-OUTRO-445566"), cliente=self.admin)
        with self.app.app_context():
            tudo = " ".join(str(v) for r in db.conexao().execute("SELECT * FROM registro_acessos") for v in tuple(r))
        for dado in ("11144477735", "111.444.777-35", RG_FICTICIO, "RG-OUTRO-445566"):
            self.assertNotIn(dado, tudo)

    def test_pedido_sem_token_e_recusado(self):
        r = self.admin.post("/rh/novo", data=formulario())
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.contar("colaboradores"), 0)


class TesteDemoDoRH(unittest.TestCase):
    def test_demo_cria_colaboradores_ficticios_uma_vez(self):
        import shutil
        import tempfile
        from app import create_app
        pasta = tempfile.mkdtemp()
        try:
            app = create_app(pasta_dados=pasta, demo=True)
            create_app(pasta_dados=pasta, demo=True)          # abrir de novo não duplica
            with app.app_context():
                nomes = [c["nome"] for c in db.listar_colaboradores(True)]
            self.assertEqual(len(nomes), 3)
            self.assertTrue(all("(demo)" in n for n in nomes))
        finally:
            shutil.rmtree(pasta, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
