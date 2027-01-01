; User-scope Inno Setup installer for LocalCPA Desktop (Windows 10/11 x64).
; Installs strictly to {localappdata}\Programs\LocalCPA with NO UAC admin prompt required,
; so CPAs on locked-down firm laptops can install, upgrade, and uninstall cleanly.
;
; Build (after running packaging/build_windows.ps1):
;   iscc /DAppVersion=0.7.0 packaging\localcpa_windows.iss

#ifndef AppVersion
  #define AppVersion "0.7.0"
#endif

[Setup]
AppId={{8D4F6C2B-6C5E-4F18-9A1D-9C65E1B0A742}
AppName=LocalCPA
AppVersion={#AppVersion}
AppPublisher=LocalCPA Contributors
AppPublisherURL=https://github.com/mozap01/localcpa
AppSupportURL=https://github.com/mozap01/localcpa/issues
DefaultDirName={localappdata}\Programs\LocalCPA
DefaultGroupName=LocalCPA
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ChangesEnvironment=yes
OutputDir=..\dist
OutputBaseFilename=LocalCPA-Setup-{#AppVersion}-win64
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile=icons\localcpa.ico
UninstallDisplayIcon={app}\LocalCPA.exe
UninstallDisplayName=LocalCPA

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; Remove stale PyInstaller runtime DLLs/pyds before extracting an upgraded release
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\LocalCPA\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs restartreplace

[Icons]
Name: "{userprograms}\LocalCPA"; Filename: "{app}\LocalCPA.exe"; Comment: "LocalCPA Offline CPA Workbench (127.0.0.1 only)"
Name: "{userdesktop}\LocalCPA"; Filename: "{app}\LocalCPA.exe"; Tasks: desktopicon; Comment: "LocalCPA Offline CPA Workbench (127.0.0.1 only)"

[Registry]
; Register per-user App Paths so Win+R (`localcpa`) and `start localcpa` work with zero UAC
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\App Paths\localcpa.exe"; ValueType: string; ValueName: ""; ValueData: "{app}\LocalCPA.exe"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\App Paths\localcpa.exe"; ValueType: string; ValueName: "Path"; ValueData: "{app}"
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\App Paths\localcpa-mcp.exe"; ValueType: string; ValueName: ""; ValueData: "{app}\LocalCPA-mcp.exe"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\App Paths\localcpa-mcp.exe"; ValueType: string; ValueName: "Path"; ValueData: "{app}"

[Run]
Filename: "{app}\LocalCPA.exe"; Description: "Launch LocalCPA Offline Workbench now"; Flags: nowait postinstall skipifsilent

[Code]
procedure StopRunningLocalCPA();
var
  ResultCode: Integer;
begin
  // Windowless LocalCPA.exe and stdio LocalCPA-mcp.exe do not handle WM_CLOSE;
  // terminate them cleanly before upgrading or uninstalling so _internal\ files are never locked.
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /T /IM LocalCPA.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /T /IM LocalCPA-mcp.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

function NormalizePathSegment(const S: String): String;
begin
  Result := Trim(S);
  while (Length(Result) > 0) and (Result[Length(Result)] = '\') do
    Delete(Result, Length(Result), 1);
  Result := Lowercase(Result);
end;

procedure AddDirToUserPath(const DirPath: String);
var
  OrigPath, TargetNorm, Remaining, Segment, NewPath: String;
  P: Integer;
  Found: Boolean;
begin
  TargetNorm := NormalizePathSegment(DirPath);
  if TargetNorm = '' then
    Exit;

  OrigPath := '';
  RegQueryStringValue(HKCU, 'Environment', 'Path', OrigPath);

  Found := False;
  Remaining := OrigPath;
  while Remaining <> '' do
  begin
    P := Pos(';', Remaining);
    if P > 0 then
    begin
      Segment := Copy(Remaining, 1, P - 1);
      Delete(Remaining, 1, P);
    end
    else
    begin
      Segment := Remaining;
      Remaining := '';
    end;
    if NormalizePathSegment(Segment) = TargetNorm then
    begin
      Found := True;
      Break;
    end;
  end;

  if not Found then
  begin
    NewPath := Trim(OrigPath);
    while (Length(NewPath) > 0) and (NewPath[Length(NewPath)] = ';') do
      Delete(NewPath, Length(NewPath), 1);
    if NewPath = '' then
      NewPath := DirPath
    else
      NewPath := NewPath + ';' + DirPath;
    RegWriteExpandStringValue(HKCU, 'Environment', 'Path', NewPath);
  end;
end;

procedure RemoveDirFromUserPath(const DirPath: String);
var
  OrigPath, TargetNorm, Remaining, Segment, NewPath: String;
  P: Integer;
  Changed: Boolean;
begin
  TargetNorm := NormalizePathSegment(DirPath);
  if TargetNorm = '' then
    Exit;
  if not RegQueryStringValue(HKCU, 'Environment', 'Path', OrigPath) then
    Exit;

  Changed := False;
  NewPath := '';
  Remaining := OrigPath;
  while Remaining <> '' do
  begin
    P := Pos(';', Remaining);
    if P > 0 then
    begin
      Segment := Copy(Remaining, 1, P - 1);
      Delete(Remaining, 1, P);
    end
    else
    begin
      Segment := Remaining;
      Remaining := '';
    end;
    if NormalizePathSegment(Segment) = TargetNorm then
    begin
      Changed := True;
    end
    else if Trim(Segment) <> '' then
    begin
      if NewPath = '' then
        NewPath := Segment
      else
        NewPath := NewPath + ';' + Segment;
    end;
  end;

  if Changed then
    RegWriteExpandStringValue(HKCU, 'Environment', 'Path', NewPath);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopRunningLocalCPA();
  Result := '';
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    AddDirToUserPath(ExpandConstant('{app}'));
end;

function InitializeUninstall(): Boolean;
begin
  StopRunningLocalCPA();
  Result := True;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    RemoveDirFromUserPath(ExpandConstant('{app}'));
end;
