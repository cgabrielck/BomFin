<#
.SYNOPSIS
Local Windows Tailscale Serve setup helper for GabFin Desk (NO VPS/GCP, NO Tailscale Funnel).
.DESCRIPTION
Defaults to dry-run output showing exact local Tailscale Serve + ExactTlsOrigin launch steps.
- Pass -Apply after installing & signing into the official Tailscale Windows client (and enabling MagicDNS + HTTPS Certificates in Tailscale Admin) to:
  1) Reconfigure and restart the GabFinDeskServer scheduled task on 127.0.0.1:<port> with exact tailnet --origin
  2) Enable private tailnet-only `tailscale serve --bg https+insecure://127.0.0.1:<port>` (NEVER Funnel)
  3) Verify live trusted HTTPS GET / (200) and GET /v1/account (401 + Cache-Control: no-store)
- Pass -VerifyOnly to re-run end-to-end checks without restarting services.
- Pass -RevertToLan to reset Tailscale Serve and restore GabFinDeskServer back to LAN defaults.
#>
param(
    [string]$TailnetHost = '',
    [int]$UpstreamPort = 19443,
    [string]$TaskName = 'GabFinDeskServer',
    [string]$LanOrigin = 'https://192.168.0.10:19443',
    [string]$ExecutorFactory = '',
    [switch]$Apply,
    [switch]$VerifyOnly,
    [switch]$RevertToLan
)

$ErrorActionPreference = 'Stop'

$repo = Split-Path -Parent $PSScriptRoot
$daemonScript = Join-Path $PSScriptRoot 'run-desk-daemon.ps1'

function Resolve-TailscaleExe {
    $cmd = Get-Command tailscale -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $defaultPaths = @(
        'C:\Program Files\Tailscale\tailscale.exe',
        'C:\Program Files (x86)\Tailscale\tailscale.exe'
    )
    foreach ($p in $defaultPaths) {
        if (Test-Path $p) { return $p }
    }
    return $null
}

function Get-TailscaleState {
    param([string]$ExePath)
    if (-not $ExePath) { return $null }
    try {
        $raw = & $ExePath status --json 2>$null
        if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($raw)) { return $null }
        return ($raw | ConvertFrom-Json)
    } catch {
        return $null
    }
}

function Stop-DeskServerTree {
    param(
        [string]$ScheduledTaskName,
        [int]$Port
    )
    $task = Get-ScheduledTask -TaskName $ScheduledTaskName -ErrorAction SilentlyContinue
    if ($task -and $task.State -eq 'Running') {
        Stop-ScheduledTask -TaskName $ScheduledTaskName -ErrorAction SilentlyContinue
    }

    # Find supervisor powershell process running run-desk-daemon.ps1 and its descendants
    $allProcs = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue
    $rootPids = New-Object System.Collections.Generic.HashSet[int]

    foreach ($p in $allProcs) {
        if ($p.CommandLine -and (
                $p.CommandLine -like '*run-desk-daemon.ps1*' -or
                ($p.CommandLine -like '*-m gabfin serve*' -and $p.CommandLine -like "*--port $Port*")
            )) {
            [void]$rootPids.Add([int]$p.ProcessId)
        }
    }

    $listeners = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    foreach ($l in $listeners) {
        if ($l.OwningProcess -gt 0) {
            [void]$rootPids.Add([int]$l.OwningProcess)
        }
    }

    # Expand to all descendant PIDs of matched roots
    $toKill = New-Object System.Collections.Generic.HashSet[int]
    $queue = New-Object System.Collections.Generic.Queue[int]
    foreach ($pidVal in $rootPids) {
        if ($toKill.Add($pidVal)) { $queue.Enqueue($pidVal) }
    }
    while ($queue.Count -gt 0) {
        $curr = $queue.Dequeue()
        foreach ($p in $allProcs) {
            if ([int]$p.ParentProcessId -eq $curr) {
                if ($toKill.Add([int]$p.ProcessId)) {
                    $queue.Enqueue([int]$p.ProcessId)
                }
            }
        }
    }

    foreach ($pidVal in $toKill) {
        if ($pidVal -ne $PID) {
            Stop-Process -Id $pidVal -Force -ErrorAction SilentlyContinue
        }
    }

    # Wait up to 15s for the port to be released
    $deadline = (Get-Date).AddSeconds(15)
    while ((Get-Date) -lt $deadline) {
        $still = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
        if (-not $still) { return }
        Start-Sleep -Milliseconds 300
    }
    throw "Port $Port is still listening after stopping $ScheduledTaskName."
}

