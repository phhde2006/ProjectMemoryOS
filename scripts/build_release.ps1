<#
.SYNOPSIS
    Project Memory OS Windows 发行包一键构建脚本（生成安装向导 .exe、绿色便携版 .zip 与 SHA256SUMS.txt）。

.DESCRIPTION
    1. 自动读取 app/__init__.py 版本号（或使用 -Version 指定）
    2. 使用 PyInstaller 构建单目录共享依赖的 ProjectMemoryOS.exe（GUI）与 pmos.exe（CLI）
    3. 执行强制纯净度安全门禁扫描（确保不含任何数据库、个人数据、日志、备份或凭据）
    4. 生成含 PORTABLE_MODE 标记的绿色免安装便携版 .zip
    5. 调用 Inno Setup 6 (ISCC.exe) 生成 Windows 图形化安装向导 .exe
    6. 输出 SHA256SUMS.txt 完整性校验文件至 release\v<version>\

.EXAMPLE
    .\scripts\build_release.ps1
.EXAMPLE
    .\scripts\build_release.ps1 -Version 2.1.0 -SkipInstaller
#>
[CmdletBinding()]
param(
    [string]$Version = "",
    [switch]$SkipPyInstaller,
    [switch]$SkipInstaller
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $ProjectRoot

$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$PyInstallerExe = Join-Path $ProjectRoot ".venv\Scripts\pyinstaller.exe"

if (-not (Test-Path $VenvPython)) {
    throw "未找到项目虚拟环境：$VenvPython，请先运行 .\scripts\install.ps1"
}
if (-not (Test-Path $PyInstallerExe)) {
    throw "未找到 PyInstaller：$PyInstallerExe，请先安装：uv pip install --python .venv\Scripts\python.exe pyinstaller"
}

if ([string]::IsNullOrWhiteSpace($Version)) {
    $Version = (& $VenvPython -c "import app; print(app.__version__)").Trim()
}
if ([string]::IsNullOrWhiteSpace($Version)) {
    throw "无法解析版本号，请通过 -Version 显式指定。"
}

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  Project Memory OS v$Version - Windows 发行包构建流水线" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan

$WorkDir = Join-Path $ProjectRoot "build\pyinstaller"
$DistDir = Join-Path $ProjectRoot "dist"
$BundleDir = Join-Path $DistDir "ProjectMemoryOS"
$PortableStageRoot = Join-Path $ProjectRoot "build\portable"
$PortableName = "ProjectMemoryOS-v$Version-win64-portable"
$PortableStageDir = Join-Path $PortableStageRoot $PortableName
$ReleaseDir = Join-Path $ProjectRoot "release\v$Version"
$PortableZip = Join-Path $ReleaseDir "$PortableName.zip"
$SetupExe = Join-Path $ReleaseDir "ProjectMemoryOS-v$Version-win64-setup.exe"
$ShaFile = Join-Path $ReleaseDir "SHA256SUMS.txt"

# 1. 清理历史构建产物
Write-Host "[1/5] 清理历史构建目录..." -ForegroundColor Green
$CleanDirs = if ($SkipPyInstaller) { @($PortableStageRoot, $ReleaseDir) } else { @($WorkDir, $BundleDir, $PortableStageRoot, $ReleaseDir) }
foreach ($d in $CleanDirs) {
    if (Test-Path $d) {
        Remove-Item -Recurse -Force $d
    }
}
New-Item -ItemType Directory -Force $ReleaseDir | Out-Null

# 2. 执行 PyInstaller 单目录双入口打包
if (-not $SkipPyInstaller) {
    Write-Host "[2/5] 正在运行 PyInstaller 打包（ProjectMemoryOS.exe + pmos.exe）..." -ForegroundColor Green
    & $PyInstallerExe --noconfirm --clean --workpath $WorkDir --distpath $DistDir (Join-Path $ProjectRoot "packaging\pmos.spec")
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller 打包失败（退出码 $LASTEXITCODE）。"
    }
} else {
    Write-Host "[2/5] 已按参数复用已有 PyInstaller 打包目录：$BundleDir" -ForegroundColor Yellow
}

foreach ($req in @("ProjectMemoryOS.exe", "pmos.exe")) {
    if (-not (Test-Path (Join-Path $BundleDir $req))) {
        throw "未找到预期打包可执行文件：$req"
    }
}

