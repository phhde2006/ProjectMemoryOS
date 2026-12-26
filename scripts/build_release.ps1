<#
.SYNOPSIS
    从干净的 Windows x64 构建环境生成安装程序、便携包和 SHA-256 校验文件。
.EXAMPLE
    .\scripts\build_release.ps1 -Version 3.0.0
.EXAMPLE
    .\scripts\build_release.ps1 -SkipPyInstaller -BundlePath .\dist\ProjectMemoryOS -SkipInstaller
#>
[CmdletBinding()]
param(
    [string]$Version = '',
    [switch]$SkipPyInstaller,
    [switch]$SkipInstaller,
    [string]$BundlePath = '',
    [string]$IsccPath = '',
    [string]$OutputDirectory = ''
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$python = Join-Path $root '.venv\Scripts\python.exe'
$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$launcher = Join-Path $root 'tools\windows-launcher'
if (!(Test-Path -LiteralPath $python) -or !(Test-Path -LiteralPath $csc)) {
    throw '请先准备 .venv 和 .NET Framework x64 编译器。'
}

Push-Location -LiteralPath $root
try {
    $detected = & $python -B -X utf8 -c "import app, tomllib, pathlib; assert app.__version__ == tomllib.loads(pathlib.Path('pyproject.toml').read_text('utf8'))['project']['version']; print(app.__version__)"
    if ($LASTEXITCODE -ne 0 -or $detected -notmatch '^\d+\.\d+\.\d+$') { throw '程序与项目版本不一致。' }
    if ($Version -and $detected -ne $Version) { throw '参数版本和源码版本不一致。' }
    $Version = $detected
    if (!$OutputDirectory) { $OutputDirectory = Join-Path $root "release\v$Version" }
    $output = [IO.Path]::GetFullPath($OutputDirectory)
    if ((Test-Path -LiteralPath $output) -and (Get-ChildItem -Force -LiteralPath $output)) {
        throw '发行目录已有文件。请选择一个空的 -OutputDirectory，避免覆盖已有制品。'
    }
    if (!$SkipInstaller -and !$IsccPath) {
        $IsccPath = @(
            "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
            "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
            "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
            (Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source
        ) | Where-Object { $_ -and (Test-Path -LiteralPath $_ -PathType Leaf) } | Select-Object -First 1
    }
    if (!$SkipInstaller -and (!$IsccPath -or !(Test-Path -LiteralPath $IsccPath -PathType Leaf))) {
        throw '安装包需要 Inno Setup 6，请指定 -IsccPath 或使用 -SkipInstaller 只构建便携包。'
    }
    # 每次构建使用新目录，绝不递归清理现有发行版、便携资料库或旧版安装目录。
    $stage = Join-Path $root ('build\release-' + [guid]::NewGuid().ToString('N'))
    New-Item -Path $stage -ItemType Directory | Out-Null
    $bundle = Join-Path $stage 'dist\ProjectMemoryOS'
    if ($SkipPyInstaller) {
        if (!$BundlePath) { $BundlePath = Join-Path $root 'dist\ProjectMemoryOS' }
        $source = (Resolve-Path -LiteralPath $BundlePath).Path
        if (Test-Path -LiteralPath (Join-Path $source 'PORTABLE_MODE')) { throw '拒绝复用便携资料库。' }
        New-Item -Path $bundle -ItemType Directory | Out-Null
        foreach ($item in @('ProjectMemoryOS.Desktop.exe', 'pmos.exe', '_internal')) {
            Copy-Item -LiteralPath (Join-Path $source $item) -Destination $bundle -Recurse
        }
    } else {
        if ($BundlePath) { throw '-BundlePath 只能搭配 -SkipPyInstaller 使用。' }
        & $python -B -X utf8 -m PyInstaller --clean --workpath (Join-Path $stage 'work') --distpath (Join-Path $stage 'dist') (Join-Path $root 'packaging\pmos.spec')
        if ($LASTEXITCODE -ne 0) { throw 'PyInstaller 构建失败。' }
    }

    $argsCsc = @('/nologo', '/target:winexe', '/define:PMOS_FROZEN', '/platform:x64', '/optimize+',
        '/warnaserror+', '/codepage:65001', '/reference:System.Windows.Forms.dll',
        '/reference:System.Drawing.dll', '/reference:System.Management.dll',
        "/win32manifest:$launcher\launcher.manifest", "/win32icon:$root\app\desktop\resources\pmos.ico",
        "/resource:$launcher\space.png,PMOS.Space", "/out:$bundle\ProjectMemoryOS.exe",
        "$launcher\Launcher.cs", "$launcher\Splash.cs", "$launcher\DatabaseUsers.cs")
    & $csc @argsCsc
    if ($LASTEXITCODE -ne 0) { throw '启动器编译失败。' }
    foreach ($name in @('ProjectMemoryOS.exe', 'ProjectMemoryOS.Desktop.exe', 'pmos.exe')) {
        $info = (Get-Item -LiteralPath (Join-Path $bundle $name)).VersionInfo
        if ($info.ProductVersion -ne $Version) { throw "$name 产品版本不一致。" }
    }
    Copy-Item -LiteralPath (Join-Path $root 'LICENSE') -Destination $bundle
    & $python -I -B -X utf8 "$PSScriptRoot\release_notices.py" "$bundle\THIRD_PARTY_NOTICES.txt"
    if ($LASTEXITCODE -ne 0) { throw '第三方许可收集失败。' }

    $zip = Join-Path $stage "ProjectMemoryOS-v$Version-win64-portable.zip"
    $setup = Join-Path $stage "ProjectMemoryOS-v$Version-win64-setup.exe"
    & $python -I -B -X utf8 "$PSScriptRoot\package_check.py" $bundle $zip
    if ($LASTEXITCODE -ne 0) { throw '发行目录或便携包校验失败。' }
    $artifacts = @($zip)
    if (!$SkipInstaller) {
        & $IsccPath '/Qp' "/DMyAppVersion=$Version" "/DSourceDistDir=$bundle" "/DOutputDir=$stage" "$root\packaging\pmos_installer.iss"
        if ($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath $setup -PathType Leaf)) { throw '安装程序编译失败。' }
        $artifacts += $setup
    }
    $sums = foreach ($file in $artifacts) {
        $hash = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant()
        "$hash  $(Split-Path -Leaf $file)"
    }
    $sha = Join-Path $stage 'SHA256SUMS.txt'
    [IO.File]::WriteAllLines($sha, [string[]]$sums, [Text.UTF8Encoding]::new($false))
    [IO.Directory]::CreateDirectory($output) | Out-Null
    foreach ($file in ($artifacts + @($sha))) {
        [IO.File]::Copy($file, (Join-Path $output (Split-Path -Leaf $file)), $false)
    }
    Write-Host "构建完成 $output"
    $sums
} finally {
    Pop-Location
}
