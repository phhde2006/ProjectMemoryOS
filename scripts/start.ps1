<#
.SYNOPSIS
    Project Memory OS Windows 一键启动与运维脚本（兼容 Windows PowerShell 5.1+）。

.DESCRIPTION
    支持以下运行模式（-Mode）：
      - desktop : 启动 PySide6 桌面客户端（内置持久化后台任务队列）
      - api     : 启动仅监听本机回环的受控 FastAPI 本地服务（/api/v1）
      - mcp     : 启动受控 MCP Server（默认 stdio，严禁向 stdout 打印非 JSON-RPC 文本）
      - all     : 后台启动本地 REST API 并探活健康后拉起桌面端，关闭桌面端时优雅回收 API 进程
      - doctor  : 执行系统健康诊断与 12 步首次运行就绪检查，可选导出脱敏诊断包

.EXAMPLE
    .\scripts\start.ps1 -Mode desktop
.EXAMPLE
    .\scripts\start.ps1 -Mode all -InitToken
.EXAMPLE
    .\scripts\start.ps1 -Mode doctor -ExportDiagnostics
#>
[CmdletBinding()]
param(
    [ValidateSet("desktop", "api", "mcp", "all", "doctor")]
    [string]$Mode = "desktop",
    [string]$VenvDir = ".venv",
    [string]$HostAddress = "127.0.0.1",
    [int]$Port = 8765,
    [switch]$InitToken,
    [ValidateSet("stdio", "streamable-http", "sse")]
    [string]$McpTransport = "stdio",
    [ValidateSet("read", "candidate_submission", "metadata_update", "admin")]
    [string]$PermissionLevel = "metadata_update",
    [string]$ClientName = "local_cli",
    [int]$McpPort = 8766,
    [switch]$ExportDiagnostics
)

$ErrorActionPreference = "Stop"

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $ProjectRoot

$VenvPath = if ([System.IO.Path]::IsPathRooted($VenvDir)) {
    $VenvDir
} else {
    Join-Path $ProjectRoot $VenvDir
}
$VenvPython = Join-Path $VenvPath "Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    throw "未找到虚拟环境 Python（$VenvPython）。请先运行 .\scripts\install.ps1 完成安装。"
}

# 安全约束：除 MCP stdio 模式外，严禁监听非回环地址
$AllowedLoopback = @("127.0.0.1", "localhost", "::1")
if (($Mode -eq "api") -or ($Mode -eq "all") -or (($Mode -eq "mcp") -and ($McpTransport -ne "stdio"))) {
    if ($AllowedLoopback -notcontains $HostAddress.ToLowerInvariant()) {
        throw "安全策略禁止绑定非回环地址 '$HostAddress'。请仅使用 127.0.0.1 或 localhost。"
    }
}

# MCP stdio 模式严禁向 stdout 写入任何普通文本，避免污染 JSON-RPC 帧
if (($Mode -eq "mcp") -and ($McpTransport -eq "stdio")) {
    & $VenvPython (Join-Path $ProjectRoot "scripts\run_mcp.py") `
        --transport stdio `
        --permission-level $PermissionLevel `
        --client-name $ClientName
    exit $LASTEXITCODE
}

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

if ($Mode -eq "doctor") {
    $DoctorArgs = @((Join-Path $ProjectRoot "scripts\doctor.py"))
    if ($ExportDiagnostics) {
        $DoctorArgs += "--export"
    }
    & $VenvPython @DoctorArgs
    exit $LASTEXITCODE
}

if ($Mode -eq "desktop") {
    Write-Host "正在启动 Project Memory OS 桌面客户端..." -ForegroundColor Cyan
    & $VenvPython (Join-Path $ProjectRoot "scripts\run_desktop.py")
    exit $LASTEXITCODE
}

if ($Mode -eq "api") {
    $ApiArgs = @(
        (Join-Path $ProjectRoot "scripts\run_api.py"),
        "--host", $HostAddress,
        "--port", "$Port"
    )
    if ($InitToken) {
        $ApiArgs += "--init-token"
    }
    Write-Host "正在启动 Project Memory OS 本地 REST API（http://${HostAddress}:${Port}/api/v1/health）..." -ForegroundColor Cyan
    & $VenvPython @ApiArgs
    exit $LASTEXITCODE
}

if ($Mode -eq "mcp") {
    Write-Host "正在启动 Project Memory OS MCP Server（$McpTransport @ http://${HostAddress}:${McpPort}）..." -ForegroundColor Cyan
    & $VenvPython (Join-Path $ProjectRoot "scripts\run_mcp.py") `
        --transport $McpTransport `
        --permission-level $PermissionLevel `
        --client-name $ClientName `
        --host $HostAddress `
        --port "$McpPort"
    exit $LASTEXITCODE
}

if ($Mode -eq "all") {
    $LogsDir = Join-Path $ProjectRoot "logs"
    if (-not (Test-Path $LogsDir)) {
        New-Item -ItemType Directory -Path $LogsDir -Force | Out-Null
    }
    $ApiOutLog = Join-Path $LogsDir "api_service_stdout.log"
    $ApiErrLog = Join-Path $LogsDir "api_service_stderr.log"

    $ApiArgList = @(
        (Join-Path $ProjectRoot "scripts\run_api.py"),
        "--host", $HostAddress,
        "--port", "$Port"
    )
    if ($InitToken) {
        $ApiArgList += "--init-token"
    }

    Write-Host "[1/2] 正在后台启动本地 REST API（http://${HostAddress}:${Port}）..." -ForegroundColor Cyan
    $ApiProc = Start-Process -FilePath $VenvPython `
        -ArgumentList $ApiArgList `
        -WorkingDirectory $ProjectRoot `
        -RedirectStandardOutput $ApiOutLog `
        -RedirectStandardError $ApiErrLog `
        -WindowStyle Hidden `
        -PassThru

    try {
        $HealthUrl = "http://${HostAddress}:${Port}/api/v1/health"
        $Ready = $false
        for ($i = 0; $i -lt 30; $i++) {
            if ($ApiProc.HasExited) {
                throw "本地 REST API 提前退出（退出码 $($ApiProc.ExitCode)），请检查日志：$ApiErrLog"
            }
            try {
                $Resp = Invoke-RestMethod -Uri $HealthUrl -Method Get -TimeoutSec 2
                if ($Resp.status -eq "ok") {
                    $Ready = $true
                    break
                }
            } catch {
                Start-Sleep -Milliseconds 350
            }
        }

        if (-not $Ready) {
            throw "等待本地 REST API 就绪超时（$HealthUrl），请查看日志：$ApiErrLog"
        }

        Write-Host "      本地 REST API 就绪（PID=$($ApiProc.Id)，日志：$ApiOutLog）" -ForegroundColor Green
        Write-Host "[2/2] 正在启动 Project Memory OS 桌面客户端..." -ForegroundColor Cyan
        & $VenvPython (Join-Path $ProjectRoot "scripts\run_desktop.py")
        $DesktopExit = $LASTEXITCODE
    } finally {
        if ($null -ne $ApiProc -and -not $ApiProc.HasExited) {
            Write-Host "正在优雅停止随启本地 REST API（PID=$($ApiProc.Id)）..." -ForegroundColor Yellow
            Stop-Process -Id $ApiProc.Id -Force -ErrorAction SilentlyContinue
        }
    }
    exit $DesktopExit
}
