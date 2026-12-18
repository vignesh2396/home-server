#!/bin/bash
# migrate_to_new_machine.sh - Package (or restore) all local homeserver configs when moving to a new machine.
#
# Package on the OLD machine:
#   sudo bash scripts/migrate_to_new_machine.sh [--output DIR] [--with-adguard] [--user NAME]
#
# Restore on the NEW machine (after cloning the repo and running install.sh):
#   sudo bash scripts/migrate_to_new_machine.sh --restore /path/to/homeserver-migration-<stamp>.tar.gz
#
# The archive contains secrets (bot token, API keys, dashboard token) - it is created 0600.
# Nothing in it is ever committed to git.

set -euo pipefail

OUTPUT_DIR="/var/backups/homeserver_2026"
TARGET_USER="${SUDO_USER:-}"
WITH_ADGUARD=0
ENCRYPT=0
RESTORE_FILE=""
BACKUP_PASSPHRASE_FILE="${BACKUP_PASSPHRASE_FILE:-/etc/vickyhome-backup.key}"

usage() {
    cat <<'EOT'
Usage: sudo bash scripts/migrate_to_new_machine.sh [options]

Package mode (default, run on the old machine):
  --output DIR      Where to write the archive (default: /var/backups/homeserver_2026)
  --with-adguard    Also include /opt/AdGuardHome/AdGuardHome.yaml (DNS settings + filter lists)
  --user NAME       Desktop user owning the dashboard configs (default: $SUDO_USER)
  --encrypt         Encrypt the archive with gpg/AES256. Passphrase from
                    $VICKYHOME_BACKUP_PASSPHRASE or /etc/vickyhome-backup.key (0600).

Restore mode (run on the new machine after install.sh):
  --restore FILE    Extract a migration archive back into /etc and the user's home
                    (.tar.gz.gpg archives are decrypted automatically)

  -h, --help        Show this help

What is migrated: /etc/vickyhome-tgbot.conf, /etc/vickyhome-alerts.conf,
/etc/vickyhome-ai-healer.conf, /etc/vickyhome-technews.json, ~/dashboard_config.json,
~/dashboard_events.json, ~/.config/autostart/dashboard.desktop (and optionally AdGuard Home config).
Still manual on the new machine: AdGuard first-run/routing and `sudo tailscale up`.
EOT
}

while [ $# -gt 0 ]; do
    case "$1" in
        --output) OUTPUT_DIR="$2"; shift 2 ;;
        --user) TARGET_USER="$2"; shift 2 ;;
        --with-adguard) WITH_ADGUARD=1; shift ;;
        --encrypt) ENCRYPT=1; shift ;;
        --restore) RESTORE_FILE="$2"; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Unknown option: $1"; usage; exit 1 ;;
    esac
done

if [ "${EUID}" -ne 0 ]; then
    echo "Please run as root: sudo bash scripts/migrate_to_new_machine.sh $*"
    exit 1
fi

if [ -z "$TARGET_USER" ] || ! getent passwd "$TARGET_USER" >/dev/null 2>&1; then
    echo "Could not detect the desktop user. Pass it explicitly: --user <name>"
    exit 1
fi
TARGET_HOME="$(getent passwd "$TARGET_USER" | cut -d: -f6)"

STAMP="$(date '+%Y%m%d-%H%M%S')"

get_passphrase() {
    if [ -n "${VICKYHOME_BACKUP_PASSPHRASE:-}" ]; then
        printf '%s' "$VICKYHOME_BACKUP_PASSPHRASE"
    elif [ -r "$BACKUP_PASSPHRASE_FILE" ]; then
        cat "$BACKUP_PASSPHRASE_FILE"
    fi
}

