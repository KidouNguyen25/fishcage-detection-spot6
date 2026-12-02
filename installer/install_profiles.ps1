<# Transactional install/commit/rollback for every current-user QGIS3/QGIS4 profile. #>
[CmdletBinding()]
param(
    [string]$PluginSource = '',
    [Parameter(Mandatory)] [string]$QgisRoot,
    [ValidateSet('Install', 'Commit', 'Rollback')] [string]$Mode = 'Install',
    [string]$PluginId = 'spot6_cage_detection',
    [string]$JournalPath = '',
    [switch]$KeepBackups,
    [ValidateSet('', 'BeforeFirstBackupMove')] [string]$FailureInjection = ''
)

$ErrorActionPreference = 'Stop'

if ($PluginId -notmatch '^[a-z0-9_]+$') {
    throw "Plugin ID khong hop le: $PluginId"
}

function Get-Spot6Profiles {
    param([Parameter(Mandatory)] [string]$Root)
    $result = @()
    foreach ($family in @(
        [PSCustomObject]@{ Name = 'QGIS3'; IniName = 'QGIS3.ini' },
        [PSCustomObject]@{ Name = 'QGIS4'; IniName = 'QGIS4.ini' }
    )) {
        $profilesRoot = Join-Path (Join-Path $Root $family.Name) 'profiles'
        if (-not (Test-Path -LiteralPath $profilesRoot -PathType Container)) { continue }
        foreach ($profile in Get-ChildItem -LiteralPath $profilesRoot -Directory -ErrorAction Stop) {
            $result += [PSCustomObject]@{
                Family = $family.Name; IniName = $family.IniName
                Profile = $profile; Created = $false
            }
        }
    }
    return $result
}

function Get-InstalledQgisMajors {
    <# QGIS only creates its profile on first launch. Detect the installed
       major versions so a machine that has never opened QGIS can still be
       installed into, instead of failing the whole Setup. #>
    $majors = @()
    foreach ($key in @(
        'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*',
        'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*',
        'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*'
    )) {
        foreach ($entry in @(Get-ItemProperty $key -ErrorAction SilentlyContinue |
            Where-Object { $_.DisplayName -like 'QGIS*' })) {
            $version = "$($entry.DisplayVersion) $($entry.DisplayName)"
            if ($version -match '(?<major>\d+)\.\d+') { $majors += [int]$Matches.major }
        }
    }
    foreach ($programs in @($env:ProgramFiles, ${env:ProgramFiles(x86)})) {
        if (-not $programs -or -not (Test-Path -LiteralPath $programs)) { continue }
        foreach ($directory in @(Get-ChildItem -LiteralPath $programs -Directory `
            -Filter 'QGIS*' -ErrorAction SilentlyContinue)) {
            $binary = @(Get-ChildItem -LiteralPath (Join-Path $directory.FullName 'bin') `
                -Filter 'qgis*bin.exe' -ErrorAction SilentlyContinue) | Select-Object -First 1
            if (-not $binary) { continue }
            $version = $binary.VersionInfo.ProductVersion
            if (-not $version) { $version = $directory.Name }
            if ($version -match '(?<major>\d+)\.\d+') { $majors += [int]$Matches.major }
        }
    }
    return @($majors | Where-Object { $_ -in @(3, 4) } | Sort-Object -Unique)
}

function New-Spot6QgisProfiles {
    <# Create the same default-profile skeleton QGIS makes on first launch.
       QGIS merges with it normally; the caller records it for rollback. #>
    param([Parameter(Mandatory)] [string]$Root)
    $majors = @(Get-InstalledQgisMajors)
    if ($majors.Count -eq 0) {
        throw "Khong tim thay QGIS 3 hoac QGIS 4 tren may. Hay cai QGIS truoc, roi chay lai Setup."
    }
    $created = @()
    foreach ($major in $majors) {
        $family = "QGIS$major"
        $profilePath = Join-Path (Join-Path (Join-Path $Root $family) 'profiles') 'default'
        New-Item -ItemType Directory -Path (Join-Path $profilePath 'python\plugins') -Force | Out-Null
        New-Item -ItemType Directory -Path (Join-Path $profilePath 'QGIS') -Force | Out-Null
        $created += [PSCustomObject]@{
            Family = $family; IniName = "$family.ini"
            Profile = (Get-Item -LiteralPath $profilePath); Created = $true
        }
        Write-Host "Da tao profile $family mac dinh (QGIS chua duoc mo lan nao)"
    }
    return $created
}

