# 直接从编译后的 EXE 加载资源和绘制函数，不运行入口，也不显示任何窗口。
[CmdletBinding()]
param(
    [ValidateRange(320, 3840)] [int] $Width = 1280,
    [switch] $Classic,
    [string] $OutputPath
)
$ErrorActionPreference = 'Stop'
if (!$OutputPath) { $OutputPath = Join-Path $PSScriptRoot 'preview.png' }
Add-Type -AssemblyName System.Drawing,System.Windows.Forms
$exe = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..\ProjectMemoryOS.exe')).Path
$assembly = [Reflection.Assembly]::Load([IO.File]::ReadAllBytes($exe))
$resource = $assembly.GetManifestResourceStream('PMOS.Space')
if (!$resource) { throw 'Missing PMOS.Space resource.' }
try {
    $sum = (Get-FileHash -InputStream $resource -Algorithm SHA256).Hash
    $source = (Get-FileHash -LiteralPath (Join-Path $PSScriptRoot 'space.png') -Algorithm SHA256).Hash
    if ($sum -ne $source) { throw 'The embedded background differs from space.png.' }
} finally { $resource.Dispose() }
$render = $assembly.GetType('Splash', $true).GetMethod('Render', [Reflection.BindingFlags]'Static,NonPublic')
$height = [int][Math]::Round($Width * 9 / 16)
$bitmap = $render.Invoke($null, @($Width, $height, [bool]$Classic))
try {
    $target = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputPath)
    if ([IO.Path]::GetExtension($target) -ne '.png' -or $target -eq (Join-Path $PSScriptRoot 'space.png')) {
        throw 'Choose a PNG output file different from space.png.'
    }
    $bitmap.Save($target, [Drawing.Imaging.ImageFormat]::Png)
    Write-Output "Preview $Width x $height  $target"
} finally { $bitmap.Dispose() }
