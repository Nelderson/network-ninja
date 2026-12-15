#!/usr/bin/env bash
# Network Ninja installer for macOS and Linux.
#
#   curl -fsSL https://raw.githubusercontent.com/Nelderson/network-ninja/main/install/install.sh | bash
#
# Installs Docker if it's missing (Docker Desktop on macOS, Docker Engine on Linux),
# downloads Network Ninja to ~/network-ninja, and runs its setup.
# Options (env vars): NINJA_DIR, NINJA_REPO, NINJA_REF, NINJA_YES=1 (no prompts).
set -euo pipefail

NINJA_REPO="${NINJA_REPO:-Nelderson/network-ninja}"
NINJA_REF="${NINJA_REF:-main}"
NINJA_DIR="${NINJA_DIR:-$HOME/network-ninja}"

bold() { printf '\033[1m%s\033[0m\n' "$*"; }
info() { printf '  %s\n' "$*"; }
warn() { printf '\033[33m! %s\033[0m\n' "$*"; }
die()  { printf '\033[31mx %s\033[0m\n' "$*" >&2; exit 1; }

# Prompts read from the terminal so this works when piped from curl.
# Anything other than a real answer from a real terminal counts as "no".
confirm() {
  [[ "${NINJA_YES:-}" == "1" ]] && return 0
  local reply
  if ! read -r -p "$1 [Y/n] " reply 2>/dev/null </dev/tty; then
    echo
    die "Can't ask for confirmation (no terminal). Re-run in a terminal, or set NINJA_YES=1 to agree to everything."
  fi
  [[ -z "$reply" || "$reply" =~ ^[Yy] ]]
}

need() { command -v "$1" >/dev/null 2>&1; }

sudo_cmd() {
  if [[ $EUID -eq 0 ]]; then "$@"; else
    need sudo || die "This step needs root and 'sudo' isn't available: $*"
    sudo "$@"
  fi
}

wait_for_docker() {
  local seconds="${1:-180}"
  for ((i = 0; i < seconds; i += 3)); do
    $DOCKER info >/dev/null 2>&1 && return 0
    sleep 3
  done
  return 1
}

# ---------------------------------------------------------------- macOS
install_docker_macos() {
  local arch dmg
  arch="$(uname -m)"; [[ "$arch" == "x86_64" ]] && arch="amd64"
  bold "Docker Desktop is required"
  info "Docker Desktop is free for personal use, education and small businesses"
  info "(see https://www.docker.com/pricing/). Installing it accepts its license."
  confirm "Download and install Docker Desktop now? (~600 MB, needs your password)" \
    || die "Install Docker Desktop from https://docs.docker.com/desktop/setup/install/mac-install/ and re-run."

  dmg="$(mktemp -d)/Docker.dmg"
  bold "Downloading Docker Desktop ($arch)..."
  curl -fL --progress-bar "https://desktop.docker.com/mac/main/${arch}/Docker.dmg" -o "$dmg"
  bold "Installing Docker Desktop..."
  sudo_cmd hdiutil attach -nobrowse -quiet "$dmg"
  sudo_cmd /Volumes/Docker/Docker.app/Contents/MacOS/install --accept-license --user="$USER"
  sudo_cmd hdiutil detach -quiet /Volumes/Docker || true
  rm -f "$dmg"
}

ensure_docker_macos() {
  export PATH="$PATH:/usr/local/bin:/Applications/Docker.app/Contents/Resources/bin"
  if ! need docker && [[ ! -d /Applications/Docker.app ]]; then
    install_docker_macos
  fi
  if ! $DOCKER info >/dev/null 2>&1; then
    if [[ -d /Applications/Docker.app ]]; then
      bold "Starting Docker Desktop (first start can take a couple of minutes)..."
      open -a Docker
    else
      warn "Docker CLI found but the engine isn't running. Start Docker Desktop, OrbStack or Colima."
    fi
    wait_for_docker 300 || die "Docker didn't start. Open Docker Desktop, finish any prompts, then re-run."
  fi
}

