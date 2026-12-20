#!/bin/bash
# laptop_setup.sh - Turn the old laptop into an appliance:
#   * ignore lid close (keeps running with the lid shut)
#   * never suspend/hibernate
#   * optional desktop auto-login (so the wall + panel start after a power cut)
#
# Usage: sudo bash scripts/laptop_setup.sh [--no-autologin]
# Details and the BIOS auto-power-on step: docs/LAPTOP_TIPS.md

set -euo pipefail

if [ "${EUID}" -ne 0 ]; then
    echo "Please run as root: sudo bash scripts/laptop_setup.sh"
    exit 1
fi

AUTOLOGIN=1
for arg in "$@"; do
    case "$arg" in
        --no-autologin) AUTOLOGIN=0 ;;
        -h|--help)
            echo "Usage: sudo bash scripts/laptop_setup.sh [--no-autologin]"
            exit 0
            ;;
        *)
            echo "Unknown option: $arg"
            exit 2
            ;;
    esac
done

TARGET_USER="${SUDO_USER:-}"
if [ -z "$TARGET_USER" ] || ! id -u "$TARGET_USER" >/dev/null 2>&1; then
    TARGET_USER="$(awk -F: '$3 >= 1000 && $3 < 65534 {print $1; exit}' /etc/passwd)"
fi
TARGET_USER="${TARGET_USER:-vicky}"

echo "[1/3] Ignore lid close in logind..."
if grep -q '^#\?HandleLidSwitch=' /etc/systemd/logind.conf; then
    sed -i 's/^#\?HandleLidSwitch=.*/HandleLidSwitch=ignore/' /etc/systemd/logind.conf
else
    echo 'HandleLidSwitch=ignore' >> /etc/systemd/logind.conf
fi
systemctl restart systemd-logind 2>/dev/null || true

echo "[2/3] Disable suspend/hibernate..."
systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target >/dev/null 2>&1 || true

if [ "$AUTOLOGIN" -eq 1 ]; then
    echo "[3/3] Enable desktop auto-login for ${TARGET_USER} (LightDM)..."
    if [ -d /etc/lightdm ]; then
        cat > /etc/lightdm/lightdm.conf.d/50-vickyhome-autologin.conf <<EOF
[Seat:*]
autologin-user=${TARGET_USER}
autologin-user-timeout=0
EOF
        chmod 0644 /etc/lightdm/lightdm.conf.d/50-vickyhome-autologin.conf
        echo "  -> ${TARGET_USER} logs in automatically on boot."
    else
        echo "  ! LightDM not found - enable auto-login in your display manager settings."
    fi
else
    echo "[3/3] Auto-login skipped (--no-autologin)."
fi

echo ""
echo "Done. Also set in the BIOS: 'AC Behavior/Wake on AC' -> Power On"
echo "(so the laptop boots by itself after a power cut). See docs/LAPTOP_TIPS.md."
