# Network Ninja installer for Windows 10/11.
#
#   irm https://raw.githubusercontent.com/Nelderson/network-ninja/main/install/install.ps1 | iex
#
# Installs WSL 2 and Docker Desktop if they're missing, downloads Network Ninja to
# %USERPROFILE%\network-ninja, opens the firewall for DNS + the dashboard, and runs setup.
# Options (env vars): NINJA_DIR, NINJA_REPO, NINJA_REF, NINJA_YES=1 (no prompts).
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # makes Invoke-WebRequest much faster on PS 5.1
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Repo = if ($env:NINJA_REPO) { $env:NINJA_REPO } else { 'Nelderson/network-ninja' }
$Ref  = if ($env:NINJA_REF)  { $env:NINJA_REF }  else { 'main' }
$Dir  = if ($env:NINJA_DIR)  { $env:NINJA_DIR }  else { Join-Path $env:USERPROFILE 'network-ninja' }

$DockerDir = Join-Path $env:ProgramFiles 'Docker\Docker'
$DockerExe = Join-Path $DockerDir 'resources\bin\docker.exe'
$DesktopExe = Join-Path $DockerDir 'Docker Desktop.exe'

function Say($m)  { Write-Host $m -ForegroundColor Cyan }
function Info($m) { Write-Host "  $m" }
function Warn($m) { Write-Host "! $m" -ForegroundColor Yellow }
function Fail($m) { Write-Host "x $m" -ForegroundColor Red; throw $m }

function Confirm-Step($question) {
    if ($env:NINJA_YES -eq '1') { return $true }
    $r = Read-Host "$question [Y/n]"
    return ($r -eq '' -or $r -match '^[Yy]')
}

function Test-Admin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    return (New-Object Security.Principal.WindowsPrincipal $id).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Require-Admin($why) {
    if (-not (Test-Admin)) {
        Fail "$why needs Administrator rights. Open PowerShell with 'Run as administrator' and run the same command again."
    }
}

function Test-DockerReady {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { return $false }
    & docker info *> $null
    return ($LASTEXITCODE -eq 0)
}

function Test-WslReady {
    if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) { return $false }
    & wsl.exe --status *> $null
    return ($LASTEXITCODE -eq 0)
}

function Install-DockerDesktop {
    Say 'Docker Desktop is required'
    Info 'Docker Desktop is free for personal use, education and small businesses'
    Info '(see https://www.docker.com/pricing/). Installing it accepts its license.'
    if (-not (Confirm-Step 'Download and install Docker Desktop now? (~600 MB)')) {
        Fail 'Install Docker Desktop from https://docs.docker.com/desktop/setup/install/windows-install/ and re-run.'
    }
    Require-Admin 'Installing Docker Desktop'

    $rebootNeeded = $false
    if (-not (Test-WslReady)) {
        Say 'Installing WSL 2 (Docker Desktop runs on it)...'
        & wsl.exe --install --no-distribution
        $rebootNeeded = $true
    }

    $arch = if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { 'arm64' } else { 'amd64' }
    $installer = Join-Path $env:TEMP 'DockerDesktopInstaller.exe'
    Say "Downloading Docker Desktop ($arch)..."
    Invoke-WebRequest -UseBasicParsing -Uri "https://desktop.docker.com/win/main/$arch/Docker%20Desktop%20Installer.exe" -OutFile $installer
    Say 'Installing Docker Desktop (this takes a few minutes)...'
    $p = Start-Process -FilePath $installer -ArgumentList 'install', '--quiet', '--accept-license', '--backend=wsl-2' -Wait -PassThru
    Remove-Item $installer -ErrorAction SilentlyContinue
    if ($p.ExitCode -ne 0) { Fail "Docker Desktop installer exited with code $($p.ExitCode)." }

    # Docker only lets members of docker-users talk to the engine.
    try { Add-LocalGroupMember -Group 'docker-users' -Member $env:USERNAME -ErrorAction Stop } catch { }

    if ($rebootNeeded) {
        Warn 'WSL 2 was just installed. Restart Windows, then run the same install command again.'
        exit 0
    }
}

