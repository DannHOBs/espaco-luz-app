# Espaço Luz Desktop

Versão local (offline) do sistema de gestão da clínica Espaço Luz, para Windows.

**Estado atual (passo 2):** Flask + SQLite rodando só neste computador, aberto no navegador, com usuários,
perfis, especialidades e trava de relatórios. A janela própria, o instalador e o novo visual vêm nos próximos passos.

> Use apenas dados fictícios enquanto o sistema estiver em desenvolvimento.

## Instalar (Windows, PowerShell, dentro desta pasta)

```
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Executar com dados fictícios

```
python run.py --demo
```
Abra http://127.0.0.1:8787 — todos com a senha `luz2026-demo`:

| Usuário | Perfil |
|---|---|
| `teste` | Administrador |
| `psi` | Profissional – Psicólogo |
| `fono` | Profissional – Fonoaudiólogo |
| `recep` | Recepção |

Para ver a trava funcionando, abra a ficha do paciente "Lucas Almeida" com `psi`, `fono` e `recep`.
Encerrar: `Ctrl+C` no PowerShell.

## Executar com dados reais

```
python run.py --criar-admin
python run.py
```
Depois entre como administrador e crie os demais usuários em **Usuários**.

## Perfis

- **Administrador:** gerencia usuários, especialidades, a trava de relatórios e vê o registro de acessos. Não escreve relatórios.
- **Profissional:** pacientes, agenda e relatórios de sessão. Precisa ter uma especialidade.
- **Recepção:** cadastro de pacientes e agenda. Nunca vê o conteúdo clínico dos relatórios.

## Trava de relatórios (Administrador > Especialidades)

Por padrão, relatórios escritos por **Psicólogo** só são lidos por psicólogos. Para cada especialidade o
administrador pode ligar ou desligar a trava, liberar outras especialidades para leitura e decidir se o
administrador também lê. O autor sempre lê o que escreveu. A especialidade fica gravada no relatório na hora em
que ele é escrito.

## Testar

```
python -m unittest discover -s tests -t . -v
```

## Onde ficam os dados

`%LOCALAPPDATA%\EspacoLuz\`: banco `espacoluz.db`, `chave_sessao.key` e a pasta `backups\`.
O modo `--demo` usa a subpasta `demo`. Nada disso vai para o GitHub (veja `.gitignore`).
Ao abrir um banco de versão antiga, o programa copia o banco para `backups\` antes de atualizá-lo.
Atenção: essas cópias ainda não são criptografadas (a criptografia dos backups é o passo 6).

## Estrutura

```
run.py                   ponto de entrada
app/__init__.py          monta o aplicativo
app/db.py                banco SQLite, versões do esquema e migrações
app/permissoes.py        regras de quem pode o quê (incluindo a trava)
app/seguranca.py         senhas (scrypt), bloqueio de login, CSRF, cabeçalhos
app/rotas.py             login, pacientes, agenda, relatórios
app/rotas_admin.py       usuários, especialidades, trava, acessos
app/caminhos.py          pasta de dados no Windows
app/demo.py              dados fictícios
app/templates/           telas HTML
app/static/estilo.css    visual
tests/test_app.py        testes automáticos
```
