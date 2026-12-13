; SSH Vault — per-user installer (no administrator rights). Build: ISCC.exe /DAppVersion=2.4.0 packaging\installer.iss
; The installer is NOT code-signed unless you sign it yourself; Windows SmartScreen will warn on first run.

#ifndef AppVersion
  #define AppVersion "2.4.0"
#endif
#define AppName "SSH Vault"
#define AppExe "SSHVault.exe"

[Setup]
AppId={{6F4C3B1E-5A2D-4E8B-9C71-2D3A8F5B9E40}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=SSH Vault
DefaultDirName={localappdata}\Programs\{#AppName}
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=
OutputDir=..\dist\installer
OutputBaseFilename=SSHVault-Setup-{#AppVersion}
SetupIconFile=..\build\assets\sshvault.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; A running copy is asked to exit in [Code] (CloseRunningApp) instead of AppMutex, which can only refuse.
CloseApplications=no
RestartApplications=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
VersionInfoVersion={#AppVersion}

[Tasks]
Name: "startup"; Description: "Start SSH Vault in the tray when I sign in"; GroupDescription: "Options:"
Name: "cli"; Description: "Add terminal commands (type a server's command, e.g. webserver, in any terminal)"; GroupDescription: "Options:"; Flags: unchecked
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Options:"; Flags: unchecked

[Files]
Source: "..\dist\SSHVault\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; remove files of the previous version (user data lives in %APPDATA%\SSHVault and is never touched)
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{userprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; AppUserModelID: "SSHVault"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Parameters: "--configure startup=on"; Tasks: startup; Flags: runhidden waituntilterminated
Filename: "{app}\{#AppExe}"; Parameters: "--configure startup=off"; Tasks: not startup; Flags: runhidden waituntilterminated
Filename: "{app}\{#AppExe}"; Parameters: "--configure cli=on"; Tasks: cli; Flags: runhidden waituntilterminated
Filename: "{app}\{#AppExe}"; Description: "Open SSH Vault"; Flags: nowait postinstall skipifsilent

[Code]
const
  NL = #13#10;

var
  DeleteData: Boolean;

const
  Mutex = 'SSHVault-SingleInstance';
  UninstKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{6F4C3B1E-5A2D-4E8B-9C71-2D3A8F5B9E40}_is1';

{ Ask a running SSH Vault (tray app) to exit through its own command line, so files can be replaced. }
function CloseRunningApp(SvExe: String; Silent: Boolean): Boolean;
var
  Code, I: Integer;
begin
  Result := True;
  if not CheckForMutexes(Mutex) then
    exit;
  if not Silent then
    if MsgBox('SSH Vault is running. It will be closed now; open sessions and port forwards will be disconnected.',
              mbConfirmation, MB_OKCANCEL) = IDCANCEL then
    begin
      Result := False;
      exit;
    end;
  if FileExists(SvExe) then
    Exec(SvExe, 'quit', '', SW_HIDE, ewWaitUntilTerminated, Code);
  for I := 0 to 50 do
  begin
    if not CheckForMutexes(Mutex) then
      exit;
    Sleep(200);
  end;
  if not Silent then
    MsgBox('SSH Vault is still running. Exit it from its tray icon (right-click > Exit) and try again.', mbError, MB_OK);
  Result := False;
end;

function InitializeSetup(): Boolean;
var
  Dir: String;
begin
  if not RegQueryStringValue(HKCU, UninstKey, 'Inno Setup: App Path', Dir) then
    Dir := ExpandConstant('{localappdata}\Programs\{#AppName}');
  Result := CloseRunningApp(AddBackslash(Dir) + 'sv.exe', WizardSilent());
end;

function InitializeUninstall(): Boolean;
begin
  DeleteData := False;
  if not CloseRunningApp(ExpandConstant('{app}\sv.exe'), UninstallSilent()) then
  begin
    Result := False;
    exit;
  end;
  if not UninstallSilent() then
    DeleteData := MsgBox('Also delete your SSH Vault data?' + NL + NL +
      'This permanently deletes your encrypted vault (all saved servers, passwords and keys), trusted host keys, ' +
      'the activity log, settings and automatic snapshots in:' + NL + ExpandConstant('{userappdata}\SSHVault') +
      NL + NL + 'Choose No to keep them (recommended if you will reinstall or have no backup).',
      mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
  Result := True;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Code: Integer;
  Params: String;
begin
  if CurUninstallStep = usUninstall then
  begin
    Params := '--uninstall-cleanup';
    if DeleteData then
      Params := Params + ' --delete-data';
    Exec(ExpandConstant('{app}\{#AppExe}'), Params, '', SW_HIDE, ewWaitUntilTerminated, Code);
  end;
end;
