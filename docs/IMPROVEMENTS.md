# homeserver_2026 - Project Review & Improvement Plan

> Generated 2026-12-18 on branch `dev/lean-profile` (HEAD `59a1a35`).
> Purpose: record what has changed so far, what the project looks like today, and which
> improvements/features are worth doing next - with priority, verification and risks.
>
> Status legend: `[ ]` open · `[~]` in progress · `[x]` done

---

## A. What has changed so far (main `bb3517d` -> `dev/lean-profile`)

13 commits on the branch, all pushed to `origin`:

| Commit | Change |
| :--- | :--- |
| `5aa51f0` | **Dynamic webcam auto-detection** - external USB webcam first, built-in fallback, clear "no webcam" warning; no hardcoded Lenovo EasyCamera. |
| `8d30ba6` | **Lean-profile rework** - bot menus/help/callbacks trimmed of cinema & photos; dashboard service chips/remote links/slide list lean; installer, updater, backup, watchdog, optimizers rewritten for the kept components only. |
| `c2f4334` | **Telegram panel tap fix** - slide/night state updates immediately in the dashboard API so the `/menu` panel edits on first tap; `editMessageText` "message is not modified" handled cleanly. |
| `cb87f41` | **Camera capture fix** - OpenCV/MJPG capture instead of truncated YUYV frames; security stream via cv2 with ffmpeg fallback. |
| `85120ec` | **Corrupt USB frame handling** - frames with repeated rows are dropped and smaller capture sizes renegotiated (USB/IP can't carry 640x480+), upscaled back transparently. |
| `83050aa` | **README rewrite** - lean profile, step-by-step install, WSL guide (VcXsrv, headless, webcam), troubleshooting. |
| `475341e` | **Windows launcher app** - Tk control panel (wall window / headless / bot / webcam / remote) built to a standalone `.exe`. |
| `64f2682` | **Migration helper** - `migrate_to_new_machine.sh` packages/restores all non-git configs with checksum + backups. |
| `1ff5bd7` | **Launcher fix** - badge argument bug + guarded status handler. |
| `90bc97f` | **Tech/AI/OSS news digest** - hourly timer, dedup, quiet hours, `/technews` command. |
| `9b7cd10` | **Tech-news polish** - verified feed URLs, balanced digest (max 2 per source). |
| `90686b1` | **Docs** - tech news in README. |
| `59a1a35` | **Multi-source gallery** - Bing (10 markets) -> Wallhaven -> Wikimedia -> NASA -> Picsum rotation. |

Kept scope (user decision): AdGuard, Tailscale, UFW, 6 wall slides, news ticker, celebration
engine, PWA remote, owner-only bot with dashboard/webcam panels, USB security cam, snapshots,
diagnostics, AI assistant, briefing/recap, flight/space alerts, AI healer, SSH/sudo alerts,
watchdog, backups, updater, optimizers, autostart, webcam udev fix, tests, docs.
Archived (in repo, not installed): FileBrowser, Copyparty, Samba, Cockpit, USB auto-mount,
Server Photos slide, night clock, proactive alerts, shortcut hints, banners overlay, IoT,
Projector Cinema C1-C10 + `/cinema` commands.

## B. Current state (measured)

| Area | Finding |
| :--- | :--- |
| Size | `dashboard/newdash25.py` 5,873 lines · bot 3,464 · cinema (archived) 2,581 · tests 847 · healer 829 · installer 207 |
| Tests | 18 portable tests (Windows + Linux), covering HTTP API, bot logic, parsing, dedup, config, line endings |
| CI / lint | **None** (no `.github/`, no shellcheck/ruff config) |
| Type hints | 0 of 161 dashboard defs, 0 of 145 bot defs annotated |
| Exception handling | Mostly justified broad `except Exception` for network/Tk; **2 bare `except:`** in the dashboard |
| TODO/FIXME markers | None |
| Architecture | Three big Python modules + systemd units + bash ops scripts; state in `/var/lib`, config in `/etc` and `$HOME` |

Note: `main` is the upstream v3.2 baseline; `dev/lean-profile` is where all current work lives.
The only dirty entry is the untracked `features.txt` (user notes, intentionally local).

## C. Strengths to preserve

- Radical low-resource design (pure Python/Tk, no Electron, runs on 1 GB RAM).
- Defensive networking: timeouts everywhere, throttled error logs, retries, source fallbacks.
- Graceful degradation: DOWN service chips, clear camera messages, skipped dead feeds.
- Security basics: owner-only guard on messages & callbacks, sandboxed units, atomic
  config/state writes, allowlisted AI healer, no secrets in git.
- Portable test suite running identically on Windows and Linux.

## D. Weaknesses & limitations

1. Monolithic 5.9k-line dashboard and 3.5k-line bot - risky to change.
2. No CI - regressions are only caught when someone runs the suite.
3. No static analysis (linters/formatters), 2 bare excepts.
4. Magic numbers: photo refresh 90 s, 3-day expiry, poll loops, radar rings, quiet-hour default.
5. Config sprawl without validation: one typo silently falls back to a default.
6. Single-instance assumptions: port 8765 conflicts need manual `pkill`.
7. Token in query string by default (header auth exists but isn't the default).
8. No rate limiting on `:8765` beyond the token.
9. Hardware paths (camera streams, X11 rendering) only manually verified in WSL.
10. Window-mode dashboard has no crash restart (the headless systemd service does).
11. Clock/timezone sensitivity (hit the UTC-vs-IST quiet-hours bug); watchdog doesn't check NTP.
12. Backup/migration archives contain secrets in plaintext (file-mode protected only).
13. Archived cinema still maintained by the test suite.

## E. Short-term improvements

| # | Prio | Improvement | Impact | Verification | Status |
| :-- | :-- | :--- | :--- | :--- | :--- |
| 1 | P0 | **CI workflow**: tests on ubuntu + windows, shellcheck, ruff | stops regressions | failing PR when broken | [~] workflow written + validated, push blocked until the GitHub token gets the `workflow` scope (`gh auth refresh -h github.com -s workflow`) |
| 2 | P0 | **Config validation on load** (tgbot conf, dashboard JSON, technews JSON) - warn on unknown keys/bad types | typos become visible | unit tests with broken configs | [x] `validate_config` / `validate_conf` / technews feed checks + 3 tests |
| 3 | P1 | **Token hardening for `:8765`**: optional header-only mode + small bad-token rate limit | brute-force resistance | HTTP test with wrong tokens | [x] `require_header_token` (API paths) + progressive delay after 5 bad tokens; owner never locked out |
| 4 | P1 | **`phone_control.bind` option** (0.0.0.0 / 127.0.0.1) | exposure control | config test + curl | [x] `phone_control.bind` validated, used by the server |
| 5 | P0 | **Watchdog clock-skew check** (NTP daemon active but unsynchronized) | catches wrong-time bugs | run watchdog with faked state | [x] skipped in WSL (false "no" there), `CLOCK_CHECK_FORCE=1` verified the alert |
| 6 | P0 | **Remove the 2 bare `except:`** + lint rule | consistency | lint | [x] both replaced; ruff baseline clean |
| 7 | P1 | **Extract magic numbers to config** (photo refresh, expiry days, radar rings, quiet hours) | tunability | config schema test | [x] `photo_refresh_seconds` + `image_expiry_days` configurable (quiet hours/radar already config) |
| 8 | P1 | **Encrypt backup/migration archives** (age/gpg, opt-in) | protects tokens | restore roundtrip | [x] `--encrypt` (gpg AES256) in both scripts; WSL roundtrips verified |
| 9 | P1 | **Dashboard token rotation helper** `scripts/rotate_dashboard_token.sh` | removes "rotate later" friction | WSL run | [x] rotates both configs in place, preserves 0400 vickybot ownership |
| 10 | P1 | **Menu webcam controls**: Snap / Snapshot buttons in `/menu` | matches D2 scope | callback test with mocked camera | [x] `cam:snap` / `cam:snapshot` callbacks send the photo |
| 11 | P1 | **More tests**: ticker fixture RSS, quiet-hours boundaries, seen-cap, more callbacks | coverage | test count grows | [x] 25 tests total (fixture RSS parser, UTC NEW badge, auth modes, camera callback, seen cap/expiry) |

## F. Long-term features

| # | Feature | Fit | Effort | Notes / edge cases |
| :-- | :--- | :--- | :--- | :--- |
| 1 | Modularize dashboard/bot into a package | high | M | Freeze behavior with tests first; watch import cycles |
| 2 | Installer profiles (`--profile lean\|full`) | high | S-M | Partial-install guards per component |
| 3 | Custom slide plugin from config (image folder, RSS, big text) | high | M | Validate types/sizes; sandbox rendering |
| 4 | PWA live preview of the current wall slide | high UX | S-M | Needs ImageMagick capture; cache 3-5 s |
| 5 | PWA push notifications (service worker) | medium | M | Needs HTTPS - Tailscale certs |
| 6 | `/api/metrics` Prometheus-style + bounded history graphs | medium | S | Ring buffers only |
| 7 | Multi-display / satellite nodes over Tailscale | medium-high | L | State sync, inter-node auth (MQTT as bus) |
| 8 | Home Assistant / MQTT bridge | medium | M | Reconnect logic, topic schema |
| 9 | RTSP / IP camera support beside USB | medium | M | Latency + auth handling |
| 10 | Local LLM fallback (Ollama on a Tailscale peer) | medium | S-M | Gemini stays primary; timeouts; privacy note |
| 11 | Web-rendered dashboard mode for tablets | stretch | XL | Only if the hardware goal changes |
| 12 | Flight radar upgrades: altitude-colored trails, plane details, history UI | high UX | M | Public API rate limits |
| 13 | Sky: full star map + other satellites, auto TLE refresh | medium | M | TLE source reliability |
| 14 | Packaging: `.deb` build or Ansible playbook | medium | M | Verify in a fresh container |
| 15 | Full web settings UI for all configs | high UX | M | Validation + secret masking already exist |

Done so far from this table: **#2 installer profiles** - `install.sh --profile full` re-offers FileBrowser,
Copyparty, Samba, Cockpit, USB auto-mount, Projector Cinema and the Server Photos slide (UFW ports
included). The Telegram bot UI intentionally stays lean in both profiles.
**#1 modularization - phase 1 done**: `dashboard/vickyhome_media.py` now owns the gallery photo
sources (Bing/Wallhaven/Wikimedia/NASA/Picsum) and the RSS ticker parser; the dashboard injects its
runtime deps once via `vickyhome_media.configure(cache_dir, session, logger, sanitizer)` and imports
the public names. `install.sh`/`update.sh` deploy the module next to `newdash25.py` (incl. rollback).
Remaining phases (deliberately deferred): split themes/slides/http-server and the bot similarly -
each as its own verified step.

## G. Edge cases & error handling to anticipate

- **News digest**: HTML error pages instead of feeds (0 items - safe), dates without timezone,
  duplicate GUIDs across feeds (title-key dedup covers), 429 rate limits (skip + throttled log),
  quiet hours across midnight (handled), DST shifts, corrupt `news_seen.json` (atomic rewrite,
  defaults on parse error), archive growth (capped at 3000).
- **Gallery**: decompression bombs (`Image.MAX_IMAGE_PIXELS` guard advisable), invalid bytes per
  source (caught per source), disk full during save (logged, next source tried), repeated failures
  (backoff to 300 s).
- **Token rate limit (new)**: must never lock out the owner - delay, not ban; reset on success.
- **CI**: Tk tests need the existing stubs; keep Windows/Linux line-ending checks separate.
- **Backup encryption**: lost passphrase = lost configs - document loudly, keep plaintext default.
- **Installer profiles**: partial archived installs need per-component guards.
- **Modularization**: import cycles between slides and theme; freeze behavior with the suite first.

## H. Verification strategy

1. Every item above has a testable acceptance criterion.
2. CI first - it verifies everything that follows.
3. New logic must stay testable on Windows and Linux (mock network, stub hardware).
4. Hardware-only paths (real webcam, X11 wall, VcXsrv) remain manual WSL checks, documented
   in `PROJECT_CONTEXT.md`.

## I. Recommended priority

1. **P0 done**: CI (#1), config validation (#2), bare excepts (#6), watchdog clock check (#5).
2. **P1 done**: token hardening (#3), backup encryption (#8), menu webcam buttons (#10),
   more tests (#11).
3. **P2 done (first slice)**: installer profiles (`--profile full`), modularization phase 1
   (`vickyhome_media.py`).
4. **Housekeeping**: `dev/lean-profile` was merged into `main` via PR #1 (merge commit `3f997c0`);
   `origin/HEAD` still points at `main`. Keep `features.txt` local.

## Review #2 (2026-12-18, after the P0-P2 and next-step batches)

Since Review #1 everything listed there is done: P0/P1/P2, the four next development steps, CI
(live and green), merge to `main` (PR #1), Tailscale connected in WSL (`vickyhome` = 100.93.204.22),
the camera-quality batch (dynamic resolution, motion-driven segmented recording), and the trim to
3 wall slides. 32/32 tests, ruff clean, all services/timers active.

State: dashboard 6.2k lines, bot 3.9k, cinema 2.6k (archived), tests 1.3k.

### J. New short-term proposals

| # | Prio | Improvement | Impact | Verification |
| :-- | :-- | :--- | :--- | :--- |
| 1 | P0 | **Parallel feed fetching** for tech news/trending (ThreadPoolExecutor, 4 workers, per-feed timeouts kept) | a 14-feed cycle drops from minutes to ~15 s | unit test with fake slow fetcher |
| 2 | P0 | **Weekly config backup timer** (`vickyhome-backup.timer`, Sunday) - backups now only run during updates | protection without updates | timer active + archive created |
| 3 | P1 | **Persist camera capability probe** (cache file keyed by by-id + sysfs path) | no 6 camera opens on every arm | probe called twice -> one open |
| 4 | P1 | **Re-encode fallback** for video parts > 45 MB instead of skipping | no lost footage | fake 50 MB part -> smaller output |
| 5 | P1 | **Bot modularization phase 1**: extract tech news + trending into `vickyhome_news.py` | bot shrinks, testable unit | function inventory + suite |
| 6 | P1 | **PWA push notifications** via Tailscale HTTPS (`tailscale cert`, service worker) | real alerts on the phone | manual push test |
| 7 | P2 | **Security slide** (camera status, last events, snapshot) - fits the kept webcam scope | one-glance security | screenshot + API test |
| 8 | P2 | **Docs**: `docs/SECRETS.md` rotation checklist; generate one table of every config key from the examples | ops clarity | review |
| 9 | P2 | **Full-profile E2E** (`--profile full`) on a spare machine/container | proves the archived path | install log |

Done so far: **#1 parallel feed fetching** (`fetch_tech_news_items` uses a 4-worker
ThreadPoolExecutor, failing feeds isolated, per-feed timeouts kept), **#2 weekly config backup
timer** (`vickyhome-backup.timer`, Sunday 03:30, runs `backup_configs.sh` which now auto-detects the
login user when started without `SUDO_USER`), **#3 persisted camera probe cache**
(`/var/lib/vickyhome-tgbot/camera_modes.json`, 24 h TTL), **#5 bot news module**
(`telegram-bot/vickyhome_news.py` owns the digest/trending helpers; the bot keeps the commands and
imports it), **#8 docs** (`docs/SECRETS.md` rotation checklist + `docs/CONFIG_KEYS.md`) and a
targeted **#9 full-profile check** in WSL (apt simulation for Samba/Cockpit, real FileBrowser on
:8080 then removed, Cinema :8096, photos-slide snippet). A complete `--profile full` run still
needs a spare machine.
Also done: **#4** oversized video parts are re-encoded (crf 32 -> 34/75% -> 36/50%) instead of
skipped; **#6 PWA push notifications** - self-contained Web Push (RFC 8291 aes128gcm + VAPID 8292)
with the existing `cryptography` package (no pywebpush), optional HTTPS listener, service worker,
subscribe/test endpoints and automatic pushes for urgent alerts - verified in WSL with a full
encrypt -> capture -> decrypt roundtrip and an HTTPS listener (self-signed cert; the phone needs a
trusted cert, e.g. Tailscale HTTPS when the tailnet supports it); **#7 Security slide** - opt-in
page 8 (`"security"` in `pages_enabled`, disabled by default) with camera status, totals, recent
events and the last alert snapshot the bot saves.

### K. Long-term (unchanged plus new)

Previously listed: multi-node/satellites, MQTT bridge, RTSP camera, local-LLM fallback, plugin
slides, web-render mode, packaging (.deb/Ansible). New: bot modularization phase 2+, face
recognition (only with a privacy decision - it processes people's images), and a real-hardware
camera benchmark on the laptop to settle the 720p-vs-Atom question with data.

### L. New edge cases to watch

- Parallel feeds: keep the per-feed timeout and the throttled error log; cap workers at 4 on the Atom.
- Backup timer: retention already trims to 7 archives; encrypted archives must match the same glob.
- Probe cache: camera swapped -> key by `/dev/v4l/by-id` name, not just `/dev/videoN`.
- Re-encode fallback: CPU spike while recording; run it after the segment closes, in the send thread.
- Push notifications: Tailscale cert renewal; service-worker cache must not serve a stale UI.
- Security slide: live preview cost on the Atom - reuse the 3 s preview cache.
- Bot module extraction: `/usr/local/bin` gains files - updater must deploy them all (rollback too).

### M. Recommended next priority

1. **P0**: parallel feeds (#1), weekly backup timer (#2) - small, concrete wins.
2. **P1**: probe cache (#3), bot news module (#5), PWA push (#6).
3. **P2**: security slide (#7), docs (#8), full-profile E2E (#9) when hardware is stable.

## Review #3 status (2026-12-20)

| # | Item | Status |
| :-- | :--- | :--- |
| 1 | YOLOv8n ONNX object model | BLOCKED - public ONNX URLs need HuggingFace auth, no pip to export; the ONNX loader is ready (`SECURITY_OBJECT_MODEL=...yolov8n.onnx` works once you have the file) |
| 2 | Reverse-geocoded locations + TTL countdown | DONE (`7dbd73c`) - Nominatim cached, soft-fail |
| 3 | Real trail history in the flight map | DONE (`7dbd73c`) - progressive reveal of the tracked trail, synthetic fallback |
| 4 | Bot modularization phase 2 | DONE - `vickyhome_camera.py` (V4L2/USB camera detection, 190 lines); installer/updater deploy it |
| 5 | Push device management | DONE - `/api/push/list` + `push/remove` + device list in the Phone Remote |
| 6 | Panel camera preview | DONE (already existed as the Snap test button in the panel) |
| 7 | Watchdog camera + update-health checks | DONE - alerts when armed without a camera, or when the last update failed (<7 days) |
| 8 | `scripts/laptop_setup.sh` | DONE - lid ignore, suspend mask, LightDM autologin (`--no-autologin` opt-out) |
| 9 | Backup encrypted by default | DONE - auto-encrypts when a passphrase source exists, `--no-encrypt` opt-out |
| 10 | Multi-camera | WAITING for the second (IR) camera hardware |

## Next development steps (approved 2026-12-18)

In the user's chosen order:

1. [x] **PWA live preview** - show a thumbnail of the current wall slide in the Phone Remote.
   Implemented: dashboard serves `/api/preview` (JPEG thumbnail of its own X display captured via
   ImageMagick `import`, throttled to one capture per 3 s, token-protected), remote shows an
   auto-refreshing `<img>` every 5 s with an "unavailable" fallback. `imagemagick` added to the
   installer packages. Verified in WSL against the live Xvfb dashboard; tests cover auth,
   success/503 paths and the throttle.
2. [x] **Weekly GitHub Trending digest** - `vickyhome-trending.timer` (Sunday 09:00) runs
   `--send-trending`: top repos from the GitHub Trending weekly RSS, with the GitHub search API
   (most-starred repos created in the last 7 days) as fallback. `/trending` sends it on demand.
   Tests cover the HTML-summary stripping, dedupe, formatting and the API fallback.
3. [x] **Modularization phase 2** - `vickyhome_theme.py` (day/evening/night/OLED + celebration
   palettes) and `vickyhome_util.py` (BMP sanitizer, moon phase, rate formatting, countdown helper)
   extracted from `newdash25.py`; installer/updater deploy all modules with rollback. Slides and
   the HTTP server stay in the dashboard for now: moving them needs dependency injection (they
   touch CONFIG/STATE and ~15 module functions) - planned as phase 3.
4. [x] **Metrics endpoint** - `/api/metrics` serves Prometheus text (CPU, temp, cores, RAM,
   disk, network, services up/down, health). `/api/metrics/history?hours=N` returns bounded
   CPU/RAM/disk/temp samples persisted every `metrics.sample_seconds` (default 300 s) with
   `metrics.retention_days` (default 7) trimming; the Phone Remote draws a 24h graph. Tests cover
   the text format, interval throttle, retention trim and both endpoints.
