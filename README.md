# Espaço Luz Desktop

Versão local (offline) do sistema de gestão da clínica Espaço Luz, para Windows.

**Estado atual (passo 8B, versão 0.8.4):** tudo do passo 7 (instalador, autoteste, publicação no GitHub, backup
criptografado, agenda), o **cadastro completo do paciente** (passo 8A: CPF, RG, CID, endereço, responsáveis, convênio,
termo de consentimento, trava contra duplicidade) e agora **permissões rigorosas e auditoria**: o profissional só
enxerga e mexe na **própria agenda**, o **financeiro** só abre para quem o administrador liberar (profissional) e o
**registro de acessos** passou a ser uma auditoria protegida contra alteração, com filtros e histórico por paciente.
Ao abrir o programa pela primeira vez depois de atualizar, o banco é migrado (versão 5 para 6) **com cópia
automática antes** na pasta `backups`. Veja também o `PUBLICAR.md`.

> Use apenas dados fictícios enquanto o sistema estiver em desenvolvimento.

## Uso no dia a dia (duplo clique, sem PowerShell)

| Arquivo | O que faz |
|---|---|
| `instalar.bat` | Primeira vez: acha o Python, cria o ambiente `.venv` e instala as dependências. Rode de novo só quando eu avisar que mudaram as dependências. |
| `iniciar-demo.bat` | Abre o sistema com dados **fictícios** em janela própria (agenda já preenchida). |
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

