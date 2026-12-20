#!/bin/bash
# backup_configs.sh (lean) - Private (0600) config backup with 7-archive retention
#
# Usage: sudo bash scripts/backup_configs.sh [--encrypt] [desktop-user]
#
# --encrypt  Also encrypt the archive with gpg (AES256). The passphrase is read from
#            $VICKYHOME_BACKUP_PASSPHRASE or /etc/vickyhome-backup.key (0600), and the
#            plaintext archive is deleted afterwards. Without a passphrase the archive
#            stays plaintext (mode 0600).

set -euo pipefail

if [ "${EUID}" -ne 0 ]; then
    echo "Please run as root: sudo bash scripts/backup_configs.sh [--encrypt] [desktop-user]"
    exit 1
fi

# auto = encrypt whenever a passphrase source exists (recommended)
ENCRYPT=auto
POS_USER=""
for arg in "$@"; do
    case "$arg" in
        --encrypt) ENCRYPT=1 ;;
        --no-encrypt) ENCRYPT=0 ;;
        *) POS_USER="$arg" ;;
    esac
done

TARGET_USER="${POS_USER:-${SUDO_USER:-}}"
if [ -z "$TARGET_USER" ]; then
    # Run from systemd (no SUDO_USER): use the first regular login user.
    TARGET_USER="$(awk -F: '$3 >= 1000 && $3 < 65534 {print $1; exit}' /etc/passwd)"
fi
TARGET_USER="${TARGET_USER:-vicky}"
TARGET_HOME="$(eval echo "~${TARGET_USER}")"
BACKUP_DIR="/var/backups/homeserver_2026"
KEEP_COUNT=7
STAMP="$(date '+%Y%m%d-%H%M%S')"
ARCHIVE="${BACKUP_DIR}/homeserver-configs-${STAMP}.tar.gz"
BACKUP_PASSPHRASE_FILE="${BACKUP_PASSPHRASE_FILE:-/etc/vickyhome-backup.key}"

encrypt_archive() {
    # Encrypt in place; returns 0 when the archive is encrypted, 1 when kept plaintext.
    local src="$1" pass=""
    if ! command -v gpg >/dev/null 2>&1; then
        echo "gpg not installed - keeping plaintext archive."
        return 1
    fi
    if [ -n "${VICKYHOME_BACKUP_PASSPHRASE:-}" ]; then
        pass="$VICKYHOME_BACKUP_PASSPHRASE"
    elif [ -r "$BACKUP_PASSPHRASE_FILE" ]; then
        pass="$(cat "$BACKUP_PASSPHRASE_FILE")"
    else
        echo "No passphrase (set VICKYHOME_BACKUP_PASSPHRASE or create ${BACKUP_PASSPHRASE_FILE} 0600) - keeping plaintext archive."
        return 1
    fi
    if printf '%s' "$pass" | gpg --batch --yes --symmetric --cipher-algo AES256 --passphrase-fd 0 -o "${src}.gpg" "$src" 2>/dev/null; then
        rm -f "$src"
        echo "Encrypted backup: ${src}.gpg"
        return 0
    fi
    rm -f "${src}.gpg"
    echo "Encryption failed - keeping plaintext archive."
    return 1
}

mkdir -p "$BACKUP_DIR"
chmod 0700 "$BACKUP_DIR"

# Lean profile configs only (archived features stay in repo but are not backed up/deployed).
CANDIDATES=(
    "${TARGET_HOME}/dashboard_config.json"
    "${TARGET_HOME}/dashboard_events.json"
    "${TARGET_HOME}/.config/autostart/dashboard.desktop"
    "/etc/vickyhome-tgbot.conf"
    "/etc/vickyhome-alerts.conf"
    "/etc/vickyhome-ai-healer.conf"
    "/etc/vickyhome-technews.json"
    "/etc/udev/rules.d/99-usb-webcam-power.rules"
)

EXISTING=()
for p in "${CANDIDATES[@]}"; do
    if [ -e "$p" ]; then
        EXISTING+=("$p")
    fi
done

if [ "${#EXISTING[@]}" -eq 0 ]; then
    echo "No homeserver config files found to back up."
    exit 0
fi

umask 0077
tar -czf "$ARCHIVE" "${EXISTING[@]}" 2>/dev/null
chmod 0600 "$ARCHIVE"
echo "Created config backup: ${ARCHIVE} (${#EXISTING[@]} files)"

HAS_PASSPHRASE=0
if [ -n "${VICKYHOME_BACKUP_PASSPHRASE:-}" ] || [ -r "$BACKUP_PASSPHRASE_FILE" ]; then
    HAS_PASSPHRASE=1
fi
if [ "$ENCRYPT" = "1" ] || { [ "$ENCRYPT" = "auto" ] && [ "$HAS_PASSPHRASE" -eq 1 ]; }; then
    encrypt_archive "$ARCHIVE" || true
elif [ "$ENCRYPT" = "auto" ]; then
    echo "Tip: create ${BACKUP_PASSPHRASE_FILE} (0600) or set VICKYHOME_BACKUP_PASSPHRASE to encrypt archives automatically."
fi

# Retain only the newest KEEP_COUNT archives (plaintext or encrypted)
mapfile -t OLD_ARCHIVES < <(ls -1t "${BACKUP_DIR}"/homeserver-configs-*.tar.gz* 2>/dev/null | tail -n +"$((KEEP_COUNT + 1))")
for old in "${OLD_ARCHIVES[@]}"; do
    rm -f "$old"
done
