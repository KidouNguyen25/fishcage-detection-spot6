<# Build and compile one offline installer edition. #>
[CmdletBinding()]
param(
    [ValidateSet('Traditional', 'AI')]
    [string]$Edition = 'AI',
    [switch]$Parallel,
    [switch]$Online,
    [switch]$AllowDirty,
    [string]$ReleaseVersion = '0.6.0',
    [string]$ReleaseId = '',
    [string]$Runtime = '',
    [string]$Weights = '',
    [string]$ModelJson = '',
    [string]$Status = '',
    [string]$ReleaseStatus = '',
    [string]$ModelValidationStatus = '',
    [string]$Config = '',
    [string]$BuildPython = '',
    [string]$InnoCompiler = ''
)

$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$editionId = $Edition.ToLowerInvariant()
if (-not $ReleaseId) {
    $ReleaseId = if ($Parallel) {
        "spot6-$ReleaseVersion-$editionId-parallel"
    } else {
        "spot6-$ReleaseVersion-$editionId"
    }
}
if (-not $ReleaseStatus) {
    $ReleaseStatus = if ($Status -and $Status -notin @('PILOT_UNVALIDATED', 'NOT_APPLICABLE')) {
        $Status
    } else { 'RELEASE_CANDIDATE' }
}
if (-not $ModelValidationStatus) {
    $ModelValidationStatus = if ($Edition -eq 'Traditional') { 'NOT_APPLICABLE' } else { 'PILOT_UNVALIDATED' }
}
if (-not $BuildPython) {
    $workspacePython = Join-Path $root '.venv\Scripts\python.exe'
    $BuildPython = if (Test-Path -LiteralPath $workspacePython) { $workspacePython } else { 'python' }
}
if (-not $Config) { $Config = Join-Path $root 'configs\spot6_human_v3.yaml' }

if ($Edition -eq 'AI') {
    # Online AI provisions the runtime at install time, so no -Runtime is needed.
    $requiredNames = if ($Online) { @('Weights', 'ModelJson') } else { @('Runtime', 'Weights', 'ModelJson') }
    foreach ($name in $requiredNames) {
        if (-not (Get-Variable -Name $name -ValueOnly)) {
            throw "AI edition requires -$name."
        }
    }
}

$onlineLabel = if ($Online) { '-Online' } else { '' }
$buildLabel = if ($Parallel) { "build-$ReleaseVersion-Parallel-$Edition$onlineLabel" } else { "build-$ReleaseVersion-$Edition$onlineLabel" }
$output = Join-Path $PSScriptRoot $buildLabel
if (Test-Path -LiteralPath $output) {
    throw "Build output da ton tai: $output. Xoa thu muc nay sau khi kiem tra target dung."
}

$builderScript = Join-Path $PSScriptRoot 'build_offline_release.py'
$builderArgs = @(
    $builderScript,
    '--output', $output,
    '--edition', $editionId,
    '--release-id', $ReleaseId,
    '--release-version', $ReleaseVersion,
    '--release-status', $ReleaseStatus,
    '--model-validation-status', $ModelValidationStatus,
    '--config', $Config
)
if ($Edition -eq 'AI') {
    $builderArgs += @('--weights', $Weights, '--model-json', $ModelJson)
    if (-not $Online) { $builderArgs += @('--runtime', $Runtime) }
}
if ($Online) { $builderArgs += '--online' }
if ($Parallel) { $builderArgs += '--parallel' }
if ($AllowDirty) { $builderArgs += '--allow-dirty' }
& $BuildPython @builderArgs
if ($LASTEXITCODE -ne 0) { throw 'Tao offline payload that bai.' }

$iscc = $InnoCompiler
if (-not $iscc) {
    $localCompiler = Join-Path $PSScriptRoot 'toolchain\InnoSetup-6.7.3\ISCC.exe'
    if (Test-Path -LiteralPath $localCompiler) { $iscc = $localCompiler }
}
if (-not $iscc) {
    $command = Get-Command iscc.exe -ErrorAction SilentlyContinue
    if ($command) { $iscc = $command.Source }
}
if (-not $iscc -or -not (Test-Path -LiteralPath $iscc)) {
    throw 'Khong tim thay Inno Setup Compiler (iscc.exe). Payload da tao trong installer\build; cai Inno Setup va chay lai buoc compile.'
}

$iss = Join-Path $PSScriptRoot 'SPOT6CageDetection.iss'
$compileArgs = @('/Qp', "/DEdition=$Edition", "/DBuildRoot=$output")
if ($Parallel) { $compileArgs += '/DParallel=1' }
if ($Online) { $compileArgs += '/DOnline=1' }
& $iscc @compileArgs $iss
if ($LASTEXITCODE -ne 0) { throw 'Inno Setup compile that bai.' }
