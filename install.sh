#!/bin/bash
# ==============================================================================
#  homeserver_2026 - Low-RAM Linux Home Server Installer
#  Installs (lean profile, default): AdGuard Home (DNS ad-blocker), Tailscale VPN,
#            UFW firewall, 5-slide Wall Dashboard + Phone Remote PWA + X11 autostart,
#            Hardened Telegram Bot + OpenCV USB Security Cam + AI Assistant,
#            SSH/sudo Auth Alerts, AI Auto-Healer, Health Watchdog,
#            Config Backup, Safe Updater, Disk & Server Optimizers,
#            Webcam USB power udev fix.
#  --profile full additionally re-enables the archived components: FileBrowser,
#            Copyparty, Samba, Cockpit, USB auto-mount, Projector Cinema and the
#            Server Photos slide. (The Telegram bot UI stays lean in both profiles.)
#  Tested on Debian / Ubuntu / Raspberry Pi OS (i386, amd64, armhf, arm64).
# ==============================================================================

set -euo pipefail

PROFILE="lean"
AUTO_ALL=0
ALLOW_WSL=0
while [ $# -gt 0 ]; do
    case "$1" in
        --all|-y) AUTO_ALL=1 ;;
        --allow-wsl) ALLOW_WSL=1 ;;
        --profile)
            PROFILE="${2:-}"
            shift || true
            case "$PROFILE" in
                lean|full) ;;
                *) echo "Invalid --profile value: '${PROFILE}' (use lean or full)"; exit 2 ;;
            esac
            ;;
        -h|--help)
            echo "Usage: sudo bash install.sh [--profile lean|full] [--all] [--allow-wsl]"
            echo "  --profile lean  Core home server (default): dashboard, bot, security cam, healer, watchdog"
            echo "  --profile full  Also re-enable archived extras: FileBrowser, Copyparty, Samba,"
            echo "                  Cockpit, USB auto-mount, Projector Cinema, Server Photos slide"
            echo "  --all           Answer yes to all optional components (unattended)"
            echo "  --allow-wsl     Continue inside WSL (testing only; host features are limited)"
            exit 0
            ;;
        *)
            echo "Unknown option: ${1} (use --help)"
            exit 2
            ;;
    esac
    shift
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
echo "  homeserver_2026 Installer (profile: ${PROFILE})"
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
    python3-opencv python3-numpy python3-cryptography \
    ffmpeg fswebcam v4l-utils x11-xserver-utils imagemagick \
    fonts-lohit-taml \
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

