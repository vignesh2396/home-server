#!/bin/bash
# Root dispatcher for remote ops requests written by the (sandboxed) bot.
# The bot can only request actions from this allowlist - never arbitrary commands.
# Triggered by vickyhome-ops.path when /var/lib/vickyhome-tgbot/ops_request.json appears.
set -u

REQ="/var/lib/vickyhome-tgbot/ops_request.json"
[ -f "$REQ" ] || exit 0

ACTION="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("action",""))' "$REQ" 2>/dev/null || true)"
TS="$(python3 -c 'import json,sys; print(int(json.load(open(sys.argv[1])).get("ts",0)))' "$REQ" 2>/dev/null || echo 0)"
rm -f "$REQ"   # single use - no replay

NOW="$(date +%s)"
AGE=$((NOW - TS))
if [ -z "$ACTION" ] || [ "$AGE" -gt 120 ] || [ "$AGE" -lt -60 ]; then
    echo "rejected stale/invalid ops request (action='${ACTION}' age=${AGE}s)" >&2
    exit 1
fi

case "$ACTION" in
    update)      exec systemctl start vickyhome-update.service ;;
    backup)      exec systemctl start vickyhome-backup.service ;;
    cleanup)     exec systemctl start vickyhome-cleanup.service ;;
    reboot)      exec systemctl start vickyhome-reboot.service ;;
    restart_bot) exec systemctl restart vickyhome-telegram-bot.service ;;
    *) echo "rejected unknown ops action: ${ACTION}" >&2; exit 1 ;;
esac