# ---------------------------------------------------------------- Linux
install_docker_linux() {
  bold "Docker Engine is required"
  info "It will be installed with Docker's official script (https://get.docker.com)."
  confirm "Install Docker Engine now? (needs sudo)" \
    || die "Install Docker from https://docs.docker.com/engine/install/ and re-run."
  curl -fsSL https://get.docker.com | sudo_cmd sh
}

install_compose_plugin_linux() {
  bold "Installing the Docker Compose plugin..."
  if need apt-get; then sudo_cmd apt-get update -qq && sudo_cmd apt-get install -y -qq docker-compose-plugin
  elif need dnf; then sudo_cmd dnf install -y -q docker-compose-plugin
  elif need yum; then sudo_cmd yum install -y -q docker-compose-plugin
  elif need pacman; then sudo_cmd pacman -S --noconfirm docker-compose
  elif need zypper; then sudo_cmd zypper install -y docker-compose
  else die "Install the Docker Compose v2 plugin for your distro, then re-run."
  fi
}

ensure_docker_linux() {
  need docker || install_docker_linux
  if need systemctl && ! sudo_cmd docker info >/dev/null 2>&1; then
    sudo_cmd systemctl enable --now docker >/dev/null 2>&1 || true
  fi
  # Use plain `docker` if this user can reach the daemon, otherwise `sudo docker`.
  if docker info >/dev/null 2>&1; then
    DOCKER="docker"
  else
    DOCKER="sudo docker"
    if [[ $EUID -ne 0 ]] && ! grep -qw docker <<<"$(id -nG "$USER")"; then
      sudo_cmd usermod -aG docker "$USER" || true
      info "Added $USER to the 'docker' group (takes effect next login). Using sudo for now."
    fi
  fi
  wait_for_docker 60 || die "The Docker daemon isn't running: try 'sudo systemctl start docker'."
  $DOCKER compose version >/dev/null 2>&1 || install_compose_plugin_linux
}

# ---------------------------------------------------------------- download
fetch_ninja() {
  # Running from a checkout? Use it in place.
  local here
  here="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." 2>/dev/null && pwd || true)"
  if [[ -n "$here" && -f "$here/docker-compose.yml" && -f "$here/setup.sh" ]]; then
    NINJA_DIR="$here"
    bold "Using local copy at $NINJA_DIR"
    return
  fi
  bold "Downloading Network Ninja ($NINJA_REPO@$NINJA_REF) to $NINJA_DIR..."
  mkdir -p "$NINJA_DIR"
  # Pre-0.2 layout kept the service in ninja/; that path is now the ./ninja command.
  if [[ -f "$NINJA_DIR/ninja/pyproject.toml" ]]; then rm -rf "${NINJA_DIR:?}/ninja"; fi
  # Extract over any existing install; .env and data/ aren't in the archive, so they're kept.
  curl -fsSL "https://codeload.github.com/${NINJA_REPO}/tar.gz/${NINJA_REF}" \
    | tar -xz -C "$NINJA_DIR" --strip-components=1 \
    || die "Download failed. Is https://github.com/${NINJA_REPO} public and reachable?"
}

# ---------------------------------------------------------------- main
main() {
  bold "Network Ninja installer"
  need curl || die "curl is required."
  need tar || die "tar is required."
  DOCKER="docker"
  case "$(uname -s)" in
    Darwin) ensure_docker_macos ;;
    Linux)  ensure_docker_linux ;;
    *) die "Unsupported OS. On Windows, use install.ps1 in PowerShell." ;;
  esac
  bold "Docker is ready: $($DOCKER --version)"
  fetch_ninja
  cd "$NINJA_DIR"
  DOCKER="$DOCKER" bash ./setup.sh
}

main "$@"
