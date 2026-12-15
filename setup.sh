#!/usr/bin/env bash
# Network Ninja one-shot setup: detect the network, write .env, start the stack,
# then fingerprint your router and print the exact DNS change to make.
set -euo pipefail
cd "$(dirname "$0")"

bold() { printf '\033[1m%s\033[0m\n' "$*"; }
warn() { printf '\033[33m! %s\033[0m\n' "$*"; }
die()  { printf '\033[31mx %s\033[0m\n' "$*" >&2; exit 1; }

DOCKER="${DOCKER:-docker}"   # the installer may pass "sudo docker"
command -v docker >/dev/null || die "Docker isn't installed. Run install/install.sh, or get it at https://docs.docker.com/get-docker/"
$DOCKER compose version >/dev/null 2>&1 || die "Docker Compose v2 is required ('docker compose')."

OS="$(uname -s)"
GATEWAY_IP=""; LAN_IP=""
case "$OS" in
  Linux)
    GATEWAY_IP="$(ip route show default 2>/dev/null | awk '/default/ {print $3; exit}')"
    LAN_IP="$(ip route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="src"){print $(i+1); exit}}')"
    if grep -qi microsoft /proc/version 2>/dev/null; then
      warn "WSL detected: the gateway seen here is the WSL virtual switch, not your router."
      warn "Run setup on a Linux box/VM/Pi on your LAN for real use, or edit .env by hand."
    fi
    ;;
  Darwin)
    GATEWAY_IP="$(route -n get default 2>/dev/null | awk '/gateway:/ {print $2; exit}')"
    IFACE="$(route -n get default 2>/dev/null | awk '/interface:/ {print $2; exit}')"
    LAN_IP="$(ipconfig getifaddr "$IFACE" 2>/dev/null || true)"
    warn "macOS/Docker Desktop: filtering works, but every device will show up as one"
    warn "client (Docker Desktop NATs traffic). Use a Linux host for per-device insight."
    ;;
  *) warn "Unrecognised OS '$OS'; fill in GATEWAY_IP / LAN_IP in .env yourself." ;;
esac

bold "Detected network"
echo "  This machine (DNS server-to-be): ${LAN_IP:-unknown}"
echo "  Router / gateway:                ${GATEWAY_IP:-unknown}"

if [[ -f .env ]]; then
  bold "Keeping your existing .env"
else
  PASSWORD="$(LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 20 || true)"
  BIND_IP="0.0.0.0"
  [[ "$OS" == "Linux" && -n "$LAN_IP" ]] && BIND_IP="$LAN_IP"

  echo
  echo "Network Ninja uses Claude (cloud) for analysis. Paste an Anthropic API key,"
  echo "or press Enter to skip (filtering still works; add the key to .env later)."
  API_KEY=""
  if [[ -n "${ANTHROPIC_API_KEY:-}" ]]; then API_KEY="$ANTHROPIC_API_KEY"; echo "  (using ANTHROPIC_API_KEY from your environment)"
  elif [[ -r /dev/tty ]]; then read -r -s -p "ANTHROPIC_API_KEY: " API_KEY </dev/tty || true; echo
  fi

  sed -e "s|^LAN_IP=.*|LAN_IP=${LAN_IP}|" \
      -e "s|^GATEWAY_IP=.*|GATEWAY_IP=${GATEWAY_IP}|" \
      -e "s|^BIND_IP=.*|BIND_IP=${BIND_IP}|" \
      -e "s|^ADGUARD_PASSWORD=.*|ADGUARD_PASSWORD=${PASSWORD}|" \
      -e "s|^ANTHROPIC_API_KEY=.*|ANTHROPIC_API_KEY=${API_KEY:-}|" \
      .env.example > .env
  chmod 600 .env
  bold "Wrote .env"
fi

mkdir -p data/adguard/work data/adguard/conf data/ninja
bold "Starting containers..."
$DOCKER compose up -d --build

bold "Waiting for Network Ninja to finish first-run setup..."
for _ in $(seq 1 60); do
  if $DOCKER compose exec -T ninja ninja status >/dev/null 2>&1; then break; fi
  sleep 2
done

echo
$DOCKER compose exec -T ninja ninja router || warn "Router check failed; run 'docker compose exec ninja ninja router' later."

# shellcheck disable=SC1091
source .env
echo
bold "You're up."
echo "  Ninja dashboard:  http://${LAN_IP:-localhost}:${NINJA_UI_PORT:-8080}"
echo "  AdGuard admin:    http://${LAN_IP:-localhost}:${ADGUARD_UI_PORT:-3000}"
echo "  Login:            ${ADGUARD_USER} / ${ADGUARD_PASSWORD}"
echo "  Quick test:       nslookup example.com ${LAN_IP:-127.0.0.1}"
echo
warn "Reserve ${LAN_IP:-the IP of this machine} for it in your router (DHCP reservation),"
warn "so the DNS address you just gave your router never changes."
