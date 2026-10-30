# Como publicar uma versão do Espaço Luz (GitHub + instalador)

Este guia é para quem **desenvolve** o programa. Quem só usa a clínica recebe o instalador pronto
(`EspacoLuz-Setup-0.7.0.exe`) e não precisa de nada daqui.

## O que acontece quando você publica

1. Você muda o número em `app/versao.py` (ex.: `0.7.0` para `0.7.1`) e envia o código para o GitHub.
2. Você cria um **rótulo (tag)** com o mesmo número, `v0.7.1`.
3. O GitHub, sozinho, num computador Windows dele: confere se o rótulo bate com a versão, procura dados de pacientes
   e senhas, roda **todos** os testes, gera o `EspacoLuz.exe`, roda o **autoteste** nele, gera o instalador e
   **testa o instalador** (instalar, atualizar por cima, desinstalar) provando que os dados sobrevivem.
4. Só se tudo passar, ele publica o instalador na página **Releases**. Se qualquer etapa falhar, **nada é publicado**.

## Regra de ouro dos dados

O programa fica em `%LOCALAPPDATA%\Programs\Espaco Luz`. Os dados ficam em `%LOCALAPPDATA%\EspacoLuz`.
São pastas diferentes: instalar uma versão nova troca só a primeira. Ao abrir, o programa migra o banco, se for
preciso, e antes faz uma cópia de segurança (`antes-da-migracao-...db`, na pasta `backups`).
**Mesmo assim, faça um backup (menu Backup) antes de atualizar a clínica inteira.**

## Primeira vez: criar o repositório (uma vez só)

> Crie um repositório **novo**. Não mexa no repositório antigo `Espaco-luz-app` (Cloudflare) sem decidir isso antes.
> Recomendo **Private** (privado): o código não precisa ser público e o GitHub Actions continua funcionando.

1. No GitHub, **New repository** > nome `espaco-luz-desktop` > **Private** > **sem** README/gitignore/licença > Create.
2. Abra o PowerShell **dentro da pasta do projeto** (na pasta, Shift + botão direito > "Abrir no Terminal").
3. Confira se não há nada perigoso. Deve responder **"Nada suspeito encontrado."**:

```
.venv\Scripts\python.exe scripts\verificar_segredos.py
```

4. Envie o código:

```
git init -b main
git add .
git status
```

   Leia a lista do `git status`. **Não pode aparecer** nenhum `.db`, `.key`, `.eluzbak`, `.env` nem pasta `backups`,
   `logs` ou `dados`. Se aparecer, **pare** e peça ajuda. Se estiver tudo certo:

```
git commit -m "Espaço Luz Desktop 0.7.0"
git remote add origin https://github.com/SEU-USUARIO/espaco-luz-desktop.git
git push -u origin main
```

5. No GitHub, aba **Actions**: o fluxo **Testes** deve rodar e ficar verde.
6. Aba **Settings > Actions > General > Workflow permissions**: deixe **Read and write permissions** (o fluxo
   de publicação precisa para anexar o instalador na página Releases).

## Toda versão nova

1. Mude `VERSAO` em `app/versao.py` (por exemplo para `0.7.1`).
2. Rode os testes: `testar.bat`.
3. Envie:

```
git add .
git status
git commit -m "Versão 0.7.1: o que mudou"
git push
git tag v0.7.1
git push origin v0.7.1
```

4. Na aba **Actions**, acompanhe **Publicar versão**. Quando ficar verde, o instalador está em **Releases**.
5. Baixe o instalador e o arquivo `.sha256`. Para conferir que o arquivo não foi alterado no caminho:

```
Get-FileHash .\EspacoLuz-Setup-0.7.1.exe -Algorithm SHA256
```

   O resultado precisa ser igual ao que está no arquivo `.sha256`.

## Gerar o instalador no seu computador (sem GitHub)

1. Instale o **Inno Setup 6** (gratuito): https://jrsoftware.org/isdl.php
2. Rode `instalar.bat` (se ainda não rodou) e depois `gerar-instalador.bat`.
3. O instalador fica em `dist-instalador\`.

## Se o Windows reclamar do instalador

O instalador **não é assinado digitalmente** (assinatura custa dinheiro todo ano). Por isso o Windows pode mostrar
"O Windows protegeu o computador" (SmartScreen). Clique em **Mais informações > Executar assim mesmo**, só se
você baixou da página Releases do **seu** repositório. Se um dia for distribuir para muita gente, vale comprar
a assinatura.

## Nunca faça

- Nunca coloque senha, token ou chave dentro do código ou dos arquivos `.yml`.
- Nunca envie ao GitHub um banco `.db`, um backup `.eluzbak` ou fotos/documentos de pacientes.
- Nunca teste o instalador apagando a pasta `%LOCALAPPDATA%\EspacoLuz` da clínica.
