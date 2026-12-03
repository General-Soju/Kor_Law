#define MyApp "BimOn-Law"
#define MyVer "2.2.4"
#define MyPub "JungGeun Park (소주장군)"
[Setup]
AppId={{F92FE2E5-7CB7-4C08-A857-68DF223E9291}
AppName={#MyApp}
AppVersion={#MyVer}
AppPublisher={#MyPub}
AppPublisherURL=https://github.com/General-Soju/Kor_Law
AppSupportURL=mailto:sojunbeer119@gmail.com
DefaultDirName={localappdata}\Programs\{#MyApp}
DefaultGroupName={#MyApp}
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
DisableDirPage=no
OutputDir=Output
OutputBaseFilename=BimOn-Law_Setup_{#MyVer}
SetupIconFile=..\icon.ico
UninstallDisplayIcon={app}\BimOn-Law.exe
UninstallDisplayName={#MyApp} {#MyVer}
VersionInfoVersion={#MyVer}
VersionInfoCompany={#MyPub}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
[Languages]
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"
[Tasks]
Name: "desktopicon"; Description: "바탕화면 바로가기"; GroupDescription: "바로가기:"; Flags: unchecked
[Files]
Source: "..\dist\BimOn-Law\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
[InstallDelete]
; Only bundled runtime files: remove obsolete dependency versions on upgrade.
; User configuration and law data are stored outside this directory.
Type: filesandordirs; Name: "{app}\_internal"
[Icons]
Name: "{group}\BimOn-Law"; Filename: "{app}\BimOn-Law.exe"; Comment: "법령 관리 콘솔"
Name: "{group}\BimOn-Law 제거"; Filename: "{uninstallexe}"
Name: "{autodesktop}\BimOn-Law"; Filename: "{app}\BimOn-Law.exe"; Tasks: desktopicon
[Run]
Filename: "{app}\BimOn-Law.exe"; Description: "BimOn-Law 시작 (설정 및 자료 가져오기)"; Flags: nowait postinstall skipifsilent
[UninstallRun]
Filename: "{app}\BimOn-Law-MCP.exe"; Parameters: "unregister-mcp"; RunOnceId: "BimOnLawUnregister"; Flags: runhidden waituntilterminated
[Code]
var
  ConnectPage, InstallPage: TInputOptionWizardPage;

function CliFound(Name: String): Boolean;
begin
  Result := (FileSearch(Name + '.exe', GetEnv('PATH')) <> '') or
            (FileSearch(Name + '.cmd', GetEnv('PATH')) <> '') or
            FileExists(ExpandConstant('{userappdata}\npm\') + Name + '.cmd') or
            FileExists(AddBackslash(GetEnv('USERPROFILE')) + '.local\bin\' + Name + '.exe');
end;

function FoundText(Found: Boolean): String;
begin
  if Found then Result := ' [설치 흔적 감지]' else Result := ' [미감지 / 설치 후 등록 가능]';
end;

procedure InitializeWizard();
var ClaudeDesktop, ClaudeCode, CodexDesktop, CodexCli, GeminiCli: Boolean;
begin
  ClaudeDesktop := FileExists(ExpandConstant('{localappdata}\AnthropicClaude\claude.exe')) or
    DirExists(ExpandConstant('{userappdata}\Claude'));
  ClaudeCode := CliFound('claude');
  CodexDesktop := DirExists(ExpandConstant('{localappdata}\Programs\Codex'));
  CodexCli := CliFound('codex');
  GeminiCli := CliFound('gemini');
  InstallPage := CreateInputOptionPage(wpSelectTasks, 'AI 클라이언트 설치 (선택)',
    '설치할 앱만 선택하세요. 기존 앱을 재설치할 필요는 없습니다.',
    'WinGet 또는 Node.js/npm이 필요합니다. 미준비 시 설치 로그에서 안내합니다. 계정 로그인은 각 앱에서 직접 진행합니다. Codex Desktop은 공식 배포 페이지에서 설치하며 Gemini 웹/데스크톱은 자동 연결 대상이 아닙니다.', False, False);
  InstallPage.Add('Claude Desktop 설치 (WinGet)');
  InstallPage.Add('Claude Code CLI 설치 (WinGet)');
  InstallPage.Add('Codex CLI 설치 (Node.js/npm 필요)');
  InstallPage.Add('Gemini CLI 설치 (Node.js/npm 필요)');
  InstallPage.Add('Node.js LTS 설치 (Codex/Gemini CLI용, WinGet 필요)');
  ConnectPage := CreateInputOptionPage(InstallPage.ID, 'MCP 연결 자동 등록',
    'BimOn-Law 자료를 사용할 AI 앱을 체크하세요.',
    '기존 설정을 보존하고 BimOn-Law 항목을 추가합니다. 앱 설치를 선택했다면 해당 연결도 체크하세요. 감지는 참고용이며 실제 호출 성공을 뜻하지 않습니다. 등록 후 AI 앱을 완전히 종료하고 다시 실행하세요.', False, False);
  ConnectPage.Add('Claude Desktop' + FoundText(ClaudeDesktop));
  ConnectPage.Add('Claude Code CLI' + FoundText(ClaudeCode));
  ConnectPage.Add('Codex Desktop (CLI와 설정 공유)' + FoundText(CodexDesktop));
  ConnectPage.Add('Codex CLI' + FoundText(CodexCli));
  ConnectPage.Add('Gemini CLI' + FoundText(GeminiCli));
  // Silent installs never change AI settings implicitly.
  if not WizardSilent then begin
    ConnectPage.Values[0] := ClaudeDesktop;
    ConnectPage.Values[1] := ClaudeCode;
    ConnectPage.Values[2] := CodexDesktop;
    ConnectPage.Values[3] := CodexCli;
    ConnectPage.Values[4] := GeminiCli;
  end;
end;

procedure AppendId(var Values: String; Id: String);
begin
  if Values <> '' then Values := Values + ',';
  Values := Values + Id;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var ConnectIds, InstallIds, Params, ReportFile: String; ResultCode: Integer;
begin
  if CurStep = ssPostInstall then begin
    ConnectIds := ''; InstallIds := '';
    if InstallPage.Values[4] then AppendId(InstallIds, 'node-lts');
    if ConnectPage.Values[0] then AppendId(ConnectIds, 'claude-desktop');
    if ConnectPage.Values[1] then AppendId(ConnectIds, 'claude-code');
    if ConnectPage.Values[2] then AppendId(ConnectIds, 'codex-desktop');
    if ConnectPage.Values[3] then AppendId(ConnectIds, 'codex-cli');
    if ConnectPage.Values[4] then AppendId(ConnectIds, 'gemini-cli');
    if InstallPage.Values[0] then AppendId(InstallIds, 'claude-desktop');
    if InstallPage.Values[1] then AppendId(InstallIds, 'claude-code');
    if InstallPage.Values[2] then AppendId(InstallIds, 'codex-cli');
    if InstallPage.Values[3] then AppendId(InstallIds, 'gemini-cli');
    if (ConnectIds <> '') or (InstallIds <> '') then begin
      ForceDirectories(ExpandConstant('{localappdata}\BimOn-Law'));
      ReportFile := ExpandConstant('{localappdata}\BimOn-Law\client-setup.log');
      Params := 'setup-clients --clients "' + ConnectIds + '" --install "' + InstallIds + '" --report "' + ReportFile + '"';
      if not Exec(ExpandConstant('{app}\BimOn-Law-MCP.exe'), Params, '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
        ResultCode := -1;
      if (ResultCode <> 0) and not WizardSilent then
        MsgBox('BimOn-Law 설치는 완료했습니다. 일부 AI 설치/연결 작업을 완료하지 못했습니다.' + #13#10 + '설정 → 고급에서 상태를 확인하세요.' + #13#10 + ReportFile, mbInformation, MB_OK);
    end;
  end;
end;
