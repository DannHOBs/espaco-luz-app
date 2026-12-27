# Espaço Luz Desktop

Versão local (offline) do sistema de gestão da clínica Espaço Luz, para Windows.

**Correção 0.18.1:** abre também os bancos que passaram por outra 0.15.0 e não tinham o histórico das evoluções.

**Novo no passo 18 (versão 0.18.0): visual novo e rotina mais curta.**
- **Menu escuro com contadores**, cartões maiores e a letra Nunito (incluída no programa, licença OFL; funciona sem internet).
- **Hoje** (antes "Início"): sessões do dia em destaque e, ao lado do nome, o que você deixou **para retomar**. Esse
  campo novo fica no fim da evolução e só aparece para quem escreveu.
- **Agenda:** com um profissional escolhido (e horários cadastrados), a grade mostra os horários **livres** de 1 hora.
  "Copiar horários livres" monta a mensagem para a família.
- **Fechamento** (menu novo): soma as sessões realizadas do mês por paciente. Informe o valor da sessão uma vez, clique em
  **Fechar**, use **Cobrar** (mensagem pronta) e **Recebi**. Cada sessão vira uma cobrança comum, com recibo e estorno em
  Cobranças. Falta só entra se você marcar. Convênio fica de fora.
- **Lista de espera** (menu novo): administrador e recepção.
- **Esconder nomes** (topo): borra os nomes quando há alguém ao lado da tela. Não substitui a senha.
- **RH, registros de habilidade, saúde do sistema e histórico de edição** continuam como na 0.17.0.
- **WhatsApp:** o botão só abre a conversa com o texto escrito (precisa de internet). O programa não envia nada sozinho.

O banco passa para a **versão 15** (campos novos; nada é apagado), com cópia automática antes de migrar.

**Passo 17 (versão 0.17.0):** registro de treino de habilidade (ABA) com gráfico de linha. Veja a seção
"Registro de treino de habilidade". O banco passa para a versão 13 (cópia automática antes de migrar).

**Passo 16 (versão 0.16.0):** instalador, backup criptografado, agenda em calendário, cadastro completo do
paciente, permissões rigorosas e auditoria (passo 8), confirmação e reagendamento (passo 9), evoluções (passo 10),
relatórios enviados por arquivo (passo 11), cobranças e recibos (passo 12), agendar clicando na grade e banco de termos
(passo 13), segurança (passo 14), histórico de edição das evoluções (passo 15: evoluções não se apagam, cada edição
guarda a versão anterior, botão **Ver histórico**) e agora (passo 16, Lote C):
- **Backup gravado aos poucos (formato 2):** o backup é cifrado em blocos de 1 MB, direto no arquivo, sem precisar
  carregar o banco inteiro na memória (vale para criar, verificar, restaurar e importar). Os backups antigos
  (formato 1) continuam abrindo e restaurando normalmente.
- **Limites alinhados:** o maior banco que o backup guarda (2 GB) é o mesmo que a restauração aceita, e a importação
  aceita o arquivo desse backup. Se o banco passar do limite, o backup avisa em vez de gerar um arquivo que não
  restauraria. Antes de criar o backup, o programa confere se há espaço livre no disco.
- **Cópias automáticas `.db` (sem senha):** são apagadas sozinhas depois do prazo escolhido pelo administrador
  (7, 15, 30, 60 ou 90 dias; padrão 30), **mas só quando já existe um backup criptografado mais novo** que elas.
  A limpeza acontece ao abrir o programa e depois de cada backup, e fica no registro de acessos. Restos de operações
  interrompidas (por exemplo, falta de energia no meio de um backup) também são apagados ao abrir.
- **Saúde do sistema** (menu Administração): versão, último backup, última verificação de backup, espaço no disco,
  tamanho do banco, cópias sem senha e, no botão "Conferir agora", a integridade do banco e do registro de acessos.
  Cada item diz se está tudo certo, se pede atenção ou se precisa ser resolvido, e o que fazer. Não mostra dados de
  pacientes.