# ---------------------------------------------------------------- restore mode
if [ -n "$RESTORE_FILE" ]; then
    [ -f "$RESTORE_FILE" ] || { echo "Archive not found: $RESTORE_FILE"; exit 1; }

    if [ -f "${RESTORE_FILE}.sha256" ]; then
        echo "Verifying archive checksum..."
        ( cd "$(dirname "$RESTORE_FILE")" && sha256sum -c "$(basename "$RESTORE_FILE").sha256" )
    else
        echo "Warning: no .sha256 file next to the archive, skipping integrity check."
    fi

    STAGE="$(mktemp -d)"
    trap 'rm -rf "$STAGE"' EXIT

    if [ "${RESTORE_FILE%.gpg}" != "$RESTORE_FILE" ]; then
        PASS="$(get_passphrase)"
        if [ -z "$PASS" ]; then
            echo "Encrypted archive needs a passphrase: set VICKYHOME_BACKUP_PASSPHRASE or create ${BACKUP_PASSPHRASE_FILE}"
            exit 1
        fi
        echo "Decrypting archive..."
        printf '%s' "$PASS" | gpg --batch --yes --passphrase-fd 0 -o "$STAGE/archive.tar.gz" -d "$RESTORE_FILE"
        RESTORE_PLAIN="$STAGE/archive.tar.gz"
    else
        RESTORE_PLAIN="$RESTORE_FILE"
    fi
    tar -xzf "$RESTORE_PLAIN" -C "$STAGE" --no-same-owner
    rm -f "$STAGE/archive.tar.gz"

    restore_file() {
        # restore_file <src> <dest> <mode> <owner>
        local src="$1" dest="$2" mode="$3" owner="$4"
        [ -f "$src" ] || return 0
        if [ -e "$dest" ]; then
            cp -a "$dest" "${dest}.bak.${STAMP}"
            echo "  backup: ${dest}.bak.${STAMP}"
        fi
        mkdir -p "$(dirname "$dest")"
        install -m "$mode" -o "${owner%%:*}" -g "${owner##*:}" "$src" "$dest"
        echo "  restored: $dest ($mode ${owner})"
    }

    if id -u vickybot >/dev/null 2>&1; then
        TGBOT_MODE=0400
        TGBOT_OWNER="vickybot:vickybot"
    else
        TGBOT_MODE=0600
        TGBOT_OWNER="${TARGET_USER}:${TARGET_USER}"
    fi

    echo "Restoring configs for user ${TARGET_USER} (${TARGET_HOME})..."
    restore_file "$STAGE/etc/vickyhome-tgbot.conf"    /etc/vickyhome-tgbot.conf    "$TGBOT_MODE" "$TGBOT_OWNER"
    restore_file "$STAGE/etc/vickyhome-alerts.conf"   /etc/vickyhome-alerts.conf   "0640" "root:root"
    restore_file "$STAGE/etc/vickyhome-ai-healer.conf" /etc/vickyhome-ai-healer.conf "0600" "root:root"
    restore_file "$STAGE/etc/vickyhome-technews.json" /etc/vickyhome-technews.json "0644" "root:root"

    for f in dashboard_config.json dashboard_events.json; do
        src="$(find "$STAGE/home" -name "$f" -type f 2>/dev/null | head -n 1)"
        restore_file "${src:-/nonexistent}" "${TARGET_HOME}/${f}" "0644" "${TARGET_USER}:${TARGET_USER}"
    done
    src="$(find "$STAGE/home" -path '*autostart/dashboard.desktop' -type f 2>/dev/null | head -n 1)"
    restore_file "${src:-/nonexistent}" "${TARGET_HOME}/.config/autostart/dashboard.desktop" "0644" "${TARGET_USER}:${TARGET_USER}"

    if [ -f "$STAGE/opt/AdGuardHome/AdGuardHome.yaml" ]; then
        if [ -d /opt/AdGuardHome ]; then
            restore_file "$STAGE/opt/AdGuardHome/AdGuardHome.yaml" /opt/AdGuardHome/AdGuardHome.yaml "0600" "root:root"
            echo "  AdGuard config restored - restart it: sudo systemctl restart AdGuardHome"
        else
            echo "  AdGuard Home not installed here - skipped AdGuardHome.yaml"
        fi
    fi

    echo ""
    echo "Restore complete. Next steps:"
    echo "  1. sudo systemctl restart vickyhome-telegram-bot vickyhome-auth-alert"
    echo "  2. sudo reboot"
    echo "  3. python3 tests/test_v30.py"
    echo "  4. Manual: AdGuard wizard/routing, sudo tailscale up"
    echo "  5. Rotate the bot token / API keys if the archive was ever shared."
    exit 0
fi

# --------------------------------------------------------------- package mode
mkdir -p "$OUTPUT_DIR"
chmod 0700 "$OUTPUT_DIR"
ARCHIVE="${OUTPUT_DIR}/homeserver-migration-${STAMP}.tar.gz"

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

