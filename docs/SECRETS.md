# Secrets & Credentials - where they live and how to rotate them

Nothing sensitive is ever committed (`.gitignore` blocks `*.conf`, `dashboard_config.json`).
This page is the rotation checklist.

| Secret | Stored in | How to rotate |
| :--- | :--- | :--- |
| **Telegram bot token** | `/etc/vickyhome-tgbot.conf` (and `vickyhome-alerts.conf`) | BotFather `/revoke` -> paste the new token -> `sudo systemctl restart vickyhome-telegram-bot vickyhome-auth-alert` |
| **Gemini API key** | `/etc/vickyhome-tgbot.conf` + `/etc/vickyhome-ai-healer.conf` | new key at aistudio.google.com -> update both files -> restart the bot and the healer timer |
| **Dashboard / PWA token** | `~/dashboard_config.json` + `/etc/vickyhome-tgbot.conf` | `sudo bash scripts/rotate_dashboard_token.sh` (updates both, restarts services) |
| **AdGuard admin password** | `~/dashboard_config.json` (`adguard.password`) + AdGuard UI | change in the AdGuard UI, then update the dashboard config |
| **Backup passphrase** | `/etc/vickyhome-backup.key` (0600) or `$VICKYHOME_BACKUP_PASSPHRASE` | create a new key file - old `.gpg` archives still need the OLD passphrase to restore |
| **Copyparty account** (archived) | `/etc/default/copyparty` (`CP_ACCT`) | edit and `sudo systemctl restart copyparty` |
| **Samba passwords** (archived) | Samba database | `sudo smbpasswd -a <user>` |
| **Tailscale account** | Tailscale daemon state | `sudo tailscale logout` then `sudo tailscale up` |
| **SSH keys** | `~/.ssh/` | standard `ssh-keygen` rotation |

## Rules

1. **Revoke first, then update** - if a token leaks, revoke it at the provider before touching configs.
2. Rotate anything that was pasted into a chat, terminal transcript or shared document.
3. `scripts/backup_configs.sh --encrypt` and `scripts/migrate_to_new_machine.sh --encrypt` produce
   gpg-encrypted archives - prefer that whenever the archive leaves the machine.
4. Keep archives `0600`; never upload them to cloud storage unencrypted.
5. The AI healer reuses the bot's Telegram alert config automatically - rotating the bot token covers it.
