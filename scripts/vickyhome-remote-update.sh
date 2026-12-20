#!/bin/bash
# Runs the repo updater (verify + auto-rollback) from the remote-ops systemd unit.
# Configured by /etc/vickyhome-remote.conf (written by install.sh / update.sh):
#   REPO_DIR=/home/<user>/home-server
#   TARGET_USER=<user>
set -u

CONF="/etc/vickyhome-remote.conf"
if [ -r "$CONF" ]; then
    # shellcheck disable=SC1090
    . "$CONF"
fi

export VICKYHOME_REPO="${REPO_DIR:-}"
export VICKYHOME_TARGET_USER="${TARGET_USER:-}"

exec bash "${REPO_DIR:?REPO_DIR missing in $CONF}/scripts/update.sh" --verify