add_file() {
    # add_file <absolute source> <relative path inside archive>
    local src="$1" rel="$2"
    if [ -e "$src" ]; then
        mkdir -p "$STAGE/$(dirname "$rel")"
        cp -a "$src" "$STAGE/$rel"
        echo "  + $src"
    else
        echo "  - skipped (not found): $src"
    fi
}

echo "Collecting configs..."
add_file "/etc/vickyhome-tgbot.conf"  "etc/vickyhome-tgbot.conf"
add_file "/etc/vickyhome-alerts.conf" "etc/vickyhome-alerts.conf"
add_file "/etc/vickyhome-ai-healer.conf" "etc/vickyhome-ai-healer.conf"
add_file "/etc/vickyhome-technews.json" "etc/vickyhome-technews.json"
add_file "${TARGET_HOME}/dashboard_config.json" "home/${TARGET_USER}/dashboard_config.json"
add_file "${TARGET_HOME}/dashboard_events.json" "home/${TARGET_USER}/dashboard_events.json"
add_file "${TARGET_HOME}/.config/autostart/dashboard.desktop" "home/${TARGET_USER}/.config/autostart/dashboard.desktop"
if [ "$WITH_ADGUARD" -eq 1 ]; then
    add_file "/opt/AdGuardHome/AdGuardHome.yaml" "opt/AdGuardHome/AdGuardHome.yaml"
fi

{
    echo "homeserver_2026 migration archive"
    echo "Created : $(date)"
    echo "Host    : $(hostname)"
    echo "User    : ${TARGET_USER} (${TARGET_HOME})"
    echo "AdGuard : $([ "$WITH_ADGUARD" -eq 1 ] && echo included || echo not included)"
} > "$STAGE/MANIFEST.txt"

cat > "$STAGE/RESTORE.txt" <<'EOT'
How to use this archive:

1. On the NEW machine, clone the repo and install everything first:
     git clone -b dev/lean-profile <repo-url> && cd home-server
     sudo bash install.sh

2. Restore these configs with the same script from the repo:
     sudo bash scripts/migrate_to_new_machine.sh --restore /path/to/this-archive.tar.gz

3. Restart the services and reboot, then verify:
     sudo systemctl restart vickyhome-telegram-bot vickyhome-auth-alert
     sudo reboot
     python3 tests/test_v30.py

4. Still manual on the new machine:
     - AdGuard Home first-run wizard / router DNS (unless you restored its config)
     - sudo tailscale up

This archive contains secrets. Rotate the bot token and API keys
if it was ever copied to an untrusted place.
EOT

umask 0077
tar -czf "$ARCHIVE" -C "$STAGE" .
chmod 0600 "$ARCHIVE"
FILES_COUNT="$(tar -tzf "$ARCHIVE" | grep -cv '/$')"

if [ "$ENCRYPT" -eq 1 ]; then
    PASS="$(get_passphrase)"
    if ! command -v gpg >/dev/null 2>&1; then
        echo "gpg not installed - keeping plaintext archive."
    elif [ -z "$PASS" ]; then
        echo "No passphrase (set VICKYHOME_BACKUP_PASSPHRASE or create ${BACKUP_PASSPHRASE_FILE}) - keeping plaintext archive."
    elif printf '%s' "$PASS" | gpg --batch --yes --symmetric --cipher-algo AES256 --passphrase-fd 0 -o "${ARCHIVE}.gpg" "$ARCHIVE" 2>/dev/null; then
        rm -f "$ARCHIVE"
        ARCHIVE="${ARCHIVE}.gpg"
        echo "Encrypted migration archive with gpg/AES256."
    else
        rm -f "${ARCHIVE}.gpg"
        echo "Encryption failed - keeping plaintext archive."
    fi
fi

( cd "$OUTPUT_DIR" && sha256sum "$(basename "$ARCHIVE")" > "${ARCHIVE}.sha256" )

echo ""
echo "Migration archive: ${ARCHIVE}"
echo "Checksum         : $(cut -d' ' -f1 "${ARCHIVE}.sha256")"
echo "Files            : ${FILES_COUNT}"
echo ""
echo "Copy the archive + .sha256 to the new machine, then:"
echo "  sudo bash scripts/migrate_to_new_machine.sh --restore /path/to/$(basename "$ARCHIVE")"
