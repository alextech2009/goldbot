; Inno Setup script (FR-PKG-01/02/06): packages the PyInstaller one-folder
; build at dist\GoldBot into a per-user installer with a desktop shortcut,
; a Start Menu entry and a clean uninstaller, and warns (without blocking)
; if no MetaTrader 5 terminal is found on the machine.
;
; Built by build.py, which passes the version with:
;   iscc build_packaging\installer.iss /DMyAppVersion=0.8.0 /DMyAppSourceDir=dist\GoldBot
; Run by hand for testing, it falls back to the two defaults below.
#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif
#ifndef MyAppSourceDir
  #define MyAppSourceDir "dist\GoldBot"
#endif

#define MyAppName "GoldBot"
#define MyAppExeName "GoldBot.exe"
#define MyAppPublisher "GoldBot"

[Setup]
AppId={{B6E2B6D0-6E2E-4C8D-9B7B-5E6C6E1E2F31}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
; Per-user install under %LOCALAPPDATA%\Programs — no admin elevation
; needed, matching FR-PKG-06's installed-mode data location being per-user
; too (%LOCALAPPDATA%\GoldBot\).
DefaultDirName={autopf}\{#MyAppName}
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
DefaultGroupName={#MyAppName}
OutputDir=installer_output
OutputBaseFilename=GoldBot-Setup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
; Uninstalling removes only what was installed under {app} — it never
; touches %LOCALAPPDATA%\GoldBot\ (the user's database, settings, logs
; and backups), so an uninstall/reinstall never loses trading history.
UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional shortcuts:"

[Files]
Source: "{#MyAppSourceDir}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName}"; Flags: nowait postinstall skipifsilent

[Code]
function MT5Found(): Boolean;
var
  FindRec: TFindRec;
  Roots: array[0..1] of String;
  i: Integer;
begin
  Result := False;
  Roots[0] := ExpandConstant('{commonpf}');
  Roots[1] := ExpandConstant('{commonpf32}');
  for i := 0 to 1 do begin
    if (Roots[i] <> '') and FindFirst(Roots[i] + '\*MetaTrader 5*\terminal64.exe', FindRec) then begin
      Result := True;
      FindClose(FindRec);
      break;
    end;
  end;
end;

procedure CurPageChanged(CurPageID: Integer);
var
  ErrorCode: Integer;
begin
  // FR-PKG-02: not a blocker — GoldBot runs fine against the mock client
  // without MT5 installed (section 1.3) — just a heads-up so a trader who
  // does want live trading knows to go install their broker's terminal.
  if (CurPageID = wpReady) and not MT5Found() then begin
    if MsgBox('No MetaTrader 5 terminal was found on this computer.' + #13#10 + #13#10 +
      'GoldBot can still run against its built-in mock data for testing, but live ' +
      'trading needs MT5 installed and logged in to your broker account.' + #13#10 + #13#10 +
      'Open the MetaTrader 5 download page now?', mbConfirmation, MB_YESNO) = IDYES then
      ShellExec('open', 'https://www.metatrader5.com/en/download', '', '', SW_SHOW, ewNoWait, ErrorCode);
  end;
end;
