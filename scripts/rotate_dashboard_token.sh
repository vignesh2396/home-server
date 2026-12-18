#!/bin/bash
# rotate_dashboard_token.sh - Generate a new Phone Remote/API token and update both configs.
#
# Usage: sudo bash scripts/rotate_dashboard_token.sh
#
# Updates ~/dashboard_config.json (phone_control.token) and /etc/vickyhome-tgbot.conf
# (DASH_TOKEN), then restarts the Telegram bot (and the dashboard service if it runs
# headless). The new token is printed once - save it for the Phone Remote URL.

set -euo pipefail

if [ "${EUID}" -ne 0 ]; then
    echo "Please run as root: sudo bash scripts/rotate_dashboard_token.sh"
    exit 1
fi

TARGET_USER="${SUDO_USER:-vicky}"
TARGET_HOME="$(eval echo "~${TARGET_USER}")"
DASH_CFG="${TARGET_HOME}/dashboard_config.json"
BOT_CFG="/etc/vickyhome-tgbot.conf"

NEW_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"

if [ -f "$DASH_CFG" ]; then
    python3 - "$DASH_CFG" "$NEW_TOKEN" <<'PY'
import json, sys
path, token = sys.argv[1], sys.argv[2]
with open(path, encoding="utf-8") as f:
    cfg = json.load(f)
cfg.setdefault("phone_control", {})["token"] = token
with open(path, "w", encoding="utf-8") as f:
    json.dump(cfg, f, indent=2, ensure_ascii=False)
PY
    chown "${TARGET_USER}:${TARGET_USER}" "$DASH_CFG"
    echo "Updated ${DASH_CFG}"
else
    echo "Warning: ${DASH_CFG} not found - dashboard token not changed."
fi

if [ -f "$BOT_CFG" ]; then
    # Rewrite in place (same inode) so ownership/mode (vickybot, 0400) survive.
    python3 - "$BOT_CFG" "$NEW_TOKEN" <<'PY'
import sys
path, token = sys.argv[1], sys.argv[2]
with open(path, encoding="utf-8") as f:
    lines = f.read().splitlines()
found = False
out = []
for line in lines:
    if line.strip().startswith("DASH_TOKEN="):
        out.append(f"DASH_TOKEN={token}")
        found = True
    else:
        out.append(line)
if not found:
    out.append(f"DASH_TOKEN={token}")
with open(path, "w", encoding="utf-8") as f:
    f.write("\n".join(out) + "\n")
PY
    echo "Updated ${BOT_CFG} (DASH_TOKEN)"
else
    echo "Warning: ${BOT_CFG} not found - bot token not changed."
fi

systemctl try-restart vickyhome-telegram-bot.service 2>/dev/null || true
if systemctl is-active --quiet vickyhome-dash.service 2>/dev/null; then
    systemctl try-restart vickyhome-dash.service
    echo "Dashboard service restarted."
else
    echo "Dashboard is not running as a service - restart the window instance to apply."
fi

echo ""
echo "New Phone Remote URL: http://<server-ip>:8765/?token=${NEW_TOKEN}"