A versão 0.16.0 não mudava o banco (versão 12 do passo 15); a 0.17.0 passa para a versão 13. Veja também o `PUBLICAR.md`.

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
  - **Clicar num espaço livre** (de hoje em diante) abre o "Novo agendamento" com o dia e o horário daquele ponto,
    arredondado para baixo de 15 em 15 minutos (clicar em 14h20 preenche 14h15). Com um único profissional no filtro,
    ele já vem escolhido. Horário de hoje que já passou não abre (o botão Agendar continua valendo). O servidor confere
    tudo como sempre: o clique só preenche o formulário.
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
- **Banco de termos (passo 13):**
  - **Administração > Termos (só administrador):** lista o termo de consentimento (que continua com o editor de antes)
    e os outros termos. **Novo termo:** nome e texto, digitado ou **importado de um .docx** ("Importar texto"). A
    importação só traz o texto (negrito, tabelas e imagens do Word não vêm) para você conferir; o arquivo não fica
    guardado e nada é salvo até clicar em Salvar. PDF e o formato .doc antigo não são aceitos.
  - **Marcações:** ao lado do texto há botões que colocam a marcação onde está o cursor: `[PACIENTE]`, `[NASCIMENTO]`,
    `[CPF_PACIENTE]`, `[ENDERECO]`, `[RESPONSAVEL]`, `[PARENTESCO]`, `[CPF_RESPONSAVEL]`, `[RESPONSAVEL_2]`,
    `[PARENTESCO_2]`, `[CPF_RESPONSAVEL_2]`, `[CLINICA]`, `[CLINICA_DOCUMENTO]`, `[CLINICA_ENDERECO]`,
    `[ENCARREGADO]`, `[CONTATO_ENCARREGADO]` e `[DATA]`. O CID nunca entra em termo.
  - **Versões:** mudar o texto cria a versão seguinte; o banco recusa apagar um modelo e recusa alterar ou apagar uma
    versão. Um termo que não se usa mais é **desativado** (some da escolha, continua guardado).
  - **Na ficha (recepção e administrador): Imprimir termos.** Marque um ou vários e clique em "Ver e imprimir": sai uma
    impressão só, cada termo começando numa folha nova (termos longos continuam na folha seguinte, sem cortar). Se o
    cadastro não tiver algum dado pedido pelo texto, a tela avisa antes de imprimir e o trecho sai com uma linha em
    branco. O profissional não imprime termos.
  - **Auditoria:** criar e alterar modelo (só número e versão, nunca o texto) e cada impressão (paciente, quais termos e
    versões, por número).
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
  - **Criar backup:** gera um arquivo `.eluzbak` criptografado (AES-256-GCM em blocos de 1 MB, chave derivada da senha com scrypt), gravado aos poucos. Antes, confere o espaço livre no disco e o tamanho do banco (até 2 GB).
    A senha tem no mínimo 12 caracteres e **não é guardada em lugar nenhum: sem ela o backup não abre.**
  - **Verificar** (sem alterar nada), **importar** um backup de outro computador, **baixar/abrir a pasta** e **excluir**.
  - **Restaurar:** exige a senha e digitar `RESTAURAR`. Antes de trocar, o programa confere o backup inteiro
    (integridade, versão, administrador ativo) e guarda uma cópia `antes-da-restauracao-*.db`. Se algo falhar,
    nada é alterado. Depois de restaurar, todos precisam entrar de novo.
  - O painel avisa o administrador quando faz mais de 7 dias sem backup.
  - **Cópias automáticas:** o quadro "Cópias automáticas (sem senha)" mostra quantas existem e o prazo. Elas só são apagadas quando há um backup criptografado mais novo.
- **Administração (só administrador):** Usuários, Especialidades e trava, Convênios, Habilidades, Termo, Acessos, Backup, Saúde do sistema.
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
`run.py --demo` abre os dados **fictícios** no navegador (desenvolvimento). Mostra no terminal um link com o código de
acesso, só aceita `127.0.0.1`/`localhost` e não abre duas cópias. **Os dados reais não abrem pelo `run.py`**: use o
programa ou, para diagnóstico, `desktop.py --navegador`.

## Tela de entrada: lembra o último usuário

- Depois de entrar com sucesso, a tela de entrada passa a vir com o **usuário já preenchido** e o cursor na senha:
  basta digitar a senha. Vale também quando o sistema bloqueia por inatividade.
- **Só o usuário é lembrado, nunca a senha.** Ele fica no banco deste computador (a janela do programa não guarda
  nada ao fechar). Tentativa com senha errada não muda o usuário lembrado; usuário desativado não é sugerido.
- **Outra pessoa vai usar o computador?** Clique em "Não é você? Trocar usuário": o campo vem em branco. Quem entrar
  passa a ser o lembrado.

## Sessão e bloqueio por inatividade

- Sem uso por **15 minutos** (nenhuma tecla, clique ou movimento do mouse), a tela vai para a entrada e pede a senha.
  Depois de entrar, volta para a mesma tela. O servidor confere o mesmo limite, então o bloqueio vale mesmo se o
  computador ficar suspenso. Texto digitado e **ainda não salvo** numa tela bloqueada se perde: salve antes de sair
  de perto do computador.
- Quem digita um texto longo sem trocar de tela continua conectado (o programa avisa o servidor uma vez por minuto).
- Quando a senha muda (redefinida pelo administrador ou trocada pela própria pessoa), as sessões abertas com a senha
  antiga deixam de valer. Quem trocou a própria senha continua na tela em que está.