function Set-DeskTaskAndStart {
    param(
        [string]$ScheduledTaskName,
        [string]$BindHost,
        [int]$Port,
        [string]$Origin,
        [string]$ExecFactory
    )
    $argParts = @(
        '-NoProfile',
        '-ExecutionPolicy', 'Bypass',
        '-WindowStyle', 'Hidden',
        '-File', "`"$daemonScript`"",
        '-BindHost', $BindHost,
        '-Port', "$Port",
        '-Origin', $Origin
    )
    if (-not [string]::IsNullOrWhiteSpace($ExecFactory)) {
        $argParts += @('-ExecutorFactory', $ExecFactory)
    }
    $arguments = ($argParts -join ' ')

    $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arguments -WorkingDirectory $repo
    $existingTask = Get-ScheduledTask -TaskName $ScheduledTaskName -ErrorAction SilentlyContinue
    if ($existingTask) {
        Set-ScheduledTask -TaskName $ScheduledTaskName -Action $action | Out-Null
    } else {
        $trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
        $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Seconds 0) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
        Register-ScheduledTask -TaskName $ScheduledTaskName -Action $action -Trigger $trigger -Settings $settings | Out-Null
    }

    Start-ScheduledTask -TaskName $ScheduledTaskName

    # Wait up to 60s for listener on expected address/port (Massive probe + startup can take ~35s)
    $deadline = (Get-Date).AddSeconds(60)
    while ((Get-Date) -lt $deadline) {
        $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($conn) {
            return $conn
        }
        Start-Sleep -Milliseconds 500
    }
    throw "Timed out waiting for $ScheduledTaskName to listen on ${BindHost}:${Port}."
}

function Invoke-StrictHttpsProbe {
    param(
        [string]$Url,
        [int]$TimeoutMs = 30000
    )
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $req = [System.Net.HttpWebRequest]::Create($Url)
    $req.Method = 'GET'
    $req.Timeout = $TimeoutMs
    $req.AllowAutoRedirect = $false
    try {
        $resp = [System.Net.HttpWebResponse]$req.GetResponse()
        try {
            $status = [int]$resp.StatusCode
            $cc = $resp.Headers['Cache-Control']
            $reader = New-Object System.IO.StreamReader($resp.GetResponseStream())
            $body = $reader.ReadToEnd()
            $reader.Close()
            return [pscustomobject]@{ StatusCode = $status; CacheControl = $cc; Body = $body }
        } finally {
            $resp.Close()
        }
    } catch [System.Net.WebException] {
        if ($_.Exception.Response) {
            $errResp = [System.Net.HttpWebResponse]$_.Exception.Response
            try {
                $status = [int]$errResp.StatusCode
                $cc = $errResp.Headers['Cache-Control']
                $reader = New-Object System.IO.StreamReader($errResp.GetResponseStream())
                $body = $reader.ReadToEnd()
                $reader.Close()
                return [pscustomobject]@{ StatusCode = $status; CacheControl = $cc; Body = $body }
            } finally {
                $errResp.Close()
            }
        }
        throw
    }
}

$tsExe = Resolve-TailscaleExe
if (-not $tsExe) {
    Write-Output 'tailscale_cli_not_installed: install official Tailscale Windows client first, then re-run.'
    if ($Apply -or $VerifyOnly -or $RevertToLan) { exit 2 }
}

if ($RevertToLan) {
    Write-Output "Reverting GabFin Desk back to LAN mode ($LanOrigin on 0.0.0.0:$UpstreamPort)..."
    & $tsExe serve reset
    if ($LASTEXITCODE -ne 0) { throw 'tailscale serve reset failed.' }
    Stop-DeskServerTree -ScheduledTaskName $TaskName -Port $UpstreamPort
    $conn = Set-DeskTaskAndStart -ScheduledTaskName $TaskName -BindHost '0.0.0.0' -Port $UpstreamPort -Origin $LanOrigin -ExecFactory $ExecutorFactory
    Write-Output "Reverted: $TaskName listening on $($conn.LocalAddress):$($conn.LocalPort) (PID $($conn.OwningProcess)); Tailscale Serve cleared."
    exit 0
}

$statusJson = Get-TailscaleState -ExePath $tsExe
$backendState = if ($statusJson) { [string]$statusJson.BackendState } else { 'Unavailable' }
$certDomains = if ($statusJson -and $statusJson.CertDomains) { @($statusJson.CertDomains) } else { @() }

if ([string]::IsNullOrWhiteSpace($TailnetHost) -and $statusJson -and $statusJson.Self -and $statusJson.Self.DNSName) {
    $TailnetHost = ([string]$statusJson.Self.DNSName).TrimEnd('.')
}

$originHost = if ([string]::IsNullOrWhiteSpace($TailnetHost)) { '<device>.<tailnet>.ts.net' } else { $TailnetHost }
$origin = "https://$originHost"
$upstream = "https+insecure://127.0.0.1:$UpstreamPort"

if (-not $Apply -and -not $VerifyOnly) {
    Write-Output "GabFin Local Tailscale Serve Plan (Zero Funnel / ExactTlsOrigin Preserved):"
    if ($tsExe) {
        Write-Output "  Detected Tailscale CLI : $tsExe"
        Write-Output "  Tailscale BackendState : $backendState"
        Write-Output "  Detected TailnetHost   : $originHost"
        Write-Output "  HTTPS CertDomains      : $(if ($certDomains.Count -gt 0) { $certDomains -join ', ' } else { '(none - enable MagicDNS + HTTPS Certificates in Tailscale Admin DNS)' })"
    }
    Write-Output "  1. Bind $TaskName on loopback with exact tailnet Origin:"
    Write-Output "     .\scripts\run-desk-daemon.ps1 -BindHost 127.0.0.1 -Port $UpstreamPort -Origin $origin"
    Write-Output "  2. Enable private tailnet-only Serve (NEVER use tailscale funnel):"
    Write-Output "     tailscale serve --bg $upstream"
    Write-Output "  3. Verify active Serve rules:"
    Write-Output "     tailscale serve status"
    Write-Output "  4. Automated switchover (after signing into Tailscale + enabling HTTPS in Admin DNS):"
    Write-Output "     .\scripts\setup-local-tailscale.ps1 -Apply"
    exit 0
}

# Validate Tailscale readiness for -Apply and -VerifyOnly
if ($backendState -ne 'Running') {
    throw "Tailscale is not Running (BackendState=$backendState). Open Tailscale and sign in first."
}
if ([string]::IsNullOrWhiteSpace($TailnetHost) -or $TailnetHost -notmatch '^[a-z0-9][a-z0-9.-]*\.ts\.net$') {
    throw "Invalid or unresolved TailnetHost '$TailnetHost'. Ensure MagicDNS is enabled or pass -TailnetHost <device>.<tailnet>.ts.net."
}
if ($certDomains.Count -eq 0 -or ($certDomains -notcontains $TailnetHost)) {
    throw "Tailscale HTTPS Certificates are not enabled for '$TailnetHost' (CertDomains=$($certDomains -join ',')). Enable MagicDNS and HTTPS Certificates at https://login.tailscale.com/admin/dns, then re-run."
}

if ($Apply) {
    Write-Output "[1/4] Stopping existing $TaskName and freeing port $UpstreamPort..."
    Stop-DeskServerTree -ScheduledTaskName $TaskName -Port $UpstreamPort

    Write-Output "[2/4] Reconfiguring $TaskName to loopback 127.0.0.1:$UpstreamPort with ExactTlsOrigin $origin..."
    $conn = Set-DeskTaskAndStart -ScheduledTaskName $TaskName -BindHost '127.0.0.1' -Port $UpstreamPort -Origin $origin -ExecFactory $ExecutorFactory
    if ($conn.LocalAddress -ne '127.0.0.1') {
        throw "Security check failed: expected loopback 127.0.0.1:$UpstreamPort, got $($conn.LocalAddress):$($conn.LocalPort)."
    }
    Write-Output "      Listening on $($conn.LocalAddress):$($conn.LocalPort) (PID $($conn.OwningProcess))"

    Write-Output "[3/4] Enabling private tailnet-only Serve -> $upstream (Zero Funnel)..."
    & $tsExe serve reset | Out-Null
    & $tsExe serve --bg $upstream
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

Write-Output "[4/4] Verifying zero-Funnel status, loopback bind, and live trusted HTTPS..."
$serveStatus = (& $tsExe serve status 2>&1) -join "`n"
Write-Output $serveStatus
if ($serveStatus -match 'Funnel on') {
    & $tsExe serve reset | Out-Null
    throw 'SAFETY ABORT: Tailscale Funnel was detected and immediately reset. GabFin must stay private tailnet-only.'
}

$loopbackCheck = Get-NetTCPConnection -LocalPort $UpstreamPort -State Listen -ErrorAction SilentlyContinue
if (-not $loopbackCheck -or ($loopbackCheck | Where-Object { $_.LocalAddress -ne '127.0.0.1' })) {
    throw "Expected $TaskName to listen ONLY on 127.0.0.1:$UpstreamPort."
}

$rootProbe = $null
for ($attempt = 1; $attempt -le 3; $attempt++) {
    try {
        $rootProbe = Invoke-StrictHttpsProbe -Url "$origin/" -TimeoutMs 35000
        break
    } catch {
        if ($attempt -eq 3) { throw }
        Write-Output "      Waiting for initial Tailscale HTTPS certificate provisioning (retry $attempt/3)..."
        Start-Sleep -Seconds 3
    }
}
if ($rootProbe.StatusCode -ne 200) {
    throw "Expected HTTP 200 on $origin/, got $($rootProbe.StatusCode)."
}

$acctProbe = Invoke-StrictHttpsProbe -Url "$origin/v1/account"
if ($acctProbe.StatusCode -ne 401) {
    throw "Expected HTTP 401 on unauthenticated $origin/v1/account, got $($acctProbe.StatusCode)."
}
if ($acctProbe.CacheControl -notmatch 'no-store') {
    throw "Expected Cache-Control: no-store on $origin/v1/account, got '$($acctProbe.CacheControl)'."
}

Write-Output ""
Write-Output "SUCCESS: GabFin Desk is live on private Tailscale HTTPS!"
Write-Output "  URL                 : $origin"
Write-Output "  Upstream            : 127.0.0.1:$UpstreamPort (loopback only, LAN exposure removed)"
Write-Output "  Funnel              : OFF (private tailnet devices only)"
Write-Output "  GET /               : 200 OK (trusted Tailscale TLS cert)"
Write-Output "  GET /v1/account     : 401 Unauthorized (Cache-Control: $($acctProbe.CacheControl))"
Write-Output "  Revert command      : .\scripts\setup-local-tailscale.ps1 -RevertToLan"
