; Armonico for Windows: the installer (Inno Setup 7.1 or newer).
;
;   iscc windows\installer\armonico.iss                         (x64)
;   iscc /DArch=arm64 windows\installer\armonico.iss            (Windows on ARM)
;   iscc /DPublishDir=C:\path\to\publish windows\installer\armonico.iss
;
; One installer per processor (x64, arm64), each about 60 MB; one installer with both would
; be twice that for everyone. The payload is the single-file Armonico.exe published for that
; RuntimeIdentifier (bin\publish\<arch> unless PublishDir says otherwise).
;
; Setup asks who it is for. The default is the current user only, in
; %LOCALAPPDATA%\Programs\Armonico: no admin rights, no UAC prompt, and the in-app updater can
; run it silently. "All users" installs in Program Files after a UAC prompt; the updater then
; asks for the same approval. /CURRENTUSER and /ALLUSERS choose on the command line.
;
; Uninstalling removes everything Armonico ever wrote, like "purge" on Linux: the program,
; %LOCALAPPDATA%\Armonico (settings, songs, shortcuts, the lesson engine, the WebView2
; profile, downloaded updates), the "start with Windows" entry, the shortcuts, and the
; native libraries .NET unpacks to %TEMP%\.net\Armonico.
;
; The version comes from the repository's VERSION file, the same one the Linux version uses.

#ifndef Arch
  #define Arch "x64"
#endif
#if Arch != "x64" && Arch != "arm64"
  #error Arch is x64 or arm64
#endif
#ifndef PublishDir
  #define PublishDir AddBackslash(SourcePath) + "..\bin\publish\" + Arch
#endif
#ifndef AppVersion
  #define VersionHandle FileOpen(AddBackslash(SourcePath) + "..\..\VERSION")
  #define AppVersion Trim(FileRead(VersionHandle))
  #expr FileClose(VersionHandle)
  #undef VersionHandle
#endif
#define RepoRoot AddBackslash(SourcePath) + "..\.."
#define AppUrl "https://github.com/vestacorelabs/armonico"
; Must match Program.vb (MutexName, ExitEventName) and AppPaths.vb (the Run value).
#define AppMutex "VestaCoreLabs.Armonico"
#define ExitEvent "VestaCoreLabs.Armonico.Exit"
#define RunKey "Software\Microsoft\Windows\CurrentVersion\Run"
#define RunValue "Armonico"
#define AppGuid "2B716AD0-1C62-45B3-9417-C00536F1A893"
; The WebView2 Runtime (shows the lesson screen inside Armonico). Microsoft's client id for it,
; and its Evergreen bootstrapper, which installs the current version for this user.
#define WebView2Id "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
#define WebView2Url "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
; The Microsoft Visual C++ runtime the lesson engine's Python needs (vcruntime140.dll). It is not
; packed with Armonico: when Windows does not have it yet, Microsoft's own installer is fetched.
#define VCRedistUrl "https://aka.ms/vs/17/release/vc_redist." + Arch + ".exe"

