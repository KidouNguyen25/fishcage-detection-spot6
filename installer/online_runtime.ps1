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
        [Parameter(Mandatory)][ValidatePattern('^[A-Fa-f0-9]{64}$')][string]$ExpectedSha256,
        [int64]$ExpectedSize = 0
    )
    $Parent = Split-Path -Parent $Destination
    [System.IO.Directory]::CreateDirectory($Parent) | Out-Null
    $Partial = "$Destination.part"
    if (Test-Path -LiteralPath $Partial) { Remove-Item -LiteralPath $Partial -Force }
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $Client = [System.Net.WebClient]::new()
    try { $Client.DownloadFile($Url, $Partial) } finally { $Client.Dispose() }
    if ($ExpectedSize -gt 0 -and (Get-Item -LiteralPath $Partial).Length -ne $ExpectedSize) {
        Remove-Item -LiteralPath $Partial -Force -ErrorAction SilentlyContinue
        throw "Downloaded file has wrong size: $Url"
    }
    $Actual = (Get-FileHash -LiteralPath $Partial -Algorithm SHA256).Hash
    if ($Actual -ne $ExpectedSha256.ToUpperInvariant()) {
        Remove-Item -LiteralPath $Partial -Force -ErrorAction SilentlyContinue
        throw "Downloaded file has wrong SHA-256: $Url"
    }
    Move-Item -LiteralPath $Partial -Destination $Destination -Force
}

function Ensure-CheckedDownload {
    param(
        [Parameter(Mandatory)][string]$Url,
        [Parameter(Mandatory)][string]$Destination,
        [Parameter(Mandatory)][ValidatePattern('^[A-Fa-f0-9]{64}$')][string]$ExpectedSha256
    )
    if (Test-Path -LiteralPath $Destination -PathType Leaf) {
        $CachedHash = (Get-FileHash -LiteralPath $Destination -Algorithm SHA256).Hash
        if ($CachedHash -eq $ExpectedSha256.ToUpperInvariant()) { return }
        Remove-Item -LiteralPath $Destination -Force
    }
    Download-Checked -Url $Url -Destination $Destination -ExpectedSha256 $ExpectedSha256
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
foreach ($Artifact in @($Manifest.python, $Manifest.pip)) {
    if (-not $Artifact.url -or [string]$Artifact.sha256 -notmatch '^[A-Fa-f0-9]{64}$') {
        throw 'Online runtime manifest must pin every bootstrap artifact with a SHA-256 checksum.'
    }
}

$CacheRoot = Join-Path $AppRoot 'cache'
$RuntimeRoot = Join-Path $AppRoot 'runtime'
[System.IO.Directory]::CreateDirectory($CacheRoot) | Out-Null

Write-RuntimeLog "Provisioning online runtime into $RuntimeRoot"

$PythonArchive = Join-Path $CacheRoot "python-$($Manifest.python.version)-embed-amd64.zip"
Write-RuntimeLog "Checking pinned Python $($Manifest.python.version) archive"
Ensure-CheckedDownload -Url ([string]$Manifest.python.url) -Destination $PythonArchive -ExpectedSha256 ([string]$Manifest.python.sha256)

$PipWheel = Join-Path $CacheRoot "pip-$($Manifest.pip.version)-py3-none-any.whl"
Write-RuntimeLog "Checking pinned pip $($Manifest.pip.version) wheel"
Ensure-CheckedDownload -Url ([string]$Manifest.pip.url) -Destination $PipWheel -ExpectedSha256 ([string]$Manifest.pip.sha256)

# Idempotent: a partial runtime from a previous failed attempt must not remain.
if (Test-Path -LiteralPath $RuntimeRoot) { Remove-Item -LiteralPath $RuntimeRoot -Recurse -Force }
[System.IO.Directory]::CreateDirectory($RuntimeRoot) | Out-Null
Expand-Archive -LiteralPath $PythonArchive -DestinationPath $RuntimeRoot -Force
Set-EmbeddedPythonSite -RuntimeRoot $RuntimeRoot
$Python = Join-Path $RuntimeRoot 'python.exe'
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { throw "python.exe missing after extract: $Python" }

# Bootstrap pip from a pinned, hash-verified wheel instead of a mutable get-pip.py.
$SitePackages = Join-Path $RuntimeRoot 'Lib\site-packages'
[System.IO.Directory]::CreateDirectory($SitePackages) | Out-Null
$PipWheelZip = Join-Path $CacheRoot "pip-$($Manifest.pip.version).zip"
Copy-Item -LiteralPath $PipWheel -Destination $PipWheelZip -Force
try {
    Expand-Archive -LiteralPath $PipWheelZip -DestinationPath $SitePackages -Force
} finally {
    Remove-Item -LiteralPath $PipWheelZip -Force -ErrorAction SilentlyContinue
}
Write-RuntimeLog "Bootstrapped pip $($Manifest.pip.version) from verified wheel"
Invoke-Checked -FilePath $Python -ArgumentList @('-m', 'pip', '--version') -Label 'Verify pip bootstrap'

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
