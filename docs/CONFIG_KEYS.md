# Configuration keys - one reference table

Every runtime setting lives in one of these files. Examples ship in `config/` and
`dashboard/dashboard_config.example.json`.

## `~/dashboard_config.json` (wall dashboard)

| Section / key | Meaning |
| :--- | :--- |
| `location_name`, `latitude`, `longitude` | Home place used for weather, flights, sky (a shared Telegram/Phone location overrides it temporarily) |
| `LOCATION_TTL_HOURS` | How long a shared location stays active (default `24`, `0` = until cleared) |
| `time_format_24h`, `temperature_unit`, `theme`, `weather_accent` | Display basics (`theme`: auto/day/evening/night/oled) |
| `pages_enabled` | Which slides exist: `main`, `weather`, `system`, `money`, `sky`, `flight`, `photos`, `security` (default `main, sky, flight`) |
| `page_cycle_seconds` / `extra_page_display_seconds` | Main-slide dwell time / other slides |
| `thought_categories` | Enabled quote-bank categories (`motivation`, `discipline`, `learning`, `technology`, `life`, `tamil`) |
| `night_mode.*` | `enabled`, `start_hour`, `end_hour`, brightness day/evening/night, `minimal_clock_screen` |
| `phone_control.*` | `enabled`, `port` (8765), `bind` (0.0.0.0), `require_header_token`, `token`, `https_port` (0 = off), `certfile`, `keyfile` (TLS for PWA push) |
| `slideshow.*` | `interval_seconds`, `max_cached_files`, `crossfade_steps`, `photo_refresh_seconds`, `image_expiry_days`, `local_folder`, `cache_folder`, `server_photo_interval_seconds` |
| `news.*` | `read_time_seconds`, `feeds` (LABEL -> RSS URL), `max_per_feed`, `filter_keywords_hide`, `filter_keywords_highlight` |
| `alerts.*` | Rain hours, heat index, AQI, battery, CPU temp, RAM and disk warning thresholds |
| `adguard.*` | `enabled`, `url`, `username`, `password` |
| `metrics.*` | `enabled`, `sample_seconds` (300), `retention_days` (7) for /api/metrics history |
| `flights.*` | `enabled`, `radius_km` (live-adjustable via `/radar` or `[+/-]`), `radius_nm`, `poll_seconds`, `max_altitude_ft` |
| `sky_dome.*` | `enabled`, `default_visible`, `min_max_el_deg`, `auto_show_minutes`, `live_overhead_km` |
| `timezone` | `auto` or an IANA name |
| `iot_energy.*` | Archived IoT energy integration |

## `/etc/vickyhome-tgbot.conf` (Telegram bot, 0400 vickybot)

| Key | Meaning |
| :--- | :--- |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Bot credentials and the owner chat |
| `ADGUARD_URL`, `ADGUARD_USER`, `ADGUARD_PASS` | AdGuard stats |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | AI assistant (`gemini-flash-latest`) |
| `DASH_URL`, `DASH_TOKEN` | Local dashboard API + its token |
| `FLIGHT_ALERTS`, `SPACE_ALERTS` | `1`/`0` background alerts |
| `SECURITY_DEVICE`, `SNAP_DEVICE` | Optional camera overrides (blank = auto-detect) |
| `SECURITY_COOLDOWN`, `SECURITY_FPS`, `SECURITY_MIN_AREA` | Detection tuning |
| `SECURITY_CLIP_MODE` | `until_motion_stops` (default) or `fixed` |
| `SECURITY_CLIP_SECONDS` | Fixed-mode clip length (5-15) |
| `SECURITY_MOTION_IDLE_SECONDS`, `SECURITY_MAX_CLIP_MINUTES` | Stop rules for motion-driven clips |
| `SECURITY_SEGMENT_SECONDS` | Split long clips into parts (0 = one file) |
| `SECURITY_MIN_FREE_MB` | Stop recording below this free disk |
| `SECURITY_STREAM_RES` | `auto` or e.g. `640x480` |
| `SECURITY_MEDIA_ARCHIVE` | `1` keeps every captured photo + video part on disk |
| `SECURITY_MEDIA_DIR` | Archive folder (default `/srv/vickyhome/security_media`) |
| `SECURITY_MEDIA_MAX_PCT` / `SECURITY_MEDIA_TARGET_PCT` | Prune the oldest files when the disk reaches 80% down to 70% |
| `SECURITY_RECORD_MODE` | `motion` (default) or `continuous` for 24/7 CCTV segments |
| `SECURITY_CONTINUOUS_KEEP_HOURS` | Optional age cap for continuous recordings (0 = off) |

