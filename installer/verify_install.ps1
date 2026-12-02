[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string]$DataRoot,
    [Parameter(Mandatory)] [string]$QgisRoot
)

$ErrorActionPreference = 'Stop'

function Resolve-SafeChild {
    param([Parameter(Mandatory)] [string]$Root, [Parameter(Mandatory)] [string]$Relative)
    if (-not $Relative -or [System.IO.Path]::IsPathRooted($Relative)) {
        throw "Unsafe managed path: $Relative"
    }
    $parts = $Relative.Replace('/', '\').Split('\')
    if ($parts -contains '..' -or $parts -contains '.') { throw "Unsafe managed path: $Relative" }
    return Join-Path $Root ($Relative.Replace('/', '\'))
}

function Get-Sha256 {
    param([Parameter(Mandatory)] [string]$Path)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    $stream = [System.IO.File]::OpenRead($Path)
    try {
        return ([System.BitConverter]::ToString($sha.ComputeHash($stream))).Replace('-', '').ToLowerInvariant()
    } finally {
        $stream.Dispose()
        $sha.Dispose()
    }
}

function Verify-ManagedRoot {
    param([Parameter(Mandatory)] $Manifest, [Parameter(Mandatory)] [string]$RootName, [Parameter(Mandatory)] [string]$Root)
    $entries = $Manifest.managed_files.$RootName
    if ($null -eq $entries) { throw "Manifest missing managed root: $RootName" }
    $issues = @()
    foreach ($property in $entries.PSObject.Properties | Sort-Object Name) {
        $target = Resolve-SafeChild -Root $Root -Relative ([string]$property.Name)
        if (-not (Test-Path -LiteralPath $target -PathType Leaf)) {
            $issues += "$($property.Name): missing"
            continue
        }
        $actual = Get-Sha256 -Path $target
        if ($actual -ne ([string]$property.Value).ToLowerInvariant()) {
            $issues += "$($property.Name): sha256_mismatch"
        }
    }
    return $issues
}

function Get-PluginId {
    param([Parameter(Mandatory)] $Manifest)
    $value = 'spot6_cage_detection'
    if ($Manifest.install_identity -and $Manifest.install_identity.plugin_id) {
        $value = [string]$Manifest.install_identity.plugin_id
    }
    if ($value -notmatch '^[a-z0-9_]+$') { throw "Invalid plugin_id: $value" }
    return $value
}

$manifestPath = Join-Path $DataRoot 'release_manifest.json'
if (-not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) { throw "Manifest missing: $manifestPath" }
$manifest = Get-Content -Raw -LiteralPath $manifestPath | ConvertFrom-Json
if ([string]$manifest.edition -ne 'traditional') {
    throw "PowerShell verifier is only for Traditional edition, got $($manifest.edition)"
}

$issues = @(Verify-ManagedRoot -Manifest $manifest -RootName 'data' -Root $DataRoot)
$pluginId = Get-PluginId -Manifest $manifest
$checked = @()
foreach ($family in @('QGIS3', 'QGIS4')) {
    $profilesRoot = Join-Path (Join-Path $QgisRoot $family) 'profiles'
    if (-not (Test-Path -LiteralPath $profilesRoot -PathType Container)) { continue }
    foreach ($profile in Get-ChildItem -LiteralPath $profilesRoot -Directory | Sort-Object Name) {
        $label = "$family/$($profile.Name)"
        $plugin = Join-Path $profile.FullName (Join-Path 'python\plugins' $pluginId)
        $issues += @((Verify-ManagedRoot -Manifest $manifest -RootName 'plugin' -Root $plugin) | ForEach-Object { "${label}: $_" })
        $iniName = if ($family -eq 'QGIS3') { 'QGIS3.ini' } else { 'QGIS4.ini' }
        $ini = Join-Path $profile.FullName "QGIS\$iniName"
        if (-not (Test-Path -LiteralPath $ini -PathType Leaf)) { $issues += "${label}: missing $iniName" }
        elseif (-not (Select-String -Path $ini -Pattern "^$([regex]::Escape($pluginId))=true\s*$" -Quiet)) {
            $issues += "${label}: plugin $pluginId is not enabled"
        }
        $checked += $label
    }
}
if ($checked.Count -eq 0) { throw 'No QGIS3/QGIS4 profiles found. Open QGIS once, close it, then run Setup again.' }
if ($issues.Count -gt 0) { throw ('Traditional install verification failed: ' + ($issues -join '; ')) }

[pscustomobject]@{
    release_id = [string]$manifest.release_id
    edition = [string]$manifest.edition
    profiles = $checked
} | ConvertTo-Json -Compress