[Setup]
; The AppId ties every version together: an update installs over the same entry.
; Never change it.
AppId={{{#AppGuid}}
AppName=Armonico
AppVersion={#AppVersion}
AppVerName=Armonico {#AppVersion}
AppPublisher=Vesta Core Labs
AppPublisherURL={#AppUrl}
AppSupportURL={#AppUrl}/issues
AppUpdatesURL={#AppUrl}/releases
AppCopyright=Copyright (c) 2026 Vesta Core Labs
VersionInfoCompany=Vesta Core Labs
VersionInfoProductName=Armonico
VersionInfoProductVersion={#AppVersion}
VersionInfoVersion={#AppVersion}
VersionInfoDescription=Armonico Setup
VersionInfoCopyright=Copyright (c) 2026 Vesta Core Labs
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
; {autopf} is %LOCALAPPDATA%\Programs for the current user and Program Files for all users
DefaultDirName={autopf}\Armonico
; No folder choice: uninstalling deletes the program folder with everything in it, so it must
; never be a folder that also holds other files (docs/windows.md lists only these two places)
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=no
; the Welcome page carries the large Armonico image
DisableWelcomePage=no
#if Arch == "arm64"
; Setup itself stays 32-bit (x86): Windows 10 on ARM runs x86 programs but not x64 ones.
; Armonico.exe is native ARM64 and installs in 64-bit mode.
ArchitecturesAllowed=arm64
ArchitecturesInstallIn64BitMode=arm64
#else
; a 64-bit Setup for a 64-bit program (Inno Setup 7). THandle in [Code] follows the bitness.
SetupArchitecture=x64
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
#endif
; The lesson screen's look: its page color behind every page (light, or dark when Windows is dark),
; Inno Setup's own Windows 11 controls on it, no bevel lines, and a matching title bar
WizardStyle=modern dynamic windows11 hidebevels includetitlebar
WizardBackColor=#f2f7fd
WizardBackColorDynamicDark=#0a1120
; Armonico's own art instead of the stock art: the lesson screen's banner (the brand's blue over a
; dark keyboard) and the icon on the rail's navy (drawn by windows/tools/make-wizard-images.py).
; Both are dark already, so the same files serve the dark appearance.
WizardImageFile=images\wizard-large-100.bmp,images\wizard-large-125.bmp,images\wizard-large-150.bmp,images\wizard-large-200.bmp
WizardImageFileDynamicDark=images\wizard-large-100.bmp,images\wizard-large-125.bmp,images\wizard-large-150.bmp,images\wizard-large-200.bmp
WizardSmallImageFile=images\wizard-small-100.bmp,images\wizard-small-125.bmp,images\wizard-small-150.bmp,images\wizard-small-200.bmp
WizardSmallImageFileDynamicDark=images\wizard-small-100.bmp,images\wizard-small-125.bmp,images\wizard-small-150.bmp,images\wizard-small-200.bmp
WizardImageStretch=no
SetupIconFile=..\Assets\armonico.ico
UninstallDisplayIcon={app}\Armonico.exe
UninstallDisplayName=Armonico
OutputDir=Output
OutputBaseFilename=Armonico-Setup-{#AppVersion}-{#Arch}
Compression=lzma2/max
SolidCompression=yes
; Armonico is closed by [Code] below, through its own exit signal, which also stops the
; lesson engine cleanly. The Restart Manager would only find the same process.
CloseApplications=no
RestartApplications=no
; The language is always asked first (Windows' own language is the one picked in advance),
; and it also becomes Armonico's language on its first start (ui_lang, see [Code])
ShowLanguageDialog=yes
LanguageDetectionMethod=uilanguage

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
; Hebrew.isl sets RightToLeft=yes, so the whole wizard is mirrored
Name: "he"; MessagesFile: "compiler:Languages\Hebrew.isl"

[CustomMessages]
en.AutoStartTask=Start Armonico with Windows (it waits next to the clock, so the alarm and the shortcuts work without opening it)
he.AutoStartTask=להפעיל את Armonico עם Windows (הוא ממתין ליד השעון, והשעון המעורר והקיצורים עובדים בלי לפתוח אותו)
en.StartupGroup=Startup:
en.ShortcutComment=Your piano talks back
he.ShortcutComment=הפסנתר שלך עונה
he.StartupGroup=הפעלה עם Windows:
en.WebView2Status=Installing Microsoft Edge WebView2 Runtime (used for the lessons)...
he.WebView2Status=מתקין את Microsoft Edge WebView2 Runtime (משמש לשיעורים)...
en.VCRedistStatus=Installing the Microsoft Visual C++ runtime (used for the lessons)...
he.VCRedistStatus=מתקין את Microsoft Visual C++ Runtime (משמש לשיעורים)...
en.BackupAsk=Save a backup of your songs and settings to the Desktop before Armonico is removed?
he.BackupAsk=לשמור גיבוי של השירים וההגדרות בשולחן העבודה לפני ש-Armonico יוסר?
en.BackupFailed=The backup could not be created. Uninstall anyway?
he.BackupFailed=לא ניתן היה ליצור את הגיבוי. להסיר בכל זאת?
en.StillRunning=Armonico is still running and did not close. Close it from its icon next to the clock (Exit), then run Setup again.
he.StillRunning=התוכנה Armonico עדיין פועלת ולא נסגרה. צריך לסגור אותה מהאייקון שליד השעון (יציאה) ולהריץ שוב את ההתקנה.
en.UpdateAsk=Armonico %1 is already installed on this computer.%n%nUpdate it to version %2? The settings, songs, shortcuts and lesson progress stay as they are.
he.UpdateAsk=במחשב הזה כבר מותקנת התוכנה Armonico בגרסה %1.%n%nלעדכן אותה לגרסה %2? ההגדרות, השירים, הקיצורים וההתקדמות בשיעורים נשארים כמו שהם.
en.RepairAsk=Armonico %1 is already installed on this computer.%n%nInstall it again over itself? The settings, songs, shortcuts and lesson progress stay as they are.
he.RepairAsk=במחשב הזה כבר מותקנת התוכנה Armonico בגרסה %1.%n%nלהתקין אותה מחדש מעל עצמה? ההגדרות, השירים, הקיצורים וההתקדמות בשיעורים נשארים כמו שהם.
en.UpdateButton=&Update
he.UpdateButton=&עדכון
en.UpdateReady=Setup is ready to update Armonico %1 to version %2.
he.UpdateReady=ההתקנה מוכנה לעדכן את Armonico מגרסה %1 לגרסה %2.
en.RepairReady=Setup is ready to install Armonico %1 again over itself.
he.RepairReady=ההתקנה מוכנה להתקין מחדש את Armonico %1 מעל עצמה.

[Tasks]
; both checked by default (the owner's choice); the "Launch Armonico" box at the end is too
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "autostart"; Description: "{cm:AutoStartTask}"; GroupDescription: "{cm:StartupGroup}"

[Files]
Source: "{#PublishDir}\Armonico.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#PublishDir}\shortcuts.conf"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#PublishDir}\songs\*"; DestDir: "{app}\songs"; Flags: ignoreversion recursesubdirs
Source: "{#RepoRoot}\LICENSE"; DestDir: "{app}"; DestName: "LICENSE.txt"; Flags: ignoreversion
Source: "{#RepoRoot}\NOTICE"; DestDir: "{app}"; DestName: "NOTICE.txt"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\Armonico"; Filename: "{app}\Armonico.exe"; Comment: "{cm:ShortcutComment}"
Name: "{autodesktop}\Armonico"; Filename: "{app}\Armonico.exe"; Tasks: desktopicon; Comment: "{cm:ShortcutComment}"

[Run]
; runasoriginaluser: after an all-users install Armonico must not start with admin rights
Filename: "{app}\Armonico.exe"; Description: "{cm:LaunchProgram,Armonico}"; Flags: nowait postinstall skipifsilent runasoriginaluser
; The in-app updater runs Setup with /VERYSILENT /RELAUNCH and expects Armonico back afterwards.
; That start is in [Code] (ssPostInstall), after WebView2 and the settings are in place: entries
; here without "postinstall" would run before them.

[UninstallDelete]
Type: filesandordirs; Name: "{localappdata}\Armonico"
Type: filesandordirs; Name: "{%TEMP}\.net\Armonico"

[Code]
const
  EVENT_MODIFY_STATE = $0002;

function OpenEvent(dwDesiredAccess: DWORD; bInheritHandle: BOOL; lpName: String): THandle;
  external 'OpenEventW@kernel32.dll stdcall';
function SetEvent(hEvent: THandle): BOOL;
  external 'SetEvent@kernel32.dll stdcall';
function CloseHandle(hObject: THandle): BOOL;
  external 'CloseHandle@kernel32.dll stdcall';

function RelaunchRequested: Boolean;
begin
  Result := Pos('/RELAUNCH', Uppercase(GetCmdTail)) > 0;
end;

function ArmonicoRunning: Boolean;
begin
  Result := CheckForMutexes('{#AppMutex}');
end;

function WaitUntilClosed(Tenths: Integer): Boolean;
var
  I: Integer;
begin
  for I := 1 to Tenths do
  begin
    if not ArmonicoRunning then
      Break;
    Sleep(100);
  end;
  Result := not ArmonicoRunning;
end;

{ Asks a running Armonico to close the way "Exit" in its tray menu does (Program.vb listens
  for this event). If it does not close within 15 seconds, it is ended, so that a silent
  update or an uninstall never stops halfway. }
function CloseArmonico: Boolean;
var
  H: THandle;
  Code: Integer;
begin
  Result := True;
  if not ArmonicoRunning then
    Exit;
  H := OpenEvent(EVENT_MODIFY_STATE, False, '{#ExitEvent}');
  if H <> 0 then
  begin
    SetEvent(H);
    CloseHandle(H);
  end;
  if WaitUntilClosed(150) then
    Exit;
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /T /IM Armonico.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Result := WaitUntilClosed(50);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if not CloseArmonico then
    Result := CustomMessage('StillRunning');
end;

var
  WasInstalled: Boolean;    { an earlier version was there when Setup started }
  InstalledVersion: String; { its version, from its uninstall entry }
  Updating: Boolean;        { the user chose to update it: the wizard goes straight to Ready }

const
  UninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{{#AppGuid}}_is1';

{ An Armonico already on this computer (for this user or for all users) is offered as an
  update: the same folder, the same choices, nothing of the user's data touched. "No" leaves
  Setup without changing anything. A silent run (the in-app updater) updates without asking. }
function InitializeSetup: Boolean;
begin
  Result := True;
  WasInstalled := RegValueExists(HKCU, UninstallKey, 'UninstallString') or RegValueExists(HKLM, UninstallKey, 'UninstallString');
  if not WasInstalled then
    Exit;
  if not RegQueryStringValue(HKCU, UninstallKey, 'DisplayVersion', InstalledVersion) then
    if not RegQueryStringValue(HKLM, UninstallKey, 'DisplayVersion', InstalledVersion) then
      InstalledVersion := '?';
  Updating := True;
  if WizardSilent then
    Exit;
  if InstalledVersion = '{#AppVersion}' then
    Result := MsgBox(FmtMessage(CustomMessage('RepairAsk'), [InstalledVersion]), mbConfirmation, MB_YESNO or MB_DEFBUTTON1) = IDYES
  else
    Result := MsgBox(FmtMessage(CustomMessage('UpdateAsk'), [InstalledVersion, '{#AppVersion}']), mbConfirmation, MB_YESNO or MB_DEFBUTTON1) = IDYES;
end;

{ An update skips the choices: the shortcuts and "start with Windows" stay as the user left
  them (Inno Setup reuses the earlier choices). It shows the welcome page, with Armonico's
  image beside it, saying what is updated, and its button is "Update", which installs at once
  (the Ready page is skipped). }
function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := Updating and ((PageID = wpSelectTasks) or (PageID = wpReady));
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if Updating and (CurPageID = wpWelcome) then
  begin
    WizardForm.NextButton.Caption := CustomMessage('UpdateButton');
    if InstalledVersion = '{#AppVersion}' then
      WizardForm.WelcomeLabel2.Caption := FmtMessage(CustomMessage('RepairReady'), [InstalledVersion])
    else
      WizardForm.WelcomeLabel2.Caption := FmtMessage(CustomMessage('UpdateReady'), [InstalledVersion, '{#AppVersion}']);
  end;
end;

{ WebView2 Runtime: Windows 11 has it, and so has nearly every Windows 10 with Edge. When it
  is missing, Microsoft's bootstrapper installs it for this user (no admin needed). Any failure
  is ignored: without it Armonico opens the lessons in the web browser instead. }
function WebView2Version(Root: Integer; Key: String): String;
begin
  if not RegQueryStringValue(Root, Key, 'pv', Result) then
    Result := '';
end;

function WebView2Installed: Boolean;
var
  V: String;
begin
  V := WebView2Version(HKLM, 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{#WebView2Id}');
  if (V = '') or (V = '0.0.0.0') then
    V := WebView2Version(HKLM, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{#WebView2Id}');
  if (V = '') or (V = '0.0.0.0') then
    V := WebView2Version(HKCU, 'Software\Microsoft\EdgeUpdate\Clients\{#WebView2Id}');
  Result := (V <> '') and (V <> '0.0.0.0');
end;

procedure EnsureWebView2;
var
  Code: Integer;
begin
  if WebView2Installed then
    Exit;
  Log('WebView2 Runtime not found, running the Evergreen bootstrapper');
  WizardForm.StatusLabel.Caption := CustomMessage('WebView2Status');
  try
    DownloadTemporaryFile('{#WebView2Url}', 'MicrosoftEdgeWebview2Setup.exe', '', nil);
    if not Exec(ExpandConstant('{tmp}\MicrosoftEdgeWebview2Setup.exe'), '/silent /install', '',
                SW_HIDE, ewWaitUntilTerminated, Code) then
      Log('The WebView2 bootstrapper did not start')
    else
      Log(Format('The WebView2 bootstrapper ended with code %d', [Code]));
  except
    Log('WebView2 was not installed: ' + GetExceptionMessage);
  end;
end;

{ The Microsoft Visual C++ runtime: Python, inside the lesson engine, needs vcruntime140.dll (and
  vcruntime140_1.dll on x64). Most PCs have it from other programs. When it is missing, Microsoft's
  installer for it is downloaded and run; it installs for the whole PC, so Windows asks for
  permission once. Any failure is ignored here: the app says so when the lessons start. }
function VCRuntimeInstalled: Boolean;
begin
  Result := FileExists(ExpandConstant('{sys}\vcruntime140.dll'));
#if Arch == "x64"
  Result := Result and FileExists(ExpandConstant('{sys}\vcruntime140_1.dll'));
#endif
end;

procedure EnsureVCRuntime;
var
  Code: Integer;
  Verb: String;
begin
  if VCRuntimeInstalled then
    Exit;
  Log('The Visual C++ runtime was not found, running Microsoft''s installer for it');
  WizardForm.StatusLabel.Caption := CustomMessage('VCRedistStatus');
  try
    DownloadTemporaryFile('{#VCRedistUrl}', 'vc_redist.exe', '', nil);
    { a per-user install runs without administrator rights: Windows asks once, for this installer only }
    if IsAdmin then
      Verb := ''
    else
      Verb := 'runas';
    if not ShellExec(Verb, ExpandConstant('{tmp}\vc_redist.exe'), '/install /quiet /norestart', '',
                     SW_HIDE, ewWaitUntilTerminated, Code) then
      Log(Format('The Visual C++ runtime installer did not run (error %d)', [Code]))
    else if VCRuntimeInstalled then
      Log('The Visual C++ runtime is installed')
    else
      Log('The Visual C++ runtime installer ended, but the runtime is still missing');
  except
    Log('The Visual C++ runtime was not installed: ' + GetExceptionMessage);
  end;
end;

{ Adds "Key=Value" to armonico.ini (one key=value per line, see MainForm.LoadSettings) when
  the key is not there yet. A setting the user already has is never changed. }
procedure SetSettingIfMissing(Key, Value: String);
var
  Ini: String;
  Lines: TArrayOfString;
  I: Integer;
begin
  Ini := ExpandConstant('{localappdata}\Armonico\armonico.ini');
  ForceDirectories(ExtractFileDir(Ini));
  if LoadStringsFromFile(Ini, Lines) then
    for I := 0 to GetArrayLength(Lines) - 1 do
      if Pos(Key + '=', Trim(Lines[I])) = 1 then
        Exit;
  SaveStringToFile(Ini, Key + '=' + Value + #13#10, True);
end;

procedure Relaunch;
var
  Code: Integer;
begin
  if RelaunchRequested then
    ExecAsOriginalUser(ExpandConstant('{app}\Armonico.exe'), '', '', SW_SHOWNORMAL, ewNoWait, Code);
end;

{ After the files are in place:
  - the language picked in the wizard becomes Armonico's language on its first start
    (ui_lang, the key the app's own language setting uses);
  - the "start with Windows" value is the same one the app's own setting writes (AppPaths.vb),
    so either place can turn it off again. When Setup turns it on, the app does not ask the
    same question again (autostart_asked). A silent update leaves both as the user last set them. }
procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep <> ssPostInstall then
    Exit;
  EnsureWebView2;
  EnsureVCRuntime;
  SetSettingIfMissing('ui_lang', ActiveLanguage);
  if WizardSilent and WasInstalled then
  begin
    Relaunch;
    Exit;
  end;
  if WizardIsTaskSelected('autostart') then
  begin
    RegWriteStringValue(HKCU, '{#RunKey}', '{#RunValue}', '"' + ExpandConstant('{app}\Armonico.exe') + '" --tray');
    SetSettingIfMissing('autostart_asked', '1');
  end
  else
    RegDeleteValue(HKCU, '{#RunKey}', '{#RunValue}');
  Relaunch;
end;


procedure DeleteWithRetries(Dir: String);
var
  I: Integer;
begin
  { WebView2 helper processes can hold their profile for a moment after Armonico closes }
  for I := 1 to 20 do
  begin
    if not DirExists(Dir) then
      Exit;
    DelTree(Dir, True, True, True);
    if not DirExists(Dir) then
      Exit;
    Sleep(250);
  end;
end;

{ Firewall rules that belong to Armonico: "Armonico MQTT", which the built-in broker for Home
  Assistant adds (LanBroker.vb), and the rules Windows itself creates for Armonico.exe when it
  asks whether to let it on the network ("Phones and tablets"). Looking needs no rights;
  removing does, so when there is something to remove and the uninstaller is not elevated,
  Windows asks once (UAC). Nothing is asked when there is nothing to remove. }
function CmdOk(Exe, Params: String): Boolean;
var
  Code: Integer;
begin
  Result := Exec(Exe, Params, '', SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0);
end;

procedure RemoveFirewallRules;
var
  Netsh, Exe, Py, Deletes: String;
  Code: Integer;
begin
  Netsh := ExpandConstant('{sys}\netsh.exe');
  Exe := ExpandConstant('{app}\Armonico.exe');
  Py := ExpandConstant('{localappdata}\Armonico\engine\python\python.exe');
  Deletes := '';
  if CmdOk(Netsh, 'advfirewall firewall show rule name="Armonico MQTT"') then
    Deletes := Deletes + ' & "' + Netsh + '" advfirewall firewall delete rule name="Armonico MQTT"';
  if CmdOk(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
       '-NoProfile -NonInteractive -Command "if (Get-NetFirewallApplicationFilter -ErrorAction SilentlyContinue | ' +
       'Where-Object { $_.Program -eq ''' + Exe + ''' -or $_.Program -eq ''' + Py + ''' }) { exit 0 } else { exit 1 }"') then
    Deletes := Deletes +
      ' & "' + Netsh + '" advfirewall firewall delete rule name=all program="' + Exe + '"' +
      ' & "' + Netsh + '" advfirewall firewall delete rule name=all program="' + Py + '"';
  if Deletes = '' then
    Exit;
  Deletes := Copy(Deletes, 4, Length(Deletes));      { without the first " & " }
  Log('Removing firewall rules: ' + Deletes);
  if IsAdmin then
    Exec(ExpandConstant('{cmd}'), '/c "' + Deletes + '"', '', SW_HIDE, ewWaitUntilTerminated, Code)
  else
    ShellExec('runas', ExpandConstant('{cmd}'), '/c "' + Deletes + '"', '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

{ Before everything is deleted: a backup of the songs and settings on the Desktop, if wanted.
  Armonico.exe writes it (--backup <folder>). Not asked in a silent uninstall. When the backup
  fails, the uninstall goes on only if the user says so: Abort, called from
  CurUninstallStepChanged(usUninstall), ends the uninstall before anything is removed. }
procedure OfferBackup;
var
  Code: Integer;
begin
  if UninstallSilent then
    Exit;
  if not FileExists(ExpandConstant('{app}\Armonico.exe')) or not DirExists(ExpandConstant('{localappdata}\Armonico')) then
    Exit;
  if MsgBox(CustomMessage('BackupAsk'), mbConfirmation, MB_YESNO or MB_DEFBUTTON1) <> IDYES then
    Exit;
  if not Exec(ExpandConstant('{app}\Armonico.exe'), '--backup "' + ExpandConstant('{userdesktop}') + '"', '',
              SW_SHOWNORMAL, ewWaitUntilTerminated, Code) or (Code <> 0) then
    if MsgBox(CustomMessage('BackupFailed'), mbError, MB_YESNO or MB_DEFBUTTON2) <> IDYES then
      Abort;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  case CurUninstallStep of
    usUninstall:
      begin
        CloseArmonico;
        OfferBackup;
      end;
    usPostUninstall:
      begin
        RegDeleteValue(HKCU, '{#RunKey}', '{#RunValue}');
        DeleteWithRetries(ExpandConstant('{localappdata}\Armonico'));
        DeleteWithRetries(ExpandConstant('{%TEMP}\.net\Armonico'));
        { only a folder of Armonico's own: one given with /DIR= may hold other files too }
        if CompareText(ExtractFileName(RemoveBackslashUnlessRoot(ExpandConstant('{app}'))), 'Armonico') = 0 then
          DeleteWithRetries(ExpandConstant('{app}'));
        RemoveFirewallRules;
      end;
  end;
end;
