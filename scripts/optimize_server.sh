#!/bin/bash
# optimize_server.sh - Safe, reversible performance optimization for vickyhome
# Target: low-RAM Debian/Ubuntu laptop server (spinning HDD / SSD, 1-8 GB RAM)
# Lean profile: preserves AdGuardHome, tailscaled, ssh, vickyhome-* services
# (archived FileBrowser/Copyparty/Samba/Cinema are not touched).
set -euo pipefail

if [ "${EUID}" -ne 0 ]; then
    echo "Run with sudo: sudo bash $0"
    exit 1
fi

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET_USER="${SUDO_USER:-vicky}"
TARGET_HOME="$(eval echo "~${TARGET_USER}")"

echo "=========================================="
echo "  VickyHome Server Optimization (v3.0)"
echo "=========================================="
echo "--- BEFORE ---"
free -m | head -n 3
df -h / | tail -n 1

# 1. Install RAM-optimized Telegram Bot (lazy-loads OpenCV/NumPy -> saves ~60 MB RAM)
STAGED_BOT="${REPO_DIR}/telegram-bot/vickyhome-telegram-bot.py"
if [ -f "${STAGED_BOT}" ]; then
    echo "[1/7] Installing RAM-optimized Telegram Bot (lazy OpenCV/NumPy)..."
    python3 -m py_compile "${STAGED_BOT}"
    if [ -f /usr/local/bin/vickyhome-telegram-bot.py ] && [ ! -f /usr/local/bin/vickyhome-telegram-bot.py.bak_before_opt ]; then
        cp -p /usr/local/bin/vickyhome-telegram-bot.py /usr/local/bin/vickyhome-telegram-bot.py.bak_before_opt
    fi
    install -m 0755 "${STAGED_BOT}" /usr/local/bin/vickyhome-telegram-bot.py
    systemctl restart vickyhome-telegram-bot.service
fi

# 2. Disable unneeded desktop/hardware daemons (~45 MB RAM saved)
echo "[2/7] Stopping & disabling unneeded daemons (ModemManager, colord, pulseaudio, rtkit)..."
systemctl disable --now ModemManager.service 2>/dev/null || true
systemctl stop colord.service 2>/dev/null || true
systemctl mask colord.service 2>/dev/null || true
systemctl stop rtkit-daemon.service 2>/dev/null || true
systemctl mask rtkit-daemon.service 2>/dev/null || true

# Disable PulseAudio autospawn for desktop user (wall display has no local audio)
if [ "$TARGET_USER" != "root" ] && id -u "$TARGET_USER" >/dev/null 2>&1; then
    mkdir -p "${TARGET_HOME}/.config/pulse"
    cat > "${TARGET_HOME}/.config/pulse/client.conf" << 'EOF'
autospawn = no
daemon-binary = /bin/true
EOF
    chown -R "${TARGET_USER}:${TARGET_USER}" "${TARGET_HOME}/.config/pulse"
    pkill -u "$TARGET_USER" pulseaudio 2>/dev/null || true
fi

# 3. Disable EOL Debian 10 daily CPU/HDD spike timers
echo "[3/7] Disabling daily EOL timers (apt-daily, apt-daily-upgrade, man-db)..."
systemctl disable --now apt-daily.timer apt-daily-upgrade.timer man-db.timer 2>/dev/null || true

# 4. Kernel, zram0 & LAN streaming tuning
echo "[4/7] Applying kernel, zram & LAN streaming tuning..."
cat > /etc/sysctl.d/99-vickyhome-optimize.conf << 'EOF'
# VickyHome optimization for 1 GB RAM + 512 MB zram0 + spinning HDD + LAN Cinema
vm.swappiness = 60
vm.vfs_cache_pressure = 120
vm.dirty_background_ratio = 5
vm.dirty_ratio = 15
vm.dirty_writeback_centisecs = 1500
net.core.rmem_max = 4194304
net.core.wmem_max = 4194304
net.ipv4.tcp_rmem = 4096 87380 4194304
net.ipv4.tcp_wmem = 4096 65536 4194304
net.ipv4.tcp_fastopen = 3
EOF
sysctl -p /etc/sysctl.d/99-vickyhome-optimize.conf >/dev/null

# 5. Clean APT cache & cap systemd-journald size
echo "[5/7] Cleaning APT cache (~171 MB) and capping journald to 25 MB..."
apt-get clean || true
mkdir -p /etc/systemd/journald.conf.d
cat > /etc/systemd/journald.conf.d/99-vickyhome-size.conf << 'EOF'
[Journal]
SystemMaxUse=25M
RuntimeMaxUse=15M
MaxRetentionSec=7day
EOF
systemctl restart systemd-journald || true
journalctl --vacuum-size=25M 2>/dev/null || true

# 6. Add logrotate cap for growing custom logs & trim current oversized ones
echo "[6/7] Adding logrotate cap & trimming oversized custom logs..."
cat > /etc/logrotate.d/vickyhome-custom << 'EOF'
/var/log/vickyhome-watchdog.log
/var/log/boot.log
{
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
for lf in /var/log/vickyhome-watchdog.log /var/log/boot.log; do
    if [ -f "${lf}" ]; then
        tail -n 200 "${lf}" > "${lf}.tmp" && cat "${lf}.tmp" > "${lf}" && rm -f "${lf}.tmp"
    fi
done

# 7. Safely add noatime to root mount in /etc/fstab (reduces spinning HDD writes)
echo "[7/7] Adding noatime to / in /etc/fstab (backup at /etc/fstab.bak_before_opt)..."
if [ ! -f /etc/fstab.bak_before_opt ]; then
    cp -p /etc/fstab /etc/fstab.bak_before_opt
fi
python3 - << 'PYEOF'
with open("/etc/fstab", "r", encoding="utf-8") as f:
    lines = f.readlines()

out = []
changed = False
for line in lines:
    s = line.strip()
    if s and not s.startswith("#"):
        parts = s.split()
        if len(parts) >= 4 and parts[1] == "/" and "noatime" not in parts[3].split(","):
            new_opts = parts[3] + ",noatime"
            line = line.replace(parts[3], new_opts, 1)
            changed = True
    out.append(line)

if changed:
    with open("/etc/fstab", "w", encoding="utf-8") as f:
        f.writelines(out)
    print("  fstab updated with noatime on /")
else:
    print("  fstab already has noatime on /")
PYEOF
mount -o remount,noatime / || true

sleep 2
echo ""
echo "--- AFTER ---"
free -m | head -n 3
df -h / | tail -n 1
echo ""
echo "--- CORE SERVICES CHECK ---"
for svc in AdGuardHome tailscaled vickyhome-telegram-bot vickyhome-auth-alert vickyhome-ai-healer.timer vickyhome-watchdog.timer; do
    printf "  %-28s %s\n" "${svc}" "$(systemctl is-active "${svc}" 2>/dev/null || echo inactive)"
done
echo ""
echo "--- TELEGRAM BOT RAM ---"
ps -o pid,rss,pmem,cmd -p "$(pgrep -f vickyhome-telegram-bot.py | head -n 1)" 2>/dev/null || true
echo ""
echo "Optimization complete! (Undo backups: /etc/fstab.bak_before_opt, /usr/local/bin/vickyhome-telegram-bot.py.bak_before_opt)"
