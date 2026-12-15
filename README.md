<img src="assets/icon.svg" width="64" height="64" alt="">

# Network Ninja

A home network defender that sets itself up. One command starts DNS filtering
(AdGuard Home), keeps a rolling history of every DNS lookup, and checks it on its own
to flag things before you notice them. To dig deeper, **bring the AI agent you already
use** (Claude Code, Codex or Gemini CLI): `./ninja agent` hands it a briefing and the
tools to investigate. No API key and no extra bill. **The agent only advises. Nothing
changes until you say yes.**

```
your devices ──DNS──▶ AdGuard Home ──▶ upstream DNS
                          │ query log
                          ▼
                  ninja: ingest ─▶ SQLite (last N hours)
                         probes ─▶ AdGuard / 1.1.1.1 / router / internet health
                         check  ─▶ rule-based report every N hours (free)
                         web UI ─▶ stats, reports, approvals

./ninja agent ─▶ your agent CLI ─▶ ./ninja tool … (read-only) + propose_action
```

## Install

One command. It installs Docker if you don't have it, downloads Network Ninja,
and walks you through setup. No accounts or API keys needed.

**macOS / Linux** (Terminal):

```bash
curl -fsSL https://raw.githubusercontent.com/Nelderson/network-ninja/main/install/install.sh | bash
```

**Windows 10/11** (PowerShell, *Run as administrator* the first time):

```powershell
irm https://raw.githubusercontent.com/Nelderson/network-ninja/main/install/install.ps1 | iex
```

What the installer does:

| | macOS | Linux | Windows |
|---|---|---|---|
| Container runtime | Docker Desktop (official DMG), or uses your existing Docker / OrbStack / Colima | Docker Engine via [get.docker.com](https://get.docker.com) + Compose plugin | WSL 2 + Docker Desktop (official installer) |
| Asks before installing | yes | yes | yes |
| Extra | starts Docker Desktop | enables the service, adds you to the `docker` group | opens firewall ports 53 / 8080 / 3000 (Private networks) |

It always asks before installing anything. Set `NINJA_YES=1` to skip prompts, `NINJA_DIR` to choose the
install folder (default `~/network-ninja`), and `NINJA_REPO` / `NINJA_REF` to install from a fork or branch.
Running the installer again updates the code and keeps your `.env` and data. Windows may need one restart
after WSL 2 is installed; just run the same command again afterwards.

Then setup (`setup.sh`, or `setup.ps1` on Windows) runs automatically and:

1. Detects this machine's LAN IP and your router's address.
2. Generates an admin password and writes `.env`.
3. Starts AdGuard Home and Network Ninja, completing AdGuard's setup wizard for you.
4. **Fingerprints your router** and prints the exact steps to point its DNS at this machine.

Then open the dashboard at `http://<this machine>:8080`. Reserve this machine's IP in your router
(DHCP reservation) so the DNS address never changes.

Already have Docker and a clone? Just run `./setup.sh` (or `.\setup.ps1`).

**Uninstall:** `cd ~/network-ninja && docker compose down`, then delete the folder.
Point your router's DNS back to automatic first, or your network loses DNS.

## Router detection

The container loads your router's web login page and matches it against known
ISP gateways and consumer routers:

| Support | Routers |
|---|---|
| Set DHCP DNS (best: per-device insight) | Verizon Fios, TP-Link, ASUS, Linksys, UniFi, OpenWrt, pfSense/OPNsense |
| Through the vendor app | Google Nest Wifi, eero |
| WAN DNS only (filters; everything looks like the router) | NETGEAR / Orbi |
| ISP-locked (workarounds shown) | Xfinity, Cox Panoramic, AT&T, Spectrum, T-Mobile Home Internet |

Unrecognised routers get generic instructions. Re-run anytime:
`docker compose exec ninja ninja router`. Add routers in `service/ninja/router/catalog.py`.

## Using it

- **Dashboard** (`:8080`): 24h stats, setup steps until traffic arrives, pending
  approvals, and reports.
- **Automatic checks**: every `PATROL_INTERVAL_HOURS`, Network Ninja looks for new devices,
  query spikes, repeatedly blocked domains, failed health probes and slow DNS, and writes a
  short report. This is rule-based and free.
- **Ask your AI agent**: from the `network-ninja` folder on the machine running it:

  ```bash
  ./ninja agent "why was the internet slow around 9pm?"     # Windows: .\ninja.cmd agent "..."
  ./ninja agent                                             # no question = run a patrol
  ```

  It finds Claude Code, Codex or Gemini CLI (asks if you have several; `--agent codex` to pick),
  writes `.ninja-briefing.md` (how to behave, a snapshot of your network, the commands it can
  run) and opens the agent on it. The agent investigates with read-only `./ninja tool …`
  commands. No agent CLI? The briefing is copied to your clipboard to paste anywhere. Using a
  chat app like claude.ai or ChatGPT? The dashboard's **Copy this briefing** link gives a
  version with more data baked in; the agent will ask you to run commands when it needs more.
- **Advise → confirm**: the agent can only queue `block_domain` / `unblock_domain` proposals
  with its evidence. It applies one (`./ninja approve ID`) only if you say yes in the chat, or
  you approve it in the dashboard.

Host commands (`./ninja help`):

```bash
./ninja status                                  # is it up?
./ninja tool                                    # list investigation tools
./ninja tool search_queries domain=netflix hours=6
./ninja actions                                 # proposed changes
./ninja approve 3                               # or: reject 3
./ninja prompt "question" > briefing.md         # just the briefing
./ninja logs
```

**Optional built-in AI.** If you'd rather have questions answered in the dashboard and AI-written
patrol reports without your own agent, set `AI_PROVIDER=anthropic` and `ANTHROPIC_API_KEY` in
`.env` (billed to that key), then `docker compose up -d`.

## Configuration (`.env`)

| Key | Default | Meaning |
|---|---|---|
| `AI_PROVIDER` | `none` | `none` = bring your own agent (`./ninja agent`). `anthropic` = optional built-in AI. |
| `ANTHROPIC_API_KEY` | | Only for `AI_PROVIDER=anthropic` |
| `AI_MODEL` | `claude-opus-5-5` | Model for the built-in AI |
| `RETENTION_HOURS` | `72` | How far back the agent can look |
| `PATROL_INTERVAL_HOURS` | `6` | How often the automatic check runs; `0` disables it |

## Limitations

- **DNS only.** It sees *which* domains devices look up, not the traffic itself.
  Devices with hard-coded DNS or DNS-over-HTTPS bypass it.
- **Docker Desktop (macOS/Windows)** NATs incoming traffic, so every device appears
  as one client. Filtering still works. For per-device insight, run on Linux
  (a Raspberry Pi, an old laptop, a NAS or a VM).
- The machine running Network Ninja must stay on: it's your network's DNS server.
- On Linux, DNS binds to your LAN IP to avoid clashing with `systemd-resolved`.

## Development

```bash
cd service && pip install -e '.[dev]' && pytest
```

## Roadmap

- Local model provider (Ollama / OpenAI-compatible endpoints)
- MCP server so Claude Code / Claude Desktop can use the same tools
- Push notifications for "needs attention" patrols
- Optional AdGuard DHCP mode for ISP-locked gateways
