; Instalador do Espaço Luz (Inno Setup 6).
; Gerar:  iscc /DVersao=0.7.0 installer\espacoluz.iss     (a pasta dist\EspacoLuz precisa existir)
;
; REGRA DE OURO: este instalador só mexe na pasta do PROGRAMA. A pasta dos DADOS
; (%LOCALAPPDATA%\EspacoLuz: banco, backups, registros) nunca é copiada, substituída nem apagada,
; nem ao atualizar e nem ao desinstalar. Por isso NÃO existe aqui nenhuma seção [InstallDelete] ou
; [UninstallDelete] apontando para essa pasta (há um teste automático que garante isso).

#ifndef Versao
  #define Versao "0.0.0"
#endif

[Setup]
; Mesmo AppId em todas as versões = o instalador novo atualiza o programa já instalado.
AppId={{3827A45A-ED0C-4402-9164-C56FF5B81ED6}
AppName=Espaço Luz
AppVersion={#Versao}
AppVerName=Espaço Luz {#Versao}
AppPublisher=Espaço Luz - Neuropsicologia e Autismo
VersionInfoVersion={#Versao}
DefaultDirName={autopf}\Espaco Luz
DefaultGroupName=Espaço Luz
DisableProgramGroupPage=yes
; Instala só para o usuário atual: não pede senha de administrador do Windows.
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist-instalador
OutputBaseFilename=EspacoLuz-Setup-{#Versao}
SetupIconFile=..\app\static\logo.ico
UninstallDisplayIcon={app}\EspacoLuz.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "atalho_area"; Description: "Criar um atalho na área de trabalho"; GroupDescription: "Atalhos:"

[Files]
Source: "..\dist\EspacoLuz\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Espaço Luz"; Filename: "{app}\EspacoLuz.exe"; IconFilename: "{app}\EspacoLuz.exe"
Name: "{autodesktop}\Espaço Luz"; Filename: "{app}\EspacoLuz.exe"; IconFilename: "{app}\EspacoLuz.exe"; Tasks: atalho_area

[Run]
Filename: "{app}\EspacoLuz.exe"; Description: "Abrir o Espaço Luz agora"; Flags: nowait postinstall skipifsilent

[Code]
// Atenção: no Inno Setup, linha que COMEÇA com "#" é lida como comando do pré-processador.
// Por isso a quebra de linha vem desta função e nunca de "#13#10" no começo de uma linha.
function QuebraDeLinha: String;
begin
  Result := #13#10;
end;

function WebView2Instalado: Boolean;
var
  VersaoRuntime: String;
begin
  Result :=
    RegQueryStringValue(HKLM, 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', VersaoRuntime) or
    RegQueryStringValue(HKLM, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', VersaoRuntime) or
    RegQueryStringValue(HKCU, 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', VersaoRuntime);
  if Result then
    Result := (VersaoRuntime <> '') and (VersaoRuntime <> '0.0.0.0');
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and (not WizardSilent) and (not WebView2Instalado) then
    MsgBox('O Espaço Luz foi instalado, mas este computador parece não ter o "Microsoft Edge WebView2", ' +
           'que o programa usa para desenhar a janela.' + QuebraDeLinha + QuebraDeLinha +
           'Ele já vem no Windows 11 e no Windows 10 atualizado. Se o programa não abrir, instale o ' +
           '"WebView2 Runtime" (gratuito, no site da Microsoft) e tente de novo.', mbInformation, MB_OK);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usDone) and (not UninstallSilent) then
    MsgBox('O programa foi removido, mas os seus DADOS (pacientes, agenda, relatórios e backups) foram mantidos em:' +
           QuebraDeLinha + ExpandConstant('{localappdata}\EspacoLuz') + QuebraDeLinha + QuebraDeLinha +
           'Eles só serão apagados se você apagar essa pasta por conta própria.', mbInformation, MB_OK);
end;
