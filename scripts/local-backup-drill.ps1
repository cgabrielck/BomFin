<#
.SYNOPSIS
Local Windows SQLite backup and offline restore integrity drill for GabFin runtime ledgers.
.DESCRIPTION
Uses `gabfin backup` and `gabfin restore` (strictly read-safe online backup API) across existing
runtime SQLite ledgers, verifies restore integrity into a temp folder outside the active runtime,
removes the temp restored copies, and writes sanitized drill status to runtime/health/backup-drill.json.
Never modifies active ledgers and never logs secrets.
#>
param(
    [string]$RuntimeDir = 'runtime'
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo

$python = Join-Path $repo '.venv\Scripts\python.exe'
$runtimePath = Resolve-Path $RuntimeDir
$stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMdd-HHmmss')
$backupRoot = Join-Path $runtimePath ("backups\" + $stamp)
New-Item -ItemType Directory -Path $backupRoot -Force | Out-Null

$tempRestoreRoot = Join-Path $env:TEMP ("gabfin-restore-drill-" + $stamp)
New-Item -ItemType Directory -Path $tempRestoreRoot -Force | Out-Null

$targets = @(
    'desktop.sqlite',
    'oms.sqlite',
    'governance.sqlite',
    'risk-basis.sqlite',
    'research-budget.sqlite',
    'paper-observation.sqlite',
    'alerts.sqlite'
)

$results = @()
$allOk = $true

try {
    foreach ($name in $targets) {
        $src = Join-Path $runtimePath $name
        if (-not (Test-Path $src)) {
            continue
        }
        $dstBackup = Join-Path $backupRoot $name
        $dstRestore = Join-Path $tempRestoreRoot ("restored-" + $name)

        & $python -B -m gabfin backup --database $src --output $dstBackup | Out-Null
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path $dstBackup)) {
            $allOk = $false
            $results += @{
                name = $name
                backup_ok = $false
                restore_ok = $false
                sha256 = $null
            }
            continue
        }

        & $python -B -m gabfin restore --source $dstBackup --destination $dstRestore | Out-Null
        $restoreOk = ($LASTEXITCODE -eq 0 -and (Test-Path $dstRestore))
        if (-not $restoreOk) {
            $allOk = $false
        }
        $hash = (Get-FileHash -Path $dstBackup -Algorithm SHA256).Hash.ToLowerInvariant()
        $results += @{
            name = $name
            backup_ok = $true
            restore_ok = $restoreOk
            sha256 = $hash
        }
    }
} finally {
    if (Test-Path $tempRestoreRoot) {
        Remove-Item -Path $tempRestoreRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
}

$healthDir = Join-Path $runtimePath 'health'
New-Item -ItemType Directory -Path $healthDir -Force | Out-Null
$reportPath = Join-Path $healthDir 'backup-drill.json'

$verified = ($allOk -and $results.Count -gt 0)
$report = @{
    status = if ($verified) { 'healthy' } else { 'degraded' }
    verified_at = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ss+00:00')
    backup_folder = ("backups/" + $stamp)
    restore_verified = $verified
    databases = $results
}

$jsonText = $report | ConvertTo-Json -Depth 4
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($reportPath, $jsonText + "`n", $utf8NoBom)

Write-Output ("backup_drill status=" + $report.status + " count=" + $results.Count + " restore_verified=" + $verified)
if (-not $verified) { exit 1 }