- O bloqueio fica no registro de acessos como "Sistema bloqueado por inatividade".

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

- **Evolução** é o registro do atendimento, escrito no sistema pelo profissional (antes chamado "relatório de sessão"). **Relatórios** são os documentos enviados como arquivo (veja a seção abaixo).
- Campos: data, tipo de atendimento, objetivos trabalhados, desempenho geral, observações e **orientações para a família** (opcional, novo).
- **Uma evolução por atendimento:** salvar a evolução de um atendimento agendado marca o atendimento como realizado. Atendimento que faltou ou foi cancelado não recebe evolução, e o mesmo atendimento não recebe duas. Evolução avulsa, direto da ficha, continua possível.
- **Início do profissional:** o bloco "Evoluções para registrar" lista os atendimentos realizados nos últimos 30 dias que ainda não têm evolução.
- **Tela do atendimento:** mostra o botão "Registrar evolução" ou, se já existe, a data em que foi registrada (sem o conteúdo).
- Quem escreve e edita: só o profissional com especialidade, e só o autor edita. A trava de leitura por especialidade (Administração > Especialidades) vale para as evoluções. A recepção nunca vê o conteúdo.
- **Histórico (passo 15):** cada edição guarda a versão anterior (tabela `relatorios_versoes`, preenchida pelo próprio banco). **Ver histórico** mostra as versões e o que mudou; vale a mesma trava de leitura. Evolução não se apaga. O registro de acessos guarda só os números (paciente, evolução, versão), nunca o texto.
- O banco passa para a **versão 8** (campo novo; nada é apagado), com cópia automática antes de migrar.

## Relatórios enviados por arquivo (ficha do paciente > aba Relatórios)

- **O que é:** o profissional envia um documento já pronto (relatório, laudo, avaliação, encaminhamento ou outro) para a
  ficha do paciente. Campos: título (3 a 120 caracteres), tipo, data do documento (não pode ser futura) e o arquivo.
- **O que se aceita:** PDF, Word (`.docx`), imagem JPG e PNG, **até 15 MB**. O programa confere o **conteúdo** do arquivo,
  não só o nome: um programa renomeado para `.pdf` é recusado, e a extensão precisa combinar com o conteúdo. O nome do
  arquivo enviado **não é guardado**; o arquivo nunca é aberto nem executado pelo programa, só entregue para baixar.
- **Onde fica guardado:** dentro do banco de dados (tabela `documentos`), junto com o resto. Por isso o **backup
  criptografado e a restauração já levam os relatórios**, sem passo extra. O arquivo de backup fica maior quando há muitos
  arquivos enviados. Cada arquivo guarda uma impressão digital (SHA-256) e, ao baixar, o programa confere se ele continua
  igual ao que foi enviado; se não estiver, **não entrega** e registra o fato na auditoria.
- **Quem envia:** só o profissional com especialidade (a mesma regra de escrever evolução), e só para paciente ativo.
  Administrador e recepção não enviam.
- **Quem lê:** vale a **trava de relatórios** (Administração > Especialidades): a especialidade de quem enviou decide. Por
  padrão os relatórios de **Psicólogo** só podem ser lidos por psicólogos, e o administrador pode mudar. Quem não pode ler vê
  só a data e a especialidade ("Restrito"): o título e o arquivo nem chegam à tela. Recepção nunca abre.
- **Remover:** só quem enviou pode **remover** o documento da ficha. Nada é apagado: o banco recusa apagar e recusa mudar
  título, data ou conteúdo. O arquivo removido continua guardado (com quem removeu e quando) e deixa de aparecer. Para
  corrigir um título, remova e envie de novo.
- **Baixar:** o navegador recebe o arquivo como download, com um nome montado a partir do título (sem acentos e **sem o
  nome do paciente**).
- **Auditoria:** enviar, abrir a lista, baixar, remover e falha de integridade entram no registro de acessos (categoria
  "Evoluções e relatórios"), só com quem fez e o número do paciente e do documento: **nunca o título nem o nome do arquivo**.
- **Cuidado:** o programa não examina o arquivo contra vírus. Mantenha o antivírus do Windows ligado e abra apenas arquivos
  de profissionais da própria clínica.
- O banco passa para a **versão 10** (tabela nova; nada é apagado), com cópia automática antes de migrar.

## Registro de treino de habilidade (passo 17, versão 0.17.0)

- **Administração > Habilidades (só administrador):** cadastre as habilidades (ex.: Sentar, Apontar o SIM) com o
  **critério** padrão (Duração ou Frequência) e a **quantidade de tentativas por sessão** (1 a 5: em cada sessão os
  acertos vão de 0 até esse número). Habilidade não se apaga: desative. Mudar uma habilidade não muda os registros já
  criados.
