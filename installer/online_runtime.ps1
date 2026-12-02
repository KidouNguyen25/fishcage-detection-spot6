<# Provision the CPU Python runtime from the internet for an online AI release.

Downloads an embeddable Python, installs pip, then pip-installs the pinned CPU
torch stack and dependencies into <AppRoot>\runtime so verify_install.py finds
<AppRoot>\runtime\python.exe. Kept ASCII-only: PowerShell 5.1 reads .ps1 as ANSI.
#>
[CmdletBinding()]
param([Parameter(Mandatory)] [string]$AppRoot)

$ErrorActionPreference = 'Stop'

function Write-Utf8NoBom {
    param([Parameter(Mandatory)][string]$Path, [Parameter(Mandatory)][string]$Text)
    $Parent = Split-Path -Parent $Path
    if ($Parent) { [System.IO.Directory]::CreateDirectory($Parent) | Out-Null }
    $Temp = "$Path.tmp"
    [System.IO.File]::WriteAllText($Temp, $Text, [System.Text.UTF8Encoding]::new($false))
    Move-Item -LiteralPath $Temp -Destination $Path -Force
}

function Write-RuntimeLog {
    param([Parameter(Mandatory)][string]$Message)
    $line = "[{0}] {1}" -f (Get-Date).ToUniversalTime().ToString('o'), $Message
    Add-Content -LiteralPath $script:LogPath -Value $line -Encoding utf8
}

function Download-Checked {
    param(
        [Parameter(Mandatory)][string]$Url,
        [Parameter(Mandatory)][string]$Destination,
        [int64]$ExpectedSize = 0,
        [string]$ExpectedSha256 = ''
    )
    $Parent = Split-Path -Parent $Destination
    [System.IO.Directory]::CreateDirectory($Parent) | Out-Null
    $Partial = "$Destination.part"
    if (Test-Path -LiteralPath $Partial) { Remove-Item -LiteralPath $Partial -Force }
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $Client = [System.Net.WebClient]::new()
    try { $Client.DownloadFile($Url, $Partial) } finally { $Client.Dispose() }
    if ($ExpectedSize -gt 0 -and (Get-Item -LiteralPath $Partial).Length -ne $ExpectedSize) {
        throw "Downloaded file has wrong size: $Url"
    }
    if ($ExpectedSha256) {
        $Actual = (Get-FileHash -LiteralPath $Partial -Algorithm SHA256).Hash
        if ($Actual -ne $ExpectedSha256.ToUpperInvariant()) {
            throw "Downloaded file has wrong SHA-256: $Url"
        }
    }
    Move-Item -LiteralPath $Partial -Destination $Destination -Force
}

function Set-EmbeddedPythonSite {
    param([Parameter(Mandatory)][string]$RuntimeRoot)
    $Pth = Get-ChildItem -LiteralPath $RuntimeRoot -Filter '*._pth' -File | Select-Object -First 1
    if (-not $Pth) { throw "Python _pth file not found in $RuntimeRoot" }
    $Lines = @(Get-Content -LiteralPath $Pth.FullName)
    if ($Lines -notcontains 'Lib\site-packages') { $Lines += 'Lib\site-packages' }
    $Lines = @($Lines | ForEach-Object { if ($_ -eq '#import site') { 'import site' } else { $_ } })
    Write-Utf8NoBom -Path $Pth.FullName -Text (($Lines -join "`r`n") + "`r`n")
}

function Invoke-Checked {
    param(
        [Parameter(Mandatory)][string]$FilePath,
        [Parameter(Mandatory)][string[]]$ArgumentList,
        [Parameter(Mandatory)][string]$Label
    )
    & $FilePath @ArgumentList
    if ($LASTEXITCODE -ne 0) { throw "$Label failed (exit code $LASTEXITCODE)." }
}

$LogRoot = Join-Path $AppRoot 'logs'
[System.IO.Directory]::CreateDirectory($LogRoot) | Out-Null
$script:LogPath = Join-Path $LogRoot 'online_runtime.log'

