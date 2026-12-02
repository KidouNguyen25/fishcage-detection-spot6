<# Install app data and all QGIS profile copies inside one verified transaction. #>
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string]$StagedRoot,
    [Parameter(Mandatory)] [string]$AppRoot,
    [Parameter(Mandatory)] [string]$QgisRoot,
    [ValidateSet('', 'BeforeProfileInstall', 'AfterAppInstall', 'AfterManagedInstall',
        'AfterRuntimeInstall', 'AfterProfileInstall', 'BeforeCommit')] [string]$FailureInjection = ''
)

$ErrorActionPreference = 'Stop'

function Remove-ItemsBestEffort {
    param([Parameter(Mandatory)] $Paths)
    foreach ($path in @($Paths)) {
        if (-not $path) { continue }
        try {
            if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Recurse -Force }
        } catch { Write-Warning "Khong don duoc $path`: $($_.Exception.Message)" }
    }
}

function Restore-AppItems {
    param([Parameter(Mandatory)] $Transactions, [Parameter(Mandatory)] [string]$BackupRoot)
    $errors = @()
    $items = @($Transactions)
    for ($index = $items.Count - 1; $index -ge 0; $index--) {
        $transaction = $items[$index]
        try {
            if ($transaction.NewInstalled -and (Test-Path -LiteralPath $transaction.Destination)) {
                Remove-Item -LiteralPath $transaction.Destination -Recurse -Force
            }
            if ($transaction.BackupCreated -and (Test-Path -LiteralPath $transaction.Backup)) {
                New-Item -ItemType Directory -Path (Split-Path -Parent $transaction.Destination) -Force | Out-Null
                Move-Item -LiteralPath $transaction.Backup -Destination $transaction.Destination
            }
        } catch { $errors += "$($transaction.Name): $($_.Exception.Message)" }
    }
    Remove-ItemsBestEffort -Paths @($BackupRoot)
    if ($errors.Count -gt 0) { throw "Rollback app khong hoan tat: $($errors -join '; ')" }
}

