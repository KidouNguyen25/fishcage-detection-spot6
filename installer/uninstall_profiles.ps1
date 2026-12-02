<# Remove only SPOT6 plugin state from every current-user QGIS3/QGIS4 profile. #>
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string]$QgisRoot,
    [string]$AppRoot = '',
    [string]$PluginId = 'spot6_cage_detection'
)

$ErrorActionPreference = 'Stop'
if ($PluginId -notmatch '^[a-z0-9_]+$') {
    throw "Plugin ID khong hop le: $PluginId"
}
$errors = @()
foreach ($family in @(
    [PSCustomObject]@{ Name = 'QGIS3'; IniName = 'QGIS3.ini' },
    [PSCustomObject]@{ Name = 'QGIS4'; IniName = 'QGIS4.ini' }
)) {
    $profilesRoot = Join-Path (Join-Path $QgisRoot $family.Name) 'profiles'
    if (-not (Test-Path -LiteralPath $profilesRoot -PathType Container)) { continue }
    try {
        $profiles = @(Get-ChildItem -LiteralPath $profilesRoot -Directory -ErrorAction Stop)
    } catch {
        $errors += "$($family.Name): khong doc duoc danh sach profile: $($_.Exception.Message)"
        continue
    }
    foreach ($profile in $profiles) {
        try {
            $plugin = Join-Path $profile.FullName (Join-Path 'python\plugins' $PluginId)
            if (Test-Path -LiteralPath $plugin) {
                Remove-Item -LiteralPath $plugin -Recurse -Force
            }

            $iniPath = Join-Path (Join-Path $profile.FullName 'QGIS') $family.IniName
            if (Test-Path -LiteralPath $iniPath -PathType Leaf) {
                $content = [System.IO.File]::ReadAllText($iniPath)
                $pluginPattern = [regex]::Escape($PluginId)
                $updated = [regex]::Replace(
                    $content,
                    "(?m)^(?:$pluginPattern|watchDogTimestamp\\$pluginPattern)=.*(?:\r?\n)?",
                    ''
                )
                if ($updated -ne $content) {
                    $token = [guid]::NewGuid().ToString('N')
                    $temporary = "$iniPath.$token.tmp"
                    $replaceBackup = "$iniPath.$token.replace-backup"
                    [System.IO.File]::WriteAllText(
                        $temporary, $updated, [System.Text.UTF8Encoding]::new($false)
                    )
                    try {
                        [System.IO.File]::Replace($temporary, $iniPath, $replaceBackup)
                    } finally {
                        if (Test-Path -LiteralPath $temporary) {
                            Remove-Item -LiteralPath $temporary -Force
                        }
                        if (Test-Path -LiteralPath $replaceBackup) {
                            Remove-Item -LiteralPath $replaceBackup -Force
                        }
                    }
                }
            }
            Write-Host "Da go plugin khoi $($family.Name) profile: $($profile.Name)"
        } catch {
            $errors += "$($family.Name)/$($profile.Name): $($_.Exception.Message)"
        }
    }
}

if ($errors.Count -gt 0) {
    throw "Khong go duoc plugin khoi mot so profile: $($errors -join '; ')"
}

function Get-OwnedAppPaths {
    param([Parameter(Mandatory)] [string]$Root)
    $manifestPath = Join-Path $Root 'release_manifest.json'
    if (-not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) { return @() }
    try { $manifest = Get-Content -Raw -LiteralPath $manifestPath | ConvertFrom-Json }
    catch { return @() }
    $paths = @()
    if ($manifest.owned_files -is [System.Array]) {
        $paths += @($manifest.owned_files | ForEach-Object { [string]$_ })
    } else {
        $entries = $manifest.managed_files.data
        if ($entries) {
            $paths += @($entries.PSObject.Properties | ForEach-Object { [string]$_.Name })
        }
        $paths += 'release_manifest.json'
    }
    return @($paths | Where-Object {
        $_ -and $_ -notmatch '(^|[\\/])\.\.([\\/]|$)|^[\\/]|^[A-Za-z]:'
    } | Select-Object -Unique)
}

