# Network Ninja host command for Windows (run it as .\ninja.cmd). macOS / Linux: ./ninja
#
#   .\ninja.cmd agent ["question"]   open your AI agent (Claude Code, Codex, Gemini CLI) on your network
#   .\ninja.cmd prompt ["question"]  print the briefing, to paste into any agent or chat app
#   .\ninja.cmd <command>            run a Network Ninja command, e.g. status, tool, actions, approve
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$Briefing = '.ninja-briefing.md'
$Runner = './ninja.cmd'
$Agents = @('claude', 'codex', 'gemini')

function Die([string]$msg) { Write-Host "x $msg" -ForegroundColor Red; exit 1 }
function Has([string]$name) { [bool](Get-Command $name -ErrorAction SilentlyContinue) }

function Show-Usage {
    @'
Network Ninja

  .\ninja.cmd agent ["question"]     Investigate your network with your own AI agent.
                                     Options: --agent claude|codex|gemini, --hours N
  .\ninja.cmd prompt ["question"]    Print the agent briefing (add --chat for chat apps).
  .\ninja.cmd status                 Is the service up?
  .\ninja.cmd tool [name k=v ...]    Run an investigation tool (no name lists them).
  .\ninja.cmd actions [--all]        Changes your agent has proposed.
  .\ninja.cmd approve ID | reject ID Apply or discard a proposed change.
  .\ninja.cmd router                 Detect your router and show DNS setup steps.
  .\ninja.cmd logs                   Follow the service logs.
'@ | Write-Host
}

function Invoke-Ninja([string[]]$CmdArgs, [switch]$Capture) {
    if (-not (Has 'docker')) { Die "Docker isn't installed. Run install\install.ps1 first." }
    docker info *> $null
    if ($LASTEXITCODE -ne 0) { Die "Can't reach Docker. Start Docker Desktop and try again." }
    $running = docker compose ps --status running -q ninja 2>$null
    if (-not $running) { Die 'Network Ninja is not running. Start it with: docker compose up -d' }
    $tty = @()
    if ($Capture -or [Console]::IsInputRedirected -or [Console]::IsOutputRedirected) { $tty = @('-T') }
    if ($Capture) {
        # Read the output as UTF-8 regardless of the console code page.
        $prev = [Console]::OutputEncoding
        [Console]::OutputEncoding = New-Object Text.UTF8Encoding $false
        try { $out = docker compose exec @tty ninja ninja @CmdArgs } finally { [Console]::OutputEncoding = $prev }
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        return ($out -join "`n")
    }
    docker compose exec @tty ninja ninja @CmdArgs
    exit $LASTEXITCODE
}

function Select-Agent([string]$wanted) {
    if ($wanted) { return $wanted }
    if ($env:NINJA_AGENT) { return $env:NINJA_AGENT }
    $found = @($Agents | Where-Object { Has $_ })
    if ($found.Count -eq 0) { return $null }
    if ($found.Count -eq 1) { return $found[0] }
    Write-Host 'Which agent?'
    for ($i = 0; $i -lt $found.Count; $i++) { Write-Host "  $($i + 1)) $($found[$i])" }
    $reply = Read-Host 'Choose [1]'
    if (-not $reply) { $reply = '1' }
    $n = 0
    if (-not [int]::TryParse($reply, [ref]$n) -or $n -lt 1 -or $n -gt $found.Count) { Die "No such choice: $reply" }
    return $found[$n - 1]
}

function Start-Agent([string[]]$Rest) {
    $agent = ''; $hours = @(); $words = @()
    for ($i = 0; $i -lt $Rest.Count; $i++) {
        switch -Regex ($Rest[$i]) {
            '^--agent=(.*)$' { $agent = $Matches[1]; continue }
            '^--agent$'      { $i++; $agent = $Rest[$i]; continue }
            '^--hours=(.*)$' { $hours = @('--hours', $Matches[1]); continue }
            '^--hours$'      { $i++; $hours = @('--hours', $Rest[$i]); continue }
            default          { $words += $Rest[$i] }
        }
    }

    $text = Invoke-Ninja (@('prompt', '--runner', $Runner) + $hours + $words) -Capture
    [IO.File]::WriteAllText((Join-Path $Root $Briefing), $text + "`n", (New-Object Text.UTF8Encoding $false))

    $agent = Select-Agent $agent
    if (-not $agent) {
        Write-Host "No agent CLI found (looked for: $($Agents -join ', '))."
        Set-Clipboard -Value $text
        Write-Host 'The briefing is on your clipboard: paste it into your agent, run from this folder.'
        Write-Host 'Install one, e.g. Claude Code: https://claude.com/claude-code'
        exit 0
    }
    if (-not (Has $agent)) { Die "Agent '$agent' not found." }

    $kickoff = "Read the file $Briefing in this folder and follow it: it explains this home network, the $Runner commands you can run, and your task (at the end)."
    Write-Host "Opening $agent (briefing: $Briefing)..."
    switch ($agent) {
        # Read-only commands run without a prompt; approve/reject still ask first.
        'claude' { & claude --allowedTools "Bash($Runner tool:*)" "Bash($Runner actions:*)" -- $kickoff }
        'gemini' { & gemini -i $kickoff }
        default  { & $agent $kickoff }
    }
    exit $LASTEXITCODE
}

$cmd = if ($args.Count -gt 0) { [string]$args[0] } else { 'help' }
$rest = @(if ($args.Count -gt 1) { $args[1..($args.Count - 1)] })

switch ($cmd) {
    { $_ -in 'help', '-h', '--help' } { Show-Usage; break }
    'agent'  { Start-Agent $rest; break }
    'prompt' { Invoke-Ninja (@('prompt', '--runner', $Runner) + $rest); break }
    'logs'   { docker compose logs -f --tail 100 ninja; break }
    default  { Invoke-Ninja (@($cmd) + $rest) }
}