function Resolve-SafeChild {
    param([Parameter(Mandatory)] [string]$Root, [Parameter(Mandatory)] [string]$Relative)
    if (-not $Relative -or
        $Relative.Contains([char]92) -or
        $Relative.Contains(':') -or
        $Relative.Contains([char]0) -or
        [System.IO.Path]::IsPathRooted($Relative)) {
        throw "Unsafe previous managed path: $Relative"
    }

    $parts = $Relative.Split('/')
    if ($parts -contains '' -or $parts -contains '.' -or $parts -contains '..') {
        throw "Unsafe previous managed path: $Relative"
    }
    $rootFull = [System.IO.Path]::GetFullPath($Root).TrimEnd([char[]]@('\', '/'))
    $targetFull = [System.IO.Path]::GetFullPath(
        (Join-Path $rootFull ($Relative.Replace('/', '\')))
    )
    $rootPrefix = $rootFull + '\'
    if ($targetFull -ne $rootFull -and
        -not $targetFull.StartsWith($rootPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Previous managed path escapes its root: $Relative"
    }

    $current = $rootFull
    foreach ($part in $parts) {
        $current = Join-Path $current $part
        if (Test-Path -LiteralPath $current) {
            $item = Get-Item -LiteralPath $current -Force
            if (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
                throw "Previous managed path traverses a reparse point: $Relative"
            }
        }
    }
    return $targetFull
}

function Get-PreviousOwnedDataFiles {
    param([Parameter(Mandatory)] [string]$ManifestPath, [Parameter(Mandatory)] [string]$Root)
    if (-not (Test-Path -LiteralPath $ManifestPath -PathType Leaf)) { return @() }
    try { $manifest = Get-Content -Raw -LiteralPath $ManifestPath | ConvertFrom-Json }
    catch { return @() }
    $entries = $manifest.managed_files.data
    if (-not $entries) { return @() }
    $owned = @()
    foreach ($entry in $entries.PSObject.Properties) {
        $relative = [string]$entry.Name
        try { $destination = Resolve-SafeChild -Root $Root -Relative $relative }
        catch { continue }
        if (-not (Test-Path -LiteralPath $destination -PathType Leaf)) { continue }
        $expected = [string]$entry.Value
        if ($expected -match '^[0-9a-fA-F]{64}$') {
            $sha = [System.Security.Cryptography.SHA256]::Create()
            try {
                $stream = [System.IO.File]::OpenRead($destination)
                try { $actual = ([System.BitConverter]::ToString($sha.ComputeHash($stream))).Replace('-', '') }
                finally { $stream.Dispose() }
            } finally { $sha.Dispose() }
            if ($actual -ne $expected) { continue }
        }
        $owned += [PSCustomObject]@{ Relative = $relative; Destination = $destination }
    }
    return @($owned)
}

function Backup-PreviousOwnedDataFiles {
    param(
        [Parameter(Mandatory)] $OwnedFiles,
        [Parameter(Mandatory)] [string]$BackupRoot,
        [Parameter(Mandatory)] [ref]$Transactions
    )
    foreach ($owned in @($OwnedFiles)) {
        $backup = Join-Path $BackupRoot (Join-Path 'previous-owned' ($owned.Relative -replace '/', '\'))
        New-Item -ItemType Directory -Path (Split-Path -Parent $backup) -Force | Out-Null
        $transaction = [PSCustomObject]@{
            Name = "previous-owned-$($owned.Relative)"; Source = $null
            Destination = $owned.Destination; Backup = $backup
            BackupCreated = $false; NewInstalled = $false
        }
        $Transactions.Value += $transaction
        Move-Item -LiteralPath $owned.Destination -Destination $backup
        $transaction.BackupCreated = $true
    }
}

function Remove-EmptyOwnedParents {
    param([Parameter(Mandatory)] $OwnedFiles, [Parameter(Mandatory)] [string]$Root)
    foreach ($owned in @($OwnedFiles)) {
        $current = Split-Path -Parent $owned.Destination
        while ($current -and ([System.IO.Path]::GetFullPath($current) -ne [System.IO.Path]::GetFullPath($Root))) {
            if (-not (Test-Path -LiteralPath $current -PathType Container)) { break }
            if (@(Get-ChildItem -LiteralPath $current -Force).Count -ne 0) { break }
            Remove-Item -LiteralPath $current -Force
            $current = Split-Path -Parent $current
        }
    }
}

function Backup-PreviousOwnedDirectories {
    param(
        [Parameter(Mandatory)] $OwnedFiles,
        [Parameter(Mandatory)] [string]$Root,
        [Parameter(Mandatory)] [string]$BackupRoot,
        [Parameter(Mandatory)] [ref]$Transactions
    )
    $directoryNames = @('runtime', 'recovery', 'installer', 'managed')
    $swapped = @()
    foreach ($name in $directoryNames) {
        $ownedInDirectory = @($OwnedFiles | Where-Object {
            ([string]$_.Relative) -match "^$([regex]::Escape($name))/"
        })
        if ($ownedInDirectory.Count -eq 0) { continue }
        $destination = Join-Path $Root $name
        if (-not (Test-Path -LiteralPath $destination -PathType Container)) { continue }
        $backup = Join-Path $BackupRoot "root-$name"
        $transaction = [PSCustomObject]@{
            Name = "root-$name"; Source = $null; Destination = $destination
            Backup = $backup; BackupCreated = $false; NewInstalled = $false
        }
        $Transactions.Value += $transaction
        Move-Item -LiteralPath $destination -Destination $backup
        $transaction.BackupCreated = $true
        $swapped += $ownedInDirectory
    }
    return @($OwnedFiles | Where-Object { $swapped -notcontains $_ })
}

function Install-AppDirectory {
    param(
        [Parameter(Mandatory)] [string]$Source,
        [Parameter(Mandatory)] [string]$Destination,
        [Parameter(Mandatory)] [string]$BackupRoot,
        [Parameter(Mandatory)] [ref]$Transactions
    )
    $backup = Join-Path $BackupRoot "root-$([System.IO.Path]::GetFileName($Destination))"
    $transaction = [PSCustomObject]@{
        Name = "root-$([System.IO.Path]::GetFileName($Destination))"; Source = $Source
        Destination = $Destination; Backup = $backup
        BackupCreated = $false; NewInstalled = $false
    }
    $Transactions.Value += $transaction
    if (Test-Path -LiteralPath $Destination -PathType Container) {
        if (Test-Path -LiteralPath $backup) {
            Remove-Item -LiteralPath $backup -Recurse -Force
        }
        Move-Item -LiteralPath $Destination -Destination $backup
        $transaction.BackupCreated = $true
    } elseif (Test-Path -LiteralPath $Destination) {
        throw "Khong the thay the file bang thu muc: $Destination"
    }
    Copy-Item -LiteralPath $Source -Destination $Destination -Recurse -Force
    $transaction.NewInstalled = $true
    Remove-Item -LiteralPath $Source -Recurse -Force -ErrorAction SilentlyContinue
}

function Install-AppTree {
    param(
        [Parameter(Mandatory)] [string]$Source,
        [Parameter(Mandatory)] [string]$Destination,
        [Parameter(Mandatory)] [string]$BackupRoot,
        [Parameter(Mandatory)] [ref]$Transactions
    )
    foreach ($file in @(Get-ChildItem -LiteralPath $Source -File -Recurse -Force)) {
        $relative = $file.FullName.Substring($Source.Length).TrimStart([char[]]@('\', '/'))
        $target = Join-Path $Destination $relative
        $backup = Join-Path $BackupRoot (Join-Path 'merged' $relative)
        New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force | Out-Null
        $transaction = [PSCustomObject]@{
            Name = "merged-$relative"; Source = $file.FullName; Destination = $target
            Backup = $backup; BackupCreated = $false; NewInstalled = $false
        }
        $Transactions.Value += $transaction
        if (Test-Path -LiteralPath $target) {
            New-Item -ItemType Directory -Path (Split-Path -Parent $backup) -Force | Out-Null
            Move-Item -LiteralPath $target -Destination $backup
            $transaction.BackupCreated = $true
        }
        # Inno Setup can still hold a readable handle on files below the
        # staging root while CurStepChanged runs. Copying keeps that source
        # handle valid; a rename would fail with WinError 32. The temporary
        # staging tree is owned by the installer and is cleaned up afterwards.
        Copy-Item -LiteralPath $file.FullName -Destination $target -Force
        $transaction.NewInstalled = $true
    }
    Remove-Item -LiteralPath $Source -Recurse -Force -ErrorAction SilentlyContinue
}

function Install-AppItem {
    param(
        [Parameter(Mandatory)] $Source,
        [Parameter(Mandatory)] [string]$Destination,
        [Parameter(Mandatory)] [string]$BackupRoot,
        [Parameter(Mandatory)] [ref]$Transactions
    )
    if ($Source.PSIsContainer) {
        # Product-owned roots swap as one item: this avoids deep per-file
        # backups that exceed PowerShell 5.1's legacy MAX_PATH limit.
        if ($Source.Name -in @('runtime', 'recovery', 'installer', 'managed', 'models')) {
            Install-AppDirectory -Source $Source.FullName -Destination $Destination `
                -BackupRoot $BackupRoot -Transactions $Transactions
        } else {
            New-Item -ItemType Directory -Path $Destination -Force | Out-Null
            Install-AppTree -Source $Source.FullName -Destination $Destination `
                -BackupRoot $BackupRoot -Transactions $Transactions
        }
        return
    }
    $backup = Join-Path $BackupRoot $Source.Name
    $transaction = [PSCustomObject]@{
        Name = $Source.Name; Source = $Source.FullName; Destination = $Destination
        Backup = $backup; BackupCreated = $false; NewInstalled = $false
    }
    $Transactions.Value += $transaction
    if (Test-Path -LiteralPath $Destination) {
        New-Item -ItemType Directory -Path (Split-Path -Parent $backup) -Force | Out-Null
        Move-Item -LiteralPath $Destination -Destination $backup
        $transaction.BackupCreated = $true
    }
    New-Item -ItemType Directory -Path (Split-Path -Parent $Destination) -Force | Out-Null
    # Do not rename from Inno's still-open staging tree. A copy is safe under
    # FILE_SHARE_READ/FILE_SHARE_WRITE and preserves rollback data.
    Copy-Item -LiteralPath $Source.FullName -Destination $Destination -Force
    Remove-Item -LiteralPath $Source.FullName -Force -ErrorAction SilentlyContinue
    $transaction.NewInstalled = $true
}

$required = @(
    (Join-Path $StagedRoot 'release_manifest.json'),
    (Join-Path $StagedRoot 'recovery\plugin\metadata.txt'),
    (Join-Path $StagedRoot 'installer\install_profiles.ps1'),
    (Join-Path $StagedRoot 'installer\verify_install.py'),
    (Join-Path $StagedRoot 'installer\verify_install.ps1'),
    (Join-Path $StagedRoot 'installer\uninstall_profiles.ps1')
)
foreach ($path in $required) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Release staging thieu file: $path" }
}
$stagedManifest = Get-Content -Raw -LiteralPath (Join-Path $StagedRoot 'release_manifest.json') | ConvertFrom-Json
$stagedEdition = [string]$stagedManifest.edition
if ($stagedEdition -notin @('ai', 'traditional')) {
    throw "Unknown release edition: $stagedEdition"
}
if ([string]$stagedManifest.distribution.runtime -eq 'cpu-online') {
    foreach ($relative in @('installer\online_runtime.ps1', 'installer\online_runtime.json')) {
        $bootstrapPath = Join-Path $StagedRoot $relative
        if (-not (Test-Path -LiteralPath $bootstrapPath -PathType Leaf)) {
            throw "Online runtime staging thieu file: $bootstrapPath"
        }
    }
}
$pluginId = 'spot6_cage_detection'
if ($stagedManifest.install_identity -and $stagedManifest.install_identity.plugin_id) {
    $pluginId = [string]$stagedManifest.install_identity.plugin_id
}
if ($pluginId -notmatch '^[a-z0-9_]+$') {
    throw "Unknown plugin identity: $pluginId"
}

New-Item -ItemType Directory -Path $AppRoot -Force | Out-Null
$token = [guid]::NewGuid().ToString('N')
$backupRoot = Join-Path $AppRoot ".spot6-install-$token.backup"
$failureLog = Join-Path $AppRoot 'install_failure.log'
Remove-Item -LiteralPath $failureLog -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Path $backupRoot -Force | Out-Null
$profileJournal = Join-Path $backupRoot 'profiles.json'
$transactions = @()
$profilesInstalled = $false

try {
    $owned = @(Get-PreviousOwnedDataFiles `
        -ManifestPath (Join-Path $AppRoot 'release_manifest.json') -Root $AppRoot
    )
    if ($owned.Count -gt 0) {
        $remainingOwned = @(Backup-PreviousOwnedDirectories `
            -OwnedFiles $owned -Root $AppRoot -BackupRoot $backupRoot `
            -Transactions ([ref]$transactions)
        )
        if ($remainingOwned.Count -gt 0) {
            Backup-PreviousOwnedDataFiles -OwnedFiles $remainingOwned `
                -BackupRoot $backupRoot -Transactions ([ref]$transactions)
            Remove-EmptyOwnedParents -OwnedFiles $remainingOwned -Root $AppRoot
        }
    }

    foreach ($source in Get-ChildItem -LiteralPath $StagedRoot -Force -ErrorAction Stop) {
        $destination = Join-Path $AppRoot $source.Name
        Install-AppItem -Source $source -Destination $destination -BackupRoot $backupRoot -Transactions ([ref]$transactions)
        if ($FailureInjection -eq 'AfterManagedInstall' -and $source.Name -eq 'managed') {
            throw 'Injected failure after managed install.'
        }
        if ($FailureInjection -eq 'AfterRuntimeInstall' -and $source.Name -eq 'runtime') {
            throw 'Injected failure after runtime install.'
        }
    }
    if ($FailureInjection -eq 'AfterAppInstall') { throw 'Injected failure after app install.' }
    if ($FailureInjection -eq 'BeforeProfileInstall') { throw 'Injected failure before profile install.' }

    $profileScript = Join-Path $AppRoot 'installer\install_profiles.ps1'
    & $profileScript -Mode Install -PluginSource (Join-Path $AppRoot 'recovery\plugin') `
        -QgisRoot $QgisRoot -PluginId $pluginId -KeepBackups -JournalPath $profileJournal
    $profilesInstalled = $true
    if ($FailureInjection -eq 'AfterProfileInstall') { throw 'Injected failure after profile install.' }

    # Online AI releases ship no runtime; provision it from PyPI before the
    # verifier looks for runtime\python.exe. Runs inside the try so a failure
    # rolls the transaction back like any other post-install step.
    if ([string]$stagedManifest.distribution.runtime -eq 'cpu-online') {
        $onlineScript = Join-Path $AppRoot 'installer\online_runtime.ps1'
        $onlineManifest = Join-Path $AppRoot 'installer\online_runtime.json'
        foreach ($bootstrapPath in @($onlineScript, $onlineManifest)) {
            if (-not (Test-Path -LiteralPath $bootstrapPath -PathType Leaf)) {
                throw "Online runtime bootstrap file missing: $bootstrapPath"
            }
        }
        & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $onlineScript -AppRoot $AppRoot
        if ($LASTEXITCODE -ne 0) { throw 'Online runtime provisioning failed.' }
    }

    $manifest = Get-Content -Raw -LiteralPath (Join-Path $AppRoot 'release_manifest.json') | ConvertFrom-Json
    $edition = [string]$manifest.edition
    if ($edition -eq 'ai') {
        $runtimePython = Join-Path $AppRoot 'runtime\python.exe'
        if (-not (Test-Path -LiteralPath $runtimePython -PathType Leaf)) {
            throw "AI runtime interpreter missing: $runtimePython"
        }
        $verifyScript = Join-Path $AppRoot 'installer\verify_install.py'
        $verificationOutput = @(
            & $runtimePython $verifyScript --data-root $AppRoot --qgis-root $QgisRoot 2>&1 |
                ForEach-Object { [string]$_ }
        )
        $verificationExitCode = $LASTEXITCODE
        if ($verificationExitCode -ne 0) {
            $detail = ($verificationOutput -join ' ').Trim()
            if (-not $detail) { $detail = 'khong co chi tiet verifier' }
            throw "Post-install verification exit code $verificationExitCode`: $detail"
        }
    } elseif ($edition -eq 'traditional') {
        $verifyScript = Join-Path $AppRoot 'installer\verify_install.ps1'
        $verificationOutput = @(
            & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $verifyScript `
                -DataRoot $AppRoot -QgisRoot $QgisRoot 2>&1 |
                ForEach-Object { [string]$_ }
        )
        $verificationExitCode = $LASTEXITCODE
        if ($verificationExitCode -ne 0) {
            $detail = ($verificationOutput -join ' ').Trim()
            if (-not $detail) { $detail = 'khong co chi tiet verifier' }
            throw "Post-install verification exit code $verificationExitCode`: $detail"
        }
    } else {
        throw "Unknown release edition: $edition"
    }
    if ($FailureInjection -eq 'BeforeCommit') { throw 'Injected failure before commit.' }
} catch {
    $installError = $_.Exception.Message
    try {
        $diagnostic = @(
            "SPOT6 release transaction failed: $installError"
            "StagedRoot=$StagedRoot"
            "AppRoot=$AppRoot"
            "QgisRoot=$QgisRoot"
        )
        if ($verificationOutput) {
            $diagnostic += 'Verifier output:'
            $diagnostic += @($verificationOutput | ForEach-Object { [string]$_ })
        }
        [System.IO.File]::WriteAllLines(
            $failureLog,
            $diagnostic,
            [System.Text.UTF8Encoding]::new($false)
        )
    } catch { Write-Warning "Khong ghi duoc log loi cai dat: $($_.Exception.Message)" }
    $rollbackErrors = @()
    if ($profilesInstalled -and (Test-Path -LiteralPath $profileJournal)) {
        try {
            $profileScript = Join-Path $AppRoot 'installer\install_profiles.ps1'
            & $profileScript -Mode Rollback -QgisRoot $QgisRoot -JournalPath $profileJournal
        } catch { $rollbackErrors += $_.Exception.Message }
    }
    try { Restore-AppItems -Transactions $transactions -BackupRoot $backupRoot } catch {
        $rollbackErrors += $_.Exception.Message
    }
    if ($rollbackErrors.Count -gt 0) {
        throw "$installError Rollback errors: $($rollbackErrors -join '; ')"
    }
    throw $installError
}

# Verification succeeded. Cleanup is best-effort because the installed state is already valid.
try {
    $profileScript = Join-Path $AppRoot 'installer\install_profiles.ps1'
    & $profileScript -Mode Commit -QgisRoot $QgisRoot -JournalPath $profileJournal
} catch { Write-Warning "Khong don het backup profile: $($_.Exception.Message)" }
Remove-ItemsBestEffort -Paths @($backupRoot)
Remove-Item -LiteralPath $failureLog -Force -ErrorAction SilentlyContinue
Write-Host 'SPOT6 release transaction verified and committed.'
