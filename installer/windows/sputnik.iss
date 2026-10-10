; Установщик Спутника для Windows (Inno Setup 6). Собирается в GitHub Actions: см. .github/workflows/build.yml.
; Кладёт код в %LOCALAPPDATA%\Sputnik, ставит Python и библиотеки (install.cmd), при необходимости — Ollama.
; Модели скачиваются при первом запуске окна (sputnik/firstrun.py).

#define AppVersion GetEnv("SPUTNIK_VERSION")

[Setup]
AppId={{8C2F7E1A-5B4D-4F7B-9E1A-53A7B1C0D2E4}
AppName=Спутник
AppVersion={#AppVersion}
AppPublisher=Спутник
DefaultDirName={localappdata}\Sputnik
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\..\dist
OutputBaseFilename=Sputnik-Setup-{#AppVersion}
SetupIconFile=..\icon.ico
UninstallDisplayIcon={app}\icon.ico
UninstallDisplayName=Спутник
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Значок на рабочем столе"

[Files]
Source: "..\..\stage\app\*"; DestDir: "{app}\app"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "..\..\stage\uv.exe"; DestDir: "{app}\bin"; Flags: ignoreversion
Source: "install.cmd"; DestDir: "{app}\bin"; Flags: ignoreversion
Source: "..\icon.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\Спутник"; Filename: "{app}\app\.venv\Scripts\sputnik-window.exe"; WorkingDir: "{app}\app"; IconFilename: "{app}\icon.ico"
Name: "{userdesktop}\Спутник"; Filename: "{app}\app\.venv\Scripts\sputnik-window.exe"; WorkingDir: "{app}\app"; IconFilename: "{app}\icon.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\bin\install.cmd"; StatusMsg: "Устанавливаю Python и компоненты Спутника (несколько минут)…"; Flags: waituntilterminated
Filename: "{app}\app\.venv\Scripts\sputnik-window.exe"; WorkingDir: "{app}\app"; Description: "Запустить Спутника"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
; программа, Python, библиотеки и модели; личные данные (%APPDATA%\Sputnik) остаются
Type: filesandordirs; Name: "{app}"

[Code]
var
  DownloadPage: TDownloadWizardPage;

function OllamaInstalled: Boolean;
begin
  Result := FileExists(ExpandConstant('{localappdata}\Programs\Ollama\ollama.exe'));
end;

procedure InitializeWizard;
begin
  DownloadPage := CreateDownloadPage(SetupMessage(msgWizardPreparing), 'Скачиваю Ollama — программу, в которой работает мозг Спутника…', nil);
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = wpReady) and not OllamaInstalled then begin
    DownloadPage.Clear;
    DownloadPage.Add('https://ollama.com/download/OllamaSetup.exe', 'OllamaSetup.exe', '');
    DownloadPage.Show;
    try
      try
        DownloadPage.Download;
      except
        MsgBox('Не удалось скачать Ollama: ' + GetExceptionMessage + #13#10 +
               'Спутник установится, а Ollama можно поставить позже с сайта ollama.com.', mbInformation, MB_OK);
      end;
    finally
      DownloadPage.Hide;
    end;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
begin
  if (CurStep = ssPostInstall) and not OllamaInstalled and FileExists(ExpandConstant('{tmp}\OllamaSetup.exe')) then begin
    WizardForm.StatusLabel.Caption := 'Устанавливаю Ollama…';
    Exec(ExpandConstant('{tmp}\OllamaSetup.exe'), '/SILENT /NORESTART', '', SW_SHOW, ewWaitUntilTerminated, ResultCode);
  end;
end;
