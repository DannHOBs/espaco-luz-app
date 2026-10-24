# Espaço Luz Desktop

Versão local (offline) do sistema de gestão da clínica Espaço Luz, para Windows.

**Estado atual (passo 3):** o sistema abre em **janela própria** (sem navegador), com servidor local protegido,
instância única, registro técnico e mensagens claras de erro. Já tem usuários, perfis, especialidades e a trava
de relatórios (passo 2). O instalador e o novo visual vêm nos próximos passos.

> Use apenas dados fictícios enquanto o sistema estiver em desenvolvimento.

## Uso no dia a dia (duplo clique, sem PowerShell)

| Arquivo | O que faz |
|---|---|
| `instalar.bat` | Primeira vez: cria o ambiente `.venv` e instala as dependências. Rode de novo quando eu avisar que mudaram as dependências. |
| `iniciar-demo.bat` | Abre o sistema com dados **fictícios** em janela própria. |
| `iniciar-demo-navegador.bat` | Só se a janela não abrir: abre no navegador (diagnóstico). Feche com Ctrl+C. |
| `criar-admin.bat` | Cria o primeiro administrador dos dados reais. |
| `iniciar.bat` | Abre o sistema com os dados **reais**. |
| `testar.bat` | Roda os testes automáticos. |

Usuários do modo demonstração (senha `luz2026-demo` para todos): `teste` (administrador), `psi` (psicólogo),
`fono` (fonoaudiólogo), `recep` (recepção).

## Como atualizar para uma versão nova

1. Feche o Espaço Luz.
2. Extraia o ZIP novo **por cima da mesma pasta**, escolhendo "Substituir os arquivos".
3. Pronto. Só rode `instalar.bat` de novo se a atualização avisar que mudaram as dependências.

A pasta `.venv` não vem no ZIP, então ela é mantida. Os dados **não ficam nesta pasta** (ficam em
`%LOCALAPPDATA%\EspacoLuz\`), então atualizar nunca apaga o banco. Se a estrutura do banco mudar, o programa
copia o banco para `backups\` antes de atualizá-lo.

## Linha de comando (alternativa)

```
.venv\Scripts\python.exe desktop.py --demo
.venv\Scripts\python.exe desktop.py --criar-admin   (use run.py --criar-admin)
.venv\Scripts\python.exe -m unittest discover -s tests -t . -v
```
`run.py` abre o sistema no navegador (modo de desenvolvimento, sem janela e sem token).

## Como funciona a janela

- O programa sobe um servidor local (`127.0.0.1`, porta livre escolhida na hora) e abre a janela do pywebview.
- Só a janela do programa consegue usar o servidor: ela entra por um endereço com código temporário e recebe um
  cookie. Outros programas ou abas do navegador recebem "acesso não permitido".
- Não é possível abrir duas cópias ao mesmo tempo (trava na pasta de dados).
- Ao fechar a janela, o servidor é encerrado e a trava é liberada.
- Erros aparecem em caixas de mensagem em português. Detalhes técnicos (sem dados de pacientes) ficam em
  `%LOCALAPPDATA%\EspacoLuz\logs\espacoluz.log`.

## Perfis

- **Administrador:** gerencia usuários, especialidades, a trava de relatórios e vê o registro de acessos. Não escreve relatórios.
- **Profissional:** pacientes, agenda e relatórios de sessão. Precisa ter uma especialidade.
- **Recepção:** cadastro de pacientes e agenda. Nunca vê o conteúdo clínico dos relatórios.

## Trava de relatórios (Administrador > Especialidades)

Por padrão, relatórios escritos por **Psicólogo** só são lidos por psicólogos. Para cada especialidade o
administrador liga ou desliga a trava, libera outras especialidades para leitura e decide se o administrador
também lê. O autor sempre lê o que escreveu. A especialidade fica gravada no relatório na hora em que ele é escrito.

## Onde ficam os dados

`%LOCALAPPDATA%\EspacoLuz\`: banco `espacoluz.db`, `chave_sessao.key`, `backups\` e `logs\`.
O modo demonstração usa a subpasta `demo`. Nada disso vai para o GitHub (veja `.gitignore`).
As cópias em `backups\` ainda não são criptografadas (a criptografia dos backups é o passo 6).

## Estrutura

```
desktop.py               abre a janela do aplicativo
run.py                   abre no navegador / cria administrador (desenvolvimento)
app/janela.py            roteiro de abrir e encerrar, mensagens de erro
app/servidor.py          servidor local (waitress; werkzeug como reserva)
app/instancia.py         trava de instância única
app/registro.py          registro técnico em arquivo
app/mensagens.py         caixas de mensagem do Windows
app/versao.py            número da versão
app/__init__.py          monta o aplicativo
app/db.py                banco SQLite, versões do esquema e migrações
app/permissoes.py        quem pode o quê (incluindo a trava)
app/seguranca.py         senhas, bloqueio de login, CSRF, token da janela, cabeçalhos
app/rotas.py             login, pacientes, agenda, relatórios
app/rotas_admin.py       usuários, especialidades, trava, acessos
app/caminhos.py          pasta de dados no Windows
app/demo.py              dados fictícios
app/templates/           telas HTML
app/static/estilo.css    visual
tests/                   testes automáticos
```
