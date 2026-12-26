[CmdletBinding()]
param([string] $ArchivePath)

# 仅为当前用户准备已固定版本的 Google 云端硬盘传输组件，不登录、不修改全局配置。
$ErrorActionPreference = "Stop"
$Version = "v1.76.1"
$Bundle = "rclone-$Version-windows-amd64"
$ArchiveHash = "DD427474E0CDB8BF1461C742340C893F153EC7BEDE92E5C1C80659248EC1DFA8"
$ProgramHash = "A85E45EA173C71FBA29698C784A2AF6173A3BAAFC522E67B409C3DE6C4AD80C7"
if (-not $env:LOCALAPPDATA) { throw "未找到当前用户的本地应用目录。" }
$InstallDir = Join-Path $env:LOCALAPPDATA "ProjectMemoryOS\tools\rclone-$Version"
$Program = Join-Path $InstallDir "rclone.exe"
if ((Test-Path -LiteralPath $Program -PathType Leaf) -and
    (Get-FileHash -LiteralPath $Program -Algorithm SHA256).Hash -eq $ProgramHash) {
    Write-Output "Google 云端硬盘组件 $Version 已安装并通过校验。"
    return
}
Add-Type -AssemblyName System.IO.Compression.FileSystem
[void](New-Item -ItemType Directory -Path $InstallDir -Force)
$Nonce = [Guid]::NewGuid().ToString("N")
$Download = Join-Path $InstallDir "$Nonce.zip"
$Candidate = Join-Path $InstallDir "$Nonce.exe"
try {
    if (!$ArchivePath) {
        Invoke-WebRequest -Uri "https://downloads.rclone.org/$Version/$Bundle.zip" -OutFile $Download -UseBasicParsing
        $ArchivePath = $Download
    }
    if ((Get-FileHash -LiteralPath $ArchivePath -Algorithm SHA256).Hash -ne $ArchiveHash) {
        throw "安装包校验失败，未改动当前组件。"
    }
    $Zip = [IO.Compression.ZipFile]::OpenRead((Resolve-Path -LiteralPath $ArchivePath).Path)
    try {
        $Entry = $Zip.GetEntry("$Bundle/rclone.exe")
        if (!$Entry) { throw "安装包中没有指定版本的程序。" }
        [IO.Compression.ZipFileExtensions]::ExtractToFile($Entry, $Candidate, $false)
    } finally {
        $Zip.Dispose()
    }
    if ((Get-FileHash -LiteralPath $Candidate -Algorithm SHA256).Hash -ne $ProgramHash) {
        throw "传输程序校验失败，未改动当前组件。"
    }
    if (Test-Path -LiteralPath $Program) {
        [IO.File]::Replace($Candidate, $Program, (Join-Path $InstallDir "previous-$Nonce.exe.bak"))
    } else {
        [IO.File]::Move($Candidate, $Program)
    }
    Write-Output "Google 云端硬盘组件 $Version 已准备好。可在记忆工坊的备份页连接账号。"
} finally {
    foreach ($TempFile in @($Candidate, $Download)) {
        if (Test-Path -LiteralPath $TempFile -PathType Leaf) { Remove-Item -LiteralPath $TempFile -Force }
    }
}