function Start-DockerDesktop {
    if (Test-DockerReady) { return }
    if (Test-Path $DesktopExe) {
        Say 'Starting Docker Desktop (first start can take a couple of minutes)...'
        Start-Process -FilePath $DesktopExe
    }
    for ($i = 0; $i -lt 100; $i++) {
        if (Test-DockerReady) { return }
        Start-Sleep -Seconds 3
    }
    Fail "Docker didn't start. Open Docker Desktop, finish any prompts (you may need to sign out and back in), then re-run."
}

function Get-Ninja {
    $here = if ($PSScriptRoot) { Split-Path $PSScriptRoot -Parent } else { $null }
    if ($here -and (Test-Path (Join-Path $here 'docker-compose.yml'))) {
        Say "Using local copy at $here"
        return $here
    }
    Say "Downloading Network Ninja ($Repo@$Ref) to $Dir..."
    $zip = Join-Path $env:TEMP 'network-ninja.zip'
    $tmp = Join-Path $env:TEMP ('network-ninja-' + [guid]::NewGuid())
    try {
        Invoke-WebRequest -UseBasicParsing -Uri "https://codeload.github.com/$Repo/zip/refs/heads/$Ref" -OutFile $zip
    } catch {
        Fail "Download failed. Is https://github.com/$Repo public and reachable?"
    }
    Expand-Archive -Path $zip -DestinationPath $tmp -Force
    $src = Get-ChildItem $tmp | Select-Object -First 1
    New-Item -ItemType Directory -Force -Path $Dir | Out-Null
    # Pre-0.2 layout kept the service in ninja\; that path is now the ninja command.
    if (Test-Path (Join-Path $Dir 'ninja\pyproject.toml')) { Remove-Item (Join-Path $Dir 'ninja') -Recurse -Force }
    # Copy over any existing install; .env and data\ aren't in the archive, so they're kept.
    Copy-Item -Path (Join-Path $src.FullName '*') -Destination $Dir -Recurse -Force
    Remove-Item $zip, $tmp -Recurse -Force -ErrorAction SilentlyContinue
    return $Dir
}

function Open-Firewall {
    if (-not (Test-Admin)) {
        Warn 'Not running as Administrator, so firewall rules were skipped. If other devices'
        Warn "can't reach DNS (port 53) or the dashboard (8080), re-run this as Administrator."
        return
    }
    $rules = @(
        @{ Name = 'Network Ninja DNS (UDP)'; Protocol = 'UDP'; Port = 53 },
        @{ Name = 'Network Ninja DNS (TCP)'; Protocol = 'TCP'; Port = 53 },
        @{ Name = 'Network Ninja dashboard'; Protocol = 'TCP'; Port = @(8080, 3000) }
    )
    foreach ($r in $rules) {
        if (-not (Get-NetFirewallRule -DisplayName $r.Name -ErrorAction SilentlyContinue)) {
            New-NetFirewallRule -DisplayName $r.Name -Direction Inbound -Action Allow `
                -Protocol $r.Protocol -LocalPort $r.Port -Profile Private, Domain | Out-Null
        }
    }
    $public = Get-NetConnectionProfile -ErrorAction SilentlyContinue | Where-Object { $_.NetworkCategory -eq 'Public' }
    if ($public) {
        Warn "Your network '$($public[0].Name)' is set to Public, which blocks incoming DNS."
        Warn 'Set it to Private: Settings > Network & internet > (your connection) > Private network.'
    }
}

Say 'Network Ninja installer'
if (-not (Get-Command docker -ErrorAction SilentlyContinue) -and (Test-Path $DockerExe)) {
    $env:Path += ";$(Split-Path $DockerExe)"
}
if (-not (Get-Command docker -ErrorAction SilentlyContinue) -and -not (Test-Path $DesktopExe)) {
    Install-DockerDesktop
    $env:Path += ";$(Split-Path $DockerExe)"
}
Start-DockerDesktop
Say "Docker is ready: $(& docker --version)"

$ninjaDir = Get-Ninja
Open-Firewall
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $ninjaDir 'setup.ps1')