function Enable-Spot6Plugin {
    param(
        [Parameter(Mandatory)] [string]$ProfilePath,
        [Parameter(Mandatory)] [string]$IniName,
        [Parameter(Mandatory)] [string]$PluginId
    )
    $qgisDir = Join-Path $ProfilePath 'QGIS'
    $iniPath = Join-Path $qgisDir $IniName
    New-Item -ItemType Directory -Path $qgisDir -Force | Out-Null
    $content = if (Test-Path -LiteralPath $iniPath -PathType Leaf) {
        [System.IO.File]::ReadAllText($iniPath)
    } else { '' }
    $sectionPattern = '(?ms)^\[PythonPlugins\](?:\r?\n)?(?<body>.*?)(?=^\[|\z)'
    $section = [regex]::Match($content, $sectionPattern)
    if ($section.Success) {
        $current = $section.Value
        $pluginPattern = [regex]::Escape($PluginId)
        if ([regex]::IsMatch($current, "(?m)^$pluginPattern=.*$")) {
            $updatedSection = [regex]::Replace($current, "(?m)^$pluginPattern=.*$", "$PluginId=true")
        } else {
            $updatedSection = $current.TrimEnd() + [Environment]::NewLine + "$PluginId=true" + [Environment]::NewLine
        }
        $updatedSection = [regex]::Replace(
            $updatedSection, "(?m)^watchDogTimestamp\\$pluginPattern=.*(?:\r?\n)?", ''
        )
        $updated = $content.Substring(0, $section.Index) + $updatedSection +
            $content.Substring($section.Index + $section.Length)
    } else {
        $suffix = if ($content.Length -gt 0 -and -not $content.EndsWith("`n")) { [Environment]::NewLine } else { '' }
        $updated = $content + $suffix + '[PythonPlugins]' + [Environment]::NewLine +
            "$PluginId=true" + [Environment]::NewLine
    }
    $token = [guid]::NewGuid().ToString('N')
    $temporary = "$iniPath.$token.tmp"
    $replaceBackup = "$iniPath.$token.replace-backup"
    [System.IO.File]::WriteAllText($temporary, $updated, [System.Text.UTF8Encoding]::new($false))
    try {
        if (Test-Path -LiteralPath $iniPath -PathType Leaf) {
            [System.IO.File]::Replace($temporary, $iniPath, $replaceBackup)
        } else {
            [System.IO.File]::Move($temporary, $iniPath)
        }
    } finally {
        if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary -Force }
        if (Test-Path -LiteralPath $replaceBackup) { Remove-Item -LiteralPath $replaceBackup -Force }
    }
}

function Read-Journal {
    if (-not $JournalPath -or -not (Test-Path -LiteralPath $JournalPath -PathType Leaf)) {
        throw "Khong tim thay journal profile: $JournalPath"
    }
    return @((Get-Content -LiteralPath $JournalPath -Raw | ConvertFrom-Json))
}

function Remove-TransactionFiles {
    param([Parameter(Mandatory)] $Transactions)
    $cleanupErrors = @()
    foreach ($transaction in @($Transactions)) {
        foreach ($temporary in @($transaction.Staging, $transaction.Backup, $transaction.IniBackup)) {
            if (-not $temporary) { continue }
            try {
                if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary -Recurse -Force }
            } catch { $cleanupErrors += "$temporary`: $($_.Exception.Message)" }
        }
    }
    if ($cleanupErrors.Count -gt 0) { Write-Warning "Khong don duoc backup tam: $($cleanupErrors -join '; ')" }
}

function Restore-Transactions {
    param([Parameter(Mandatory)] $Transactions)
    $rollbackErrors = @()
    $items = @($Transactions)
    for ($index = $items.Count - 1; $index -ge 0; $index--) {
        $transaction = $items[$index]
        try {
            if ($transaction.NewInstalled -and (Test-Path -LiteralPath $transaction.Destination)) {
                Remove-Item -LiteralPath $transaction.Destination -Recurse -Force
            }
            if ($transaction.BackupCreated -and (Test-Path -LiteralPath $transaction.Backup)) {
                Move-Item -LiteralPath $transaction.Backup -Destination $transaction.Destination
            }
        } catch { $rollbackErrors += "plugin $($transaction.Destination): $($_.Exception.Message)" }
        try {
            if ($transaction.IniUpdated) {
                if ($transaction.IniExisted -and $transaction.IniBackupCreated -and
                    (Test-Path -LiteralPath $transaction.IniBackup)) {
                    Copy-Item -LiteralPath $transaction.IniBackup -Destination $transaction.IniPath -Force
                } elseif (-not $transaction.IniExisted -and (Test-Path -LiteralPath $transaction.IniPath)) {
                    Remove-Item -LiteralPath $transaction.IniPath -Force
                }
            }
        } catch { $rollbackErrors += "INI $($transaction.IniPath): $($_.Exception.Message)" }
        try {
            # Only a profile this run created may be removed; never one QGIS owns.
            if ($transaction.ProfileCreated -and $transaction.ProfileRoot -and
                (Test-Path -LiteralPath $transaction.ProfileRoot)) {
                Remove-Item -LiteralPath $transaction.ProfileRoot -Recurse -Force
            }
        } catch { $rollbackErrors += "profile $($transaction.ProfileRoot): $($_.Exception.Message)" }
    }
    Remove-TransactionFiles -Transactions $items
    if ($JournalPath -and (Test-Path -LiteralPath $JournalPath)) {
        Remove-Item -LiteralPath $JournalPath -Force -ErrorAction SilentlyContinue
    }
    if ($rollbackErrors.Count -gt 0) { throw "Rollback profile khong hoan tat: $($rollbackErrors -join '; ')" }
}