Os dados **não ficam nesta pasta** (ficam em `%LOCALAPPDATA%\EspacoLuz\`), então atualizar nunca apaga o banco.
Quando a estrutura do banco muda, o programa copia o banco para `backups\` antes de atualizá-lo.

## Identidade visual

Estética minimalista, orgânica, leve e acolhedora. Base bege-creme `#F8F4EC` e branco; verde-sálvia `#A8B49A` nos
detalhes; azul-petróleo `#3D7180` em títulos, botões e destaques; azul-claro `#A9D6E5`, amarelo suave `#F2C66D`,
coral rosado `#E9A0A9` e verde-claro `#D5E2CC` como pontos de cor; texto `#34434A`. O logo (borboleta com cérebro e
lâmpada) fica em `app/static/` e é usado no menu, na tela de entrada e como ícone. Tudo funciona sem internet.

## Telas

- **Início:** atendimentos de hoje, realizados, pendentes, total de pacientes, aviso de atendimentos de dias
  anteriores sem baixa, próximos dias e atalhos. Profissional vê só os próprios atendimentos.
- **Agenda (calendário):** vistas **Semana** (domingo a sábado), **Dia** e **Lista**.
  **Profissional vê só a própria agenda** (grade, dia, lista, aviso de atendimentos sem baixa e pontinhos do mini
  calendário): não existe filtro por outros profissionais, e mexer no endereço da página não amplia o que aparece.
  Ele agenda só para si mesmo, e só marca realizado, faltou ou cancela os atendimentos dele. Administrador e
  recepção veem e mexem em todos.
  - Grade das 06h às 22h com blocos coloridos por situação (Agendado, Realizado, Faltou, Cancelado) e linha de "agora".
  - Atendimentos no mesmo horário aparecem lado a lado. Atendimentos de dias anteriores sem baixa ficam com borda tracejada.
  - Clicar num bloco abre os detalhes e as ações (registrar sessão, marcar realizado, faltou, cancelar, abrir ficha).
  - Mini calendário do mês (com pontinho nos dias com atendimento), filtro por situação, filtro por profissional,
    busca por paciente e botões Hoje, setas e Agendar.
  - Atendimentos têm duração (30, 45, 60, 90 ou 120 minutos). O sistema recusa horários que se sobrepõem para o
    mesmo paciente ou o mesmo profissional.
- **Pacientes:** tabela com busca pelo nome (sem diferenciar acentos) e filtro por atendimento.
  Recepção e administrador têm o botão **Novo paciente** (página própria com todos os campos).
- **Cadastro do paciente (recepção e administrador):** nome, data de nascimento (a idade é calculada), CPF, RG, CID,
  telefone, endereço completo, escola e série, contato de emergência, até 2 responsáveis (nome, parentesco, CPF,
  telefone, e-mail, "responsável financeiro"), particular ou convênio com carteirinha, observações administrativas
  e data do termo assinado. Obrigatórios: nome, data de nascimento, atendimento e, para menores de 18 anos, o
  responsável 1 (nome e telefone). CPF e CID são conferidos (dígitos verificadores e formato).
  - **Duplicidade:** o sistema **bloqueia** o mesmo nome + mesma data de nascimento e o mesmo CPF (também no
    próprio banco). Mesmo nome com data diferente só avisa e pede confirmação. Cadastros repetidos que já existiam
    só são **listados** para o administrador (menu Pacientes, aviso "mesmo nome"): nada é unido nem apagado sozinho.
  - **CID:** a recepção vê e preenche no cadastro. Nunca aparece na agenda, nas listas nem no painel.
    Cada mudança de CID fica no registro de acessos com o valor antigo e o novo.
  - **Termo de consentimento:** botão "Imprimir termo para assinatura" (abre uma folha pronta para imprimir ou
    salvar em PDF). A ficha tem o botão **Termos**, que já preenche nome, data de nascimento, responsável, nome da clínica e o contato de proteção de dados. Esses dados da clínica o administrador cadastra uma vez em **Termo**. O texto também é editável (cada mudança cria uma nova versão). **O texto
    padrão é um modelo: peça a revisão de quem entende de LGPD e de saúde antes de usar com famílias.**
- **Convênios (só administrador):** cadastre, renomeie e desative os convênios que a clínica atende.
- **Ficha do paciente:** abas Dados, Atendimentos e Relatórios de sessão. **Editar cadastro** (recepção e administrador).
  O profissional vê só os dados clínicos (nome, idade, atendimento, CID e quem é o responsável com telefone):
  CPF, RG, endereço, convênio e observações administrativas não chegam ao navegador dele. Na aba **Atendimentos**
  ele vê só os atendimentos dele com aquele paciente. Se o administrador liberar o **financeiro** para ele, passa a
  ver também a forma de atendimento (particular ou convênio) e a carteirinha, e nada além disso.
  O administrador tem o botão **Histórico de acessos**, que mostra quem abriu ou alterou aquela ficha.
  **Arquivar** (só administrador): tira das listas e impede novos agendamentos e relatórios, sem apagar nada; dá
  para restaurar.
- **Relatórios:** o autor pode editar o que escreveu (a data da edição fica registrada). A trava por especialidade continua valendo.
- **Dias e horários de atendimento:** no cadastro do profissional, até 3 faixas por dia (ex.: seg e qua 8h–12h e
  13h–17h; sex 8h–12h). A agenda sombreia o que está fora do expediente e avisa ao agendar; só o administrador
  pode abrir um encaixe fora do horário.
- **Backup e restauração (só administrador, menu Backup):**
  - **Criar backup:** gera um arquivo `.eluzbak` criptografado (AES-256-GCM, chave derivada da senha com scrypt).
    A senha tem no mínimo 12 caracteres e **não é guardada em lugar nenhum: sem ela o backup não abre.**
  - **Verificar** (sem alterar nada), **importar** um backup de outro computador, **baixar/abrir a pasta** e **excluir**.
  - **Restaurar:** exige a senha e digitar `RESTAURAR`. Antes de trocar, o programa confere o backup inteiro
    (integridade, versão, administrador ativo) e guarda uma cópia `antes-da-restauracao-*.db`. Se algo falhar,
    nada é alterado. Depois de restaurar, todos precisam entrar de novo.
  - O painel avisa o administrador quando faz mais de 7 dias sem backup.
- **Administração (só administrador):** Usuários, Especialidades e trava, Convênios, Termo, Acessos, Backup.
- **Acesso ao financeiro (Administração > Usuários):** administrador e recepção têm acesso por padrão; o **profissional
  só se o administrador marcar** "Pode acessar o financeiro" no cadastro dele. A caixa vale só para o perfil
  Profissional (ao mudar o perfil, ela é zerada). O módulo de Cobranças (passo 12) usará essa regra; hoje ela já
  controla o que o profissional vê do pagamento na ficha.
- **Registro de acessos (auditoria):** veja a seção abaixo.

## Linha de comando (alternativa)

```
.venv\Scripts\python.exe desktop.py --demo
.venv\Scripts\python.exe run.py --criar-admin
.venv\Scripts\python.exe -m unittest discover -s tests -t . -v
```
`run.py` abre o sistema no navegador (modo de desenvolvimento, sem janela e sem token).

## Como funciona a janela

- O programa sobe um servidor local (`127.0.0.1`, porta livre escolhida na hora) e abre a janela do pywebview.
- Só a janela do programa consegue usar o servidor (código temporário + cookie).
- Não é possível abrir duas cópias ao mesmo tempo. Ao fechar a janela, tudo é encerrado e a trava é liberada.
- Erros aparecem em caixas de mensagem em português. Detalhes técnicos (sem dados de pacientes) ficam em
  `%LOCALAPPDATA%\EspacoLuz\logs\espacoluz.log`.

## Perfis

- **Administrador:** gerencia usuários, especialidades, a trava de relatórios, arquivamento de pacientes e vê o registro de acessos. Não escreve relatórios.
- **Profissional:** pacientes (só dados clínicos), **a própria agenda** e relatórios de sessão (edita os próprios). Não cadastra nem edita o cadastro. Sem financeiro, salvo liberação do administrador. Precisa ter uma especialidade.
- **Recepção:** cadastro e edição de pacientes (inclui CID, CPF, endereço e termo), agenda de todos e financeiro. Nunca vê o conteúdo clínico dos relatórios.

Todas as regras ficam em `app/permissoes.py` e são conferidas **no servidor**: esconder um botão não basta, e um endereço
digitado à mão recebe a mesma recusa (tela "acesso negado", que também fica registrada).

## Evoluções (ficha do paciente > aba Evoluções)

- **Evolução** é o registro do atendimento, escrito no sistema pelo profissional (antes chamado "relatório de sessão"). **Relatórios** ficarão para os documentos enviados por upload (próximo passo).
- Campos: data, tipo de atendimento, objetivos trabalhados, desempenho geral, observações e **orientações para a família** (opcional, novo).
- **Uma evolução por atendimento:** salvar a evolução de um atendimento agendado marca o atendimento como realizado. Atendimento que faltou ou foi cancelado não recebe evolução, e o mesmo atendimento não recebe duas. Evolução avulsa, direto da ficha, continua possível.
- **Início do profissional:** o bloco "Evoluções para registrar" lista os atendimentos realizados nos últimos 30 dias que ainda não têm evolução.
- **Tela do atendimento:** mostra o botão "Registrar evolução" ou, se já existe, a data em que foi registrada (sem o conteúdo).
- Quem escreve e edita: só o profissional com especialidade, e só o autor edita. A trava de leitura por especialidade (Administração > Especialidades) vale para as evoluções. A recepção nunca vê o conteúdo.
- O banco passa para a **versão 8** (campo novo; nada é apagado), com cópia automática antes de migrar.

## Cobranças e recibos (menu Cobranças)

- **Quem usa:** administrador e recepção criam cobranças, registram pagamentos e cancelam. **Só o administrador estorna** um
  pagamento. O profissional liberado pelo administrador (Usuários > "Pode acessar o financeiro") **só consulta**, e apenas as
  cobranças dos próprios atendimentos. Sem a liberação, o menu nem aparece e as telas respondem "acesso não permitido".
- **Criar:** pelo menu Cobranças, pela aba **Financeiro** da ficha ou pelo botão **Criar cobrança** na tela do atendimento
  (a descrição já vem preenchida). Cada atendimento tem **no máximo uma cobrança ativa**. Valor com vírgula nos centavos
  (`150,00`, `1.250,50`); `150.5` é recusado de propósito, para nunca interpretar errado.
- **Pagar:** o pagamento pode ser **total ou parcial** (o saldo é calculado: valor menos pagamentos não estornados). A data
  não pode ser futura e a soma nunca passa do valor da cobrança. Formas: dinheiro, Pix, débito, crédito, transferência,
  repasse do convênio e outra.
- **Situações:** em aberto, paga em parte, vencida (venceu e ainda há saldo), paga e cancelada. A tela inicial avisa quando
  há cobranças vencidas para quem tem acesso ao financeiro.
- **Nada se apaga:** o banco recusa apagar cobranças e pagamentos e recusa mudar valor, vencimento, forma ou data. Para
  corrigir, **cancele** a cobrança (só sem pagamento ativo) ou **estorne** o pagamento, escolhendo um motivo; os dois ficam
  marcados com quem fez e quando, e entram na auditoria como eventos que pedem atenção.
- **Recibo (só para imprimir):** botão **Recibo** em cada pagamento. Mostra clínica, pagador (o responsável financeiro, ou o
  primeiro responsável, ou o próprio paciente), valor em algarismos e **por extenso**, forma, data e saldo restante. O CPF só
  aparece para quem pode ver CPF de responsáveis. A partir da segunda abertura sai marcado como **2ª via**; recibo de
  pagamento estornado sai com a faixa **RECIBO CANCELADO**. O programa **não guarda PDF** nem emite nota fiscal.
- **Antes de usar o recibo:** preencha o **CNPJ/CPF e o endereço da clínica** em Administração > Termo ("Dados da clínica") e
  confira com o contador/responsável as regras fiscais e o que o recibo precisa conter na clínica.
- **Auditoria:** criar, abrir e cancelar cobrança, registrar e estornar pagamento e abrir recibo entram no registro de
  acessos (categoria "Cobranças e pagamentos"), com valores e números, sem dados clínicos nem a descrição da cobrança.
- O banco passa para a **versão 9** (tabelas novas; nada é apagado), com cópia automática antes de migrar.

## Confirmação e reagendamento (Agenda > Confirmar ou reagendar)

- **Tela do atendimento:** abre pelo botão "Confirmar ou reagendar" na agenda, no início ou na ficha do paciente.
- **Confirmar presença:** o programa não envia mensagens (funciona sem internet). Ele mostra os telefones dos responsáveis, do paciente e do contato de emergência, e uma mensagem pronta para copiar. Depois da conversa, a recepção registra com quem falou e por qual meio. A confirmação só vale para atendimento agendado, de hoje em diante.
- **Início:** o bloco "Para confirmar" lista os atendimentos de amanhã e depois de amanhã que ainda não foram confirmados.
- **Reagendar:** muda dia, horário, duração e/ou profissional do mesmo atendimento (relatórios continuam ligados a ele). A confirmação anterior deixa de valer. Cada remarcação fica no histórico (de, para, motivo, quem fez) e o banco recusa alterar ou apagar esse histórico. Conflitos e horário de atendimento do profissional são conferidos como no agendamento; encaixe fora do horário só o administrador.
- **Quem pode:** administrador e recepção em qualquer atendimento; profissional só nos seus (e só mantém o atendimento para si).
- **Auditoria:** confirmação, desfazer confirmação e reagendamento entram no registro de acessos (sem nomes nem telefones).
- Banco passa para a **versão 7**, com cópia automática antes de migrar.

## Auditoria (Administração > Acessos)

O registro guarda **quem fez, o quê, quando e qual paciente**. Nunca guarda o conteúdo de relatórios, senhas nem o texto
do cadastro: ao alterar um cadastro, só os **nomes** dos campos que mudaram (o CID é a exceção: guarda o valor antigo e o
novo, por ser diagnóstico).

- **O que é registrado:** entradas, saídas e senhas erradas; acessos negados; abrir ficha, relatórios e termo; cadastrar,
  alterar, arquivar e restaurar paciente; escrever e editar relatório; criar agendamento e mudar a situação de um
  atendimento; criar e alterar usuários (com o que mudou: perfil, situação, especialidade, horários, financeiro);
  mudar a trava de relatórios; backups; e as consultas ao próprio registro.
- **Tela de Acessos:** nomes em português, filtros por tipo de evento (inclusive "só os que pedem atenção"), usuário,
  paciente e período, páginas de 100 eventos.
- **Proteção contra adulteração:** o banco **recusa alterar ou apagar** eventos, e cada evento tem um selo encadeado ao
  anterior. Se alguém mexer no arquivo do banco por fora, a tela mostra o aviso "o registro de acessos foi alterado fora do
  programa" e em qual evento a sequência quebra. **Limite:** quem tiver acesso total ao arquivo e souber refazer a cadeia
  inteira consegue reescrevê-la; por isso valem a senha do Windows e o BitLocker. Eventos de antes desta versão não têm
  selo e aparecem como "anteriores à proteção".

## Trava de relatórios (Administrador > Especialidades)

Por padrão, relatórios escritos por **Psicólogo** só são lidos por psicólogos. Para cada especialidade o
administrador liga ou desliga a trava, libera outras especialidades para leitura e decide se o administrador
também lê. O autor sempre lê o que escreveu. A especialidade fica gravada no relatório na hora em que ele é escrito.

## Primeiro uso (instalação nova)

Ao abrir o programa pela primeira vez, num computador sem nenhum usuário, aparece a tela **Primeiro acesso**: informe
seu nome, um usuário (ex.: `danilo`) e uma senha de pelo menos 10 caracteres (duas vezes). Isso cria o **administrador**.
Essa tela só existe enquanto não há nenhum usuário; depois, os outros usuários são cadastrados no menu
Administração > Usuários. Anote a senha em lugar seguro e faça um backup em seguida (menu Backup).
O `criar-admin.bat` continua existindo só para quem desenvolve (pasta de desenvolvimento).

## Instalador e atualizações

- O instalador coloca o programa em `%LOCALAPPDATA%\Programs\Espaco Luz` (sem pedir administrador), cria o atalho
  no Menu Iniciar e, se você marcar, na área de trabalho. O ícone é o logo da clínica.
- **Atualizar:** instale a versão nova por cima. Só o programa é trocado; os dados (`%LOCALAPPDATA%\EspacoLuz`)
  não são tocados. Se o banco precisar de ajuste, o programa faz uma cópia de segurança antes.
- **Desinstalar:** remove o programa e **mantém os dados**.
- **Versão em uso:** menu da conta (canto superior direito).
- `EspacoLuz.exe --autoteste` confere se o programa está completo (usa dados fictícios, não mexe nos dados da clínica).

## Onde ficam os dados

`%LOCALAPPDATA%\EspacoLuz\`: banco `espacoluz.db`, `chave_sessao.key`, `backups\` e `logs\`.
O modo demonstração usa a subpasta `demo`. Nada disso vai para o GitHub (veja `.gitignore`).
Os arquivos `.eluzbak` em `backups\` são criptografados. **Atenção:** o banco em uso (`espacoluz.db`) e as cópias
automáticas `.db` (feitas antes de migrar e antes de restaurar) **não** são criptografados; proteja o computador com
senha do Windows e ative o **BitLocker**. Guarde os backups `.eluzbak` também fora do computador (pen drive, nuvem).

## Estrutura

```
desktop.py               abre a janela do aplicativo
run.py                   abre no navegador / cria administrador (desenvolvimento)
app/janela.py            roteiro de abrir e encerrar, mensagens de erro
app/autoteste.py         confere se o programa instalado está completo
espacoluz.spec           receita do PyInstaller (gera o EspacoLuz.exe)
installer/espacoluz.iss  receita do instalador (Inno Setup)
scripts/                 conferir_versao.py e verificar_segredos.py
.github/workflows/       testes automáticos e publicação de versões
gerar-instalador.bat     gera o programa e o instalador no seu computador
app/servidor.py          servidor local (waitress; werkzeug como reserva)
app/instancia.py         trava de instância única
app/registro.py          registro técnico em arquivo
app/mensagens.py         caixas de mensagem do Windows
app/versao.py            número da versão
app/__init__.py          monta o aplicativo
app/db.py                banco SQLite, versões do esquema e migrações
app/calendario.py        cálculos da agenda (semana, mini calendário, posição dos blocos)
app/financeiro.py        valores em centavos, valor por extenso e situação da cobrança
app/rotas_financeiro.py  cobranças, pagamentos, estorno e recibo
app/permissoes.py        quem pode o quê (trava de relatórios, filtro dos dados do paciente, agenda do profissional, financeiro)
app/auditoria.py         nomes dos eventos, categorias e selo encadeado do registro de acessos
app/cadastro.py          leitura e conferência do formulário de cadastro (CPF, CID, telefone, nome)
app/termo.py             texto padrão e montagem do termo de consentimento
app/seguranca.py         senhas, bloqueio de login, CSRF, token da janela, cabeçalhos
app/rotas.py             login, início, pacientes, agenda, relatórios
app/rotas_admin.py       usuários, especialidades, trava, acessos, backup
app/backup.py            backup e restauração criptografados
app/icone.py             ícone da janela no Windows
app/caminhos.py          pasta de dados no Windows
app/demo.py              dados fictícios (inclui a agenda de exemplo)
app/templates/           telas HTML
app/static/              estilo.css, app.js e o logo
tests/                   testes automáticos (Python e JavaScript; o de JavaScript precisa do Node.js e é pulado sem ele)
```
