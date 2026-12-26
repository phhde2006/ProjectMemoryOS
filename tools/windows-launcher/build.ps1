# 使用本机 .NET Framework、Visual C++ 和 Windows SDK，不下载依赖，也不嵌入用户数据。
[CmdletBinding()]
param([switch]$StageOnly)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$exe = Join-Path $root 'ProjectMemoryOS.exe'
$desktop = Join-Path $root 'ProjectMemoryOS.Desktop.exe'
$build = Join-Path $PSScriptRoot 'build'
$launcherBuild = Join-Path $build 'ProjectMemoryOS.exe'
$desktopBuild = Join-Path $build 'ProjectMemoryOS.Desktop.exe'
$python = Join-Path $root '.venv\Scripts\python.exe'
$vswhere = Join-Path "${env:ProgramFiles(x86)}" 'Microsoft Visual Studio\Installer\vswhere.exe'
$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$icon = Join-Path $root 'app\desktop\resources\pmos.ico'
$space = Join-Path $PSScriptRoot 'space.png'
$manifest = Join-Path $PSScriptRoot 'launcher.manifest'
if (!(Test-Path -LiteralPath $csc -PathType Leaf)) { throw 'Missing .NET Framework x64 compiler.' }
if (!(Test-Path -LiteralPath $space -PathType Leaf)) { throw 'Missing tools/windows-launcher/space.png.' }
if (!(Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Missing project virtual environment.' }
if (!(Test-Path -LiteralPath $vswhere -PathType Leaf)) { throw 'Visual Studio with C++ Build Tools and Windows SDK required.' }
$installation = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (!$installation) { throw 'Missing Visual Studio x64 C++ Build Tools.' }
foreach ($target in @($exe, $desktop)) {
    if ((Test-Path -LiteralPath $target) -and ((Get-Item -LiteralPath $target).VersionInfo.FileDescription -ne '记忆工坊 · Project Memory OS')) {
        throw "Unexpected executable at $target. Refusing to overwrite."
    }
}
New-Item -Path $build -ItemType Directory -Force | Out-Null
Push-Location -LiteralPath $PSScriptRoot
try {
    & .\build-host.cmd $installation
    if ($LASTEXITCODE -ne 0) { throw "Native compiler exit code $LASTEXITCODE" }
} finally {
    Pop-Location
}
$compilerArgs = @('/nologo','/target:winexe','/platform:x64','/optimize+','/warnaserror+','/codepage:65001',
    '/reference:System.Windows.Forms.dll','/reference:System.Drawing.dll','/reference:System.Management.dll',
    "/win32manifest:$manifest", "/win32icon:$icon", "/resource:$space,PMOS.Space", "/out:$launcherBuild",
    (Join-Path $PSScriptRoot 'Launcher.cs'), (Join-Path $PSScriptRoot 'Splash.cs'),
    (Join-Path $PSScriptRoot 'DatabaseUsers.cs'))
& $csc @compilerArgs
if ($LASTEXITCODE -ne 0) { throw "Compiler exit code $LASTEXITCODE" }
# 在暂存目录内先校验两份产物，避免编译或资源校验失败时覆盖原入口。
& $python -I -B -X utf8 (Join-Path $PSScriptRoot 'test_launcher.py') --inspect $build
if ($LASTEXITCODE -ne 0) { throw "Binary verification exit code $LASTEXITCODE" }
if ($StageOnly) {
    Get-FileHash -LiteralPath $launcherBuild,$desktopBuild -Algorithm SHA256
    return
}
Copy-Item -LiteralPath $desktopBuild -Destination $desktop -Force
Copy-Item -LiteralPath $launcherBuild -Destination $exe -Force
# 让预览与启动器使用同一套 .NET Framework 绘图实现，避免 PowerShell 版本差异。
& "$env:WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -File (Join-Path $PSScriptRoot 'render-preview.ps1') -OutputPath (Join-Path $build 'preview-check.png')
if ($LASTEXITCODE -ne 0) { throw "Preview exit code $LASTEXITCODE" }
Get-FileHash -LiteralPath $exe,$desktop -Algorithm SHA256
