<#
.SYNOPSIS
Local Windows Tailscale Serve setup helper for GabFin Desk (NO VPS/GCP, NO Tailscale Funnel).
.DESCRIPTION
Defaults to dry-run output showing exact local Tailscale Serve + ExactTlsOrigin launch steps.
Pass -Apply only after verifying local Windows Tailscale client is signed into your tailnet.
#>
param(
    [string]$TailnetHost = '',
    [int]$UpstreamPort = 19443,
    [switch]$Apply
)

$ErrorActionPreference = 'Stop'

$tsCmd = Get-Command tailscale -ErrorAction SilentlyContinue
if (-not $tsCmd) {
    Write-Output 'tailscale_cli_not_installed: install official Tailscale Windows client first, then re-run.'
    if ($Apply) { exit 2 }
}

if ([string]::IsNullOrWhiteSpace($TailnetHost) -and $tsCmd) {
    try {
        $statusJson = & tailscale status --json | ConvertFrom-Json
        if ($statusJson.Self.DNSName) {
            $TailnetHost = $statusJson.Self.DNSName.TrimEnd('.')
        }
    } catch {
        # Keep empty if tailnet is disconnected
    }
}

$originHost = if ([string]::IsNullOrWhiteSpace($TailnetHost)) { '<device>.<tailnet>.ts.net' } else { $TailnetHost }
$origin = "https://$originHost"
$upstream = "https+insecure://127.0.0.1:$UpstreamPort"

Write-Output "GabFin Local Tailscale Serve Plan (Zero Funnel / ExactTlsOrigin Preserved):"
Write-Output "  1. Bind GabFinDeskServer on loopback with exact tailnet Origin:"
Write-Output "     .\scripts\run-desk-daemon.ps1 -BindHost 127.0.0.1 -Port $UpstreamPort -Origin $origin"
Write-Output "  2. Enable private tailnet-only Serve (NEVER use tailscale funnel):"
Write-Output "     tailscale serve --bg $upstream"
Write-Output "  3. Verify active Serve rules:"
Write-Output "     tailscale serve status"

if ($Apply) {
    if (-not $tsCmd) { throw 'Tailscale CLI missing.' }
    if ([string]::IsNullOrWhiteSpace($TailnetHost)) { throw 'Could not resolve TailnetHost; specify -TailnetHost.' }
    & tailscale serve --bg $upstream
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & tailscale serve status
}
