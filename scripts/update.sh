#!/bin/bash
# update.sh (lean profile) - Safe, verified one-command updater & rollback helper for homeserver_2026
# Deploys only lean-profile components. Never overwrites user secrets
# (/etc/vickyhome-*.conf or ~/dashboard_config.json). Archived features (Cinema, FileBrowser,
# Copyparty, Samba, Cockpit, USB auto-mount) stay in the repo but are not touched.
#
# Usage: sudo bash scripts/update.sh [--no-pull | --verify | --rollback]
#   --verify   after deploying, run the test suite as the desktop user and roll back on failure
#              (used by the remote /update action; writes /var/lib/vickyhome-tgbot/update_status.json)
# Env overrides (systemd unit context): VICKYHOME_REPO, VICKYHOME_TARGET_USER

set -euo pipefail

if [ "${EUID}" -ne 0 ]; then
    echo "Please run as root: sudo bash scripts/update.sh [--no-pull | --verify | --rollback]"
    exit 1
fi

REPO_DIR="${VICKYHOME_REPO:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
TARGET_USER="${VICKYHOME_TARGET_USER:-${SUDO_USER:-vicky}}"
TARGET_HOME="$(eval echo "~${TARGET_USER}")"
MODE="${1:-update}"
STATE_DIR="/var/lib/vickyhome-tgbot"

write_status() {
    # write_status <ok 0|1> <message>
    local ok="$1" msg="$2" commit=""
    commit="$(git -C "$REPO_DIR" -c safe.directory="$REPO_DIR" rev-parse --short HEAD 2>/dev/null || echo "?")"
    [ -d "$STATE_DIR" ] || STATE_DIR="${TARGET_HOME}/.cache/vickyhome-tgbot"
    mkdir -p "$STATE_DIR" 2>/dev/null || return 0
    python3 - "$ok" "$msg" "$commit" "${STATE_DIR}/update_status.json" <<'PY' || true
import json, sys, time
ok, msg, commit, path = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
with open(path, "w", encoding="utf-8") as f:
    json.dump({"ts": time.time(), "ok": ok == "1", "message": msg, "commit": commit, "reported": False}, f)
PY
    chmod 0644 "${STATE_DIR}/update_status.json" 2>/dev/null || true
}

do_rollback() {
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
        vickyhome_camera.py \
        vickyhome_objects.py \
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
}

if [ "$MODE" = "--rollback" ]; then
    do_rollback
    write_status 0 "Manual rollback executed"
    exit 0
fi

echo "============================================================"
echo "  homeserver_2026 Safe Updater (lean profile)"
echo "  Repo: ${REPO_DIR} | User: ${TARGET_USER}"
echo "============================================================"

# Keep the remote-ops wrapper pointed at this repo/user
if [ -d /etc ]; then
    printf 'REPO_DIR=%s\nTARGET_USER=%s\n' "$REPO_DIR" "$TARGET_USER" > /etc/vickyhome-remote.conf
    chmod 0644 /etc/vickyhome-remote.conf
fi

if [ "$MODE" != "--no-pull" ] && [ -d "${REPO_DIR}/.git" ]; then
    echo "[1/5] Pulling latest changes from Git..."
    # Pull as the desktop user so .git stays theirs - a root-owned FETCH_HEAD
    # breaks their own `git pull` later ("Permission denied").
    if ! sudo -u "$TARGET_USER" git -C "$REPO_DIR" pull --ff-only; then
        echo "  ! git pull as ${TARGET_USER} failed."
        echo "    Permission problem? Fix ownership once:"
        echo "      sudo chown -R ${TARGET_USER}:${TARGET_USER} ${REPO_DIR}"
        echo "    Local changes? Commit or stash them, then retry."
        write_status 0 "Update failed - git pull failed (ownership or local changes)"
        exit 1
    fi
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
    "${REPO_DIR}/telegram-bot/vickyhome_camera.py" \
    "${REPO_DIR}/telegram-bot/vickyhome_objects.py" \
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
for bin in vickyhome-telegram-bot.py vickyhome_news.py vickyhome_camera.py vickyhome_objects.py vickyhome-auth-alert.py vickyhome-ai-healer.py health_watchdog.sh backup_configs.sh; do
    [ -f "/usr/local/bin/${bin}" ] && cp -p "/usr/local/bin/${bin}" "/usr/local/bin/${bin}.bak"
done

echo "[4/5] Deploying updated scripts (user configs & secrets untouched)..."
install -m 0755 "${REPO_DIR}/dashboard/newdash25.py" "${TARGET_HOME}/newdash25.py"
for mod in "${REPO_DIR}"/dashboard/vickyhome_*.py; do
    [ -f "$mod" ] && install -m 0755 "$mod" "${TARGET_HOME}/$(basename "$mod")"
done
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
chown "${TARGET_USER}:${TARGET_USER}" "${TARGET_HOME}"/vickyhome_*.py "${TARGET_HOME}/newdash25.py" "${TARGET_HOME}/start_dashboard.sh"

install -m 0755 "${REPO_DIR}/telegram-bot/vickyhome-telegram-bot.py" /usr/local/bin/vickyhome-telegram-bot.py
# Every sibling module (glob) - a newly added module can never be forgotten:
for mod in "${REPO_DIR}"/telegram-bot/vickyhome_*.py; do
    [ -f "$mod" ] && install -m 0755 "$mod" "/usr/local/bin/$(basename "$mod")"
