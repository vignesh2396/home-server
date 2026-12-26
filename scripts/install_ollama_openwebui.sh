#!/bin/bash
# install_ollama_openwebui.sh - Self-hosted AI chat on the laptop server:
#   * Ollama     - local LLM runtime (systemd service, 127.0.0.1:11434)
#   * Open WebUI - chat frontend in Docker (http://<server>:8090 by default)
#
# Usage: sudo bash scripts/install_ollama_openwebui.sh [options]
#   --model NAME   model to pull after install (default: qwen2.5:3b)
#   --no-model     install only, pull no model
#   --port PORT    Open WebUI port (default: 8090)
#   --no-docker    Ollama only (skip the Open WebUI container)
#   --ufw          open the web port in UFW (only if UFW is active)
#   -h, --help     show this help
#
# Details, model suggestions and ops: docs/OLLAMA_WEBUI.md
set -euo pipefail

MODEL="qwen2.5:3b"
MODEL_SET=0
PULL_MODEL=1
PORT=8090
WITH_DOCKER=1
OPEN_UFW=0

usage() {
    sed -n '2,14p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

while [ $# -gt 0 ]; do
    case "$1" in
        --model)     MODEL="${2:-}"; MODEL_SET=1; shift 2 ;;
        --no-model)  PULL_MODEL=0; shift ;;
        --port)      PORT="${2:-}"; shift 2 ;;
        --no-docker) WITH_DOCKER=0; shift ;;
        --ufw)       OPEN_UFW=1; shift ;;
        -h|--help)   usage; exit 0 ;;
        *)           echo "Unknown option: $1 (see --help)"; exit 2 ;;
    esac
done

if [ "${EUID}" -ne 0 ]; then
    echo "Run with sudo: sudo bash $0"
    exit 1
fi

if ! [[ "$PORT" =~ ^[0-9]+$ ]] || [ "$PORT" -lt 1 ] || [ "$PORT" -gt 65535 ]; then
    echo "Invalid port: $PORT"
    exit 2
fi

case "$(uname -m)" in
    x86_64|amd64|aarch64|arm64) ;;
    *) echo "Unsupported architecture: $(uname -m)"; exit 1 ;;
esac

echo "=========================================="
echo "  Ollama + Open WebUI Installer"
echo "=========================================="

# 0. Base packages
echo "[0/5] Base packages..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq curl ca-certificates

# 1. Ollama (official installer creates the ollama user + systemd service)
# A partial download can leave a binary without the service unit - treat that as not installed.
if command -v ollama >/dev/null 2>&1 && systemctl cat ollama.service >/dev/null 2>&1; then
    echo "[1/5] Ollama already installed: $(ollama --version 2>/dev/null | head -n1)"
else
    if command -v ollama >/dev/null 2>&1; then
        echo "[1/5] Found a partial Ollama install (binary without service) - reinstalling..."
    else
        echo "[1/5] Installing Ollama..."
    fi
    tmp_install="$(mktemp /tmp/ollama_install.XXXXXX.sh)"
    trap 'rm -f "$tmp_install"' EXIT
    curl -fsSL https://ollama.com/install.sh -o "$tmp_install"
    sh "$tmp_install"
    rm -f "$tmp_install"
    trap - EXIT
fi
systemctl enable --now ollama
systemctl is-active --quiet ollama && echo "      ollama service is running (127.0.0.1:11434)."

# 2. Model (the CLI asks the running service to download it)
if [ "$PULL_MODEL" -eq 1 ]; then
    echo "[2/5] Pulling model: $MODEL (this can take a while)..."
    ollama pull "$MODEL"
    if [ "$MODEL_SET" -eq 0 ]; then
        echo "      Tip: pick a model that fits your RAM - docs/OLLAMA_WEBUI.md"
    fi
else
    echo "[2/5] Model pull skipped (--no-model)."
fi

# 3. Docker
if [ "$WITH_DOCKER" -eq 1 ]; then
    if command -v docker >/dev/null 2>&1; then
        echo "[3/5] Docker already installed."
    else
        echo "[3/5] Installing Docker (docker.io)..."
        apt-get install -y -qq docker.io
    fi
    systemctl enable --now docker
fi

# 4. Open WebUI container (data lives in the open-webui volume, not in the container)
if [ "$WITH_DOCKER" -eq 1 ]; then
    echo "[4/5] Starting Open WebUI on port ${PORT}..."
    if docker ps -a --format '{{.Names}}' | grep -qx open-webui; then
        docker rm -f open-webui >/dev/null
    fi
    docker run -d \
        --name open-webui \
        --restart unless-stopped \
        -p "${PORT}:8080" \
        --add-host=host.docker.internal:host-gateway \
        -e OLLAMA_BASE_URL=http://host.docker.internal:11434 \
        -v open-webui:/app/backend/data \
        ghcr.io/open-webui/open-webui:main >/dev/null
    echo "      Container 'open-webui' started."
else
    echo "[4/5] Open WebUI skipped (--no-docker)."
fi

# 5. Firewall + summary
echo "[5/5] Firewall..."
if [ "$OPEN_UFW" -eq 1 ] && command -v ufw >/dev/null 2>&1 && ufw status | grep -q "Status: active"; then
    ufw allow "${PORT}/tcp" >/dev/null
    echo "      UFW: allowed ${PORT}/tcp."
else
    echo "      UFW not changed (use --ufw to allow ${PORT}/tcp if UFW is active)."
fi

echo ""
echo "=== Done ==="
IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
TS_IP="$(tailscale ip -4 2>/dev/null | head -n1 || true)"
echo "  Open WebUI:  http://${IP:-<server-ip>}:${PORT}/"
[ -n "$TS_IP" ] && echo "  Via Tailscale: http://${TS_IP}:${PORT}/"
echo "  Ollama API:  http://127.0.0.1:11434"
echo ""
echo "First visit: create the admin account (the first account becomes admin),"
echo "then Settings -> Models should list your local Ollama models."
echo "Next steps: docs/OLLAMA_WEBUI.md"