$ManifestPath = Join-Path $AppRoot 'installer\online_runtime.json'
if (-not (Test-Path -LiteralPath $ManifestPath -PathType Leaf)) {
    throw "Missing online runtime manifest: $ManifestPath"
}
$Manifest = Get-Content -LiteralPath $ManifestPath -Raw | ConvertFrom-Json

$CacheRoot = Join-Path $AppRoot 'cache'
$RuntimeRoot = Join-Path $AppRoot 'runtime'
[System.IO.Directory]::CreateDirectory($CacheRoot) | Out-Null

Write-RuntimeLog "Provisioning online runtime into $RuntimeRoot"

$PythonArchive = Join-Path $CacheRoot "python-$($Manifest.python.version)-embed-amd64.zip"
if (-not (Test-Path -LiteralPath $PythonArchive -PathType Leaf)) {
    Write-RuntimeLog "Downloading Python $($Manifest.python.version)"
    Download-Checked -Url ([string]$Manifest.python.url) -Destination $PythonArchive
}

# Idempotent: a partial runtime from a previous failed attempt must not remain.
if (Test-Path -LiteralPath $RuntimeRoot) { Remove-Item -LiteralPath $RuntimeRoot -Recurse -Force }
[System.IO.Directory]::CreateDirectory($RuntimeRoot) | Out-Null
Expand-Archive -LiteralPath $PythonArchive -DestinationPath $RuntimeRoot -Force
Set-EmbeddedPythonSite -RuntimeRoot $RuntimeRoot
$Python = Join-Path $RuntimeRoot 'python.exe'
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { throw "python.exe missing after extract: $Python" }

$GetPip = Join-Path $CacheRoot 'get-pip.py'
if (-not (Test-Path -LiteralPath $GetPip -PathType Leaf)) {
    Download-Checked -Url ([string]$Manifest.pip_url) -Destination $GetPip
}
Write-RuntimeLog 'Installing pip'
Invoke-Checked -FilePath $Python -ArgumentList @($GetPip, '--disable-pip-version-check') -Label 'Install pip'

Write-RuntimeLog "Installing torch $($Manifest.pytorch.torch)+cpu / torchvision $($Manifest.pytorch.torchvision)+cpu"
Invoke-Checked -FilePath $Python -ArgumentList @(
    '-m', 'pip', 'install', '--disable-pip-version-check', '--no-cache-dir',
    '--index-url', [string]$Manifest.pytorch.cpu_index_url, '--extra-index-url', 'https://pypi.org/simple',
    "torch==$($Manifest.pytorch.torch)+cpu", "torchvision==$($Manifest.pytorch.torchvision)+cpu"
) -Label 'Install PyTorch CPU'

Write-RuntimeLog 'Installing pinned dependencies'
# Parentheses keep the array concat one argument: '@() + @()' unparenthesised
# makes the parser treat '+' as a positional parameter.
Invoke-Checked -FilePath $Python -ArgumentList (@(
    '-m', 'pip', 'install', '--disable-pip-version-check', '--no-cache-dir'
) + @([string[]]$Manifest.packages)) -Label 'Install SPOT6 dependencies'

# PS 5.1 swallows double quotes in "-c <code>" passed to an .exe, so run a file.
$ProbeCode = 'import cv2, rasterio, shapely, torch, ultralytics; assert torch.version.cuda is None, "CUDA-enabled torch build"; assert not torch.cuda.is_available(), "CUDA is available"; print("cpu runtime ok")'
$ProbeFile = Join-Path $CacheRoot 'runtime_probe.py'
Write-Utf8NoBom -Path $ProbeFile -Text $ProbeCode
$ProbeText = (& $Python $ProbeFile 2>&1 | Out-String).Trim()
if ($LASTEXITCODE -ne 0) { throw "Runtime probe failed (exit code $LASTEXITCODE): $ProbeText" }
Write-RuntimeLog "Runtime probe: $ProbeText"
Write-RuntimeLog 'Online runtime provisioning completed.'
Write-Host 'SPOT6 online runtime provisioned.'