if ask_yes "[4/8] Install 5-Slide Fullscreen Wall Dashboard, Phone Remote & X11 Autostart?"; then
    install -m 0755 "${REPO_DIR}/dashboard/newdash25.py" "${TARGET_HOME}/newdash25.py"
    install -m 0755 "${REPO_DIR}/dashboard/vickyhome_media.py" "${TARGET_HOME}/vickyhome_media.py"
    install -m 0755 "${REPO_DIR}/dashboard/vickyhome_theme.py" "${TARGET_HOME}/vickyhome_theme.py"
    install -m 0755 "${REPO_DIR}/dashboard/vickyhome_util.py" "${TARGET_HOME}/vickyhome_util.py"
    install -m 0755 "${REPO_DIR}/dashboard/vickyhome_push.py" "${TARGET_HOME}/vickyhome_push.py"
    install -m 0755 "${REPO_DIR}/dashboard/start_dashboard.sh" "${TARGET_HOME}/start_dashboard.sh"
    if [ ! -f "${TARGET_HOME}/dashboard_config.json" ]; then
        cp "${REPO_DIR}/dashboard/dashboard_config.example.json" "${TARGET_HOME}/dashboard_config.json"
    fi
    mkdir -p "${TARGET_HOME}/.config/autostart"
    cp "${REPO_DIR}/dashboard/dashboard.desktop.example" "${TARGET_HOME}/.config/autostart/dashboard.desktop"
    # Offline control panel (desktop app, autostarts with the session)
    if [ -f "${REPO_DIR}/panel/security_panel.py" ]; then
        install -m 0755 "${REPO_DIR}/panel/security_panel.py" "${TARGET_HOME}/security_panel.py"
        sed "s|/home/USER/security_panel.py|${TARGET_HOME}/security_panel.py|" \
            "${REPO_DIR}/panel/security-panel.desktop.example" > "${TARGET_HOME}/.config/autostart/security-panel.desktop"
    fi
    if [ "$TARGET_USER" != "root" ]; then
        chown -R "${TARGET_USER}:${TARGET_USER}" \
            "${TARGET_HOME}/newdash25.py" \
            "${TARGET_HOME}/vickyhome_media.py" \
            "${TARGET_HOME}/vickyhome_theme.py" \
            "${TARGET_HOME}/vickyhome_util.py" \
            "${TARGET_HOME}/vickyhome_push.py" \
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
    # Local archive for security captures (photos + video parts, auto-pruned).
    # /srv, not /home: the bot service runs with ProtectHome=yes.
    mkdir -p /srv/vickyhome/security_media
    chown -R vickybot:vickybot /srv/vickyhome
    chmod 0755 /srv/vickyhome /srv/vickyhome/security_media

    install -m 0755 "${REPO_DIR}/telegram-bot/vickyhome-telegram-bot.py" /usr/local/bin/vickyhome-telegram-bot.py
    install -m 0755 "${REPO_DIR}/telegram-bot/vickyhome_news.py" /usr/local/bin/vickyhome_news.py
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
        vickyhome-technews.timer \
        vickyhome-trending.service \
        vickyhome-trending.timer; do
        install -m 0644 "${REPO_DIR}/systemd/${unit}" "/etc/systemd/system/${unit}"
    done
    systemctl daemon-reload
    systemctl enable \
        vickyhome-telegram-bot.service \
        vickyhome-auth-alert.service \
        vickyhome-briefing.timer \
        vickyhome-flight-recap.timer \
        vickyhome-technews.timer \
        vickyhome-trending.timer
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
    install -m 0644 "${REPO_DIR}/systemd/vickyhome-backup.service" /etc/systemd/system/vickyhome-backup.service
    install -m 0644 "${REPO_DIR}/systemd/vickyhome-backup.timer" /etc/systemd/system/vickyhome-backup.timer
    systemctl daemon-reload
    systemctl enable --now vickyhome-watchdog.timer vickyhome-backup.timer
    echo "  -> Health Watchdog enabled (5 min) & weekly config backup timer (Sun 03:30)."
    echo "     Safe updater & optimizers stay in the repo: scripts/update.sh, disk_optimize.sh, optimize_server.sh."

    # Remote ops from Telegram (allowlisted actions only)
    install -m 0755 "${REPO_DIR}/scripts/disk_optimize.sh" /usr/local/bin/disk_optimize.sh
    install -m 0755 "${REPO_DIR}/scripts/vickyhome-remote-update.sh" /usr/local/bin/vickyhome-remote-update.sh
    printf 'REPO_DIR=%s\nTARGET_USER=%s\n' "${REPO_DIR}" "${TARGET_USER}" > /etc/vickyhome-remote.conf
    chmod 0644 /etc/vickyhome-remote.conf
    for unit in vickyhome-update.service vickyhome-cleanup.service vickyhome-reboot.service; do
        install -m 0644 "${REPO_DIR}/systemd/${unit}" "/etc/systemd/system/${unit}"
    done
    systemctl daemon-reload
    if id -u vickybot >/dev/null 2>&1; then
        cat > /etc/sudoers.d/vickyhome-bot <<'EOF'
vickybot ALL=(root) NOPASSWD: /usr/bin/systemctl start vickyhome-update.service, /usr/bin/systemctl start vickyhome-cleanup.service, /usr/bin/systemctl start vickyhome-reboot.service, /usr/bin/systemctl start vickyhome-backup.service, /usr/bin/systemctl restart vickyhome-telegram-bot.service
EOF
        chmod 0440 /etc/sudoers.d/vickyhome-bot
        if ! visudo -c -f /etc/sudoers.d/vickyhome-bot >/dev/null 2>&1; then
            rm -f /etc/sudoers.d/vickyhome-bot
            echo "  ! sudoers rule invalid - remote ops will be read-only."
        fi
    fi
    echo "  -> Remote ops ready: /ops in Telegram (update, backup, cleanup, camera reload, restart, reboot)."