function Remove-OwnedAppFiles {
    param([Parameter(Mandatory)] [string]$Root)
    $owned = @(Get-OwnedAppPaths -Root $Root)
    foreach ($relative in $owned) {
        $target = [System.IO.Path]::GetFullPath((Join-Path $Root ($relative -replace '/', '\')))
        $resolvedRoot = [System.IO.Path]::GetFullPath($Root).TrimEnd('\')
        if (-not $target.StartsWith($resolvedRoot + '\', [System.StringComparison]::OrdinalIgnoreCase) -and
            $target -ne $resolvedRoot) {
            throw "Tu choi xoa duong dan ngoai app root: $target"
        }
        if (Test-Path -LiteralPath $target -PathType Leaf) {
            Remove-Item -LiteralPath $target -Force
        }
        $current = Split-Path -Parent $target
        while ($current -and $current -ne $resolvedRoot -and (Test-Path -LiteralPath $current -PathType Container)) {
            if (@(Get-ChildItem -LiteralPath $current -Force).Count -ne 0) { break }
            Remove-Item -LiteralPath $current -Force
            $current = Split-Path -Parent $current
        }
    }
}

function Remove-InstallerCreatedFiles {
    <# Product files that release_manifest.json cannot list, so owned_files never
       covers them and Remove-OwnedAppFiles can never reach them:
       - recovery\SPOT6CageDetectionSetup.exe, copied from {srcexe} by CurStepChanged;
       - recovery\data\release_manifest.json, a copy of the manifest itself, which
         the builder writes after the owned-file list has already been computed;
       - install_failure.log, written by install_release.ps1 on a failed transaction;
       - .spot6-install-<token>.backup, left behind if cleanup was interrupted;
       - __pycache__ / *.pyc, generated the first time the bundled runtime executes.
       Keep this list in step with SPOT6CageDetection.iss, install_release.ps1 and
       build_offline_release.py. #>
    param([Parameter(Mandatory)] [string]$Root)
    $resolvedRoot = [System.IO.Path]::GetFullPath($Root).TrimEnd('\')
    if (-not (Test-Path -LiteralPath $resolvedRoot -PathType Container)) { return }

    foreach ($relative in @(
        'recovery\SPOT6CageDetectionSetup.exe',
        'recovery\data\release_manifest.json',
        'install_failure.log',
        'installer\online_runtime.ps1',
        'installer\online_runtime.json')) {
        $target = Join-Path $resolvedRoot $relative
        if (Test-Path -LiteralPath $target -PathType Leaf) {
            Remove-Item -LiteralPath $target -Force -ErrorAction SilentlyContinue
        }
    }
    foreach ($backup in @(Get-ChildItem -LiteralPath $resolvedRoot -Directory -Force `
        -Filter '.spot6-install-*.backup' -ErrorAction SilentlyContinue)) {
        Remove-Item -LiteralPath $backup.FullName -Recurse -Force -ErrorAction SilentlyContinue
    }
    # Deepest first: removing an inner __pycache__ can empty its parent.
    foreach ($cache in @(Get-ChildItem -LiteralPath $resolvedRoot -Directory -Recurse -Force `
        -Filter '__pycache__' -ErrorAction SilentlyContinue |
        Sort-Object { $_.FullName.Length } -Descending)) {
        Remove-Item -LiteralPath $cache.FullName -Recurse -Force -ErrorAction SilentlyContinue
    }
    # -Include with -LiteralPath is unreliable on PowerShell 5.1; filter explicitly.
    foreach ($pyc in @(Get-ChildItem -LiteralPath $resolvedRoot -File -Recurse -Force `
        -ErrorAction SilentlyContinue |
        Where-Object { $_.Extension -in @('.pyc', '.pyo') })) {
        Remove-Item -LiteralPath $pyc.FullName -Force -ErrorAction SilentlyContinue
    }
    # Online AI releases provision the runtime with pip and download into cache/,
    # so release_manifest.json never lists these and owned_files cannot reach them.
    # Offline runtime is manifest-owned and already gone here, so this is a no-op.
    foreach ($dirName in @('runtime', 'cache', 'logs')) {
        $dir = Join-Path $resolvedRoot $dirName
        if (Test-Path -LiteralPath $dir -PathType Container) {
            Remove-Item -LiteralPath $dir -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}

function Remove-EmptyAppDirectories {
    <# Inno only deletes {app} when it is empty, so collapse the directories the
       removals above emptied. User output folders keep files and therefore survive. #>
    param([Parameter(Mandatory)] [string]$Root)
    $resolvedRoot = [System.IO.Path]::GetFullPath($Root).TrimEnd('\')
    if (-not (Test-Path -LiteralPath $resolvedRoot -PathType Container)) { return }
    foreach ($directory in @(Get-ChildItem -LiteralPath $resolvedRoot -Directory -Recurse -Force `
        -ErrorAction SilentlyContinue | Sort-Object { $_.FullName.Length } -Descending)) {
        if (-not (Test-Path -LiteralPath $directory.FullName -PathType Container)) { continue }
        if (@(Get-ChildItem -LiteralPath $directory.FullName -Force -ErrorAction SilentlyContinue).Count -ne 0) { continue }
        Remove-Item -LiteralPath $directory.FullName -Force -ErrorAction SilentlyContinue
    }
}

# Product-owned paths and installer-created files are removed. Genuinely unknown
# files (user output folders) deliberately keep {app} non-empty so Inno leaves them.
if ($AppRoot) {
    Remove-OwnedAppFiles -Root $AppRoot
    Remove-InstallerCreatedFiles -Root $AppRoot
    Remove-EmptyAppDirectories -Root $AppRoot
}