- **Ficha do paciente > aba Registros (profissionais e administrador):** **Novo registro** com habilidade, objetivo
  ("A criança vai: ..."), critério, critério de domínio (padrão **90% de acerto em 3 sessões consecutivas**), **Passos
  1 a 5** (cada um com o próprio critério, ou o do registro) e observações. As tentativas ficam fixas depois de criado,
  para o gráfico continuar comparável.
- **Lançar sessão:** data (não pode ser futura), passo trabalhado, **linha de base** (sim/não), acertos (botões de 0 até
  as tentativas) e observação. Pela **tela do atendimento** (Agenda), a seção "Registro de habilidades" lança a sessão
  ligada àquele atendimento (um atendimento recebe no máximo uma sessão de cada registro; atendimento futuro, que faltou
  ou foi cancelado não recebe). Lançar sessão **não** muda a situação do atendimento. Na aba **Evoluções**, cada
  evolução mostra os acertos lançados no mesmo atendimento.
- **Gráfico de linha (padrão ABA):** acertos por sessão; linha de base primeiro (pontos vazios), depois Dia 1, Dia 2...;
  linha tracejada vertical em cada troca de fase (linha de base -> intervenção e troca de passo), sem ligar pontos de
  fases diferentes; linha tracejada do critério. O percentual é **arredondado para cima** (90% de 5 = 5 acertos).
  **Critério atingido** aparece quando há N sessões seguidas (fora da linha de base, no mesmo passo) no critério.
  O gráfico é desenhado pelo próprio programa, sem internet.
- **Quem pode:** criar registro e lançar sessão: profissional com especialidade e administrador. Editar, encerrar e
  reabrir o registro: quem criou ou o administrador. Corrigir uma sessão: só quem lançou. Profissional só lança sessão
  pelos próprios atendimentos. **Recepção nunca vê.** A **trava de relatórios** (Administração > Especialidades) vale
  para os registros: a especialidade de quem criou decide (por padrão, registro de Psicólogo só psicólogos leem).
- **Nada se apaga:** registro se **encerra** (e pode ser reaberto). Editar um registro ou corrigir uma sessão guarda a
  versão anterior (botão **Ver histórico**); o banco recusa apagar, mudar o dono e acertos acima das tentativas.
- **Auditoria:** criar, abrir, editar, encerrar, reabrir, lançar e corrigir entram no registro de acessos (categoria
  "Evoluções e relatórios") **só com números** (paciente, registro, sessão, atendimento): nunca o objetivo, os passos,
  as observações nem os acertos.
- O banco passa para a **versão 13** (tabelas novas; nada é apagado), com cópia automática antes de migrar. O backup
  criptografado já leva os registros.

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
automáticas `.db` (feitas antes de migrar e antes de restaurar) **não** são criptografados (as cópias são apagadas sozinhas depois do prazo, quando já há um backup criptografado mais novo); proteja o computador com
senha do Windows e ative o **BitLocker**. Guarde os backups `.eluzbak` também fora do computador (pen drive, nuvem).

## Estrutura

```
desktop.py               abre a janela do aplicativo
run.py                   demonstração no navegador / cria administrador (desenvolvimento)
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
app/fechamento.py        contas do mês por paciente e mensagem de cobrança
app/rotas_fechamento.py  tela do fechamento
app/rotas_espera.py      lista de espera
app/financeiro.py        valores em centavos, valor por extenso e situação da cobrança
app/rotas_financeiro.py  cobranças, pagamentos, estorno e recibo
app/habilidades.py       registro de treino de habilidade: formulários, critério de domínio e gráfico (SVG)
app/rotas_registros.py   habilidades (administrador), registros do paciente e sessões
app/permissoes.py        quem pode o quê (trava de relatórios, filtro dos dados do paciente, agenda do profissional, financeiro)
app/auditoria.py         nomes dos eventos, categorias e selo encadeado do registro de acessos
app/cadastro.py          leitura e conferência do formulário de cadastro (CPF, CID, telefone, nome)
app/termo.py             texto padrão e montagem do termo de consentimento
app/seguranca.py         senhas, bloqueio de login, CSRF, token da janela, cabeçalhos
app/rotas.py             login, início, pacientes, agenda, relatórios
app/rotas_admin.py       usuários, especialidades, trava, acessos, backup
app/backup.py            backup e restauração criptografados (formato 2 em blocos), cópias automáticas
app/saude.py             tela de saúde do sistema
app/icone.py             ícone da janela no Windows
app/caminhos.py          pasta de dados no Windows
app/demo.py              dados fictícios (inclui a agenda de exemplo)
app/templates/           telas HTML
app/static/              estilo.css, app.js e o logo
tests/                   testes automáticos (Python e JavaScript; o de JavaScript precisa do Node.js e é pulado sem ele)
```
