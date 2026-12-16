param(
    [string]$BindHost = '0.0.0.0',
    [int]$Port = 19443,
    [string]$Origin = 'https://192.168.0.10:19443',
    [string]$ExecutorFactory = ''
)

$ErrorActionPreference = 'Continue'
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo

$python = Join-Path $repo '.venv\Scripts\python.exe'
$cert = Join-Path $repo 'runtime\tls\cert.pem'
$key = Join-Path $repo 'runtime\tls\key.pem'
$dist = Join-Path $repo 'apps\desk-web\dist'
$logDir = Join-Path $repo 'runtime\logs'
New-Item -ItemType Directory -Path $logDir -Force | Out-Null
$stdoutLog = Join-Path $logDir 'desk-daemon-out.log'
$stderrLog = Join-Path $logDir 'desk-daemon-err.log'
$metaLog = Join-Path $logDir 'desk-daemon-supervisor.log'

# Prevent duplicate instances bound to the same port
$existing = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($existing) {
    "[$(Get-Date -Format 's')] Port $Port already listening (PID $($existing[0].OwningProcess)); exiting duplicate supervisor." | Add-Content -Path $metaLog
    exit 0
}

while ($true) {
    $ts = Get-Date -Format 's'
    "[$ts] Starting GabFin desk server on ${BindHost}:${Port} (origin=${Origin})" | Add-Content -Path $metaLog

    $argsList = @(
        '-m', 'gabfin', 'serve',
        '--mode', 'paper',
        '--runtime', 'runtime',
        '--cert', $cert,
        '--key', $key,
        '--host', $BindHost,
        '--port', "$Port",
        '--origin', $Origin,
        '--dist', $dist,
        '--session-seconds', '604800'
    )
    if (-not [string]::IsNullOrWhiteSpace($ExecutorFactory)) {
        $argsList += @('--executor-factory', $ExecutorFactory)
    }

    try {
        $proc = Start-Process -FilePath $python `
            -ArgumentList $argsList `
            -WorkingDirectory $repo `
            -WindowStyle Hidden `
            -RedirectStandardOutput $stdoutLog `
            -RedirectStandardError $stderrLog `
            -PassThru
        $proc.WaitForExit()
        $code = $proc.ExitCode
    } catch {
        $code = -1
        "[$(Get-Date -Format 's')] Failed to launch gabfin serve: $_" | Add-Content -Path $metaLog
    }

    "[$(Get-Date -Format 's')] GabFin desk server exited with code $code; restarting in 5s..." | Add-Content -Path $metaLog
    Start-Sleep -Seconds 5
}
