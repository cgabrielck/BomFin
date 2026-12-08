param(
    [int]$Port = 19443,
    [string]$Tape = '',
    [string]$Runtime = '',
    [switch]$SkipBuild,
    [switch]$Offline,
    [string]$EnvFile = '',
    [string]$Origin = '',
    [string[]]$MarketInstrument = @(),
    [string]$LearningAccount = '',
    [string]$LearningOms = '',
    [string]$ExecutorFactory = '',
    [string]$AccountId = ''
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo
$python = Join-Path $repo '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw 'Python environment missing: install project dependencies first.' }

# The trusted Python bootstrap parses the environment once and isolates services.
if (-not $SkipBuild) {
    & npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw 'Front-end build failed.' }
}
$tls = Join-Path $repo 'runtime\tls'
$cert = Join-Path $tls 'cert.pem'
$key = Join-Path $tls 'key.pem'
if (-not (Test-Path $cert) -or -not (Test-Path $key)) {
    $openssl = 'C:\Program Files\Git\usr\bin\openssl.exe'
    if (-not (Test-Path $openssl)) { throw 'Local TLS certificate missing; install Git OpenSSL or supply runtime/tls/cert.pem and key.pem.' }
    New-Item -ItemType Directory -Path $tls -Force | Out-Null
    & $openssl req -x509 -newkey rsa:2048 -nodes -keyout $key -out $cert -days 30 -subj '/CN=localhost' -addext 'subjectAltName=IP:127.0.0.1,DNS:localhost' 2>$null
    if ($LASTEXITCODE -ne 0) { throw 'Local TLS certificate creation failed.' }
}
$arguments = @('-m', 'gabfin', 'serve', '--mode', 'paper', '--cert', $cert, '--key', $key, '--port', "$Port")
if ($EnvFile) { $arguments += @('--env-file', $EnvFile) }
if ($Origin) { $arguments += @('--origin', $Origin) }
foreach ($instrumentPath in $MarketInstrument) { $arguments += @('--market-instrument', $instrumentPath) }
if ($LearningAccount) { $arguments += @('--learning-account', $LearningAccount) }
if ($LearningOms) { $arguments += @('--learning-oms', $LearningOms) }
if ($AccountId) { $arguments += @('--account-id', $AccountId) }
if ($ExecutorFactory) { $arguments += @('--executor-factory', $ExecutorFactory) }
if ($Tape) { $arguments += @('--tape', $Tape) }
if ($Offline) { $arguments += '--offline' }
if ($Runtime) { $arguments += @('--runtime', $Runtime) }
Write-Host "GabFin local desk: https://127.0.0.1:$Port"
Write-Host 'Use the one-time pairing code printed by the server. Keep this window open; Ctrl+C stops the desk.'
Write-Host 'The local certificate may require browser confirmation. Execution needs a separately approved factory.'
& $python @arguments
exit $LASTEXITCODE