if ($Mode -eq 'Commit') {
    $transactions = Read-Journal
    Remove-TransactionFiles -Transactions $transactions
    Remove-Item -LiteralPath $JournalPath -Force -ErrorAction SilentlyContinue
    return
}
if ($Mode -eq 'Rollback') {
    Restore-Transactions -Transactions (Read-Journal)
    return
}

if (-not $PluginSource -or
    -not (Test-Path -LiteralPath (Join-Path $PluginSource 'metadata.txt') -PathType Leaf)) {
    throw "Plugin source khong hop le: $PluginSource"
}
$profiles = @(Get-Spot6Profiles -Root $QgisRoot)
if ($profiles.Count -eq 0) {
    $profiles = @(New-Spot6QgisProfiles -Root $QgisRoot)
}

$transactions = @()
try {
    foreach ($item in $profiles) {
        $profilePath = $item.Profile.FullName
        $pluginsDir = Join-Path $profilePath 'python\plugins'
        New-Item -ItemType Directory -Path $pluginsDir -Force | Out-Null
        $destination = Join-Path $pluginsDir $PluginId
        $token = [guid]::NewGuid().ToString('N')
        $staging = Join-Path $pluginsDir ".$PluginId.$token.staging"
        $backup = Join-Path $pluginsDir ".$PluginId.$token.backup"
        $iniPath = Join-Path (Join-Path $profilePath 'QGIS') $item.IniName
        $iniBackup = "$iniPath.$token.spot6-backup"
        $iniExisted = Test-Path -LiteralPath $iniPath -PathType Leaf
        $transaction = [PSCustomObject]@{
            Destination = $destination; Staging = $staging; Backup = $backup
            IniPath = $iniPath; IniBackup = $iniBackup; IniExisted = $iniExisted
            BackupCreated = $false; NewInstalled = $false
            IniBackupCreated = $false; IniUpdated = $false
            ProfileRoot = $profilePath; ProfileCreated = [bool]$item.Created
        }
        $transactions += $transaction
        Copy-Item -LiteralPath $PluginSource -Destination $staging -Recurse -Force
        if (-not (Test-Path -LiteralPath (Join-Path $staging 'metadata.txt') -PathType Leaf)) {
            throw "Plugin staging khong hop le: $staging"
        }
        if ($FailureInjection -eq 'BeforeFirstBackupMove' -and $transactions.Count -eq 1) {
            throw 'Injected failure before first backup move.'
        }
        if (Test-Path -LiteralPath $destination) {
            Move-Item -LiteralPath $destination -Destination $backup
            $transaction.BackupCreated = $true
        }
        Move-Item -LiteralPath $staging -Destination $destination
        $transaction.NewInstalled = $true
        if ($iniExisted) {
            Copy-Item -LiteralPath $iniPath -Destination $iniBackup -Force
            $transaction.IniBackupCreated = $true
        }
        Enable-Spot6Plugin -ProfilePath $profilePath -IniName $item.IniName -PluginId $PluginId
        $transaction.IniUpdated = $true
        Write-Host "Da cai plugin vao $($item.Family) profile: $($item.Profile.Name)"
    }
} catch {
    $installError = $_.Exception.Message
    try { Restore-Transactions -Transactions $transactions } catch {
        throw "$installError Rollback error: $($_.Exception.Message)"
    }
    throw $installError
}

if ($KeepBackups) {
    if (-not $JournalPath) { throw 'KeepBackups yeu cau JournalPath.' }
    $journalParent = Split-Path -Parent $JournalPath
    if ($journalParent) { New-Item -ItemType Directory -Path $journalParent -Force | Out-Null }
    @($transactions) | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $JournalPath -Encoding UTF8
} else {
    Remove-TransactionFiles -Transactions $transactions
}