Notifications: `/security_notify on|off` toggles Telegram messages at runtime (persisted in the security state) - recording and archiving continue either way.
| `SECURITY_SCHEDULE` | Auto arm/disarm window `HH:MM-HH:MM` |
| `SECURITY_AUTO_ARM` | `1` = arm the camera when the bot starts (ignored with a schedule) |
| `TECH_NEWS_*` | `MAX_PER_RUN`, `MAX_PER_FEED`, `MAX_AGE_HOURS`, `QUIET_HOURS`, `INCLUDE`, `EXCLUDE` |
| `SECURITY_NIGHT_AUTO`, `SECURITY_DARK_LUMA` | Low-light detection (defaults `1`, `40`) |
| `SECURITY_BRIGHT_LUMA` | Bright-light threshold for stricter detection (default `170`) |
| `SECURITY_CAM_EXPOSURE`, `SECURITY_CAM_GAIN` | `auto` (default) or manual values (e.g. `166` / `100`) |
| `SECURITY_OBJECT_MODEL` | Optional ONNX (YOLO) or prototxt (MobileNet-SSD) path - enables object/animal tagging |
| `SECURITY_OBJECT_WEIGHTS` | Caffemodel path (SSD only) |
| `SECURITY_OBJECT_CONF`, `SECURITY_OBJECT_CLASSES` | Confidence threshold (0.35) / comma list of classes to keep (empty = all) |
| `PANEL_API_PORT` | Local control API for the desktop panel (default `8766`, binds 127.0.0.1) |
| `AI_SYSTEM_CONTEXT` | `1` (default) lets `/ai` see a compact server context - no news, no credentials |

## `/etc/vickyhome-technews.json`

`{"feeds": [{"label": "AI", "url": "https://...", "enabled": true}, ...]}` - any RSS/Atom URL.

## `/etc/vickyhome-alerts.conf` (SSH/sudo alerts, 0640 root)

`NTFY_SERVER`, `NTFY_TOPIC`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`,
`ENABLE_SSH_ALERTS`, `ENABLE_SUDO_ALERTS`, `SSH_FAIL_THRESHOLD`, `DASH_URL`, `DASH_TOKEN`.

## `/etc/vickyhome-ai-healer.conf` (0600 root)

`AUTO_HEAL`, `AI_PROVIDER_ORDER`, `GEMINI_API_KEY`/`GEMINI_MODEL`, `GROQ_API_KEY`/`GROQ_MODEL`,
`OPENROUTER_API_KEY`/`OPENROUTER_MODEL`, thresholds (`MIN_AVAIL_RAM_MB`, `WARN_DISK_PCT`,
`WARN_TEMP_C`...), anti-loop limits (`ACTION_COOLDOWN_SEC`, `MAX_ACTIONS_PER_HOUR`).

## Archived components

- `/etc/vickyhome-cinema.conf` - `PORT`, `HOST`, `MEDIA_ROOT`, `STATE_DIR`, `CACHE_DIR`, `MAX_THUMBS`, `POSTER_FETCH_ENABLED`, `DASH_URL`, `DASH_TOKEN`
- `/etc/default/copyparty` - `CP_ACCT=admin:password`
- `/etc/samba/smb.conf` - see `config/smb.conf.example`