fi

if ask_yes "[8/8] Configure UFW Firewall rules (keeps SSH 22 open)?"; then
    ufw allow 22/tcp comment 'SSH'
    ufw allow 53/tcp comment 'AdGuard DNS TCP'
    ufw allow 53/udp comment 'AdGuard DNS UDP'
    ufw allow 3000/tcp comment 'AdGuard Initial Setup'
    ufw allow 8081/tcp comment 'AdGuard Home Admin UI'
    ufw allow 8765/tcp comment 'Wall Dashboard Phone Remote'
    ufw allow in on tailscale0 comment 'Tailscale Private VPN' || true
    if [ "$PROFILE" = "full" ]; then
        ufw allow 8080/tcp comment 'FileBrowser'
        ufw allow 3923/tcp comment 'Copyparty'
        ufw allow 445/tcp comment 'Samba SMB'
        ufw allow 139/tcp comment 'Samba NetBIOS'
        ufw allow 9090/tcp comment 'Cockpit HUD'
        ufw allow 8096/tcp comment 'Projector Cinema'
    fi
    ufw --force enable
    echo "  -> UFW firewall active (${PROFILE} profile ports)."
fi

if [ "$PROFILE" = "full" ]; then
    echo ""
    echo "============================================================"
    echo "  Full Profile - re-enabling archived components"
    echo "============================================================"

    mkdir -p /home/shared
    chown "${TARGET_USER}:${TARGET_USER}" /home/shared 2>/dev/null || true
    chmod 0775 /home/shared

    if ask_yes "[full 1/7] Install FileBrowser web file manager (:8080)?"; then
        if [ ! -x /usr/local/bin/filebrowser ]; then
            fb_arch="amd64"
            case "$(uname -m)" in
                aarch64|arm64) fb_arch="arm64" ;;
                armv7l|armv6l) fb_arch="armv7" ;;
                i386|i686) fb_arch="386" ;;
            esac
            fb_tmp="$(mktemp -d)"
            if curl -fsSL -o "${fb_tmp}/fb.tar.gz" \
                "https://github.com/filebrowser/filebrowser/releases/latest/download/linux-${fb_arch}-filebrowser.tar.gz"; then
                tar -xzf "${fb_tmp}/fb.tar.gz" -C "$fb_tmp" filebrowser
                install -m 0755 "${fb_tmp}/filebrowser" /usr/local/bin/filebrowser
                echo "  -> FileBrowser binary installed."
            else
                echo "  ! Could not download FileBrowser - install it manually to /usr/local/bin/filebrowser."
            fi
            rm -rf "$fb_tmp"
        fi
        if [ -x /usr/local/bin/filebrowser ]; then
            install -m 0644 "${REPO_DIR}/systemd/filebrowser.service" /etc/systemd/system/filebrowser.service
            systemctl daemon-reload
            systemctl enable --now filebrowser.service || true
            echo "  -> FileBrowser on :8080 (initial admin credentials: journalctl -u filebrowser)."
        fi
    fi

    if ask_yes "[full 2/7] Install Copyparty drag-and-drop uploader (:3923)?"; then
        if [ ! -f /usr/local/bin/copyparty-sfx.py ]; then
            if curl -fsSL -o /usr/local/bin/copyparty-sfx.py \
                "https://github.com/9001/copyparty/releases/latest/download/copyparty-sfx.py"; then
                chmod 0755 /usr/local/bin/copyparty-sfx.py
            else
                rm -f /usr/local/bin/copyparty-sfx.py
                echo "  ! Could not download Copyparty."
            fi
        fi
        mkdir -p /var/lib/copyparty
        if [ ! -f /etc/default/copyparty ]; then
            cp "${REPO_DIR}/config/copyparty.env.example" /etc/default/copyparty
            chmod 0600 /etc/default/copyparty
            echo "  -> Edit /etc/default/copyparty (CP_ACCT=admin:yourpassword)."
        fi
        install -m 0644 "${REPO_DIR}/systemd/copyparty.service" /etc/systemd/system/copyparty.service
        systemctl daemon-reload
        systemctl enable --now copyparty.service || true
        echo "  -> Copyparty enabled on :3923."
    fi

    if ask_yes "[full 3/7] Install Samba LAN file share (SMB + recycle bin)?"; then
        apt-get install -y --no-install-recommends samba
        if [ -f /etc/samba/smb.conf ] && [ ! -f /etc/samba/smb.conf.orig ]; then
            cp -a /etc/samba/smb.conf /etc/samba/smb.conf.orig
        fi
        cp "${REPO_DIR}/config/smb.conf.example" /etc/samba/smb.conf
        testparm -s >/dev/null 2>&1 || true
        systemctl enable --now smbd nmbd || true
        echo "  -> Samba share: \\\\<server-ip>\\shared -> /home/shared."
    fi

    if ask_yes "[full 4/7] Install Cockpit admin HUD (:9090)?"; then
        apt-get install -y --no-install-recommends cockpit
        systemctl enable --now cockpit.socket || true
        echo "  -> Cockpit at https://<server-ip>:9090 (log in as ${TARGET_USER})."
    fi

    if ask_yes "[full 5/7] Install USB auto-mount (drives appear in /home/shared/USB-Drive)?"; then
        install -m 0755 "${REPO_DIR}/scripts/auto_usb_mount.sh" /usr/local/bin/auto_usb_mount.sh
        install -m 0644 "${REPO_DIR}/udev/99-auto-usb-mount.rules" /etc/udev/rules.d/99-auto-usb-mount.rules
        udevadm control --reload-rules || true
        echo "  -> Plug in any formatted USB drive and it mounts automatically."
    fi

    if ask_yes "[full 6/7] Install Projector Cinema (:8096)?"; then
        install -m 0755 "${REPO_DIR}/cinema/vickyhome-cinema.py" /usr/local/bin/vickyhome-cinema.py
        if [ ! -f /etc/vickyhome-cinema.conf ]; then
            cp "${REPO_DIR}/config/vickyhome-cinema.conf.example" /etc/vickyhome-cinema.conf
            chmod 0640 /etc/vickyhome-cinema.conf
            echo "  -> Edit /etc/vickyhome-cinema.conf (DASH_TOKEN = your dashboard token)."
        fi
        install -m 0644 "${REPO_DIR}/systemd/vickyhome-cinema.service" /etc/systemd/system/vickyhome-cinema.service
        systemctl daemon-reload
        systemctl enable --now vickyhome-cinema.service || true
        echo "  -> Cinema at http://<server-ip>:8096 (bot /cinema command stays archived in this build)."
    fi

    if ask_yes "[full 7/7] Enable the archived Server Photos slide in the dashboard?"; then
        mkdir -p "${TARGET_HOME}/slides_local"
        chown "${TARGET_USER}:${TARGET_USER}" "${TARGET_HOME}/slides_local" 2>/dev/null || true
        python3 - "${TARGET_HOME}/dashboard_config.json" <<'PYCFG' || true
