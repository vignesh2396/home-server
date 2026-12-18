#!/bin/bash
# install_ai_healer.sh - Installs VickyHome Safe AI Auto-Healer (v3.1) + Telegram /heal
# Preserves all existing secrets & services; runs on a 5-min systemd timer (0 MB idle RAM).
# Lean profile: resolves all files relative to this repo (no hardcoded /home/vicky paths).
set -euo pipefail

if [ "${EUID}" -ne 0 ]; then
    echo "Run with sudo: sudo bash $0"
    exit 1
fi

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HEALER_SRC="${REPO_DIR}/scripts/vickyhome-ai-healer.py"
HEALER_CONF_EXAMPLE="${REPO_DIR}/config/vickyhome-ai-healer.conf.example"

echo "=========================================="
echo "  VickyHome AI Auto-Healer Installer v3.1"
echo "=========================================="

# 1. Compile check & install healer
python3 -m py_compile "${HEALER_SRC}"
install -m 0755 "${HEALER_SRC}" /usr/local/bin/vickyhome-ai-healer.py

# 2. Create config file (only if missing so existing API keys are never overwritten)
if [ ! -f /etc/vickyhome-ai-healer.conf ]; then
    install -m 0600 "${HEALER_CONF_EXAMPLE}" /etc/vickyhome-ai-healer.conf
    echo "Created /etc/vickyhome-ai-healer.conf (chmod 600)."
else
    echo "Preserved existing /etc/vickyhome-ai-healer.conf."
fi

# 3. Install systemd service & 5-minute timer
install -m 0644 "${REPO_DIR}/systemd/vickyhome-ai-healer.service" /etc/systemd/system/vickyhome-ai-healer.service
install -m 0644 "${REPO_DIR}/systemd/vickyhome-ai-healer.timer" /etc/systemd/system/vickyhome-ai-healer.timer

# 4. Logrotate for healer log
cat > /etc/logrotate.d/vickyhome-ai-healer << 'EOF'
/var/log/vickyhome-ai-healer.log {
    weekly
    maxsize 2M
    rotate 2
    compress
    delaycompress
    missingok
    notifempty
    copytruncate
}
EOF

# 5. Enable & start timer (0 MB idle RAM). Telegram /heal command ships with the bot itself.
systemctl daemon-reload
systemctl enable --now vickyhome-ai-healer.timer

echo ""
echo "=== Timer Status ==="
systemctl is-active vickyhome-ai-healer.timer || true
systemctl is-active vickyhome-telegram-bot.service || true

echo ""
echo "=== Live Health Check ==="
/usr/bin/python3 -B /usr/local/bin/vickyhome-ai-healer.py --check-only || true

echo ""
echo "Done! To enable a Free AI model (optional - local SRE auto-healer works right away):"
echo "  sudo nano /etc/vickyhome-ai-healer.conf"
echo "  (Add a free GEMINI_API_KEY, GROQ_API_KEY, or OPENROUTER_API_KEY; GEMINI_MODEL=gemini-flash-latest)"
