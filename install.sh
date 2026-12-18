#!/bin/bash
# ==============================================================================
#  homeserver_2026 - Lean Profile Low-RAM Linux Home Server Installer
#  Installs: AdGuard Home (DNS ad-blocker), Tailscale VPN, UFW firewall,
#            6-slide Wall Dashboard + Phone Remote PWA + X11 autostart,
#            Hardened Telegram Bot + OpenCV USB Security Cam + AI Assistant,
#            SSH/sudo Auth Alerts, AI Auto-Healer, Health Watchdog,
#            Config Backup, Safe Updater, Disk & Server Optimizers,
#            Webcam USB power udev fix.
#  Archived features (files stay in repo, NOT installed): FileBrowser,
#            Copyparty, Samba, Cockpit, USB auto-mount, Projector Cinema,
#            Server Photos slide, Night Clock slide.
#  Tested on Debian / Ubuntu / Raspberry Pi OS (i386, amd64, armhf, arm64).
# ==============================================================================

set -euo pipefail

AUTO_ALL=0
ALLOW_WSL=0
for arg in "$@"; do
    case "$arg" in
        --all|-y) AUTO_ALL=1 ;;
        --allow-wsl) ALLOW_WSL=1 ;;
        -h|--help)
            echo "Usage: sudo bash install.sh [--all] [--allow-wsl]"
            echo "  --all        Answer yes to all optional components (unattended)"
            echo "  --allow-wsl  Continue inside WSL (testing only; host features are limited)"
            exit 0
            ;;
        *)
            echo "Unknown option: ${arg} (use --help)"
            exit 2
            ;;
    esac
done

if [ "${EUID}" -ne 0 ]; then
    echo "Please run as root: sudo bash install.sh"
    exit 1
fi

if [ -n "${WSL_DISTRO_NAME:-}" ] || grep -qi microsoft /proc/version 2>/dev/null; then
    if [ "$ALLOW_WSL" -eq 0 ]; then
        echo "ERROR: This looks like WSL, but install.sh targets a real Debian/Ubuntu laptop/server."
        echo "       AdGuard DNS :53, UFW, Tailscale, X11 autostart and webcam udev rules need a real host."
        echo "       For a disposable WSL test run: sudo bash install.sh --allow-wsl"
        exit 1
    fi
    echo "WARNING: Continuing inside WSL (--allow-wsl). Host networking/udev features are limited."
fi

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_USER="${SUDO_USER:-${USER}}"
if [ "$TARGET_USER" = "root" ]; then
    TARGET_HOME="/root"
else
    TARGET_HOME="$(eval echo "~${TARGET_USER}")"
fi

ask_yes() {
    local prompt="$1"
    if [ "$AUTO_ALL" -eq 1 ]; then
        return 0
    fi
    local ans=""
    read -r -p "${prompt} [Y/n]: " ans || true
    case "${ans}" in
        [nN]|[nN][oO]) return 1 ;;
        *) return 0 ;;
    esac
}

echo "============================================================"
echo "  homeserver_2026 Lean Profile Installer"
echo "  Target Desktop User: ${TARGET_USER} (${TARGET_HOME})"
echo "============================================================"
echo ""

echo "[1/8] Installing base system & Python packages..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y --no-install-recommends \
    ca-certificates curl gnupg lsb-release \
    python3 python3-tk python3-pil python3-pil.imagetk \
    python3-requests python3-feedparser python3-psutil \
    python3-opencv python3-numpy \
    ffmpeg fswebcam v4l-utils x11-xserver-utils \
    ufw

if ask_yes "[2/8] Install AdGuard Home network-wide DNS ad-blocker (DNS :53, Web UI :8081)?"; then
    if [ ! -x /opt/AdGuardHome/AdGuardHome ]; then
        curl -s -S -L https://raw.githubusercontent.com/AdGuardTeam/AdGuardHome/master/scripts/install.sh | sh -s -- -v
    fi
    echo "  -> AdGuard Home installed! Complete initial wizard at http://<server-ip>:3000"
    echo "     TIP: Set Admin Web Interface port to 8081 and DNS to 53."
fi

