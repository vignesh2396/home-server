# All-in-One Low-RAM Home Server Suite (`homeserver_2026`) - Lean Profile

Turn an old laptop into a complete self-hosted home server: a fullscreen **wall dashboard**, a hardened **Telegram ops bot**, an on-demand **USB security camera**, and an **AI auto-healer** - all designed to run comfortably on ~1 GB RAM with plain Python and systemd.

This repository ships the **lean profile** by default: only the core features are installed and enabled out of the box. Everything else stays in the repository as **archived** code (see [Archived Features](#archived-features)) and can be re-enabled manually later.

---

## Table of Contents

1. [What the Lean Profile Includes](#1-what-the-lean-profile-includes)
2. [Archived Features](#2-archived-features)
3. [Requirements](#3-requirements)
4. [Install on a Real Server (Step by Step)](#4-install-on-a-real-server-step-by-step)
5. [Daily Use](#5-daily-use)
6. [Try It on WSL2 (Windows) - Optional Testbed](#6-try-it-on-wsl2-windows---optional-testbed)
7. [Maintenance & Ops](#7-maintenance--ops)
8. [Troubleshooting](#8-troubleshooting)
9. [Services & Ports](#9-services--ports)
10. [Repository Layout](#10-repository-layout)
11. [Security & Safety Notes](#11-security--safety-notes)

---

## 1. What the Lean Profile Includes

### Network & Remote Access
| Feature | What it does |
| :--- | :--- |
| **AdGuard Home** | Network-wide DNS ad/tracker blocker for every device on your Wi-Fi (UI on `:8081`, setup on `:3000`) |
| **Tailscale VPN** | Secure access to your server from anywhere, no router port-forwarding |
| **UFW Firewall** | Locked down to only the ports the suite needs |

### Wall Dashboard (X11 fullscreen, 3 slides)
| Slide | What it shows |
| :---: | :--- |
| **1. Main** | Clock, live weather + icon, unified upcoming list (events · festivals · reminders), thought of the day, online photo, news ticker |
| **2. Sky Dome & ISS** | All-sky dome with live ISS position, next visible pass, ISRO launch info |
| **3. Flight Radar** | Overhead radar around home (5/10/25/50/100 km, `[+/-]` zoom); auto-pops up when a plane is nearby; `[M]` toggles the route map |

Plus: **news ticker**, **themes & night mode**, **festival celebration engine** (fireworks, snow, diya sparks...), **Phone Remote PWA** (`:8765`) and the **dashboard control API**.

**Web Push notifications (optional)** - the Phone Remote can receive real push notifications (e.g. security alerts) as an installed PWA. It needs HTTPS: set `phone_control.https_port`, `certfile` and `keyfile` in `dashboard_config.json` (any trusted certificate - e.g. Tailscale HTTPS when your tailnet supports it, or a self-signed cert trusted on the phone), then open the remote over `https://` and tap **Enable Push**. No extra Python packages: the Web Push encryption is implemented with `cryptography` in `dashboard/vickyhome_push.py`.

**Offline control panel (Linux desktop)** - `panel/security_panel.py` (installed as `~/security_panel.py`, autostarts with XFCE) controls the security camera with **no internet**: Security ON/OFF, Motion/Continuous recording, Telegram notify ON/OFF, Snap test (shows the photo), Open archive folder - plus status badges (bot, camera, stream age, mode, notify, disk). It talks to the bot's localhost API on `127.0.0.1:8766` (token = your dashboard token, read automatically from `dashboard_config.json`). Alerts that can't be delivered while offline are queued and arrive as one summary message when Telegram is reachable again.

**Security slide (opt-in)** - add `"security"` to `pages_enabled` for an extra slide with camera status, totals, recent events and the last alert snapshot (saved by the bot).

**Thought for the Day (Main slide)** - a categorized local quote bank (motivation, discipline, learning, technology, life, and Tamil Thirukkural with English meaning). One thought per day, deterministic per date, and nothing repeats until the whole pool has cycled. Pick categories in `dashboard_config.json` with `"thought_categories": [...]`; Tamil kurals automatically fall back to their English meaning when no Tamil font is installed (`fonts-lohit-taml` is installed by the installer).

### Telegram Bot & Security
| Feature | What it does |
| :--- | :--- |
| **Owner-only hardened bot** | Strict private-chat guard; runs sandboxed as unprivileged user |
| **Interactive button panels** | `/menu` inline keyboard for dashboard + webcam controls |
| **Dashboard commands** | Play/pause, slides, theme, celebration, banner, brightness, timer, night clock |
| **USB security camera** | Motion + person detection with JPEG alerts and MP4 clips (or 24/7 CCTV segments with `SECURITY_RECORD_MODE=continuous`); every capture is archived locally (`/srv/vickyhome/security_media/continuous|motion`) and the oldest files are auto-deleted when the disk reaches 80%; `/security_notify on|off` mutes Telegram while recording continues |
| **Quick snapshots** | `/snap` live photo, `/snapshot` security-overlay photo |
| **Server diagnostics** | `/health`, `/status`, `/temp`, `/ram`, `/disk`, `/top`, `/services`, `/adguard` |
| **AI assistant** | `/ai <question>` (Gemini) with short chat memory |
| **Daily briefing & flight recap** | 07:30 briefing, 21:00 flight recap (systemd timers) |
| **Tech/AI/OSS news digest** | Hourly RSS digest (deduplicated, quiet 22:00-07:00); feeds in `/etc/vickyhome-technews.json` |
| **Weekly GitHub Trending digest** | Sunday 09:00 message with the week's top repositories (`/trending` on demand) |
| **Background flight/space alerts** | Notifies when aircraft are overhead or ISS passes are near |
| **AI auto-healer** | Every 5 min: diagnoses RAM/CPU/disk/service issues and applies safe allowlisted fixes |
| **SSH/sudo intrusion alerts** | Instant Telegram alert on logins, brute force and sudo use |

### Ops
Installer (`install.sh`), health watchdog timer, config backups, safe updater with rollback, disk & server optimizers, X11 desktop autostart, USB webcam udev fix, automated test suite, docs.

---

## 2. Archived Features

These are **kept in the repository** but are **not installed or enabled** by `install.sh` in the lean profile (the default). They are also hidden from the bot menus, dashboard slides and remote UI.

> To re-enable them on a machine, run the installer again with `sudo bash install.sh --profile full` - it offers each archived component individually. The Telegram bot UI stays lean in both profiles.

| Archived feature | Where the code lives |
| :--- | :--- |
| **FileBrowser** web file manager (`:8080`) | `systemd/filebrowser.service` |
| **Copyparty** drag-and-drop uploader (`:3923`) | `systemd/copyparty.service`, `config/copyparty.env.example` |
| **Samba** LAN share (SMB + recycle bin) | `config/smb.conf.example` |
| **Cockpit** admin HUD (`:9090`) | installed via apt only when chosen manually |
| **USB auto-mount** | `scripts/auto_usb_mount.sh`, `udev/99-auto-usb-mount.rules` |
| **Server Photos slide** (photo frame) | `dashboard/newdash25.py` (page 6 code) |
| **Money & Quotes slide** (currency/day/astronomy) | `dashboard/newdash25.py` (page 3 code) |
| **Night clock-only screen, proactive alerts, shortcut hints, banners overlay, IoT integrations** | inside the dashboard/bot code |
| **Projector Cinema** (`:8096`, web UI, phone remote, 4K clarity engine) and its `/cinema` bot commands | `cinema/vickyhome-cinema.py`, `systemd/vickyhome-cinema.service`, `config/vickyhome-cinema.conf.example` |

The bot still answers `/cinema` with a short notice that cinema is archived, so nothing silently breaks.

---

## 3. Requirements

- An old **Debian / Ubuntu / Xubuntu** laptop (or Raspberry Pi OS), 64-bit recommended.
- ~1 GB RAM is enough. The dashboard needs an **X11 desktop session** (any lightweight desktop).
- Internet connection during install.
- Optional (but recommended): a USB webcam, a Telegram bot token, a Gemini API key, a Tailscale account, and AdGuard Home as your DNS.

---

## 4. Install on a Real Server (Step by Step)

> ⚠️ Do **not** run the installer inside WSL unless you pass `--allow-wsl` (see [section 6](#6-try-it-on-wsl2-windows---optional-testbed)). It detects WSL and stops with a clear message.

**Step 1 - Clone the repo**

```bash
git clone https://github.com/techtrainer20/Homeserver_2026.git homeserver_2026
cd homeserver_2026
```

**Step 2 - Run the installer**

```bash
sudo bash install.sh          # interactive: asks yes/no for each of the 8 steps
# or install everything without questions:
sudo bash install.sh --all
# or also re-enable the archived components (FileBrowser, Copyparty, Samba,
# Cockpit, USB auto-mount, Projector Cinema, Server Photos slide):
sudo bash install.sh --profile full
```

The 8 installer steps are:

1. Base system & Python packages (tk, PIL, OpenCV, ffmpeg, fswebcam, v4l-utils...)
2. AdGuard Home
3. Tailscale
4. Wall dashboard (3 slides) + X11 autostart entry
5. Telegram bot + security camera + SSH/sudo alerts + webcam udev fix
6. AI auto-healer
7. Health watchdog + config backup
8. UFW firewall rules (`22`, `53/tcp+udp`, `3000`, `8081`, `8765`, Tailscale interface)

**Step 3 - Finish the AdGuard Home wizard**

1. Open `http://<server-ip>:3000` in your browser.
2. Set the **Admin Web Interface** port to `8081` and the **DNS Server** port to `53`.
3. (Optional, network-wide ad blocking) point your router's DNS to `<server-ip>`.

**Step 4 - Link Tailscale**

```bash
sudo tailscale up
```

Sign in on the server and on your phone.

**Step 5 - Configure the dashboard**

Edit `~/dashboard_config.json` (created from the example):

- `location_name`, `latitude`, `longitude`
- `phone_control.token` - a long random secret for the Phone Remote / API
- `adguard` username/password (optional)

**Step 6 - Configure the Telegram bot**

```bash
sudo nano /etc/vickyhome-tgbot.conf
```

Fill in:

- `TELEGRAM_BOT_TOKEN` (from `@BotFather`)
- `TELEGRAM_CHAT_ID` (your numeric ID, get it from `@userinfobot`)
- `DASH_URL=http://127.0.0.1:8765` and `DASH_TOKEN` (same token as step 5)
- optional `GEMINI_API_KEY` for the AI assistant
- optional `SNAP_DEVICE` / `SECURITY_DEVICE` if you want to force a specific `/dev/video*` (normally leave empty - the bot auto-detects: external USB webcam first, built-in as fallback)

**Step 7 - Configure alerts and the AI healer** (optional)

```bash
sudo nano /etc/vickyhome-alerts.conf    # SSH/sudo alert options
sudo nano /etc/vickyhome-ai-healer.conf # GEMINI_API_KEY, AUTO_HEAL=1
```

**Step 8 - Start the services**

```bash
sudo systemctl start vickyhome-telegram-bot vickyhome-auth-alert
sudo systemctl start vickyhome-briefing.timer vickyhome-flight-recap.timer
sudo reboot    # the dashboard autostarts with your desktop session
```

**Step 9 - Verify**

```bash
python3 tests/test_v30.py        # 42 automated tests (+6 in test_relay_client.py)
systemctl status vickyhome-telegram-bot vickyhome-watchdog.timer vickyhome-ai-healer.timer
```

Send `/help` to your bot in Telegram - if it answers, everything is wired up.

---

## 5. Daily Use

### Wall display keyboard shortcuts

| Key | Action |
| :--- | :--- |
| `←` / `→` or `1-3` | Previous / next / jump to slide |
| `Space` | Pause/resume auto-rotation |
| `S` | Jump to Sky Dome (on it: `1-3` picks ISS passes) |
| `M` | Flight Radar / route map |
| `+` / `-` | Radar zoom in / out (5-100 km range, also `/radar` in Telegram) |
| `T` | Cycle theme (Day / Evening / Night / OLED) |
| `E` | Preview celebration themes |
| `D` | Night Clock screen (any key wakes) |
| `F` | Toggle 12h/24h clock |
| `B` | Night dim |
| `R` | Reload config & events |
| `H` | Show key hints |
| `Esc` | Quit |

### Phone Remote

Open `http://<server-ip>:8765/?token=<your-token>` from any phone on the LAN (or via Tailscale). Tabs: **Control** (live wall preview thumbnail, slide switcher, play/pause, celebration themes), **Events**, **Alerts**, **Settings**.

### Telegram commands (send `/help` for the live list)

```
Dashboard:  /menu  /dash  /play  /pause  /slide  /theme  /celebrate  /banner
            /brightness  /timer  /night  /heal
Security:   /security_on  /security_off  /security_status  /snapshot  /snap
System/AI:  /health  /status  /temp  /ram  /top  /disk  /services  /adguard
            /technews [on|off|feeds]  /trending  /ai  /clear  /flights  /recap  /sky  /briefing  /help
```

---

## 6. Try It on WSL2 (Windows) - Optional Testbed

You can run the whole suite inside **WSL2 Ubuntu** to try it before deploying to the laptop. This is a testbed only: AdGuard DNS, UFW enforcement, auth.log alerts and real webcam hardware behave differently than on a real host.

**Setup notes**

- Enable systemd in WSL: add `systemd=true` under `[boot]` in `/etc/wsl.conf`, then `wsl --shutdown`.
- Install the same apt packages as `install.sh` (tk, PIL, OpenCV, numpy, ffmpeg, fswebcam, v4l-utils, xvfb, imagemagick, x11-utils...).
- The installer refuses to run in WSL by default; for a disposable testbed you may use:

```bash
sudo bash install.sh --allow-wsl
```

- Keep the distro alive while testing (WSL stops idle distros after a few seconds, killing the dashboard). From Windows:

```powershell
wsl -d Ubuntu-24.04 -- sleep infinity
```

### 6a. See the wall dashboard from Windows

WSL runs the dashboard headless (on a virtual Xvfb display), so you can't see it directly on Windows 10 (no WSLg). Two options:

#### Option A - Live view in your browser (no installs)

Inside WSL, capture the virtual screen every few seconds into a folder you can read from Windows:

```bash
while true; do
  sudo -u $USER env DISPLAY=:99 import -window root png:/tmp/live.png && cp /tmp/live.png ~/live.png
  sleep 3
done
```

Create `~/live.html` and open it in Edge/Chrome:

```html
<!doctype html>
<html><body style="background:#000;text-align:center">
  <img id="w" src="live.png" style="max-width:100vw">
  <script>setInterval(()=>{document.getElementById('w').src='live.png?'+Date.now()},3000)</script>
</body></html>
```

You get a near-live view of the wall, refreshing every 3 seconds. (`import` is from ImageMagick; the `png:` prefix matters when the temp file has no `.png` extension.)

#### Option B - Real interactive window with VcXsrv (mouse + keyboard)

Windows 10 has no WSLg, so install an X server for Windows:

1. **Install VcXsrv**

   ```powershell
   winget install --id marha.VcXsrv --exact
   # or download from https://github.com/marchaesen/vcxsrv/releases
   ```

2. **Allow it through the Windows Firewall** (first time only, in an admin PowerShell):

   ```powershell
   New-NetFirewallRule -DisplayName "VcXsrv X11" -Direction Inbound `
     -Program "C:\Program Files\VcXsrv\vcxsrv.exe" -Action Allow
   ```

3. **Start VcXsrv** (1024x576 is the wall resolution; `-ac` allows the WSL client):

   ```powershell
   & 'C:\Program Files\VcXsrv\vcxsrv.exe' :0 -ac -screen 0 1024x576x24 +xinerama -wgl -clipboard
   ```

4. **Stop the headless dashboard and start the windowed one** in WSL:

   ```bash
   sudo systemctl stop vickyhome-dash.service
   sudo pkill -f newdash25.py
   export DISPLAY=$(ip route show default | awk '{print $3}'):0   # e.g. 172.x.x.1:0
   python3 ~/home-server/dashboard/newdash25.py
   ```

   A 1024x576 window with the full wall dashboard appears on your desktop. Click buttons, press `1-6`, arrows, etc.

5. **Go back to headless mode** (dashboard in the background, seen only via the Phone Remote / screenshots):

   ```bash
   # close the VcXsrv window first (or: powershell Stop-Process -Name vcxsrv)
   sudo pkill -f newdash25.py
   sudo systemctl start vickyhome-dash.service
   ```

   The service runs the dashboard on the virtual display `:99` again. Check it with:

   ```bash
   curl -s "http://127.0.0.1:8765/api/status?token=<your-token>"
   ```

#### Optional: Windows launcher app

`windows-launcher/` contains a small Tk control panel for all of the above. Build it once:

```powershell
cd windows-launcher
.\build.bat        # needs Python 3 + pip; produces dist\vickyhome-launcher.exe
```

Then just double-click `vickyhome-launcher.exe`. It gives you buttons to:

- **Show window (VcXsrv)** - starts VcXsrv if needed and launches the dashboard as a real window
- **Back to headless** - closes the window instance and restarts the systemd service
- **Telegram bot** - Start / Restart / Stop
- **Attach webcam** - runs `usbipd attach` and loads the WSL camera modules
- **Open in browser (:8765)** - opens the Phone Remote (token is read from the WSL config)

Status badges (wall display, bot, webcam, VcXsrv) refresh every 5 seconds.

### 6b. Webcam passthrough in WSL (usbipd)

WSL2 does not see Windows USB devices directly. To test `/snap` and `/snapshot` with your real webcam:

1. **Install usbipd-win** on Windows:

   ```powershell
   winget install --id dorssel.usbipd-win --exact
   ```

2. **Share the device once** (admin PowerShell; `usbipd list` shows the BUSID):

   ```powershell
   usbipd bind --busid <BUSID>
   ```

3. **Attach it after every WSL restart / re-plug** (no admin needed; `--hardware-id` survives BUSID changes):

   ```powershell
   usbipd attach --wsl --hardware-id 046d:094c   # your webcam's VID:PID from usbipd list
   ```

4. **Prepare WSL**:

   ```bash
   sudo apt install linux-tools-virtual hwdata fswebcam v4l-utils
   sudo modprobe vhci-hcd uvcvideo
   ls /dev/video* /dev/v4l/by-id
   ```

5. Test in Telegram: `/snap` and `/snapshot`.

On a real laptop this is unnecessary - the webcam is detected directly.

> **Note on image quality in WSL:** the USB/IP link can corrupt large video frames. The bot detects garbled frames automatically and renegotiates a smaller capture size (e.g. 320x240) that arrives intact, so images stay usable instead of striped. Full resolution works on real hardware.

---

## 7. Maintenance & Ops

**Remote ops from Telegram:** send `/ops` for a button menu (update, backup, disk cleanup, reload camera, restart bot, reboot). Every action needs a confirmation tap and is backed by one exact sudo rule per systemd unit - the AI can only ever *propose* these same actions, never run anything else. `/update` style updates run with `--verify`: the test suite runs after deploying and the previous version is restored automatically on failure; the result is sent to Telegram.

| Task | Command |
| :--- | :--- |
| Safe update (pull, backup, validate, deploy) | `sudo bash scripts/update.sh` |
| Verified update with auto-rollback | `sudo bash scripts/update.sh --verify` |
| Roll back the last update | `sudo bash scripts/update.sh --rollback` |
| Backup private configs (keeps last 7 archives) | `sudo bash scripts/backup_configs.sh` |
| Package configs for a new machine (or restore them) | `sudo bash scripts/migrate_to_new_machine.sh` → `--restore <archive>` |
| Run the automated test suite | `python3 tests/test_v30.py` |
| Disk cleanup (APT cache, journals, logs, thumbnails - never media/configs) | `sudo bash scripts/disk_optimize.sh` |
| Server tuning report | `sudo bash scripts/optimize_server.sh` |
| Reinstall the AI healer | `sudo bash scripts/install_ai_healer.sh` |
| Watchdog status | `systemctl status vickyhome-watchdog.timer` and `/var/log/vickyhome-watchdog.log` |
| AI healer status | `systemctl status vickyhome-ai-healer.timer`, or Telegram `/heal report` |

Timers: **watchdog** and **AI healer** run every 5 minutes; **briefing** at 07:30, **flight recap** at 21:00, the **tech news digest** hourly (quiet hours 22:00-07:00 configured via `TECH_NEWS_QUIET_HOURS`), the **GitHub Trending digest** every Sunday at 09:00 and the **weekly config backup** every Sunday at 03:30 (`vickyhome-backup.timer`).

Tech news: edit `/etc/vickyhome-technews.json` to add/remove feeds (any RSS/Atom URL), and `/etc/vickyhome-tgbot.conf` for `TECH_NEWS_MAX_PER_RUN`, `TECH_NEWS_MAX_PER_FEED`, `TECH_NEWS_MAX_AGE_HOURS`, `TECH_NEWS_QUIET_HOURS`, `TECH_NEWS_INCLUDE` / `TECH_NEWS_EXCLUDE`. In Telegram: `/technews` (latest now), `/technews feeds` (list sources), `/technews on|off` (toggle the hourly push). Preview without sending: `sudo -u vickybot python3 /usr/local/bin/vickyhome-telegram-bot.py --send-technews --dry-run`.

---

## 8. Troubleshooting

| Problem | Fix |
| :--- | :--- |
| `/snap` says *"No webcam detected"* | Check `ls /dev/video*`. On WSL, re-run `usbipd attach --wsl --hardware-id <VID:PID>`. Check the camera isn't held by another process (`sudo fuser -v /dev/video0`). |
| Snapshots are striped / half gray | Corrupt USB frames over USB/IP. The bot already retries smaller sizes; if it persists, use a different USB port or test on real hardware. |
| Dashboard visible only from screenshots in WSL | Expected - WSL is headless. Use the Phone Remote or the VcXsrv window (section 6a). |
| VcXsrv window never appears | Firewall rule missing (section 6a step 2), or `DISPLAY` wrong inside WSL (`echo $DISPLAY` should be `<windows-ip>:0`). |
| Remote page shows old service chips | Refresh the browser page. |
| Bot silent | `journalctl -u vickyhome-telegram-bot -n 50`; verify token/chat id in `/etc/vickyhome-tgbot.conf`; only the owner chat is allowed. |
| Gemini returns 404 | The model was retired. Use a current alias such as `GEMINI_MODEL=gemini-flash-latest` in the bot/healer configs. |
| Dashboard cannot bind port 8765 | Another dashboard instance is running: `sudo pkill -f newdash25.py`, then start the service again. |
| Rotate leaked secrets | BotFather `/revoke` for the bot token; regenerate the Gemini key at aistudio.google.com; update the configs and restart services. |

---

## 9. Services & Ports

| Service | Port / Protocol | Purpose |
| :--- | :---: | :--- |
| AdGuard Home | `53/udp,tcp` & `:8081` (`:3000` first run) | Network-wide DNS ad blocking |
| Wall Dashboard + Phone Remote API | X11 + `:8765/tcp` | 3-slide wall display + mobile control panel |
| SSH | `22/tcp` | Remote shell (UFW opens this first to avoid lockout) |
| Tailscale VPN | `tailscale0` interface | Encrypted remote access from anywhere |
| UFW Firewall | - | Only the ports above are opened |
| Telegram bot, auth alerts | outbound HTTPS | Bot, security cam, SSH/sudo alerts |
| Watchdog, AI healer, briefing, recap, tech news | systemd timers | No open ports |

---

## 10. Repository Layout

```text
homeserver_2026/
├── install.sh                        # Lean installer (8 steps; --all, --allow-wsl, --help)
├── README.md                         # This guide
├── requirements.txt                  # Python dependencies
├── dashboard/
│   ├── newdash25.py                  # 3-slide wall dashboard + :8765 Phone Remote/API
│   ├── vickyhome_media.py            # Shared gallery sources (Bing/Wallhaven/Wikimedia/NASA/Picsum) + RSS ticker parser
│   ├── vickyhome_theme.py            # Theme palettes (day/evening/night/OLED + celebration themes)
│   ├── vickyhome_util.py             # Pure helpers (BMP sanitizer, moon phase, rate formatting, countdowns)
│   ├── start_dashboard.sh            # Single-instance launcher with crash guard
│   ├── dashboard.desktop.example     # X11 autostart entry
│   └── dashboard_config.example.json # Dashboard config template
├── telegram-bot/
│   ├── vickyhome-telegram-bot.py     # Hardened bot + webcam security + AI + dashboard control
│   ├── vickyhome_news.py            # Tech-news digest + GitHub trending helpers
│   └── vickyhome-auth-alert.py       # SSH/sudo intrusion alert daemon
├── config/
│   ├── vickyhome-tgbot.conf.example        # Bot config template
│   ├── vickyhome-alerts.conf.example       # Auth-alert config template
│   ├── vickyhome-ai-healer.conf.example    # AI healer config template
│   ├── vickyhome-cinema.conf.example       # ARCHIVED cinema template
│   ├── copyparty.env.example               # ARCHIVED copyparty template
│   └── smb.conf.example                    # ARCHIVED Samba template
├── scripts/
│   ├── update.sh                    # Safe updater with --rollback
│   ├── backup_configs.sh            # Private config backups (7 kept)
│   ├── health_watchdog.sh           # Service/thermal/disk auto-healer
│   ├── vickyhome-ai-healer.py       # AI diagnostics + safe auto-fixes
│   ├── install_ai_healer.sh         # Installs the healer + timer
│   ├── disk_optimize.sh             # Safe disk cleanup
│   ├── optimize_server.sh           # Server tuning
│   └── auto_usb_mount.sh            # ARCHIVED USB auto-mount
├── systemd/                         # Units & timers (cinema/filebrowser/copyparty = archived)
├── udev/
│   ├── 99-usb-webcam-power.rules     # Webcam autosuspend fix
│   └── 99-auto-usb-mount.rules       # ARCHIVED USB auto-mount
├── cinema/                          # ARCHIVED projector cinema
└── tests/
    ├── test_v30.py                  # Automated tests (Windows + Linux portable)
    └── test_relay_client.py         # Relay client tests
```

---

## 11. Security & Safety Notes

- **No secrets in git:** tokens, passwords and API keys live only in `/etc/vickyhome-*.conf` and `~/dashboard_config.json` (excluded via `.gitignore`).
- **Owner-only bot:** every message and inline-button callback is checked against your private chat ID; anything else is rejected.
- **Sandboxed bot service:** unprivileged user, `ProtectSystem=strict`, `ProtectHome=yes`, `PrivateTmp=yes`.
- **AI healer is allowlisted:** it can only restart known services or clear caches/trim logs; it can never run arbitrary shell commands, reboot, or touch SSH.
- **Safe USB auto-mount (archived):** never formats disks.
- **UFW safety:** SSH (`22`) is allowed before the firewall is enabled, so a remote install can't lock you out.
- **Rotate secrets** if a token was ever pasted into a chat or terminal log.

---

## License

MIT License - see [LICENSE](LICENSE).
