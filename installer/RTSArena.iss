; RTS-Arena 통합런처 설치 프로그램 (Inno Setup 6). 빌드: ISCC /DAppVersion=<버전> installer\RTSArena.iss
; (이 파일은 UTF-8 BOM 으로 저장한다 — 한글 문구)
;
; - 사용자 폴더에 설치한다 (관리자 권한 없이): %LOCALAPPDATA%\Programs\RTS-Arena
;   설정·게임 모듈은 예전과 같은 %LOCALAPPDATA%\RTS-Arena (설치 폴더와 다른 곳 — 지우지 않는다).
; - 자체 업데이트 = 통합런처가 이 설치 프로그램을 받아 /SILENT 로 실행하고 끝난다 (arena_core/updater.py).
;   설치 프로그램은 런처가 꺼질 때까지 기다렸다가 파일을 바꾸고 다시 띄운다.
; - /NOLAUNCH = 설치 뒤 런처를 띄우지 않는다 (빌드 검사용).

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{8B1F6C0E-5C0B-4E57-9B43-6C1E7F1D2A90}
AppName=RTS-Arena Launcher
AppVersion={#AppVersion}
AppVerName=RTS-Arena Launcher {#AppVersion}
AppPublisher=RTS-Arena
AppPublisherURL=https://github.com/japanoxx-afk/rts-arena-launcher
AppSupportURL=https://github.com/japanoxx-afk/rts-arena-launcher
DefaultDirName={localappdata}\Programs\RTS-Arena
DisableDirPage=auto
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=RTS-Arena-Setup
SetupIconFile=..\assets\app.ico
UninstallDisplayIcon={app}\RTS-Arena.exe
UninstallDisplayName=RTS-Arena Launcher
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
RestartApplications=no
VersionInfoVersion={#AppVersion}
VersionInfoCompany=RTS-Arena (github.com/japanoxx-afk)
VersionInfoDescription=RTS-Arena Launcher Setup
VersionInfoProductName=RTS-Arena Launcher
VersionInfoProductVersion={#AppVersion}

[Languages]
#ifdef Korean
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"
#endif
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; 지난 버전에만 있던 파일이 남지 않게 프로그램 파일 폴더를 비우고 새로 넣는다 (사용자 자료는 여기에 없다)
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\RTS-Arena\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\RTS-Arena"; Filename: "{app}\RTS-Arena.exe"
Name: "{autodesktop}\RTS-Arena"; Filename: "{app}\RTS-Arena.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\RTS-Arena.exe"; Parameters: "--installed-from ""{srcexe}"""; Description: "{cm:LaunchProgram,RTS-Arena}"; Flags: nowait postinstall shellexec; Check: ShouldLaunch

[Code]
function CmdLineHas(const S: String): Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), S) = 0 then
      Result := True;
end;

function ShouldLaunch: Boolean;
begin
  Result := not CmdLineHas('/NOLAUNCH');
end;

// 통합런처가 켜져 있으면 꺼질 때까지 기다린다 (런처는 켜져 있는 동안 이름 있는 뮤텍스 RTSArenaLauncher 를 쥔다).
// 자체 업데이트(/SILENT): 런처가 이 프로그램을 띄우고 곧 끝난다 → 최대 60초 기다린 뒤 진행.
// 직접 실행: 3초 뒤에도 켜져 있으면 끄라고 알린다.
function InitializeSetup: Boolean;
var
  Waited: Integer;
  Go: Boolean;
begin
  Result := True;
  Waited := 0;
  Go := True;
  while Go and CheckForMutexes('RTSArenaLauncher') do
  begin
    if WizardSilent then
    begin
      if Waited >= 60000 then
        Go := False;
    end
    else if Waited >= 3000 then
    begin
      if MsgBox('RTS-Arena 통합런처가 실행 중입니다.' + #13#10 + '런처를 끈 뒤(트레이 아이콘 → 종료) [확인]을 누르세요.',
                mbInformation, MB_OKCANCEL) = IDCANCEL then
      begin
        Result := False;
        Go := False;
      end;
      Waited := 0;
    end;
    if Go then
    begin
      Sleep(250);
      Waited := Waited + 250;
    end;
  end;
end;