if ask_yes "[3/8] Install Tailscale VPN (secure remote access from anywhere)?"; then
    if ! command -v tailscale >/dev/null 2>&1; then
        curl -fsSL https://tailscale.com/install.sh | sh
    fi
    systemctl enable --now tailscaled
    echo "  -> Tailscale installed! Run 'sudo tailscale up' to link your device."
fi

if ask_yes "[4/8] Install 6-Slide Fullscreen Wall Dashboard, Phone Remote & X11 Autostart?"; then
    install -m 0755 "${REPO_DIR}/dashboard/newdash25.py" "${TARGET_HOME}/newdash25.py"
    install -m 0755 "${REPO_DIR}/dashboard/start_dashboard.sh" "${TARGET_HOME}/start_dashboard.sh"
    if [ ! -f "${TARGET_HOME}/dashboard_config.json" ]; then
        cp "${REPO_DIR}/dashboard/dashboard_config.example.json" "${TARGET_HOME}/dashboard_config.json"
    fi
    mkdir -p "${TARGET_HOME}/.config/autostart"
    cp "${REPO_DIR}/dashboard/dashboard.desktop.example" "${TARGET_HOME}/.config/autostart/dashboard.desktop"
    if [ "$TARGET_USER" != "root" ]; then
        chown -R "${TARGET_USER}:${TARGET_USER}" \
            "${TARGET_HOME}/newdash25.py" \
            "${TARGET_HOME}/start_dashboard.sh" \
            "${TARGET_HOME}/dashboard_config.json" \
            "${TARGET_HOME}/.config/autostart"
    fi
    echo "  -> Dashboard installed at ${TARGET_HOME}/newdash25.py (edit ${TARGET_HOME}/dashboard_config.json)."
fi

if ask_yes "[5/8] Install Hardened Telegram Bot, OpenCV Security Cam, SSH/sudo Alerts & Webcam udev Fix?"; then
    if ! id -u vickybot >/dev/null 2>&1; then
        useradd -r -s /usr/sbin/nologin -G video vickybot
    else
        usermod -aG video vickybot || true
    fi
    mkdir -p /var/lib/vickyhome-tgbot
    chown vickybot:vickybot /var/lib/vickyhome-tgbot
    chmod 0700 /var/lib/vickyhome-tgbot

    install -m 0755 "${REPO_DIR}/telegram-bot/vickyhome-telegram-bot.py" /usr/local/bin/vickyhome-telegram-bot.py
    install -m 0755 "${REPO_DIR}/telegram-bot/vickyhome-auth-alert.py" /usr/local/bin/vickyhome-auth-alert.py

    if [ ! -f /etc/vickyhome-tgbot.conf ]; then
        cp "${REPO_DIR}/config/vickyhome-tgbot.conf.example" /etc/vickyhome-tgbot.conf
        chown vickybot:vickybot /etc/vickyhome-tgbot.conf
        chmod 0400 /etc/vickyhome-tgbot.conf
    fi
    if [ ! -f /etc/vickyhome-alerts.conf ]; then
        cp "${REPO_DIR}/config/vickyhome-alerts.conf.example" /etc/vickyhome-alerts.conf
        chown root:root /etc/vickyhome-alerts.conf
        chmod 0640 /etc/vickyhome-alerts.conf
    fi

    install -m 0644 "${REPO_DIR}/udev/99-usb-webcam-power.rules" /etc/udev/rules.d/99-usb-webcam-power.rules
    udevadm control --reload-rules && udevadm trigger --subsystem-match=usb || true

    if [ ! -f /etc/vickyhome-technews.json ]; then
        cp "${REPO_DIR}/config/vickyhome-technews.json.example" /etc/vickyhome-technews.json
        chown root:root /etc/vickyhome-technews.json
        chmod 0644 /etc/vickyhome-technews.json
    fi

    for unit in \
        vickyhome-telegram-bot.service \
        vickyhome-auth-alert.service \
        vickyhome-briefing.service \
        vickyhome-briefing.timer \
        vickyhome-flight-recap.service \
        vickyhome-flight-recap.timer \
        vickyhome-technews.service \
        vickyhome-technews.timer; do
        install -m 0644 "${REPO_DIR}/systemd/${unit}" "/etc/systemd/system/${unit}"
    done
    systemctl daemon-reload
    systemctl enable \
        vickyhome-telegram-bot.service \
        vickyhome-auth-alert.service \
        vickyhome-briefing.timer \
        vickyhome-flight-recap.timer \
        vickyhome-technews.timer
    echo "  -> Telegram bot, auth alert & briefing/recap/tech-news timers enabled."
    echo "     Add your bot token/chat ID/Gemini key to /etc/vickyhome-tgbot.conf & /etc/vickyhome-alerts.conf."
    echo "     Tech/AI/OSS news feeds: /etc/vickyhome-technews.json (hourly digest, quiet 22:00-07:00)."
