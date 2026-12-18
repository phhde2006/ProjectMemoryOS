<#
.SYNOPSIS
    在 Windows 桌面创建 Project Memory OS 无控制台黑框快捷方式（兼容 PowerShell 5.1+）。

.DESCRIPTION
    默认在当前用户桌面生成 "Project Memory OS.lnk"，通过虚拟环境 pythonw.exe
    直接启动 PySide6 中文桌面客户端，不弹出命令行黑框，并关联专属多分辨率图标。

.EXAMPLE
    .\scripts\create_desktop_shortcut.ps1
.EXAMPLE
    .\scripts\create_desktop_shortcut.ps1 -ShortcutName "个人AI资产中枢"
#>
[CmdletBinding()]
param(
    [string]$ShortcutName = "Project Memory OS",
    [string]$OutputDir = "",
    [string]$VenvDir = ".venv"
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$VenvPath = if ([System.IO.Path]::IsPathRooted($VenvDir)) {
    $VenvDir
} else {
    Join-Path $ProjectRoot $VenvDir
}

$PythonW = Join-Path $VenvPath "Scripts\pythonw.exe"
$LaunchScript = Join-Path $ProjectRoot "scripts\run_desktop.py"
$VbsLauncher = Join-Path $ProjectRoot "scripts\launch_desktop.vbs"
$IconPath = Join-Path $ProjectRoot "app\desktop\resources\pmos.ico"
$WScriptExe = Join-Path $env:SystemRoot "System32\wscript.exe"

if (-not (Test-Path $PythonW)) {
    throw "未找到虚拟环境无控制台解释器（$PythonW）。请先运行 .\scripts\install.ps1 完成安装。"
}
if (-not (Test-Path $LaunchScript)) {
    throw "未找到桌面启动脚本（$LaunchScript）。"
}
if (-not (Test-Path $VbsLauncher)) {
    throw "未找到静默启动包装器（$VbsLauncher）。"
}

$TargetDir = if ([string]::IsNullOrWhiteSpace($OutputDir)) {
    [Environment]::GetFolderPath("Desktop")
} else {
    $OutputDir
}

if (-not (Test-Path $TargetDir)) {
    New-Item -ItemType Directory -Path $TargetDir -Force | Out-Null
}

$ShortcutFile = Join-Path $TargetDir ("{0}.lnk" -f $ShortcutName)

$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut($ShortcutFile)
$Shortcut.TargetPath = $WScriptExe
$Shortcut.Arguments = ('//B "{0}"' -f $VbsLauncher)
$Shortcut.WorkingDirectory = $ProjectRoot
$Shortcut.Description = "Project Memory OS — 个人跨项目 AI 资产中枢"
$Shortcut.WindowStyle = 1
if (Test-Path $IconPath) {
    $Shortcut.IconLocation = ("{0},0" -f $IconPath)
}
$Shortcut.Save()

# 通知 Windows Shell 刷新桌面与任务栏图标缓存，确保新图标即时生效
try {
    $shellNotifySig = @"
[DllImport("shell32.dll", CharSet = CharSet.Auto, SetLastError = true)]
public static extern void SHChangeNotify(int wEventId, uint uFlags, IntPtr dwItem1, IntPtr dwItem2);
"@
    if (-not ("PmosShellNotify.NativeMethods" -as [type])) {
        Add-Type -MemberDefinition $shellNotifySig -Name "NativeMethods" -Namespace "PmosShellNotify" | Out-Null
    }
    [PmosShellNotify.NativeMethods]::SHChangeNotify(0x08000000, 0x0000, [IntPtr]::Zero, [IntPtr]::Zero)
} catch {
    Write-Warning ("通知 Windows 刷新图标缓存时出现非致命提示：{0}" -f $_.Exception.Message)
}

Write-Host "已生成桌面快捷方式：$ShortcutFile" -ForegroundColor Green
Write-Host "  目标程序：$($Shortcut.TargetPath)"
Write-Host "  启动参数：$($Shortcut.Arguments)"
Write-Host "  工作目录：$($Shortcut.WorkingDirectory)"
Write-Host "  图标位置：$($Shortcut.IconLocation)"
