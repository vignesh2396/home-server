#!/bin/bash
# update.sh (lean profile) - Safe, verified one-command updater & rollback helper for homeserver_2026
# Deploys only lean-profile components. Never overwrites user secrets
# (/etc/vickyhome-*.conf or ~/dashboard_config.json). Archived features (Cinema, FileBrowser,
# Copyparty, Samba, Cockpit, USB auto-mount) stay in the repo but are not touched.

set -euo pipefail

if [ "${EUID}" -ne 0 ]; then
    echo "Please run as root: sudo bash scripts/update.sh [--no-pull | --rollback]"
    exit 1
fi

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET_USER="${SUDO_USER:-vicky}"
TARGET_HOME="$(eval echo "~${TARGET_USER}")"
MODE="${1:-update}"

if [ "$MODE" = "--rollback" ]; then
    echo "Rolling back to .bak files..."
    if [ -f "${TARGET_HOME}/newdash25.py.bak" ]; then
        cp -p "${TARGET_HOME}/newdash25.py.bak" "${TARGET_HOME}/newdash25.py"
        chown "${TARGET_USER}:${TARGET_USER}" "${TARGET_HOME}/newdash25.py"
        echo "  -> Restored ${TARGET_HOME}/newdash25.py"
    fi
    for mod in vickyhome_media vickyhome_theme vickyhome_util vickyhome_push; do
        if [ -f "${TARGET_HOME}/${mod}.py.bak" ]; then
            cp -p "${TARGET_HOME}/${mod}.py.bak" "${TARGET_HOME}/${mod}.py"
            chown "${TARGET_USER}:${TARGET_USER}" "${TARGET_HOME}/${mod}.py"
            echo "  -> Restored ${TARGET_HOME}/${mod}.py"
        fi
    done
    for bin in \
        vickyhome-telegram-bot.py \
        vickyhome_news.py \
        vickyhome-auth-alert.py \
        vickyhome-ai-healer.py \
        health_watchdog.sh \
        backup_configs.sh; do
        if [ -f "/usr/local/bin/${bin}.bak" ]; then
            cp -p "/usr/local/bin/${bin}.bak" "/usr/local/bin/${bin}"
            echo "  -> Restored /usr/local/bin/${bin}"
        fi
    done
    systemctl try-restart vickyhome-telegram-bot.service vickyhome-auth-alert.service || true
    echo "Rollback complete."
    exit 0
fi

echo "============================================================"
echo "  homeserver_2026 Safe Updater (lean profile)"
echo "  Repo: ${REPO_DIR} | User: ${TARGET_USER}"
echo "============================================================"

if [ "$MODE" != "--no-pull" ] && [ -d "${REPO_DIR}/.git" ]; then
    echo "[1/5] Pulling latest changes from Git..."
    git -C "$REPO_DIR" pull --ff-only
else
    echo "[1/5] Skipping git pull."
fi

echo "[2/5] Running syntax validation before touching live files..."
python3 -m py_compile \
    "${REPO_DIR}/dashboard/newdash25.py" \
    "${REPO_DIR}/dashboard/vickyhome_media.py" \
    "${REPO_DIR}/dashboard/vickyhome_theme.py" \
    "${REPO_DIR}/dashboard/vickyhome_util.py" \
    "${REPO_DIR}/dashboard/vickyhome_push.py" \
    "${REPO_DIR}/telegram-bot/vickyhome-telegram-bot.py" \
    "${REPO_DIR}/telegram-bot/vickyhome_news.py" \
    "${REPO_DIR}/telegram-bot/vickyhome-auth-alert.py" \
    "${REPO_DIR}/scripts/vickyhome-ai-healer.py"
for shf in \
    "${REPO_DIR}/dashboard/start_dashboard.sh" \
    "${REPO_DIR}/scripts/health_watchdog.sh" \
    "${REPO_DIR}/scripts/backup_configs.sh" \
    "${REPO_DIR}/scripts/disk_optimize.sh" \
    "${REPO_DIR}/scripts/optimize_server.sh"; do
    bash -n "$shf"
done

echo "[3/5] Backing up configs & existing binaries..."
bash "${REPO_DIR}/scripts/backup_configs.sh" "${TARGET_USER}" || true
[ -f "${TARGET_HOME}/newdash25.py" ] && cp -p "${TARGET_HOME}/newdash25.py" "${TARGET_HOME}/newdash25.py.bak"
[ -f "${TARGET_HOME}/vickyhome_media.py" ] && cp -p "${TARGET_HOME}/vickyhome_media.py" "${TARGET_HOME}/vickyhome_media.py.bak"
[ -f "${TARGET_HOME}/vickyhome_theme.py" ] && cp -p "${TARGET_HOME}/vickyhome_theme.py" "${TARGET_HOME}/vickyhome_theme.py.bak"
[ -f "${TARGET_HOME}/vickyhome_util.py" ] && cp -p "${TARGET_HOME}/vickyhome_util.py" "${TARGET_HOME}/vickyhome_util.py.bak"
[ -f "${TARGET_HOME}/vickyhome_push.py" ] && cp -p "${TARGET_HOME}/vickyhome_push.py" "${TARGET_HOME}/vickyhome_push.py.bak"
for bin in vickyhome-telegram-bot.py vickyhome_news.py vickyhome-auth-alert.py vickyhome-ai-healer.py health_watchdog.sh backup_configs.sh; do
    [ -f "/usr/local/bin/${bin}" ] && cp -p "/usr/local/bin/${bin}" "/usr/local/bin/${bin}.bak"