fi

if ask_yes "[6/8] Install AI Auto-Healer (allowlisted self-healing, 5-min timer)?"; then
    bash "${REPO_DIR}/scripts/install_ai_healer.sh"
    echo "  -> AI Auto-Healer installed (edit /etc/vickyhome-ai-healer.conf for free AI keys)."
fi

if ask_yes "[7/8] Install Health Watchdog timer & Config Backup?"; then
    install -m 0755 "${REPO_DIR}/scripts/health_watchdog.sh" /usr/local/bin/health_watchdog.sh
    install -m 0755 "${REPO_DIR}/scripts/backup_configs.sh" /usr/local/bin/backup_configs.sh
    install -m 0644 "${REPO_DIR}/systemd/vickyhome-watchdog.service" /etc/systemd/system/vickyhome-watchdog.service
    install -m 0644 "${REPO_DIR}/systemd/vickyhome-watchdog.timer" /etc/systemd/system/vickyhome-watchdog.timer
    systemctl daemon-reload
    systemctl enable --now vickyhome-watchdog.timer
    echo "  -> Health Watchdog enabled (runs every 5 mins) & backup_configs.sh installed."
    echo "     Safe updater & optimizers stay in the repo: scripts/update.sh, disk_optimize.sh, optimize_server.sh."
fi

if ask_yes "[8/8] Configure UFW Firewall rules (keeps SSH 22 open)?"; then
    ufw allow 22/tcp comment 'SSH'
    ufw allow 53/tcp comment 'AdGuard DNS TCP'
    ufw allow 53/udp comment 'AdGuard DNS UDP'
    ufw allow 3000/tcp comment 'AdGuard Initial Setup'
    ufw allow 8081/tcp comment 'AdGuard Home Admin UI'
    ufw allow 8765/tcp comment 'Wall Dashboard Phone Remote'
    ufw allow in on tailscale0 comment 'Tailscale Private VPN' || true
    ufw --force enable
    echo "  -> UFW firewall active (lean ports only)."
fi

SERVER_IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
echo ""
echo "============================================================"
echo "  Installation Complete! (Lean Profile)"
echo "============================================================"
echo "  AdGuard Setup : http://${SERVER_IP:-<server-ip>}:3000  (set Admin UI to :8081)"
echo "  AdGuard UI    : http://${SERVER_IP:-<server-ip>}:8081"
echo "  Dashboard UI  : http://${SERVER_IP:-<server-ip>}:8765/?token=CHANGE_ME_TOKEN"
echo ""
echo "  Next Steps:"
echo "   1. Finish the AdGuard Home wizard and configure DNS on your router."
echo "   2. Edit ${TARGET_HOME}/dashboard_config.json (city, lat/lon, phone token, AdGuard pass)."
echo "   3. Edit /etc/vickyhome-tgbot.conf (Telegram token/chat ID/Gemini key) and /etc/vickyhome-alerts.conf."
echo "   4. Start Telegram services: sudo systemctl start vickyhome-telegram-bot vickyhome-auth-alert"
echo "   5. Optional AI: edit /etc/vickyhome-ai-healer.conf (GEMINI_MODEL=gemini-flash-latest)."
echo "   6. Run 'sudo tailscale up' for remote access from your phone anywhere."
echo "   7. Reboot or run '${TARGET_HOME}/start_dashboard.sh &' (autostarts fullscreen on X11 login)."
echo ""
echo "  Archived features (FileBrowser, Copyparty, Samba, Cockpit, USB auto-mount,"
echo "  Projector Cinema, Server Photos) stay in the repo but were intentionally NOT installed."
echo "============================================================"