import json, sys
path = sys.argv[1]
try:
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
except Exception:
    sys.exit(0)
pages = cfg.setdefault("pages_enabled", ["main", "weather", "system", "money", "sky", "flight"])
if "photos" not in pages:
    pages.append("photos")
with open(path, "w", encoding="utf-8") as f:
    json.dump(cfg, f, indent=2, ensure_ascii=False)
print("  -> 'photos' added to pages_enabled.")
PYCFG
        chown "${TARGET_USER}:${TARGET_USER}" "${TARGET_HOME}/dashboard_config.json" 2>/dev/null || true
        echo "  -> Drop images into ${TARGET_HOME}/slides_local and restart the dashboard to show slide 7."
    fi
fi

SERVER_IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
echo ""
echo "============================================================"
echo "  Installation Complete! (${PROFILE} profile)"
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
if [ "$PROFILE" = "lean" ]; then
    echo "  Archived features (FileBrowser, Copyparty, Samba, Cockpit, USB auto-mount,"
    echo "  Projector Cinema, Server Photos) were NOT installed."
    echo "  Re-enable them later with: sudo bash install.sh --profile full"
else
    echo "  Full profile: archived services were offered above."
    echo "  Note: the Telegram bot UI stays lean (no cinema buttons)."
fi
echo "============================================================"
