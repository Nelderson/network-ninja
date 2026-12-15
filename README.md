<img src="assets/icon.svg" width="64" height="64" alt="">

# Network Ninja

A home network defender that sets itself up. One command starts DNS filtering
(AdGuard Home), keeps a rolling history of every DNS lookup, and gives an AI agent
tools to investigate it. You can ask it questions, and it patrols on its own to flag
things before you notice them. **The agent only advises. Nothing changes until you
approve it.**

```
your devices ──DNS──▶ AdGuard Home ──▶ upstream DNS
                          │ query log
                          ▼
                  ninja: ingest ─▶ SQLite (last N hours)
                         probes ─▶ AdGuard / 1.1.1.1 / router / internet health
                         agent  ─▶ read-only tools + propose_action
                         patrol ─▶ report every N hours
                         web UI ─▶ reports, approvals, "ask the ninja"
```

## Install

One command. It installs Docker if you don't have it, downloads Network Ninja,
and walks you through setup. You'll want an [Anthropic API key](https://console.anthropic.com/)
handy (optional: filtering works without one).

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
2. Generates an admin password, asks for your Anthropic API key, and writes `.env`.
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
`docker compose exec ninja ninja router`. Add routers in `ninja/ninja/router/catalog.py`.

## Using it

- **Dashboard** (`:8080`): 24h stats, setup steps until traffic arrives, pending
  approvals, a box to ask questions, and patrol reports.
- **Patrol**: every `PATROL_INTERVAL_HOURS`, the agent checks precomputed signals
  (new devices, query spikes, repeatedly blocked domains, failed probes, slow DNS),
  investigates anything notable and writes a short report.
- **Advise → confirm**: the agent can only queue `block_domain` / `unblock_domain`
  proposals with its evidence. You approve or reject each one in the dashboard or CLI.

CLI (inside the container):

```bash
docker compose exec ninja ninja ask "why was the internet slow around 9pm?"
docker compose exec ninja ninja patrol --hours 12
docker compose exec ninja ninja actions
docker compose exec ninja ninja approve 3
```

## Configuration (`.env`)

| Key | Default | Meaning |
|---|---|---|
| `AI_PROVIDER` | `anthropic` | Cloud (Claude). A `local` provider (Ollama / LM Studio) is planned. |
| `AI_MODEL` | `claude-opus-5-5` | Model used for questions and patrols |
| `ANTHROPIC_API_KEY` | | Required for the agent. Filtering works without it. |
| `RETENTION_HOURS` | `72` | How far back the agent can look |
| `PATROL_INTERVAL_HOURS` | `6` | `0` disables patrols |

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
cd ninja && pip install -e '.[dev]' && pytest
```

## Roadmap

- Local model provider (Ollama / OpenAI-compatible endpoints)
- MCP server so Claude Code / Claude Desktop can use the same tools
- Push notifications for "needs attention" patrols
- Optional AdGuard DHCP mode for ISP-locked gateways
