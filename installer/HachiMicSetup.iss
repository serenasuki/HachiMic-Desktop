; HachiMic Desktop Client - Inno Setup 6 Installer Script
; Builds a clean, lightweight (~5 MB) Windows installer + standard uninstaller.
; Runtime (Python 3.12, PyTorch, Qwen3-TTS, FFmpeg) installs inside {app} on first launch,
; so both standard Windows uninstall AND simply deleting the folder leave zero junk behind.

#define MyAppName "HachiMic 配音工作室"
#define MyAppVersion "1.2.0"
#define MyAppPublisher "HachiMic 桌面客户端"
#define MyAppURL "https://github.com/serenasuki/HachiMic-Desktop"
#define MyAppExeName "HachiMic配音工作室.exe"

[Setup]
AppId={{8F9D4A12-6C3B-4E2F-9A71-5B4E2D1C8A30}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
DefaultDirName={code:GetDefaultInstallDir}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist
OutputBaseFilename=HachiMic配音工作室_安装程序
SetupIconFile=..\client\app_icon.ico
UninstallDisplayIcon={app}\client\app_icon.ico
UninstallDisplayName={#MyAppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
AllowNoIcons=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
SetupWindowTitle=安装 {#MyAppName}
UninstallAppTitle=卸载 {#MyAppName}
UninstallAppFullTitle=卸载 {#MyAppName}
ButtonBack=< 上一步(&B)
ButtonNext=下一步(&N) >
ButtonInstall=立即安装(&I)
ButtonOK=确定
ButtonCancel=取消
ButtonYes=是(&Y)
ButtonNo=否(&N)
ButtonBrowse=浏览(&R)...
ButtonFinish=完成(&F)
WelcomeLabel1=欢迎安装 {#MyAppName}
WelcomeLabel2=本程序将在你的电脑上安装 {#MyAppName}（离线 AI 配音客户端）。%n%n所有运行环境与模型均保存在安装目录内，绿色干净；既可通过「卸载程序」卸载，也可直接删除整个文件夹。
WizardSelectDir=选择安装位置
SelectDirDesc=你想将 {#MyAppName} 安装到哪里？
SelectDirLabel3=安装程序将把 {#MyAppName} 安装到以下文件夹。
SelectDirBrowseLabel=建议安装在空间充足的磁盘（如 D:\HachiMic），点击「下一步」继续。
WizardSelectTasks=选择附加任务
SelectTasksDesc=你想同时执行哪些操作？
SelectTasksLabel2=选择安装 {#MyAppName} 时需要执行的附加任务，然后点击「下一步」。
WizardReady=准备安装
ReadyDesc=安装程序已准备好在你的电脑上安装 {#MyAppName}。
ReadyLabel1=准备就绪，点击「立即安装」开始安装 {#MyAppName}。
WizardInstalling=正在安装
InstallingLabel=正在安装 {#MyAppName}，请稍候…
FinishedHeadingLabel={#MyAppName} 安装完成！
FinishedLabel=首次启动会自动打开「硬件体检与一键安装向导」，按你的显卡自动配置运行环境与配音模型。
ClickFinish=点击「完成」退出安装向导。
ConfirmUninstall=确定要彻底卸载 %1 及其组件吗？
UninstalledAll=%1 已成功从你的电脑中移除。

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式（推荐）"; GroupDescription: "快捷方式："

[Files]
; Native zero-console launcher
Source: "..\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
; Fallback .bat launchers & guide
Source: "..\一键安装与体检.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\打开HachiMic配音工作室.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\关闭HachiMic配音工作室.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\新设备安装说明.txt"; DestDir: "{app}"; Flags: ignoreversion

; Desktop client engine & icons (exclude __pycache__)
Source: "..\client\*"; DestDir: "{app}\client"; Excludes: "__pycache__,*.pyc"; Flags: ignoreversion recursesubdirs createallsubdirs

; Fresh-device bootstrapper & wizard
Source: "..\installer\bootstrap.ps1"; DestDir: "{app}\installer"; Flags: ignoreversion
Source: "..\installer\setup_gui.py"; DestDir: "{app}\installer"; Flags: ignoreversion

; Portable HachiMic launchers only
Source: "..\launchers\start_hachimic.ps1"; DestDir: "{app}\launchers"; Flags: ignoreversion
Source: "..\launchers\stop_hachimic.ps1"; DestDir: "{app}\launchers"; Flags: ignoreversion

; Upstream HachiMic core + licenses + Gemini-style theme/catgirl assets (exclude caches & git)
Source: "..\HachiMic\*"; DestDir: "{app}\HachiMic"; Excludes: "__pycache__,*.pyc,.git,tests,mac"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\client\app_icon.ico"; Tasks: desktopicon
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\client\app_icon.ico"
Name: "{group}\硬件体检与一键安装"; Filename: "{app}\{#MyAppExeName}"; Parameters: "--setup"; IconFilename: "{app}\client\app_icon.ico"
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "立即启动 {#MyAppName}（首次自动进行硬件体检）"; Flags: nowait postinstall skipifsilent

[Code]
function GetDefaultInstallDir(Param: String): String;
begin
  if DirExists('D:\') then
    Result := 'D:\HachiMic'
  else
    Result := ExpandConstant('{localappdata}\HachiMic');
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  ResultCode: Integer;
  KeepData: Integer;
  RemoveEnv: Integer;
begin
  if CurUninstallStep = usUninstall then
  begin
    { Stop running HachiMic desktop process cleanly before deleting files }
    Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
         '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\launchers\stop_hachimic.ps1') + '"',
         '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  end;

  if CurUninstallStep = usPostUninstall then
  begin
    { Ask whether to also remove downloaded Python runtime, models & tools }
    if DirExists(ExpandConstant('{app}\venv-qwen')) or DirExists(ExpandConstant('{app}\models')) or DirExists(ExpandConstant('{app}\tools')) then
    begin
      RemoveEnv := MsgBox(
        '是否同时删除已下载的 Python 运行环境与 AI 配音模型（venv-qwen / models / tools）以释放全部磁盘空间？',
        mbConfirmation, MB_YESNO);
      if RemoveEnv = IDYES then
      begin
        DelTree(ExpandConstant('{app}\venv-qwen'), True, True, True);
        DelTree(ExpandConstant('{app}\models'), True, True, True);
        DelTree(ExpandConstant('{app}\tools'), True, True, True);
      end;
    end;

    { Ask whether to preserve user's generated audio takes & custom voices }
    if DirExists(ExpandConstant('{app}\hachimic-home')) then
    begin
      KeepData := MsgBox(
        '是否保留你的「自建音色、历史配音与设置（hachimic-home）」？' + #13#10 +
        '点「是」保留作品；点「否」彻底清空全部数据。',
        mbConfirmation, MB_YESNO);
      if KeepData = IDNO then
      begin
        DelTree(ExpandConstant('{app}\hachimic-home'), True, True, True);
      end;
    end;

    { Remove desktop shortcut created by setup wizard if any }
    DeleteFile(ExpandConstant('{userdesktop}\打开 HachiMic 配音工作室.lnk'));

    { Remove root directory if now empty }
    RemoveDir(ExpandConstant('{app}'));
  end;
end;