done
install -m 0755 "${REPO_DIR}/telegram-bot/vickyhome-auth-alert.py" /usr/local/bin/vickyhome-auth-alert.py
install -m 0755 "${REPO_DIR}/scripts/vickyhome-ai-healer.py" /usr/local/bin/vickyhome-ai-healer.py
install -m 0755 "${REPO_DIR}/scripts/health_watchdog.sh" /usr/local/bin/health_watchdog.sh
install -m 0755 "${REPO_DIR}/scripts/backup_configs.sh" /usr/local/bin/backup_configs.sh
install -m 0755 "${REPO_DIR}/scripts/disk_optimize.sh" /usr/local/bin/disk_optimize.sh
if [ -f "${REPO_DIR}/scripts/vickyhome-remote-update.sh" ]; then
    install -m 0755 "${REPO_DIR}/scripts/vickyhome-remote-update.sh" /usr/local/bin/vickyhome-remote-update.sh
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
    vickyhome-trending.timer \
    vickyhome-watchdog.service \
    vickyhome-watchdog.timer \
    vickyhome-backup.service \
    vickyhome-backup.timer \
    vickyhome-ai-healer.service \
    vickyhome-ai-healer.timer \
    vickyhome-update.service \
    vickyhome-cleanup.service \
    vickyhome-reboot.service \
    vickyhome-ops.service \
    vickyhome-ops.path; do
    install -m 0644 "${REPO_DIR}/systemd/${unit}" "/etc/systemd/system/${unit}"
done
if [ ! -f /etc/vickyhome-technews.json ] && [ -f "${REPO_DIR}/config/vickyhome-technews.json.example" ]; then
    install -m 0644 "${REPO_DIR}/config/vickyhome-technews.json.example" /etc/vickyhome-technews.json
fi
install -m 0644 "${REPO_DIR}/udev/99-usb-webcam-power.rules" /etc/udev/rules.d/99-usb-webcam-power.rules
udevadm control --reload-rules 2>/dev/null || true
install -m 0755 "${REPO_DIR}/scripts/vickyhome-ops-dispatch.sh" /usr/local/bin/vickyhome-ops-dispatch.sh
rm -f /etc/sudoers.d/vickyhome-bot
systemctl daemon-reload
systemctl enable --now vickyhome-ops.path 2>/dev/null || true

echo "[5/5] Restarting updated background services..."
systemctl try-restart vickyhome-telegram-bot.service vickyhome-auth-alert.service || true

if [ "$MODE" = "--verify" ]; then
    # Smoke check of the DEPLOYED files (the suite below runs from the repo and
    # would not notice a module missing in /usr/local/bin). Glob so every
    # importable vickyhome_* module is checked, including future ones.
    echo "[verify] Checking deployed bot modules..."
    cat > /tmp/vickyhome_import_check.py <<'PYEOF'
import glob, importlib, os, sys
sys.path.insert(0, "/usr/local/bin")
mods = sorted(
    os.path.splitext(os.path.basename(p))[0]
    for p in glob.glob("/usr/local/bin/vickyhome_*.py")
)
mods = [m for m in mods if m.replace("_", "a").isalnum()]
for m in mods:
    importlib.import_module(m)
print("deployed modules OK:", ", ".join(mods))
PYEOF
    if ! sudo -u "$TARGET_USER" python3 /tmp/vickyhome_import_check.py 2>/tmp/vickyhome_import.log; then
        cat /tmp/vickyhome_import.log 2>/dev/null || true
        echo "[verify] Deployed modules are broken - rolling back."
        do_rollback
        write_status 0 "Update FAILED - deployed modules could not be imported, rolled back"
        rm -f /tmp/vickyhome_import.log /tmp/vickyhome_import_check.py
        exit 1
    fi
    tail -n 1 /tmp/vickyhome_import.log 2>/dev/null || true
    rm -f /tmp/vickyhome_import.log

    echo "[verify] Running the test suite as ${TARGET_USER}..."
    # shellcheck disable=SC2024 # root owns the log on purpose; only the test runs as the user
    if sudo -u "$TARGET_USER" python3 "${REPO_DIR}/tests/test_v30.py" > /tmp/vickyhome_verify.log 2>&1; then
        tail -n 3 /tmp/vickyhome_verify.log || true
        write_status 1 "Update OK - $(git -C "$REPO_DIR" -c safe.directory="$REPO_DIR" rev-parse --short HEAD 2>/dev/null) deployed, tests passed"
        echo "[verify] Tests passed."
    else
        tail -n 12 /tmp/vickyhome_verify.log || true
        echo "[verify] Tests FAILED - rolling back."
        do_rollback
        write_status 0 "Update FAILED - tests failed, rolled back to the previous version"
        exit 1
    fi
    rm -f /tmp/vickyhome_verify.log
fi

echo ""
echo "Update complete! Restart the wall dashboard when ready (or press Esc and run ~/start_dashboard.sh &)."
echo "If anything misbehaves, run: sudo bash ${REPO_DIR}/scripts/update.sh --rollback"
