; Project Memory OS Windows 安装向导脚本（Inno Setup 6）
; 编译方式：ISCC.exe /DMyAppVersion=3.0.0 /DSourceDistDir=..\dist\ProjectMemoryOS /DOutputDir=..\release\v3.0.0 packaging\pmos_installer.iss

#ifndef MyAppVersion
  #define MyAppVersion "3.0.0"
#endif
#ifndef SourceDistDir
  #define SourceDistDir "..\dist\ProjectMemoryOS"
#endif
#ifndef OutputDir
  #define OutputDir "..\release\v3.0.0"
#endif

#define MyAppName "Project Memory OS"
#define MyAppExeName "ProjectMemoryOS.exe"
#define MyCliExeName "pmos.exe"
#define MyAppPublisher "Project Memory OS"
#define MyAppURL "https://github.com/phhde2006/ProjectMemoryOS"

[Setup]
AppId={{9A3E4C2D-7F18-4D5A-9B0C-4E1285F6A7B1}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
VersionInfoVersion={#MyAppVersion}.0
VersionInfoProductVersion={#MyAppVersion}.0
VersionInfoDescription=记忆工坊安装程序
LicenseFile=..\LICENSE
AppVerName={#MyAppName} v{#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}/releases
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
AllowNoIcons=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename=ProjectMemoryOS-v{#MyAppVersion}-win64-setup
SetupIconFile=..\app\desktop\resources\pmos.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName} v{#MyAppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ChangesEnvironment=yes
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "default"; MessagesFile: "compiler:Default.isl"

[Messages]
SetupWindowTitle=安装 - %1
WelcomeLabel1=欢迎使用 [name] 安装向导
WelcomeLabel2=即将在你的电脑上安装 [name/ver]（记忆工坊）。%n%n· 无需预先安装 Python，开箱即用%n· 个人数据与配置独立保存于 %LOCALAPPDATA%\ProjectMemoryOS，升级前请先备份资料%n· 内置桌面端 ProjectMemoryOS.exe 与命令行/MCP 工具 pmos.exe
SelectDirLabel3=安装向导将把 [name] 安装到以下文件夹。
SelectDirBrowseLabel=如需更改安装目录，请点击“浏览”。点击“下一步”继续。
SelectTasksLabel2=请选择在安装 [name] 时需要执行的附加任务：
ReadyLabel1=安装向导已准备就绪，即将开始安装 [name]。
FinishedHeadingLabel=[name] 安装完成
FinishedLabelNoIcons=[name] 已成功安装到你的电脑中。
FinishedLabel=[name] 已成功安装。你现在可以直接启动桌面端，或在终端运行 pmos.exe。
ClickFinish=点击“完成”退出安装向导。
ButtonNext=下一步(&N) >
ButtonBack=< 上一步(&B)
ButtonInstall=开始安装(&I)
ButtonCancel=取消
ButtonFinish=完成(&F)
ButtonBrowse=浏览(&R)...

[CustomMessages]
AdditionalIcons=快捷方式与环境变量：
CreateDesktopIcon=创建桌面快捷方式（可选）
AddCliToPath=将 pmos.exe 添加到当前用户 PATH 环境变量（便于终端与 MCP 调用）
LaunchProgram=立即启动 {#MyAppName}

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "addtopath"; Description: "{cm:AddCliToPath}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#SourceDistDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; AppUserModelID: "ProjectMemoryOS.Desktop"
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; AppUserModelID: "ProjectMemoryOS.Desktop"; Tasks: desktopicon

[Registry]
Root: HKA; Subkey: "Environment"; ValueType: expandsz; ValueName: "Path"; ValueData: "{olddata};{app}"; Tasks: addtopath; Check: NeedsAddPath(ExpandConstant('{app}'))

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram}"; Flags: nowait postinstall skipifsilent

[Code]
function NeedsAddPath(Param: string): boolean;
var
  OrigPath: string;
begin
  if not RegQueryStringValue(HKA, 'Environment', 'Path', OrigPath) then
  begin
    Result := True;
    exit;
  end;
  Result := Pos(';' + Uppercase(Param) + ';', ';' + Uppercase(OrigPath) + ';') = 0;
end;