done

echo "[4/5] Deploying updated scripts (user configs & secrets untouched)..."
install -m 0755 "${REPO_DIR}/dashboard/newdash25.py" "${TARGET_HOME}/newdash25.py"
install -m 0755 "${REPO_DIR}/dashboard/vickyhome_media.py" "${TARGET_HOME}/vickyhome_media.py"
install -m 0755 "${REPO_DIR}/dashboard/vickyhome_theme.py" "${TARGET_HOME}/vickyhome_theme.py"
install -m 0755 "${REPO_DIR}/dashboard/vickyhome_util.py" "${TARGET_HOME}/vickyhome_util.py"
install -m 0755 "${REPO_DIR}/dashboard/vickyhome_push.py" "${TARGET_HOME}/vickyhome_push.py"
install -m 0755 "${REPO_DIR}/dashboard/start_dashboard.sh" "${TARGET_HOME}/start_dashboard.sh"
if [ -f "${REPO_DIR}/panel/security_panel.py" ]; then
    install -m 0755 "${REPO_DIR}/panel/security_panel.py" "${TARGET_HOME}/security_panel.py"
    chown "${TARGET_USER}:${TARGET_USER}" "${TARGET_HOME}/security_panel.py"
    if [ ! -f "${TARGET_HOME}/.config/autostart/security-panel.desktop" ]; then
        mkdir -p "${TARGET_HOME}/.config/autostart"
        sed "s|/home/USER/security_panel.py|${TARGET_HOME}/security_panel.py|" \
            "${REPO_DIR}/panel/security-panel.desktop.example" > "${TARGET_HOME}/.config/autostart/security-panel.desktop"
        chown "${TARGET_USER}:${TARGET_USER}" "${TARGET_HOME}/.config/autostart/security-panel.desktop"
    fi
fi
chown "${TARGET_USER}:${TARGET_USER}" "${TARGET_HOME}/newdash25.py" "${TARGET_HOME}/vickyhome_media.py" "${TARGET_HOME}/vickyhome_theme.py" "${TARGET_HOME}/vickyhome_util.py" "${TARGET_HOME}/vickyhome_push.py" "${TARGET_HOME}/start_dashboard.sh"

install -m 0755 "${REPO_DIR}/telegram-bot/vickyhome-telegram-bot.py" /usr/local/bin/vickyhome-telegram-bot.py
install -m 0755 "${REPO_DIR}/telegram-bot/vickyhome_news.py" /usr/local/bin/vickyhome_news.py
install -m 0755 "${REPO_DIR}/telegram-bot/vickyhome-auth-alert.py" /usr/local/bin/vickyhome-auth-alert.py
install -m 0755 "${REPO_DIR}/scripts/vickyhome-ai-healer.py" /usr/local/bin/vickyhome-ai-healer.py
install -m 0755 "${REPO_DIR}/scripts/health_watchdog.sh" /usr/local/bin/health_watchdog.sh
install -m 0755 "${REPO_DIR}/scripts/backup_configs.sh" /usr/local/bin/backup_configs.sh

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
    vickyhome-trending.timer \
    vickyhome-watchdog.service \
    vickyhome-watchdog.timer \
    vickyhome-backup.service \
    vickyhome-backup.timer \
    vickyhome-ai-healer.service \
    vickyhome-ai-healer.timer; do
    install -m 0644 "${REPO_DIR}/systemd/${unit}" "/etc/systemd/system/${unit}"
done
if [ ! -f /etc/vickyhome-technews.json ] && [ -f "${REPO_DIR}/config/vickyhome-technews.json.example" ]; then
    install -m 0644 "${REPO_DIR}/config/vickyhome-technews.json.example" /etc/vickyhome-technews.json
fi
install -m 0644 "${REPO_DIR}/udev/99-usb-webcam-power.rules" /etc/udev/rules.d/99-usb-webcam-power.rules
udevadm control --reload-rules 2>/dev/null || true
systemctl daemon-reload

echo "[5/5] Restarting updated background services..."
systemctl try-restart vickyhome-telegram-bot.service vickyhome-auth-alert.service || true

echo ""
echo "Update complete! Restart the wall dashboard when ready (or press Esc and run ~/start_dashboard.sh &)."
echo "If anything misbehaves, run: sudo bash ${REPO_DIR}/scripts/update.sh --rollback"
