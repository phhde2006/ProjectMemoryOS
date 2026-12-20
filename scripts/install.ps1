<#
.SYNOPSIS
    Project Memory OS Windows 一键幂等安装与初始化脚本（兼容 Windows PowerShell 5.1+）。

.DESCRIPTION
    自动检测 uv 或 Python 3.11+ 环境，在项目目录下创建隔离的虚拟环境，
    安装全部核心依赖及命令行入口，初始化运行时目录与 SQLite 数据库迁移，
    并执行系统健康自检。绝不修改任何用户私人项目目录，也不写入明文凭据。

.EXAMPLE
    .\scripts\install.ps1 -UseTsinghuaMirror -IncludeDev
.EXAMPLE
    .\scripts\install.ps1 -DataDir "D:\ProjectMemoryOSData"
#>
[CmdletBinding()]
param(
    [string]$VenvDir = ".venv",
    [string]$IndexUrl = "",
    [switch]$UseTsinghuaMirror,
    [switch]$IncludeDev,
    [switch]$ForceReinstall,
    [string]$DataDir = "",
    [switch]$SkipVerify
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $ProjectRoot

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  Project Memory OS - Windows 安装与初始化向导" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "项目根目录：$ProjectRoot"

if ($UseTsinghuaMirror -and [string]::IsNullOrWhiteSpace($IndexUrl)) {
    $IndexUrl = "https://pypi.tuna.tsinghua.edu.cn/simple"
}

$VenvPath = if ([System.IO.Path]::IsPathRooted($VenvDir)) {
    $VenvDir
} else {
    Join-Path $ProjectRoot $VenvDir
}
$VenvPython = Join-Path $VenvPath "Scripts\python.exe"

# 1. 检测 uv 或 Python 3.11+
$UvCmd = Get-Command uv -ErrorAction SilentlyContinue
$SysPythonCmd = Get-Command python -ErrorAction SilentlyContinue

if ($ForceReinstall -and (Test-Path $VenvPath)) {
    Write-Host "[1/5] 正在清理已有虚拟环境：$VenvPath" -ForegroundColor Yellow
    Remove-Item -Recurse -Force $VenvPath
}

if (-not (Test-Path $VenvPython)) {
    Write-Host "[1/5] 正在创建隔离 Python 虚拟环境：$VenvPath" -ForegroundColor Green
    if ($null -ne $UvCmd) {
        & $UvCmd.Source venv $VenvPath --python 3.12
        if ($LASTEXITCODE -ne 0) {
            & $UvCmd.Source venv $VenvPath
            if ($LASTEXITCODE -ne 0) {
                throw "使用 uv 创建虚拟环境失败（退出码 $LASTEXITCODE）。"
            }
        }
    } elseif ($null -ne $SysPythonCmd) {
        $VerCheck = & $SysPythonCmd.Source -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}'); raise SystemExit(0 if sys.version_info >= (3, 11) else 1)"
        if ($LASTEXITCODE -ne 0) {
            throw "需要 Python 3.11 及以上版本，当前检测到：$VerCheck"
        }
        & $SysPythonCmd.Source -m venv $VenvPath
        if ($LASTEXITCODE -ne 0) {
            throw "创建虚拟环境失败（退出码 $LASTEXITCODE）。"
        }
    } else {
        throw "未找到 uv 或 python 命令，请先安装 Python 3.11/3.12 或 uv 后重试。"
    }
} else {
    Write-Host "[1/5] 检测到已有虚拟环境，直接复用：$VenvPath" -ForegroundColor Green
}

$PyVersion = & $VenvPython -c "import sys; print(sys.version.split()[0])"
Write-Host "      虚拟环境 Python 版本：$PyVersion"

# 2. 安装项目依赖与可编辑包（含 pmos-* CLI 入口）
$InstallSpec = if ($IncludeDev) { ".[dev,workbench]" } else { ".[workbench]" }
Write-Host "[2/5] 正在安装 Project Memory OS ($InstallSpec)..." -ForegroundColor Green

if ($null -ne $UvCmd) {
    $UvArgs = @("pip", "install", "--python", $VenvPython, "-e", $InstallSpec)
    if (-not [string]::IsNullOrWhiteSpace($IndexUrl)) {
        Write-Host "      使用镜像源：$IndexUrl"
        $UvArgs += @("--index-url", $IndexUrl)
    }
    & $UvCmd.Source @UvArgs
    if ($LASTEXITCODE -ne 0) {
        throw "uv pip install 安装依赖失败（退出码 $LASTEXITCODE）。"
    }
} else {
    $PipArgs = @("-m", "pip", "install", "-e", $InstallSpec)
    if (-not [string]::IsNullOrWhiteSpace($IndexUrl)) {
        Write-Host "      使用镜像源：$IndexUrl"
        $PipArgs += @("-i", $IndexUrl)
    }
    & $VenvPython @PipArgs
    if ($LASTEXITCODE -ne 0) {
        throw "pip install 安装依赖失败（退出码 $LASTEXITCODE）。"
    }
}

# 3. 初始化数据库与目录迁移
Write-Host "[3/5] 正在初始化运行时目录与 SQLite 数据库迁移..." -ForegroundColor Green
$InitArgs = @((Join-Path $ProjectRoot "scripts\init_db.py"))
if (-not [string]::IsNullOrWhiteSpace($DataDir)) {
    $InitArgs += @("--data-dir", $DataDir)
}
& $VenvPython @InitArgs
if ($LASTEXITCODE -ne 0) {
    throw "数据库初始化失败（退出码 $LASTEXITCODE）。"
}

# 4. 运行健康自检（可选跳过）
if (-not $SkipVerify) {
    Write-Host "[4/5] 正在执行系统健康检查（scripts\doctor.py）..." -ForegroundColor Green
    $OldDataDir = $env:PMOS_DATA_DIR
    try {
        if (-not [string]::IsNullOrWhiteSpace($DataDir)) {
            $env:PMOS_DATA_DIR = $DataDir
        }
        & $VenvPython (Join-Path $ProjectRoot "scripts\doctor.py")
        if ($LASTEXITCODE -ne 0) {
            throw "系统健康检查返回异常（退出码 $LASTEXITCODE）。"
        }
    } finally {
        $env:PMOS_DATA_DIR = $OldDataDir
    }
} else {
    Write-Host "[4/5] 已按参数跳过安装后健康自检。" -ForegroundColor Yellow
}

# 5. 输出后续操作提示
Write-Host ""
Write-Host "[5/5] 安装与初始化全部完成！" -ForegroundColor Cyan
Write-Host "常用启动命令："
Write-Host "  - 启动桌面端客户端：         .\scripts\start.ps1 -Mode desktop"
Write-Host "  - 启动本地受控 REST API：    .\scripts\start.ps1 -Mode api -InitToken"
Write-Host "  - 同时启动 API + 桌面端：    .\scripts\start.ps1 -Mode all -InitToken"
Write-Host "  - 启动 MCP Server (stdio)：  .\scripts\start.ps1 -Mode mcp"
Write-Host "  - 运行诊断并导出脱敏报告：   .\scripts\start.ps1 -Mode doctor -ExportDiagnostics"
Write-Host ""
Write-Host "安全提醒：所有外部 API 密钥与 Token 仅应通过 Windows DPAPI 录入，严禁写入 YAML 或代码仓库。" -ForegroundColor Yellow
