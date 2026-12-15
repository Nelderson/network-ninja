# Network Ninja setup for Windows (the PowerShell twin of setup.sh).
# Detects the network, writes .env, starts the stack, then prints router DNS steps.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

function Say($m)  { Write-Host $m -ForegroundColor Cyan }
function Warn($m) { Write-Host "! $m" -ForegroundColor Yellow }

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw "Docker isn't installed. Run install\install.ps1 first."
}
& docker compose version *> $null
if ($LASTEXITCODE -ne 0) { throw "Docker Compose v2 is required ('docker compose')." }

# --- Detect network ---------------------------------------------------------
$route = Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue |
    Sort-Object { $_.RouteMetric + (Get-NetIPInterface -InterfaceIndex $_.ifIndex -AddressFamily IPv4).InterfaceMetric } |
    Select-Object -First 1
$GatewayIp = if ($route) { $route.NextHop } else { '' }
$LanIp = ''
if ($route) {
    $LanIp = (Get-NetIPAddress -AddressFamily IPv4 -InterfaceIndex $route.ifIndex -ErrorAction SilentlyContinue |
        Select-Object -First 1).IPAddress
}

Say 'Detected network'
Write-Host "  This machine (DNS server-to-be): $(if ($LanIp) { $LanIp } else { 'unknown' })"
Write-Host "  Router / gateway:                $(if ($GatewayIp) { $GatewayIp } else { 'unknown' })"
Warn 'Docker Desktop: filtering works, but every device will show up as one client'
Warn '(Docker Desktop NATs traffic). Use a Linux host for per-device insight.'

# --- Write .env ---------------------------------------------------------------
$envPath = Join-Path $PSScriptRoot '.env'
if (Test-Path $envPath) {
    Say 'Keeping your existing .env'
} else {
    $chars = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789'
    $bytes = New-Object byte[] 20
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $password = -join ($bytes | ForEach-Object { $chars[$_ % $chars.Length] })

    # Bind DNS to all interfaces unless something already owns port 53.
    $bindIp = '0.0.0.0'
    if ($LanIp -and (Get-NetUDPEndpoint -LocalPort 53 -ErrorAction SilentlyContinue)) { $bindIp = $LanIp }

    Write-Host ''
    Write-Host 'Network Ninja uses Claude (cloud) for analysis. Paste an Anthropic API key,'
    Write-Host 'or press Enter to skip (filtering still works; add the key to .env later).'
    $apiKey = $env:ANTHROPIC_API_KEY
    if ($apiKey) {
        Write-Host '  (using ANTHROPIC_API_KEY from your environment)'
    } else {
        $secure = Read-Host 'ANTHROPIC_API_KEY' -AsSecureString
        $apiKey = [Runtime.InteropServices.Marshal]::PtrToStringAuto(
            [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
    }

    $values = @{
        LAN_IP = $LanIp; GATEWAY_IP = $GatewayIp; BIND_IP = $bindIp
        ADGUARD_PASSWORD = $password; ANTHROPIC_API_KEY = $apiKey
    }
    $lines = Get-Content (Join-Path $PSScriptRoot '.env.example') | ForEach-Object {
        $line = $_
        foreach ($k in $values.Keys) { if ($line -match "^$k=") { $line = "$k=$($values[$k])" } }
        $line
    }
    # UTF-8 without BOM and LF endings, so docker compose reads it cleanly.
    [IO.File]::WriteAllText($envPath, (($lines -join "`n") + "`n"), (New-Object Text.UTF8Encoding $false))
    Say 'Wrote .env'
}

# --- Start ----------------------------------------------------------------------
foreach ($d in 'data\adguard\work', 'data\adguard\conf', 'data\ninja') {
    New-Item -ItemType Directory -Force -Path $d | Out-Null
}
Say 'Starting containers...'
& docker compose up -d --build
if ($LASTEXITCODE -ne 0) { throw 'docker compose up failed; see the output above.' }

Say 'Waiting for Network Ninja to finish first-run setup...'
for ($i = 0; $i -lt 60; $i++) {
    & docker compose exec -T ninja ninja status *> $null
    if ($LASTEXITCODE -eq 0) { break }
    Start-Sleep -Seconds 2
}

Write-Host ''
& docker compose exec -T ninja ninja router
if ($LASTEXITCODE -ne 0) { Warn "Router check failed; run 'docker compose exec ninja ninja router' later." }

$cfg = @{}
Get-Content $envPath | Where-Object { $_ -match '^\s*([A-Z_]+)=([^#]*)' } | ForEach-Object {
    $cfg[$Matches[1]] = $Matches[2].Trim()
}
$hostName = if ($cfg.LAN_IP) { $cfg.LAN_IP } else { 'localhost' }
Write-Host ''
Say "You're up."
Write-Host "  Ninja dashboard:  http://${hostName}:$($cfg.NINJA_UI_PORT)"
Write-Host "  AdGuard admin:    http://${hostName}:$($cfg.ADGUARD_UI_PORT)"
Write-Host "  Login:            $($cfg.ADGUARD_USER) / $($cfg.ADGUARD_PASSWORD)"
Write-Host "  Quick test:       nslookup example.com $hostName"
Write-Host ''
Warn "Reserve $hostName for this machine in your router (DHCP reservation),"
Warn 'so the DNS address you just gave your router never changes.'