# 3. 纯净度与零敏感数据安全门禁
Write-Host "[3/5] 正在执行打包产物纯净度安全门禁..." -ForegroundColor Green
$ForbiddenPatterns = @("*.db", "*.db-wal", "*.db-shm", "*.sqlite*", "*.pmosbak.enc", "*.dpapi.json", "*.key", "*.pem", "*.env")
$Leaks = @()
foreach ($pat in $ForbiddenPatterns) {
    $found = Get-ChildItem -Path $BundleDir -Recurse -File -Filter $pat -ErrorAction SilentlyContinue
    if ($found) {
        foreach ($item in $found) {
            # 允许公开 CA 根证书库 certifi\cacert.pem（同时确认不含任何私钥）
            if ($item.FullName -match 'certifi[\\/]cacert\.pem$') {
                if (Select-String -Path $item.FullName -Pattern 'PRIVATE KEY' -Quiet) {
                    $Leaks += $item.FullName
                }
                continue
            }
            $Leaks += $item.FullName
        }
    }
}
foreach ($forbiddenDir in @("data", "logs", "backups")) {
    $topDir = Join-Path $BundleDir $forbiddenDir
    $innerDir = Join-Path $BundleDir "_internal\$forbiddenDir"
    if (Test-Path $topDir) { $Leaks += $topDir }
    if (Test-Path $innerDir) { $Leaks += $innerDir }
}
if ($Leaks.Count -gt 0) {
    throw "安全门禁拦截：打包产物中发现禁止包含的运行数据/敏感文件：`n$($Leaks -join "`n")"
}
Write-Host "      纯净度校验通过：零数据库、零凭据、零运行日志泄漏。" -ForegroundColor Green

# 4. 组装绿色免安装便携版 .zip
Write-Host "[4/5] 正在组装绿色免安装便携版：$PortableZip" -ForegroundColor Green
New-Item -ItemType Directory -Force $PortableStageDir | Out-Null
Copy-Item -Path (Join-Path $BundleDir "*") -Destination $PortableStageDir -Recurse -Force

Set-Content -LiteralPath (Join-Path $PortableStageDir "PORTABLE_MODE") -Value "portable=true`n" -Encoding UTF8

$PortableGuide = @"
Project Memory OS v$Version - Windows 绿色免安装便携版
========================================================

1. 开箱即用（免安装 Python）
   - 双击 ProjectMemoryOS.exe 直接启动原生中文桌面端。
   - 在终端中使用 pmos.exe 执行命令行工具、本地 REST API 或接入 FastMCP（39 工具）：
       .\pmos.exe --version
       .\pmos.exe doctor --json
       .\pmos.exe mcp --transport stdio --client-name codex --permission-level admin
       .\pmos.exe backup create

2. 便携数据隔离说明
   - 本目录包含 PORTABLE_MODE 标记文件，所有配置（config\）、数据库与 Obsidian Vault（data\）、
     运行日志（logs\）均保存在当前解压目录中，可整体迁移。
   - 默认加密备份优先保存在 D:\ProjectMemoryOSBackups（可在桌面端「备份中心」自由更改）。
   - 如删除 PORTABLE_MODE 文件，程序将改为把用户数据保存在 %LOCALAPPDATA%\ProjectMemoryOS。

3. 安全提醒
   - 所有外部 API Key / Token 仅通过桌面端写入 Windows DPAPI 系统加密库，请勿写入任何 YAML 文件。
"@
Set-Content -LiteralPath (Join-Path $PortableStageDir "便携版使用说明.txt") -Value $PortableGuide -Encoding UTF8

Compress-Archive -Path $PortableStageDir -DestinationPath $PortableZip -CompressionLevel Optimal -Force
if (-not (Test-Path $PortableZip)) {
    throw "未能生成便携版压缩包：$PortableZip"
}

# 5. 编译 Windows 安装向导 .exe（Inno Setup 6）
$Artifacts = @($PortableZip)
if (-not $SkipInstaller) {
    $IsccCandidates = @(
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        "C:\Program Files\Inno Setup 6\ISCC.exe"
    )
    $IsccExe = $IsccCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $IsccExe) {
        $cmd = Get-Command iscc -ErrorAction SilentlyContinue
        if ($cmd) { $IsccExe = $cmd.Source }
    }
    if (-not $IsccExe) {
        throw "未找到 Inno Setup 6 (ISCC.exe)。可通过 winget install --id JRSoftware.InnoSetup 安装，或附加 -SkipInstaller 仅构建便携包。"
    }

    Write-Host "[5/5] 正在通过 Inno Setup 6 编译安装向导：$SetupExe" -ForegroundColor Green
    & $IsccExe "/DMyAppVersion=$Version" "/DSourceDistDir=$BundleDir" "/DOutputDir=$ReleaseDir" (Join-Path $ProjectRoot "packaging\pmos_installer.iss")
    if ($LASTEXITCODE -ne 0) {
        throw "Inno Setup 6 编译失败（退出码 $LASTEXITCODE）。"
    }
    if (-not (Test-Path $SetupExe)) {
        throw "未找到编译产出的安装向导：$SetupExe"
    }
    $Artifacts = @($SetupExe, $PortableZip)
} else {
    Write-Host "[5/5] 已按参数跳过 Inno Setup 安装向导编译。" -ForegroundColor Yellow
}

# 生成 SHA256SUMS.txt
$HashLines = @()
foreach ($art in $Artifacts) {
    $h = (Get-FileHash -Path $art -Algorithm SHA256).Hash.ToLowerInvariant()
    $name = Split-Path -Leaf $art
    $HashLines += "$h  $name"
}
[System.IO.File]::WriteAllLines($ShaFile, $HashLines, [System.Text.UTF8Encoding]::new($false))

Write-Host ""
Write-Host "构建成功！发行产物清单（$ReleaseDir）：" -ForegroundColor Cyan
foreach ($f in @($Artifacts + $ShaFile)) {
    $item = Get-Item $f
    $sizeMb = [Math]::Round($item.Length / 1MB, 2)
    Write-Host ("  - {0,-48} {1,8} MB" -f $item.Name, $sizeMb)
}
Write-Host ""
Write-Host "SHA256SUMS.txt:" -ForegroundColor Cyan
Get-Content $ShaFile
