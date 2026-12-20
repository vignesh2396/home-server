#!/usr/bin/env python3
"""Hardened, read-only 2-way Telegram monitoring, interactive remote & celebration bot for vickyhome (v3.0)."""

BOT_VERSION = "3.0"

import base64
from collections import Counter, deque
import datetime
import glob
import hmac
import html
import json
import math
import os
import re
import shutil
import socket
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

_HERE_DIR = os.path.dirname(os.path.abspath(__file__))
if _HERE_DIR not in sys.path:
    sys.path.insert(0, _HERE_DIR)
import vickyhome_news  # noqa: E402
import vickyhome_objects  # noqa: E402
from vickyhome_objects import load_object_detector  # noqa: E402
from vickyhome_news import (  # noqa: E402
    DEFAULT_TECH_NEWS_FEEDS,
    GITHUB_TRENDING_FEEDS,
    TECH_NEWS_CONFIG_PATH,
    TECH_NEWS_MAX_SEEN,
    TECH_NEWS_SETTINGS_PATH,
    TECH_NEWS_STATE_PATH,
    _pick_balanced,
    _trending_blocked,
    _trending_from_items,
    cmd_technews,
    collect_tech_news,
    fetch_tech_news_items,
    fetch_trending_repos,
    format_technews_digest,
    format_trending_digest,
    load_news_seen,
    load_news_settings,
    load_tech_news_feeds,
    parse_feed_xml,
    parse_hour_range,
    save_news_seen,
    save_news_settings,
)

# Lazy-load OpenCV & NumPy only when security motion monitoring is actually armed
# (saves ~60 MB of permanent RSS RAM on a 1 GB Atom server during normal operation).
cv2 = None
np = None
_CV2_LOAD_ATTEMPTED = False


def _ensure_cv2():
    global cv2, np, _CV2_LOAD_ATTEMPTED
    if cv2 is not None and np is not None:
        return True
    if _CV2_LOAD_ATTEMPTED:
        return False
    _CV2_LOAD_ATTEMPTED = True
    try:
        import cv2 as _cv2
        import numpy as _np
        _cv2.setNumThreads(2)
        cv2 = _cv2
        np = _np
        return True
    except Exception:
        cv2 = None
        np = None
        return False

# Prefer IPv4 for outbound HTTPS because tailscale0 advertises an IPv6 address while ISP IPv6 is unreachable.
_ORIG_GETADDRINFO = socket.getaddrinfo


def _ipv4_first_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    res = _ORIG_GETADDRINFO(host, port, family, type, proto, flags)
    v4 = [r for r in res if r[0] == socket.AF_INET]
    return v4 if v4 else res


socket.getaddrinfo = _ipv4_first_getaddrinfo

CONF_PATH = os.path.expanduser("~/.config/vickyhome-tgbot.conf")
if not os.path.exists(CONF_PATH):
    CONF_PATH = "/etc/vickyhome-tgbot.conf"

# State lives in /var/lib when the service user owns it; otherwise (running as a
# normal user on the laptop) fall back to the user's cache directory.
_STATE_BASE = "/var/lib/vickyhome-tgbot"
try:
    os.makedirs(_STATE_BASE, exist_ok=True)
    _probe = os.path.join(_STATE_BASE, ".write_test")
    with open(_probe, "w") as _f:
        _f.write("1")
    os.remove(_probe)
except Exception:
    _STATE_BASE = os.path.expanduser("~/.cache/vickyhome-tgbot")
    os.makedirs(_STATE_BASE, exist_ok=True)

OFFSET_PATH = os.path.join(_STATE_BASE, "offset")

LOCAL_WEATHER_URL = (
    "https://api.open-meteo.com/v1/forecast"
    "?latitude=13.0827&longitude=80.2707"
    "&current=temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m"
    "&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code,sunrise,sunset,daylight_duration"
    "&timezone=Asia%2FKolkata&forecast_days=1"
)
WMO_CODES = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    61: "Light rain",
    63: "Moderate rain",
    65: "Heavy rain",
    71: "Light snow",
    80: "Light rain showers",
    81: "Moderate rain showers",
    82: "Heavy rain showers",
    95: "Thunderstorm",
    96: "Thunderstorm with hail",
    99: "Severe thunderstorm",
}

# Lean profile service set (archived features such as Cinema/FileBrowser/Copyparty/Samba are not monitored).
MONITORED_SERVICES = [
    ("AdGuardHome", "AdGuardHome.service"),
    ("Tailscale", "tailscaled.service"),
    ("SSH Server", "ssh.service"),
    ("Auth Alerts", "vickyhome-auth-alert.service"),
    ("Telegram Bot", "vickyhome-telegram-bot.service"),
    ("AI Healer", "vickyhome-ai-healer.timer"),
    ("Watchdog", "vickyhome-watchdog.timer"),
]

BOT_COMMANDS = [
    {"command": "menu", "description": "Interactive tap-button remote for Dashboard & Security"},
    {"command": "dash", "description": "Wall dashboard status + Play/Pause remote buttons"},
    {"command": "play", "description": "Play/Resume wall dashboard slide rotation"},
    {"command": "pause", "description": "Pause wall dashboard slide rotation"},
    {"command": "slide", "description": "Switch wall slide (1-6, name, next, play, pause)"},
    {"command": "theme", "description": "Set wall theme (auto/day/evening/night/oled)"},
    {"command": "celebrate", "description": "Event theme & fireworks (auto/newyear/christmas/diwali/off)"},
    {"command": "banner", "description": "Show banner on wall display (/banner clear)"},
    {"command": "brightness", "description": "Set wall brightness (20-100)"},
    {"command": "timer", "description": "Wall countdown timer (/timer 10 or cancel)"},
    {"command": "night", "description": "Toggle minimal Night Clock screen (on/off)"},
    {"command": "health", "description": "Server 0-100 health score & warnings"},
    {"command": "ai", "description": "Ask Gemini AI (or just send plain text)"},
    {"command": "security_on", "description": "Arm webcam motion & person security (auto-detected camera)"},
    {"command": "security_off", "description": "Disarm webcam security monitoring"},
    {"command": "security_notify", "description": "Telegram notifications on/off (recording continues)"},
    {"command": "security_status", "description": "Check security camera status & recent log"},
    {"command": "snapshot", "description": "Instant photo from auto-detected webcam (security overlay)"},
    {"command": "snap", "description": "Take a live photo from auto-detected webcam"},
    {"command": "flights", "description": "Live planes within 10 km of Chennai"},
    {"command": "radar", "description": "Flight radar range (5/10/25/50/100 km or in/out)"},
    {"command": "location", "description": "Share/track current location (radar follows you)"},
    {"command": "recap", "description": "Today's 10 km Chennai flight recap"},
    {"command": "sky", "description": "Local sky, ISS overhead & ISRO Sriharikota"},
    {"command": "briefing", "description": "Local weather, health & AdGuard summary"},
    {"command": "status", "description": "Full server health summary"},
    {"command": "temp", "description": "CPU & board temperature"},
    {"command": "ram", "description": "Memory, swap & top processes"},
    {"command": "disk", "description": "Disk & USB storage usage"},
    {"command": "services", "description": "Running & failed services"},
    {"command": "adguard", "description": "AdGuard Home ad-blocking stats"},
    {"command": "technews", "description": "Latest Tech/AI/OSS news digest (hourly push)"},
    {"command": "trending", "description": "Top GitHub repos of the week"},
    {"command": "ops", "description": "Remote maintenance menu (update, backup, reboot...)"},
    {"command": "top", "description": "Top CPU processes"},
    {"command": "clear", "description": "Clear AI conversation memory"},
    {"command": "help", "description": "Show available commands"},
]


_TGBOT_KNOWN_KEYS = {
    "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID",
    "ADGUARD_URL", "ADGUARD_USER", "ADGUARD_PASS",
    "GEMINI_API_KEY", "GEMINI_MODEL",
    "DASH_URL", "DASH_TOKEN",
    "FLIGHT_ALERTS", "SPACE_ALERTS",
    "SECURITY_SCHEDULE", "SECURITY_DEVICE", "SNAP_DEVICE",
    "SECURITY_COOLDOWN", "SECURITY_CLIP_SECONDS", "SECURITY_MIN_AREA", "SECURITY_FPS",
    "SECURITY_CLIP_MODE", "SECURITY_MOTION_IDLE_SECONDS", "SECURITY_MAX_CLIP_MINUTES",
    "SECURITY_SEGMENT_SECONDS", "SECURITY_MIN_FREE_MB", "SECURITY_STREAM_RES",
    "SECURITY_MEDIA_ARCHIVE", "SECURITY_MEDIA_DIR", "SECURITY_MEDIA_MAX_PCT",
    "SECURITY_MEDIA_TARGET_PCT", "SECURITY_RECORD_MODE", "SECURITY_CONTINUOUS_KEEP_HOURS",
    "SECURITY_NIGHT_AUTO", "SECURITY_DARK_LUMA", "SECURITY_BRIGHT_LUMA",
    "SECURITY_CAM_EXPOSURE", "SECURITY_CAM_GAIN",
    "SECURITY_OBJECT_MODEL", "SECURITY_OBJECT_WEIGHTS", "SECURITY_OBJECT_CONF", "SECURITY_OBJECT_CLASSES",
    "SECURITY_AUTO_ARM",
    "TECH_NEWS_MAX_PER_RUN", "TECH_NEWS_MAX_PER_FEED", "TECH_NEWS_MAX_AGE_HOURS",
    "TECH_NEWS_QUIET_HOURS", "TECH_NEWS_INCLUDE", "TECH_NEWS_EXCLUDE",
}
_CONF_WARNED = set()


def _conf_warn(key, message):
    if key in _CONF_WARNED:
        return
    _CONF_WARNED.add(key)
    print(f"[config warning] {message}", file=sys.stderr, flush=True)


def validate_conf(cfg):
    """Warn (once per process) about unknown keys or invalid values in the bot config."""
    for key in cfg:
        if key not in _TGBOT_KNOWN_KEYS:
            _conf_warn(key, f"unknown key '{key}' in {CONF_PATH} (typo?) - ignored")
    for key in (
        "SECURITY_COOLDOWN", "SECURITY_CLIP_SECONDS", "SECURITY_MIN_AREA", "SECURITY_FPS",
        "SECURITY_MOTION_IDLE_SECONDS", "SECURITY_MAX_CLIP_MINUTES", "SECURITY_SEGMENT_SECONDS",
        "SECURITY_MIN_FREE_MB", "SECURITY_MEDIA_MAX_PCT", "SECURITY_MEDIA_TARGET_PCT",
        "SECURITY_CONTINUOUS_KEEP_HOURS", "SECURITY_DARK_LUMA", "SECURITY_BRIGHT_LUMA",
        "SECURITY_OBJECT_CONF",
        "TECH_NEWS_MAX_PER_RUN", "TECH_NEWS_MAX_PER_FEED", "TECH_NEWS_MAX_AGE_HOURS",
    ):
        val = cfg.get(key, "")
        if val != "":
            try:
                float(val)
            except (TypeError, ValueError):
                _conf_warn(key, f"{key}={val!r} is not a number - using the default")
    for key in ("FLIGHT_ALERTS", "SPACE_ALERTS"):
        val = cfg.get(key)
        if val is not None and val not in ("0", "1"):
            _conf_warn(key, f"{key} should be 1 or 0 (got {val!r}) - treated as enabled")
    sched = cfg.get("SECURITY_SCHEDULE", "")
    if sched and parse_security_schedule(sched) is None:
        _conf_warn("SECURITY_SCHEDULE", f"SECURITY_SCHEDULE={sched!r} is not HH:MM-HH:MM - schedule disabled")
    quiet = cfg.get("TECH_NEWS_QUIET_HOURS", "")
    if quiet and parse_hour_range(quiet) is None:
        _conf_warn("TECH_NEWS_QUIET_HOURS", f"TECH_NEWS_QUIET_HOURS={quiet!r} is not HH-HH - quiet hours disabled")
    return cfg


def load_conf():
    cfg = {}
    if os.path.exists(CONF_PATH):
        with open(CONF_PATH, "r", encoding="utf-8") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                # Allow inline comments ("KEY=5  # note"); a lone '#' inside a
                # value (e.g. a password) is preserved because only ' #' splits.
                cfg[k.strip()] = v.split(" #", 1)[0].strip()
    validate_conf(cfg)
    return cfg


def load_offset():
    try:
        with open(OFFSET_PATH, "r", encoding="utf-8") as f:
            return int(f.read().strip())
    except Exception:
        return None


def save_offset(offset):
    try:
        with open(OFFSET_PATH, "w", encoding="utf-8") as f:
            f.write(str(offset))
    except Exception as e:
        print(f"[offset write error] {e}", file=sys.stderr, flush=True)


def run_cmd(args, timeout=8):
    try:
        res = subprocess.run(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
            shell=False,
        )
        return res.returncode, res.stdout.strip(), res.stderr.strip()
    except Exception as e:
        return 1, "", str(e)


_ERR_LOG_LOCK = threading.Lock()
_ERR_LOG_STATE = {}


def _log_throttled(key, msg, min_interval=180):
    now = time.monotonic()
    with _ERR_LOG_LOCK:
        prev_ts, skipped = _ERR_LOG_STATE.get(key, (0.0, 0))
        if now - prev_ts < min_interval:
            _ERR_LOG_STATE[key] = (prev_ts, skipped + 1)
            return
        _ERR_LOG_STATE[key] = (now, 0)
    suffix = f" (suppressed {skipped} similar)" if skipped else ""
    print(f"{msg}{suffix}", file=sys.stderr, flush=True)


def _is_retryable_exc(exc):
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in (408, 429, 500, 502, 503, 504)
    return isinstance(exc, (urllib.error.URLError, socket.timeout, TimeoutError, OSError))


def tg_api(token, method, data=None, timeout=35):
    url = f"https://api.telegram.org/bot{token}/{method}"
    body = None
    headers = {"Connection": "close"}
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(
        url,
        data=body,
        headers=headers,
        method="POST" if data is not None else "GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def send_message(token, chat_id, text, reply_markup=None):
    chunks = [text[i:i + 3900] for i in range(0, len(text), 3900)] or [""]
    for idx, chunk in enumerate(chunks):
        payload = {"chat_id": chat_id, "text": chunk}
        if reply_markup is not None and idx == len(chunks) - 1:
            payload["reply_markup"] = reply_markup
        last_err = None
        for attempt in range(3):
            try:
                tg_api(token, "sendMessage", payload, timeout=12)
                last_err = None
                break
            except Exception as e:
                last_err = e
                if attempt < 2 and _is_retryable_exc(e):
                    time.sleep(2 * (attempt + 1))
                else:
                    break
        if last_err is not None:
            print(f"[sendMessage error] {last_err}", file=sys.stderr, flush=True)


def _http_error_detail(exc):
    """Extract Telegram's JSON error description from an HTTPError body."""
    try:
        raw = exc.read().decode("utf-8", errors="replace")
    except Exception:
        return ""
    finally:
        try:
            exc.close()
        except Exception:
            pass
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return str(parsed.get("description") or raw)
    except Exception:
        pass
    return raw


def edit_message(token, chat_id, message_id, text, reply_markup=None):
    payload = {"chat_id": chat_id, "message_id": message_id, "text": text[:3900]}
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    try:
        tg_api(token, "editMessageText", payload, timeout=10)
    except urllib.error.HTTPError as e:
        detail = _http_error_detail(e)
        if "message is not modified" in detail.lower():
            return
        print(f"[editMessage error] HTTP {e.code}: {detail or e.reason}", file=sys.stderr, flush=True)
    except Exception as e:
        if "message is not modified" not in str(e).lower():
            print(f"[editMessage error] {e}", file=sys.stderr, flush=True)


def answer_callback(token, callback_id, text=""):
    try:
        tg_api(token, "answerCallbackQuery", {"callback_query_id": callback_id, "text": (text or "")[:180]}, timeout=8)
    except Exception:
        pass


def read_uptime_load():
    uptime_str = "unknown"
    _, out, _ = run_cmd(["uptime", "-p"])
    if out:
        uptime_str = out.replace("up ", "")
    load_str = "?"
    try:
        with open("/proc/loadavg", "r", encoding="utf-8") as f:
            parts = f.read().split()
            load_str = f"{parts[0]} / {parts[1]} / {parts[2]}"
    except Exception:
        pass
    return uptime_str, load_str


def read_temps():
    readings = []
    for hw in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
        name_path = os.path.join(hw, "name")
        name = os.path.basename(hw)
        if os.path.exists(name_path):
            try:
                with open(name_path, "r", encoding="utf-8") as f:
                    name = f.read().strip()
            except Exception:
                pass
        for tp in sorted(glob.glob(os.path.join(hw, "temp*_input"))):
            try:
                with open(tp, "r", encoding="utf-8") as f:
                    val_c = int(f.read().strip()) / 1000.0
                readings.append((name, val_c))
            except Exception:
                pass
    if not readings:
        for tz in sorted(glob.glob("/sys/class/thermal/thermal_zone*")):
            tp = os.path.join(tz, "temp")
            if os.path.exists(tp):
                try:
                    with open(tp, "r", encoding="utf-8") as f:
                        val_c = int(f.read().strip()) / 1000.0
                    readings.append((os.path.basename(tz), val_c))
                except Exception:
                    pass
    return readings


def read_memory():
    _, out, _ = run_cmd(["free", "-m"])
    mem_line = {}
    swap_line = {}
    for line in out.splitlines():
        parts = line.split()
        if parts and parts[0] == "Mem:":
            mem_line = {
                "total": int(parts[1]),
                "used": int(parts[2]),
                "free": int(parts[3]),
                "avail": int(parts[6]) if len(parts) > 6 else int(parts[3]),
            }
        elif parts and parts[0] == "Swap:":
            swap_line = {
                "total": int(parts[1]),
                "used": int(parts[2]),
                "free": int(parts[3]),
            }
    return mem_line, swap_line


def service_state(unit):
    _, out, _ = run_cmd(["systemctl", "is-active", unit])
    return out or "unknown"


def build_multipart_form(fields, file_field, filename, content_type, data_bytes):
    boundary = uuid.uuid4().hex
    parts = []
    for k, v in fields.items():
        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{k}"\r\n\r\n'
                f"{v}\r\n"
            ).encode("utf-8")
        )
    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode("utf-8")
    )
    parts.append(data_bytes)
    parts.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def _send_media(
    token,
    endpoint,
    file_field,
    filename,
    content_type,
    data_bytes,
    chat_id,
    caption="",
    extra_fields=None,
    timeout=30,
):
    url = f"https://api.telegram.org/bot{token}/{endpoint}"
    fields = {"chat_id": str(chat_id)}
    if caption:
        fields["caption"] = caption[:1024]
    if extra_fields:
        for k, v in extra_fields.items():
            fields[k] = str(v)
    body, ctype = build_multipart_form(fields, file_field, filename, content_type, data_bytes)
    last_err = None
    for attempt in range(3):
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": ctype, "Connection": "close"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            last_err = e
            if attempt < 2 and _is_retryable_exc(e):
                time.sleep(2 + attempt * 3)
            else:
                raise
    raise last_err


def send_photo(token, chat_id, jpg_bytes, caption="", timeout=25):
    return _send_media(
        token,
        "sendPhoto",
        "photo",
        "snap.jpg",
        "image/jpeg",
        jpg_bytes,
        chat_id,
        caption=caption,
        timeout=timeout,
    )


def send_video(token, chat_id, mp4_bytes, caption="", duration=8, width=640, height=480, timeout=60):
    return _send_media(
        token,
        "sendVideo",
        "video",
        "security_clip.mp4",
        "video/mp4",
        mp4_bytes,
        chat_id,
        caption=caption,
        extra_fields={
            "supports_streaming": "true",
            "duration": max(1, int(round(duration))),
            "width": int(width),
            "height": int(height),
        },
        timeout=timeout,
    )


# Optional explicit webcam overrides (blank = auto-detect).
# Auto-detection order: external USB webcam first, built-in laptop camera as fallback.
DEFAULT_SNAP_DEVICE = ""
DEFAULT_SECURITY_DEVICE = ""
V4L_BY_ID_DIR = "/dev/v4l/by-id"
V4L_SYSFS_DIR = "/sys/class/video4linux"
NO_CAMERA_MSG = (
    "No webcam detected. Connect an external USB webcam (preferred) "
    "or enable the built-in camera, then try again."
)
# Built-in laptop camera name hints (checked before USB classification because
# many laptop cameras are wired internally on the USB bus).
BUILTIN_CAMERA_KEYWORDS = (
    "easycamera", "easy camera", "integrated", "built-in", "builtin", "internal",
    "laptop", "user facing", "facetime", "truevision", "bisoncam", "front camera",
    "ir camera",
)
# Known external USB webcam brands / model families (highest priority).
EXTERNAL_CAMERA_BRANDS = (
    "logitech", "c920", "c922", "c925", "c930", "c270", "c310", "c505", "c525",
    "brio", "streamcam", "razer", "kiyo", "obsbot", "elgato", "facecam", "insta360",
    "creative", "lifecam", "anker", "aukey", "nexigo", "depstech", "spedal",
    "d-link", "trust", "usb camera", "usb webcam",
)
SECURITY_STATE_PATH = os.path.join(_STATE_BASE, "security_state.json")
SECURITY_LOG_PATH = os.path.join(_STATE_BASE, "security_events.log")
SECURITY_WORK_DIR = _STATE_BASE
# The bot service runs with ProtectHome=yes, so /home is off-limits - keep the
# archive on /srv (allowed via ReadWritePaths in the unit).
SECURITY_ARCHIVE_DEFAULT_DIR = "/srv/vickyhome/security_media"
SECURITY_STATE_LOCK = threading.Lock()
SNAP_LOCK = threading.Lock()


def _read_text_file(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except Exception:
        return ""


def _usb_identity(sysbase):
    """Best-effort USB manufacturer/product for a sysfs video node."""
    dev = os.path.join(sysbase, "device")
    if not os.path.exists(dev):
        return ""
    cur = os.path.realpath(dev)
    for _ in range(4):
        vendor = _read_text_file(os.path.join(cur, "manufacturer"))
        product = _read_text_file(os.path.join(cur, "product"))
        if vendor or product or os.path.exists(os.path.join(cur, "idVendor")):
            parts = []
            if vendor and (not product or vendor.lower() not in product.lower()):
                parts.append(vendor)
            if product:
                parts.append(product)
            if parts:
                return " ".join(parts)
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return ""


def _pretty_camera_name(by_id_name):
    name = re.sub(r"-video-index\d+$", "", by_id_name or "")
    if name.startswith("usb-"):
        name = name[4:]
    return name.replace("_", " ").strip()


def _classify_camera(text, by_id_name="", sys_real=""):
    """Return (kind, rank): external rank 0 (known brand) / 1 (USB), built-in rank 2."""
    t = (text or "").lower()
    if any(k in t for k in BUILTIN_CAMERA_KEYWORDS):
        return "builtin", 2
    if any(k in t for k in EXTERNAL_CAMERA_BRANDS):
        return "external", 0
    sys_l = (sys_real or "").replace("\\", "/").lower()
    if (by_id_name or "").lower().startswith("usb-") or "/usb" in sys_l:
        return "external", 1
    return "builtin", 2


def list_v4l_cameras(by_id_dir=V4L_BY_ID_DIR, sys_dir=V4L_SYSFS_DIR, dev_dir="/dev"):
    """Enumerate V4L2 capture devices, external USB webcams ranked before built-in cameras."""
    candidates = []
    by_id_names = []
    if by_id_dir and os.path.isdir(by_id_dir):
        try:
            by_id_names = sorted(os.listdir(by_id_dir))
        except Exception:
            by_id_names = []
    for entry in by_id_names:
        m = re.search(r"-video-index(\d+)$", entry)
        if not m or m.group(1) != "0":
            continue  # index1+ are usually UVC metadata nodes
        full = os.path.join(by_id_dir, entry)
        real = os.path.realpath(full)
        if not os.path.exists(real):
            continue
        base = os.path.basename(real)
        idx = int(base[5:]) if base.startswith("video") and base[5:].isdigit() else int(m.group(1))
        candidates.append((full, entry, real, idx))

    if not candidates and dev_dir and os.path.isdir(dev_dir):
        try:
            video_nodes = sorted(
                (n for n in os.listdir(dev_dir) if re.fullmatch(r"video\d+", n)),
                key=lambda n: int(n[5:]),
            )
        except Exception:
            video_nodes = []
        for node in video_nodes:
            real = os.path.join(dev_dir, node)
            idx = int(node[5:])
            sysbase = os.path.join(sys_dir, f"video{idx}")
            sys_index = _read_text_file(os.path.join(sysbase, "index"))
            if sys_index and sys_index != "0":
                continue  # skip metadata nodes when sysfs tells us
            candidates.append((None, None, real, idx))

    cameras = []
    seen = set()
    for by_id_path, by_id_name, real, idx in candidates:
        if real in seen:
            continue
        seen.add(real)
        sysbase = os.path.join(sys_dir, f"video{idx}")
        sys_name = _read_text_file(os.path.join(sysbase, "name"))
        usb_id = _usb_identity(sysbase)
        dev_link = os.path.join(sysbase, "device")
        sys_real = os.path.realpath(dev_link) if os.path.exists(dev_link) else ""
        derived = _pretty_camera_name(by_id_name or os.path.basename(real))
        name = sys_name or usb_id or derived or os.path.basename(real)
        kind, rank = _classify_camera(
            " ".join(x for x in (by_id_name or "", sys_name, usb_id, derived) if x),
            by_id_name or "",
            sys_real,
        )
        cameras.append({
            "path": real,
            "by_id": by_id_path,
            "name": name,
            "kind": kind,
            "rank": rank,
            "index": idx,
        })
    cameras.sort(key=lambda c: (c["rank"], (c["name"] or "").lower(), c["path"]))
    return cameras


def detect_webcam(configured_device="", by_id_dir=V4L_BY_ID_DIR, sys_dir=V4L_SYSFS_DIR, dev_dir="/dev"):
    """Pick a webcam: explicit config override if present, else external USB -> built-in.

    Returns (camera_dict | None, error_message | None).
    """
    cameras = list_v4l_cameras(by_id_dir=by_id_dir, sys_dir=sys_dir, dev_dir=dev_dir)
    pref = (configured_device or "").strip()
    if pref and os.path.exists(pref):
        real = os.path.realpath(pref)
        for cam in cameras:
            if cam["path"] == real or cam["by_id"] == pref:
                return cam, None
        base = os.path.basename(real)
        idx = int(base[5:]) if base.startswith("video") and base[5:].isdigit() else None
        sys_name = ""
        if idx is not None:
            sys_name = _read_text_file(os.path.join(sys_dir, f"video{idx}", "name"))
        kind, _ = _classify_camera(pref + " " + sys_name, os.path.basename(pref), pref.replace("\\", "/"))
        return {
            "path": real,
            "by_id": pref,
            "name": sys_name or _pretty_camera_name(os.path.basename(pref)) or os.path.basename(real),
            "kind": kind,
            "rank": -1,
            "index": idx,
        }, None
    if cameras:
        return cameras[0], None
    return None, NO_CAMERA_MSG


def resolve_v4l_device(preferred_path="", fallback_path=None):
    """Resolve explicit or auto-detected webcam to (realpath, v4l_index)."""
    cam, _ = detect_webcam(preferred_path or "")
    if cam:
        return cam["path"], cam["index"]
    if fallback_path and os.path.exists(fallback_path):
        real = os.path.realpath(fallback_path)
        base = os.path.basename(real)
        idx = int(base[5:]) if base.startswith("video") and base[5:].isdigit() else None
        return real, idx
    return None, None


def _parse_resolution(spec, default=(1280, 720)):
    m = re.match(r"^\s*(\d+)\s*x\s*(\d+)\s*$", str(spec or ""))
    if not m:
        return default
    return max(160, int(m.group(1))), max(120, int(m.group(2)))


# Corrupted (truncated/garbled) USB frames decode into images whose rows repeat
# almost exactly. Fraction of rows identical to the previous row above this is bad.
BAD_FRAME_FLAT_RATIO = 0.4
# Largest first; used to renegotiate when the USB link cannot carry big frames
# (e.g. USB/IP passthrough in WSL truncates >= 640x480 isochronous transfers).
CAPTURE_FALLBACK_SIZES = ((1280, 720), (640, 480), (320, 240), (160, 120))


def _frame_flat_ratio(frame):
    """Fraction of rows identical to the previous row (high = corrupt frame). 0 if undecidable."""
    if cv2 is None or np is None or frame is None:
        return 0.0
    try:
        g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).astype(np.int16)
        if g.shape[0] < 2:
            return 0.0
        flat = float((np.abs(np.diff(g, axis=0)).mean(axis=1) < 1.0).mean())
        # A genuinely dark/featureless frame is not corruption: nothing to lose by using it.
        if flat >= BAD_FRAME_FLAT_RATIO and float(g.std()) < 6.0:
            return 0.0
        return flat
    except Exception:
        return 0.0


# Known UVC modes tried largest-first when probing a camera's real capabilities.
CAMERA_MODE_PROBE_SIZES = ((1920, 1080), (1280, 720), (960, 540), (800, 600), (640, 480), (320, 240))
_CAMERA_CAPS_CACHE = {}
CAMERA_PROBE_CACHE_PATH = os.path.join(_STATE_BASE, "camera_modes.json")
CAMERA_PROBE_CACHE_TTL = 86400  # 24 h - re-probe when the camera may have changed


def _probe_cache_read(device_path):
    try:
        with open(CAMERA_PROBE_CACHE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        entry = data.get(device_path) if isinstance(data, dict) else None
        if entry and time.time() - float(entry.get("ts", 0)) < CAMERA_PROBE_CACHE_TTL:
            return [
                (int(m[0]), int(m[1]))
                for m in entry.get("modes", [])
                if isinstance(m, (list, tuple)) and len(m) == 2
            ]
    except Exception:
        pass
    return None


def _probe_cache_write(device_path, modes):
    try:
        data = {}
        try:
            with open(CAMERA_PROBE_CACHE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                data = {}
        except Exception:
            data = {}
        data[device_path] = {"modes": [list(m) for m in modes], "ts": time.time()}
        os.makedirs(os.path.dirname(CAMERA_PROBE_CACHE_PATH), exist_ok=True)
        tmp = f"{CAMERA_PROBE_CACHE_PATH}.tmp.{os.getpid()}"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, CAMERA_PROBE_CACHE_PATH)
    except Exception:
        pass


def probe_camera_capabilities(device_path):
    """Return the (w, h) MJPG modes the device really delivers, largest first. Cached.

    Results are cached in memory and on disk (24 h) so arming the security camera
    does not re-open the device six times. Each mode is negotiated and a frame is
    read; modes whose frames are corrupt (truncated USB transfers) are rejected -
    so the result adapts to both the camera and the transport.
    """
    if device_path in _CAMERA_CAPS_CACHE:
        return _CAMERA_CAPS_CACHE[device_path]
    cached = _probe_cache_read(device_path)
    if cached is not None:
        _CAMERA_CAPS_CACHE[device_path] = cached
        return cached
    modes = []
    if not _ensure_cv2():
        _CAMERA_CAPS_CACHE[device_path] = modes
        return modes
    cap = None
    try:
        cap = cv2.VideoCapture(device_path, cv2.CAP_V4L2)
        if cap.isOpened():
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            for _w, _h in CAMERA_MODE_PROBE_SIZES:
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, _w)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, _h)
                ok, fr = cap.read()
                if not ok or fr is None:
                    continue
                if _frame_flat_ratio(fr) >= BAD_FRAME_FLAT_RATIO:
                    continue
                modes.append((int(fr.shape[1]), int(fr.shape[0])))
    except Exception as e:
        print(f"[camera probe] {e}", file=sys.stderr, flush=True)
    finally:
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass
    modes = sorted(set(modes), reverse=True)
    _CAMERA_CAPS_CACHE[device_path] = modes
    if modes:
        _probe_cache_write(device_path, modes)
    return modes


_CAMERA_CTRLS_APPLIED = set()


def _supported_ctrls(list_output):
    """Which auto-lighting controls a `v4l2-ctl --list-ctrls` output offers.

    Cameras name the exposure control differently: "auto_exposure" (Brio) or
    "exposure_auto" (others) - both are detected.
    """
    wanted = ("auto_exposure", "exposure_auto", "exposure_auto_priority", "backlight_compensation")
    return {
        name for name in wanted
        if re.search(rf"^\s*{re.escape(name)}\s+0x", list_output or "", re.M)
    }


def _camera_ctl_values(cfg):
    """Explicit camera settings from config: SECURITY_CAM_EXPOSURE / SECURITY_CAM_GAIN.

    "auto" keeps the driver's automatic control; a number switches to manual.
    """
    cfg = cfg or {}
    vals = {}
    try:
        exp = str(cfg.get("SECURITY_CAM_EXPOSURE", "auto")).strip().lower()
        if exp not in ("auto", "", "0"):
            exp_val = max(5, min(2500, int(float(exp))))
            vals["auto_exposure"] = 1
            vals["exposure_time_absolute"] = exp_val
    except (TypeError, ValueError):
        pass
    try:
        gain = str(cfg.get("SECURITY_CAM_GAIN", "auto")).strip().lower()
        if gain not in ("auto", ""):
            vals["gain"] = max(0, min(255, int(float(gain))))
    except (TypeError, ValueError):
        pass
    return vals


def apply_camera_controls(device_path, cfg=None):
    """Best-effort lighting: backlight compensation, auto exposure (or configured manual)."""
    applied = []
    try:
        out = subprocess.run(
            ["v4l2-ctl", "-d", device_path, "--list-ctrls"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=5,
        ).stdout or ""
    except Exception:
        return applied
    ctrls = _supported_ctrls(out)
    if not ctrls:
        return applied
    wanted = _camera_ctl_values(cfg)

    def ctl(name, value):
        try:
            res = subprocess.run(
                ["v4l2-ctl", "-d", device_path, "-c", f"{name}={value}"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5,
            )
            if res.returncode == 0:
                applied.append(f"{name}={value}")
        except Exception:
            pass

    def set_exposure(value):
        for nm in ("auto_exposure", "exposure_auto"):
            if nm in ctrls:
                ctl(nm, value)
                return

    if "exposure_auto_priority" in ctrls:
        ctl("exposure_auto_priority", 0)   # let the exposure mode actually apply
    if "auto_exposure" not in wanted:
        set_exposure(3)                   # aperture priority = full auto
    else:
        set_exposure(wanted.pop("auto_exposure"))  # manual mode requested
    for name, value in wanted.items():
        ctl(name, value)
    if "backlight_compensation" in ctrls:
        ctl("backlight_compensation", 1)   # subject against a bright window
    return applied


def _apply_camera_controls_once(device_path, cfg=None):
    if device_path in _CAMERA_CTRLS_APPLIED:
        return
    _CAMERA_CTRLS_APPLIED.add(device_path)
    applied = apply_camera_controls(device_path, cfg)
    if applied:
        print(f"[camera] auto lighting on {device_path}: {', '.join(applied)}", file=sys.stderr, flush=True)


def parse_res_spec(spec):
    """'1280x720' -> (1280, 720); 'auto'/'max'/empty/invalid -> None."""
    m = re.match(r"^\s*(\d+)\s*x\s*(\d+)\s*$", str(spec or ""))
    if not m:
        return None
    return max(160, int(m.group(1))), max(120, int(m.group(2)))


def choose_stream_mode(modes, want_w=0, want_h=0, max_auto_width=1280):
    """Pick a capture mode: the largest fitting the request, otherwise the auto cap."""
    if not modes:
        return (640, 480)
    if want_w and want_h:
        fit = [m for m in modes if m[0] <= want_w and m[1] <= want_h]
        return fit[0] if fit else modes[-1]
    auto = [m for m in modes if m[0] <= max_auto_width]
    return auto[0] if auto else modes[-1]


def _cv2_capture_jpeg(device_path, width=1280, height=720, skip_frames=5):
    """Grab a JPEG from a V4L2 device via OpenCV/MJPG (robust against partial USB frames).

    Tries the requested size first, then progressively smaller ones when the USB
    link corrupts big frames. Returns (jpeg_bytes | None, error | None).
    """
    if not _ensure_cv2():
        return None, "OpenCV not available"
    sizes = [(int(width), int(height))]
    for sw, sh in CAPTURE_FALLBACK_SIZES:
        if sw <= width and sh <= height and (sw, sh) != (width, height):
            sizes.append((sw, sh))
    last_err = "no frames received"
    for cap_w, cap_h in sizes:
        cap = None
        try:
            cap = cv2.VideoCapture(device_path, cv2.CAP_V4L2)
            if not cap.isOpened():
                return None, f"cannot open {device_path}"
            # MJPG is compressed: fewer bytes over USB and frames arrive whole.
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, cap_w)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, cap_h)
            best, best_score = None, 1.0
            for _ in range(max(3, int(skip_frames))):
                ok, fr = cap.read()
                if not ok or fr is None:
                    continue
                sc = _frame_flat_ratio(fr)
                if sc < best_score:
                    best_score, best = sc, fr
                if sc < 0.05:
                    break
            if best is not None and best_score < BAD_FRAME_FLAT_RATIO:
                ok_enc, buf = cv2.imencode(".jpg", best, [cv2.IMWRITE_JPEG_QUALITY, 90])
                if ok_enc:
                    return buf.tobytes(), None
            last_err = f"corrupt frames at {cap_w}x{cap_h} (flat ratio {best_score:.2f})"
        except Exception as e:
            last_err = f"OpenCV capture error ({e})"
        finally:
            if cap is not None:
                try:
                    cap.release()
                except Exception:
                    pass
    return None, last_err


def capture_snapshot(device=None, fallback_device=None, resolution="auto", skip_frames=10):
    if not SNAP_LOCK.acquire(blocking=False):
        return None, "Camera is already busy capturing a photo. Try again in a few seconds."
    try:
        resolved, _ = resolve_v4l_device(device or "", fallback_device)
        if not resolved:
            return None, NO_CAMERA_MSG
        _apply_camera_controls_once(resolved)
        # Preferred path: OpenCV/MJPG (whole frames even on flaky USB links; also used by
        # the security monitor). fswebcam stays as fallback when OpenCV is unavailable.
        width, height = _parse_resolution(resolution)
        if str(resolution).strip().lower() in ("auto", "max"):
            # Dynamic: use the highest mode this camera + transport actually delivers
            modes = probe_camera_capabilities(resolved)
            if modes:
                width, height = modes[0]
        cv_jpg, _cv_err = _cv2_capture_jpeg(resolved, width=width, height=height, skip_frames=max(3, skip_frames // 2))
        if cv_jpg:
            return cv_jpg, None
        with tempfile.TemporaryDirectory(prefix="vickysnap_") as tmpdir:
            out_path = os.path.join(tmpdir, "snap.jpg")
            res = subprocess.run(
                [
                    "fswebcam",
                    "-d",
                    resolved,
                    "-r",
                    f"{width}x{height}",
                    "-S",
                    str(skip_frames),
                    "--no-banner",
                    "--jpeg",
                    "85",
                    out_path,
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=18,
                shell=False,
            )
            if res.returncode != 0 or not os.path.exists(out_path):
                err = (res.stderr or res.stdout or "capture failed").strip().splitlines()[-1:] or ["capture failed"]
                return None, f"Camera capture failed ({err[0]})."
            with open(out_path, "rb") as f:
                data = f.read()
            if len(data) < 1024 or not data.startswith(b"\xff\xd8"):
                return None, "Camera returned an invalid or empty image."
            return data, None
    except subprocess.TimeoutExpired:
        return None, "Camera capture timed out."
    except Exception as e:
        return None, f"Camera error ({e})."
    finally:
        SNAP_LOCK.release()


class _Cv2V4L2Stream:
    """V4L2 BGR frame stream via OpenCV/MJPG (whole frames even on flaky USB links).

    Captures at ``capture_size`` (defaults to the requested size) and upscales to
    ``width`` x ``height`` so the rest of the pipeline always sees one resolution.
    """

    def __init__(self, device, width=640, height=480, fps=None, max_frames=None, capture_size=None):
        self.device = device
        self.width = int(width)
        self.height = int(height)
        self.capture_w, self.capture_h = capture_size or (self.width, self.height)
        self.max_frames = max_frames
        self.frame_count = 0
        self.closed = False
        self.cap = None
        if not _ensure_cv2():
            return
        try:
            cap = cv2.VideoCapture(device, cv2.CAP_V4L2)
        except Exception:
            return
        if cap.isOpened():
            # MJPG is compressed: fewer bytes over USB and frames arrive whole.
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.capture_w)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.capture_h)
            if fps:
                cap.set(cv2.CAP_PROP_FPS, float(fps))
        self.cap = cap

    def is_open(self):
        return self.cap is not None and self.cap.isOpened()

    def read(self):
        if self.closed or not self.is_open():
            return False, None
        if self.max_frames is not None and self.frame_count >= int(self.max_frames):
            return False, None
        for _ in range(8):
            try:
                ok, fr = self.cap.read()
            except Exception:
                return False, None
            if not ok or fr is None:
                time.sleep(0.02)
                continue
            if _frame_flat_ratio(fr) >= BAD_FRAME_FLAT_RATIO:
                time.sleep(0.02)  # truncated/garbled frame: drop it and grab the next
                continue
            self.frame_count += 1
            if fr.shape[1] != self.width or fr.shape[0] != self.height:
                fr = cv2.resize(fr, (self.width, self.height))
            return True, fr
        return False, None

    def close(self, read_err=False):
        self.closed = True
        if self.cap is not None:
            try:
                self.cap.release()
            except Exception:
                pass
            self.cap = None
        return ""


class _FfmpegV4L2Stream:
    """BGR24 V4L2 frame stream via ffmpeg (fallback when OpenCV is unavailable)."""

    def __init__(self, device, width=640, height=480, fps=None, max_frames=None):
        self.device = device
        self.width = int(width)
        self.height = int(height)
        self.frame_bytes = self.width * self.height * 3
        self.closed = False
        cmd = [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            # MJPG (compressed) is far more reliable than raw YUYV: whole frames even over
            # USB/IP passthrough or marginal USB cables, and much lower USB bandwidth.
            "-f", "v4l2", "-input_format", "mjpeg",
            "-video_size", f"{self.width}x{self.height}",
            "-i", device,
        ]
        if fps is not None:
            cmd.extend(["-vf", f"fps={float(fps):.2f}"])
        if max_frames is not None:
            cmd.extend(["-frames:v", str(int(max_frames))])
        cmd.extend(["-f", "rawvideo", "-pix_fmt", "bgr24", "-"])
        self.proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=self.frame_bytes * 2,
            shell=False,
        )

    def read(self):
        if self.closed or self.proc is None or self.proc.stdout is None:
            return False, None
        need = self.frame_bytes
        chunks = []
        got = 0
        try:
            while got < need and not self.closed:
                part = self.proc.stdout.read(need - got)
                if not part:
                    return False, None
                chunks.append(part)
                got += len(part)
        except Exception:
            return False, None
        if got != need:
            return False, None
        buf = b"".join(chunks) if len(chunks) > 1 else chunks[0]
        frame = np.frombuffer(buf, dtype=np.uint8).reshape((self.height, self.width, 3)).copy()
        return True, frame

    def close(self, read_err=False):
        if self.closed:
            return ""
        self.closed = True
        p = self.proc
        if p is None:
            return ""
        if p.stdout is not None:
            try:
                p.stdout.close()
            except Exception:
                pass
        try:
            if p.poll() is None:
                p.terminate()
                p.wait(timeout=2.0)
        except Exception:
            try:
                p.kill()
                p.wait(timeout=1.0)
            except Exception:
                pass
        err_msg = ""
        if read_err and p.stderr is not None:
            try:
                err_msg = (p.stderr.read() or b"").decode("utf-8", "ignore").strip()[-220:]
            except Exception:
                pass
        if p.stderr is not None:
            try:
                p.stderr.close()
            except Exception:
                pass
        return err_msg


def _open_security_stream(device, width=640, height=480, fps=None, max_frames=None, retries=2):
    """Open a V4L2 camera stream (OpenCV/MJPG preferred, ffmpeg fallback) with retry.

    Probes smaller capture sizes and upscales when the USB link corrupts big
    frames (e.g. USB/IP passthrough); downstream code always sees width x height.
    """
    _apply_camera_controls_once(device, load_conf())
    last_err = "no frames received"
    sizes = [(int(width), int(height))]
    for sw, sh in CAPTURE_FALLBACK_SIZES:
        if sw < width and sh < height:
            sizes.append((sw, sh))
    for attempt in range(max(1, retries)):
        for cap_w, cap_h in sizes:
            stream = None
            if _ensure_cv2():
                stream = _Cv2V4L2Stream(
                    device, width=width, height=height, fps=fps, max_frames=max_frames,
                    capture_size=(cap_w, cap_h),
                )
            if stream is None or not stream.is_open():
                if stream is not None:
                    stream.close()
                if (cap_w, cap_h) != (int(width), int(height)):
                    continue  # ffmpeg fallback only at the requested size
                stream = _FfmpegV4L2Stream(device, width=width, height=height, fps=fps, max_frames=max_frames)
            ok, first_fr = stream.read()
            if ok and first_fr is not None:
                return stream, first_fr, None
            err = stream.close(read_err=True)
            if err:
                last_err = err
        if attempt + 1 < retries:
            time.sleep(0.45)
    return None, None, last_err


def _stamp_security_frame(frame, label_text, bar_color=(24, 34, 52), boxes=None):
    out = frame.copy()
    h, w = out.shape[:2]
    if boxes:
        for x, y, bw, bh, tag, col in boxes:
            x1, y1 = max(0, int(x)), max(30, int(y))
            x2, y2 = min(w - 1, int(x + bw)), min(h - 1, int(y + bh))
            cv2.rectangle(out, (x1, y1), (x2, y2), col, 2)
            if tag:
                cv2.rectangle(out, (x1, max(28, y1 - 18)), (min(w - 1, x1 + max(72, len(tag) * 9)), y1), col, -1)
                cv2.putText(out, tag, (x1 + 4, max(41, y1 - 5)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (15, 23, 42), 1, cv2.LINE_AA)
    cv2.rectangle(out, (0, 0), (w, 28), bar_color, -1)
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    txt = f"{stamp} | {label_text}"
    cv2.putText(out, txt, (8, 19), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (248, 250, 252), 1, cv2.LINE_AA)
    return out


class _ClipRecorder:
    """Streams raw BGR frames to ffmpeg H.264, optionally split into fixed-length segments.

    With segment_seconds > 0 ffmpeg's segment muxer writes part_001.mp4, part_002.mp4...
    while recording continues, so finished parts can be sent as they complete.
    """

    def __init__(self, width=640, height=480, fps=6.0, segment_seconds=0):
        parent = SECURITY_WORK_DIR if os.path.isdir(SECURITY_WORK_DIR) else None
        self.tmpdir = tempfile.mkdtemp(prefix="secclip_", dir=parent)
        self.fps = float(fps)
        self.width = int(width)
        self.height = int(height)
        self.segment_seconds = max(0, int(segment_seconds))
        self.out_pattern = os.path.join(self.tmpdir, "part_%03d.mp4")
        self.frame_count = 0
        self.closed = False
        self._taken = set()
        cmd = [
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "rawvideo", "-pix_fmt", "bgr24",
            "-s", f"{self.width}x{self.height}", "-r", f"{self.fps:.2f}",
            "-i", "-",
            "-c:v", "libx264", "-preset", "ultrafast", "-threads", "2", "-crf", "28",
            "-pix_fmt", "yuv420p",
        ]
        if self.segment_seconds > 0:
            # Force a keyframe at every segment boundary - the segment muxer can only
            # split at keyframes (x264 otherwise emits one every ~10 s).
            cmd += ["-force_key_frames", f"expr:gte(t,n_forced*{self.segment_seconds})"]
            cmd += ["-f", "segment", "-segment_time", str(self.segment_seconds), "-reset_timestamps", "1"]
        else:
            cmd += ["-movflags", "+faststart"]
        cmd.append(self.out_pattern)
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE, shell=False)

    def duration(self):
        return self.frame_count / self.fps if self.fps > 0 else 0.0

    def write_frame(self, frame):
        if self.closed or not self.proc or self.proc.poll() is not None:
            return False
        try:
            self.proc.stdin.write(frame.tobytes())
            self.frame_count += 1
            return True
        except Exception:
            return False

    def take_ready_segments(self):
        """Finished segment files not returned before - the one being written is kept back."""
        try:
            parts = sorted(glob.glob(os.path.join(self.tmpdir, "part_*.mp4")))
        except Exception:
            return []
        if self.segment_seconds > 0 and self.proc and self.proc.poll() is None:
            parts = parts[:-1]
        new_parts = [p for p in parts if p not in self._taken]
        self._taken.update(new_parts)
        return new_parts

    def finish(self):
        """Stop ffmpeg and return (remaining segment paths, error or None)."""
        if self.closed:
            return [], "clip already finalized"
        self.closed = True
        err = None
        try:
            if self.proc.stdin:
                try:
                    self.proc.stdin.flush()
                except Exception:
                    pass
                try:
                    self.proc.stdin.close()
                except Exception:
                    pass
                self.proc.stdin = None
            _, err_out = self.proc.communicate(timeout=25)
            if self.proc.returncode != 0:
                err = (err_out or b"").decode("utf-8", "ignore").strip() or f"ffmpeg rc={self.proc.returncode}"
        except Exception as e:
            err = str(e)
            try:
                self.proc.kill()
            except Exception:
                pass
        try:
            parts = [p for p in sorted(glob.glob(os.path.join(self.tmpdir, "part_*.mp4"))) if p not in self._taken]
        except Exception:
            parts = []
        self._taken.update(parts)
        return parts, err

    def cleanup(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)


def _clip_should_stop(now_ts, start_ts, last_motion_ts, idle_sec, max_sec, fixed_end_ts=None):
    """Pure: decide whether a security recording should stop now."""
    if fixed_end_ts is not None:
        return now_ts >= fixed_end_ts
    if now_ts - start_ts >= max_sec:
        return True
    return (now_ts - max(start_ts, last_motion_ts)) >= idle_sec


def _clip_disk_low(min_free_mb=500):
    try:
        return shutil.disk_usage(SECURITY_WORK_DIR).free < min_free_mb * 1024 * 1024
    except Exception:
        return False


def _clip_caption_part(caption, part_no, dur=None):
    """Caption for a video part: '[part 2] Security Clip ... · 121s'."""
    cap = f"[part {part_no}] {caption}" if part_no else caption
    if dur:
        cap += f" \u00b7 {int(round(dur))}s"
    return cap[:1024]


def _archive_delete_count(sizes_oldest_first, used_bytes, total_bytes, max_pct=80.0, target_pct=70.0):
    """Pure: how many oldest archive files to delete to get from max_pct down to target_pct."""
    try:
        if total_bytes <= 0 or not sizes_oldest_first:
            return 0
        if used_bytes / float(total_bytes) * 100.0 < max_pct:
            return 0
        goal = total_bytes * target_pct / 100.0
        freed = 0
        for i, s in enumerate(sizes_oldest_first, 1):
            freed += max(0, int(s))
            if used_bytes - freed <= goal:
                return i
        return len(sizes_oldest_first)
    except (TypeError, ValueError):
        return 0


def prune_media_aged(media_dir, keep_hours):
    """Delete archive files older than keep_hours (0 = disabled). Returns the count."""
    if not keep_hours or float(keep_hours) <= 0:
        return 0
    cutoff = time.time() - float(keep_hours) * 3600
    deleted = 0
    try:
        for root, _dirs, names in os.walk(media_dir):
            for n in names:
                p = os.path.join(root, n)
                try:
                    if os.path.getmtime(p) < cutoff:
                        os.remove(p)
                        deleted += 1
                except OSError:
                    pass
    except Exception:
        pass
    return deleted


def prune_media_archive(media_dir, max_pct=80.0, target_pct=70.0):
    """Delete the oldest files in the archive until disk usage drops below target_pct."""
    try:
        st = os.statvfs(media_dir)
        total = st.f_blocks * st.f_frsize
        used = (st.f_blocks - st.f_bfree) * st.f_frsize
    except Exception:
        return 0
    try:
        files = []
        for root, _dirs, names in os.walk(media_dir):
            files.extend(os.path.join(root, n) for n in names)
        files = [f for f in files if os.path.isfile(f)]
        files.sort(key=os.path.getmtime)
        sizes = [os.path.getsize(f) for f in files]
    except Exception:
        return 0
    count = _archive_delete_count(sizes, used, total, max_pct, target_pct)
    deleted = 0
    for f in files[:count]:
        try:
            os.remove(f)
            deleted += 1
        except OSError:
            pass
    if deleted:
        print(f"[security archive] pruned {deleted} oldest file(s) at {used * 100.0 / max(1, total):.0f}% disk", file=sys.stderr, flush=True)
    return deleted


def archive_security_media(data, ext, tag="", media_dir=None, max_pct=80.0, target_pct=70.0, keep_hours=0):
    """Persist a captured photo/video part and prune the archive when storage fills."""
    media_dir = media_dir or SECURITY_ARCHIVE_DEFAULT_DIR
    try:
        os.makedirs(media_dir, exist_ok=True)
        ts = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        base = f"{ts}_{tag or 'sec'}"
        path = os.path.join(media_dir, f"{base}{ext}")
        idx = 1
        while os.path.exists(path):
            path = os.path.join(media_dir, f"{base}_{idx}{ext}")
            idx += 1
        with open(path, "wb") as f:
            f.write(data)
        os.chmod(path, 0o644)
        prune_media_archive(media_dir, max_pct, target_pct)
        prune_media_aged(media_dir, keep_hours)
        return path
    except Exception as e:
        print(f"[security archive error] {e}", file=sys.stderr, flush=True)
        return None


_CLAHE = None


def _get_clahe():
    global _CLAHE
    if _CLAHE is None and cv2 is not None:
        _CLAHE = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
    return _CLAHE


def _tone_strength(mean_luma):
    """Pure: 0-1 enhancement strength - stronger the further the scene is from mid-gray."""
    try:
        return max(0.0, min(1.0, abs(float(mean_luma) - 128.0) / 128.0 + 0.15))
    except (TypeError, ValueError):
        return 0.15


def _tone_map_frame(frame):
    """Adaptive contrast/backlight enhancement for the image that gets sent to the user."""
    try:
        clahe = _get_clahe()
        if clahe is None or frame is None:
            return frame
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        strength = _tone_strength(float(gray.mean()))
        if strength <= 0.16:
            return frame
        lab = cv2.cvtColor(frame, cv2.COLOR_BGR2LAB)
        l_ch, a_ch, b_ch = cv2.split(lab)
        l_mix = cv2.addWeighted(l_ch, 1.0 - strength, clahe.apply(l_ch), strength, 0)
        return cv2.cvtColor(cv2.merge((l_mix, a_ch, b_ch)), cv2.COLOR_LAB2BGR)
    except Exception:
        return frame


def _adaptive_fg_threshold(mean_luma, dark_luma=40.0, bright_luma=170.0):
    """Pure: (foreground cutoff, extra min-area multiplier) tuned to scene brightness."""
    try:
        m = float(mean_luma)
    except (TypeError, ValueError):
        return 200, 1.0
    if m < float(dark_luma):
        return 200, 2.0      # night: noisy, require bigger blobs
    if m >= float(bright_luma):
        return 230, 1.5      # bright sun: stricter cutoff, bigger blobs
    return 200, 1.0


def _update_motion_tracks(tracks, boxes, max_dist=40.0, min_frames=3, min_shift=6.0):
    """Pure: match blobs to previous tracks; returns (tracks, confirmed_boxes).

    A blob is confirmed only when it persisted for min_frames AND its centroid
    actually moved (min_shift px total) - wind flicker jumps around instead.
    """
    updated = []
    confirmed = []
    used = set()
    for box in boxes or []:
        try:
            x, y, w, h = box
        except (TypeError, ValueError):
            continue
        cx, cy = x + w / 2.0, y + h / 2.0
        best_i, best_d = None, float(max_dist)
        for i, tr in enumerate(tracks or []):
            if i in used:
                continue
            d = ((tr["cx"] - cx) ** 2 + (tr["cy"] - cy) ** 2) ** 0.5
            if d < best_d:
                best_d, best_i = d, i
        if best_i is not None:
            used.add(best_i)
            tr = tracks[best_i]
            shift = tr["shift"] + best_d
            frames = tr["frames"] + 1
        else:
            shift, frames = 0.0, 1
        updated.append({"cx": cx, "cy": cy, "shift": shift, "frames": frames})
        if frames >= min_frames and shift >= min_shift:
            confirmed.append(box)
    return updated, confirmed


def _night_detection_params(mean_luma, dark_luma=40.0, night_auto=True):
    """Pure: adjust detection for low light. Returns (is_dark, min_area_mult, use_hog)."""
    try:
        is_dark = bool(night_auto) and float(mean_luma) < float(dark_luma)
    except (TypeError, ValueError):
        return False, 1.0, True
    if is_dark:
        # Dark frames are noisy: require bigger blobs and skip the useless HOG pass.
        return True, 2.0, False
    return False, 1.0, True


def _auto_arm_enabled(cfg, has_schedule=False):
    """Arm the camera at startup? An explicit schedule takes over when configured."""
    if has_schedule:
        return False
    return str(cfg.get("SECURITY_AUTO_ARM", "0")).strip() == "1"


def _effective_record_mode(cfg, persisted=None):
    """Explicit config wins, then a mode chosen from the offline panel, then motion."""
    explicit = str(cfg.get("SECURITY_RECORD_MODE", "")).strip().lower()
    if explicit in ("motion", "continuous"):
        return explicit
    if persisted in ("motion", "continuous"):
        return persisted
    return "motion"


def _media_settings_from_cfg(cfg):
    """Effective archive/record settings (defaults applied) - shared by arm() and status."""
    archive_on = str(cfg.get("SECURITY_MEDIA_ARCHIVE", "1")).strip() != "0"
    media_dir = (
        str(cfg.get("SECURITY_MEDIA_DIR", SECURITY_ARCHIVE_DEFAULT_DIR) or SECURITY_ARCHIVE_DEFAULT_DIR)
        if archive_on else ""
    )
    try:
        max_pct = min(98.0, max(50.0, float(cfg.get("SECURITY_MEDIA_MAX_PCT", 80) or 80)))
        target_pct = min(max_pct - 1.0, max(30.0, float(cfg.get("SECURITY_MEDIA_TARGET_PCT", 70) or 70)))
        keep_hours = max(0.0, float(cfg.get("SECURITY_CONTINUOUS_KEEP_HOURS", 0) or 0))
    except (TypeError, ValueError):
        max_pct, target_pct, keep_hours = 80.0, 70.0, 0.0
    record_mode = (
        "continuous"
        if str(cfg.get("SECURITY_RECORD_MODE", "motion")).strip().lower() == "continuous"
        else "motion"
    )
    return media_dir, max_pct, target_pct, keep_hours, record_mode


def _load_notify_setting(default=True):
    try:
        st = _atomic_json_read(SECURITY_STATE_PATH, {})
        return bool(st.get("notify_enabled", default))
    except Exception:
        return default


def _save_notify_setting(enabled):
    try:
        st = _atomic_json_read(SECURITY_STATE_PATH, {})
        st["notify_enabled"] = bool(enabled)
        _atomic_json_write(SECURITY_STATE_PATH, st, prefix="secst_", mode=0o644)
        return True
    except Exception as e:
        print(f"[security notify save error] {e}", file=sys.stderr, flush=True)
        return False


def archive_security_media_file(src_path, tag="", media_dir=None, max_pct=80.0, target_pct=70.0, keep_hours=0):
    """Copy a finished clip part into the archive (see archive_security_media)."""
    media_dir = media_dir or SECURITY_ARCHIVE_DEFAULT_DIR
    try:
        ext = os.path.splitext(src_path)[1] or ".bin"
        with open(src_path, "rb") as f:
            return archive_security_media(
                f.read(), ext, tag=tag, media_dir=media_dir,
                max_pct=max_pct, target_pct=target_pct, keep_hours=keep_hours,
            )
    except Exception as e:
        print(f"[security archive error] {e}", file=sys.stderr, flush=True)
        return None


CLIP_MAX_SEND_MB = 45.0


def _clip_needs_reencode(size_bytes, limit_mb=CLIP_MAX_SEND_MB):
    try:
        return float(size_bytes) > float(limit_mb) * 1024 * 1024
    except (TypeError, ValueError):
        return False


def _clip_reencode_attempts():
    """(crf, scale factor or None) tried in order until a part fits Telegram's limit."""
    return ((32, None), (34, 0.75), (36, 0.5))


def _reencode_clip(src_path, dst_path, crf=32, scale_factor=None):
    """Shrink a clip so Telegram accepts it. Returns dst_path on success or None."""
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error", "-i", src_path,
        "-c:v", "libx264", "-preset", "ultrafast", "-threads", "2",
        "-crf", str(crf), "-pix_fmt", "yuv420p",
    ]
    if scale_factor:
        cmd += ["-vf", f"scale=trunc(iw*{scale_factor}/2)*2:trunc(ih*{scale_factor}/2)*2"]
    cmd += ["-movflags", "+faststart", dst_path]
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=240)
        if res.returncode == 0 and os.path.exists(dst_path) and os.path.getsize(dst_path) >= 512:
            return dst_path
        print(
            f"[clip re-encode failed] {(res.stderr or b'').decode('utf-8', 'ignore')[-160:]}",
            file=sys.stderr, flush=True,
        )
    except Exception as e:
        print(f"[clip re-encode error] {e}", file=sys.stderr, flush=True)
    return None


def _set_security_armed_flag(armed):
    with SECURITY_STATE_LOCK:
        st = _atomic_json_read(SECURITY_STATE_PATH, {})
        st["armed"] = bool(armed)
        try:
            _atomic_json_write(SECURITY_STATE_PATH, st, prefix="secst_", mode=0o644)
        except Exception as e:
            print(f"[security armed flag error] {e}", file=sys.stderr, flush=True)


def _append_security_event(event_type, detail_str, snapshot_sent=False, clip_sec=0.0):
    now_dt = datetime.datetime.now()
    ts_str = now_dt.strftime("%Y-%m-%d %H:%M:%S")
    log_line = f"{ts_str} | {event_type} | {detail_str}\n"
    with SECURITY_STATE_LOCK:
        try:
            os.makedirs(SECURITY_WORK_DIR, exist_ok=True)
            lines = []
            if os.path.exists(SECURITY_LOG_PATH):
                with open(SECURITY_LOG_PATH, "r", encoding="utf-8", errors="ignore") as f:
                    lines = f.readlines()
            lines.append(log_line)
            if len(lines) > 1500:
                lines = lines[-1000:]
            fd, tmp_p = tempfile.mkstemp(prefix="seclog_", suffix=".log", dir=SECURITY_WORK_DIR)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.writelines(lines)
            os.chmod(tmp_p, 0o600)
            os.replace(tmp_p, SECURITY_LOG_PATH)
        except Exception as e:
            print(f"[security log error] {e}", file=sys.stderr, flush=True)

        st = _atomic_json_read(SECURITY_STATE_PATH, {})
        st["total_events"] = int(st.get("total_events", 0)) + 1
        if event_type == "PERSON":
            st["person_events"] = int(st.get("person_events", 0)) + 1
        else:
            st["motion_events"] = int(st.get("motion_events", 0)) + 1
        entry = {
            "ts": ts_str,
            "type": event_type,
            "detail": detail_str,
            "clip_sec": round(clip_sec, 1),
        }
        st["last_event"] = entry
        recent = list(st.get("recent_events") or [])
        recent.append(entry)
        st["recent_events"] = recent[-10:]
        try:
            _atomic_json_write(SECURITY_STATE_PATH, st, prefix="secst_", mode=0o644)
        except Exception as e:
            print(f"[security state write error] {e}", file=sys.stderr, flush=True)


class SecurityMonitor:
    """On-demand OpenCV motion/person detector for the secondary USB webcam."""

    def __init__(self):
        self._lock = threading.Lock()
        self._frame_lock = threading.Lock()
        self._cam_lock = threading.Lock()
        self._stop_evt = threading.Event()
        self._thread = None
        self._stream = None
        self._armed = False
        self._started_at = 0.0
        self._session_events = 0
        self._latest_frame = None
        self._latest_ts = 0.0
        self._last_alert_ts = 0.0
        self._resolved_dev = ""
        self._cooldown_sec = 45
        self._clip_sec = 8
        self._clip_mode = "until_motion_stops"
        self._idle_sec = 10
        self._max_clip_sec = 600
        self._segment_sec = 120
        self._min_free_mb = 500
        self._clip_w = 640
        self._clip_h = 480
        self._media_dir = ""
        self._media_max_pct = 80.0
        self._media_target_pct = 70.0
        self._notify_enabled = _load_notify_setting()
        self._record_mode = "motion"
        self._cctv_keep_hours = 0.0

    def set_notify(self, enabled):
        with self._lock:
            self._notify_enabled = bool(enabled)
        _save_notify_setting(self._notify_enabled)
        return self._notify_enabled

    def get_notify(self):
        with self._lock:
            return self._notify_enabled

    def is_armed(self):
        with self._lock:
            return bool(self._armed and self._thread and self._thread.is_alive())

    def _safe_send(self, token, chat_id, send_fn, *args, **kwargs):
        try:
            send_fn(token, chat_id, *args, **kwargs)
        except Exception as e:
            print(f"[security telegram error] {e}", file=sys.stderr, flush=True)
            try:
                if _is_offline_error(e):
                    # Offline: keep a summary entry so the user learns about it later.
                    if send_fn is send_message and args:
                        queue_notification(str(args[0]))
                    elif send_fn is send_photo and args:
                        queue_notification(kwargs.get("caption") or "security alert", jpg_bytes=args[0])
            except Exception:
                pass

    def arm(self, cfg, token, chat_id):
        if not _ensure_cv2():
            return False, "OpenCV (cv2) is not available on this server."
        pref = cfg.get("SECURITY_DEVICE", "")
        cam, cam_err = detect_webcam(pref)
        if not cam:
            return False, cam_err or NO_CAMERA_MSG
        resolved = cam["path"]

        with self._lock:
            if self._armed and self._thread and self._thread.is_alive():
                up_min = max(0, int((time.time() - self._started_at) // 60))
                return True, (
                    f"Security mode is already ARMED ({resolved}).\n"
                    f"Active: {up_min}m | Session alerts: {self._session_events}"
                )
            self._stop_evt.clear()
            self._armed = True
            self._started_at = time.time()
            self._session_events = 0
            self._last_alert_ts = 0.0
            self._resolved_dev = resolved
            self._cooldown_sec = max(15, int(cfg.get("SECURITY_COOLDOWN", 45) or 45))
            self._clip_sec = max(5, min(15, int(cfg.get("SECURITY_CLIP_SECONDS", 8) or 8)))
            self._clip_mode = (
                "fixed"
                if str(cfg.get("SECURITY_CLIP_MODE", "until_motion_stops")).strip().lower() == "fixed"
                else "until_motion_stops"
            )
            self._idle_sec = max(5, min(120, int(cfg.get("SECURITY_MOTION_IDLE_SECONDS", 10) or 10)))
            self._max_clip_sec = max(60, min(1800, int(cfg.get("SECURITY_MAX_CLIP_MINUTES", 10) or 10) * 60))
            self._segment_sec = max(0, min(600, int(cfg.get("SECURITY_SEGMENT_SECONDS", 120) or 0)))
            self._min_free_mb = max(100, int(cfg.get("SECURITY_MIN_FREE_MB", 500) or 500))
            # Local archive of every captured photo/clip part, pruned when the disk fills.
            (
                self._media_dir,
                self._media_max_pct,
                self._media_target_pct,
                self._cctv_keep_hours,
                self._record_mode,
            ) = _media_settings_from_cfg(cfg)
            # No explicit config: honour the mode chosen from the offline panel.
            persisted_mode = _atomic_json_read(SECURITY_STATE_PATH, {}).get("record_mode")
            self._record_mode = _effective_record_mode(cfg, persisted_mode)
            self._notify_enabled = _load_notify_setting()
            ready_evt = threading.Event()
            start_status = {"ok": False, "err": "Camera startup timed out."}
            self._thread = threading.Thread(
                target=self._monitor_loop,
                args=(cfg, token, chat_id, resolved, ready_evt, start_status),
                name="security-monitor",
                daemon=True,
            )
            self._thread.start()

        ready_evt.wait(timeout=8.0)
        if not start_status["ok"]:
            self.disarm()
            return False, f"Failed to start security camera ({start_status['err']})."

        _set_security_armed_flag(True)
        if self._clip_mode == "fixed":
            clip_line = f"- Alert Output: Instant JPEG + {self._clip_sec}s MP4 clip"
        else:
            clip_line = (
                f"- Alert Output: Instant JPEG + MP4 until {self._idle_sec}s idle "
                f"(max {self._max_clip_sec // 60} min, parts of {self._segment_sec}s)"
            )
        return True, (
            "Security Mode ENABLED\n\n"
            f"- Camera: {cam['name']} ({resolved}, auto resolution)\n"
            "- Detection: OpenCV Motion + HOG Person\n"
            f"{clip_line}\n"
            f"- Cooldown: {self._cooldown_sec}s between alerts\n"
            "Send /security_off when you return home."
        )

    def disarm(self):
        with self._lock:
            was_armed = self._armed or bool(self._thread and self._thread.is_alive())
            thr = self._thread
            stream = self._stream
            started_at = self._started_at
            events = self._session_events
            self._armed = False
            self._stop_evt.set()
        if stream is not None:
            try:
                stream.close()
            except Exception:
                pass
        if thr and thr.is_alive() and thr is not threading.current_thread():
            thr.join(timeout=8.0)
        with self._lock:
            self._thread = None
            self._stream = None
        with self._frame_lock:
            self._latest_frame = None
            self._latest_ts = 0.0
        _set_security_armed_flag(False)
        if not was_armed:
            return "Security mode is already OFF (webcam inactive)."
        dur_s = max(0, int(time.time() - started_at)) if started_at else 0
        dur_txt = f"{dur_s // 3600}h {(dur_s % 3600) // 60}m" if dur_s >= 3600 else f"{dur_s // 60}m {dur_s % 60}s"
        return (
            "Security Mode DISABLED\n\n"
            f"- Session duration: {dur_txt}\n"
            f"- Alerts triggered: {events}\n"
            "- Webcam released cleanly (0% idle CPU)."
        )

    def capture_instant_snapshot(self, cfg):
        if cv2 is None or np is None:
            pref = cfg.get("SECURITY_DEVICE", "")
            return capture_snapshot(device=pref, resolution="640x480", skip_frames=8)

        if self.is_armed():
            deadline = time.time() + 1.5
            while time.time() < deadline:
                with self._frame_lock:
                    fr = self._latest_frame.copy() if (self._latest_frame is not None and (time.time() - self._latest_ts) < 5.0) else None
                if fr is not None:
                    stamped = _stamp_security_frame(_tone_map_frame(fr), "LIVE SNAPSHOT [ARMED]", bar_color=(20, 48, 36))
                    ok_enc, buf = cv2.imencode(".jpg", stamped, [cv2.IMWRITE_JPEG_QUALITY, 85])
                    if ok_enc:
                        return buf.tobytes(), None
                    break
                time.sleep(0.15)
            return None, "Security camera is warming up. Try /snapshot again in a moment."

        if not self._cam_lock.acquire(blocking=False):
            return None, "Security camera is busy right now. Try again in a few seconds."
        stream = None
        try:
            pref = cfg.get("SECURITY_DEVICE", "")
            cam, cam_err = detect_webcam(pref)
            if not cam:
                return None, cam_err or NO_CAMERA_MSG
            resolved = cam["path"]
            snap_w, snap_h = choose_stream_mode(probe_camera_capabilities(resolved))
            stream, fr, err = _open_security_stream(resolved, width=snap_w, height=snap_h, fps=None, max_frames=8, retries=2)
            if stream is None or fr is None:
                return None, f"Could not open security webcam ({resolved}: {err})."
            for _ in range(7):
                ok_r, tmp_fr = stream.read()
                if not ok_r or tmp_fr is None:
                    break
                fr = tmp_fr
            stamped = _stamp_security_frame(_tone_map_frame(fr), "SECURITY SNAPSHOT [ON-DEMAND]", bar_color=(15, 23, 42))
            ok_enc, buf = cv2.imencode(".jpg", stamped, [cv2.IMWRITE_JPEG_QUALITY, 90])
            if not ok_enc:
                return None, "Failed to encode snapshot JPEG."
            return buf.tobytes(), None
        except Exception as e:
            return None, f"Security snapshot error ({e})."
        finally:
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass
            self._cam_lock.release()

    def status_text(self, cfg):
        sec_cam, sec_err = detect_webcam(cfg.get("SECURITY_DEVICE", ""))
        snap_cam, _ = detect_webcam(cfg.get("SNAP_DEVICE", ""))
        armed = self.is_armed()
        with SECURITY_STATE_LOCK:
            st = _atomic_json_read(SECURITY_STATE_PATH, {})
        if sec_cam:
            sec_line = f"Security Cam: {sec_cam['name']} [{'external' if sec_cam['kind'] == 'external' else 'built-in'}] ({sec_cam['path']})"
        else:
            sec_line = f"Security Cam: NOT DETECTED - {sec_err or NO_CAMERA_MSG}"
        if snap_cam:
            snap_line = f"Photo Cam (/snap): {snap_cam['name']} [{'external' if snap_cam['kind'] == 'external' else 'built-in'}] ({snap_cam['path']})"
        else:
            snap_line = "Photo Cam (/snap): NOT DETECTED"
        lines = [
            "vickyhome Security Camera Status",
            "",
            f"Mode: {'ARMED (Monitoring Active)' if armed else 'INACTIVE (Default Standby)'}",
            sec_line,
            snap_line,
        ]
        detected = list_v4l_cameras()
        if detected:
            lines.append(
                "Detected Cameras: " + "; ".join(
                    f"{c['name']} [{'external' if c['kind'] == 'external' else 'built-in'}]" for c in detected
                )
            )
        if armed:
            up_s = max(0, int(time.time() - self._started_at))
            up_txt = f"{up_s // 3600}h {(up_s % 3600) // 60}m" if up_s >= 3600 else f"{up_s // 60}m {up_s % 60}s"
            lines.append(f"Session: Active {up_txt} | Alerts this session: {self._session_events}")
        if self._clip_mode == "fixed":
            clip_txt = f"Clip ~{self._clip_sec}s MP4 + JPEG"
        else:
            clip_txt = (
                f"Clip until {self._idle_sec}s idle (max {self._max_clip_sec // 60} min, "
                f"parts of {self._segment_sec}s) MP4 + JPEG"
            )
        lines.append(f"Settings: Cooldown {self._cooldown_sec}s | {clip_txt}")
        media_dir, max_pct, target_pct, keep_hours, record_mode = _media_settings_from_cfg(cfg)
        if media_dir:
            keep_txt = f", keep {keep_hours:g}h" if keep_hours else ""
            lines.append(
                f"Archive: {media_dir} (oldest auto-deleted at {max_pct:.0f}% disk, "
                f"down to {target_pct:.0f}%{keep_txt})"
            )
        else:
            lines.append("Archive: OFF (SECURITY_MEDIA_ARCHIVE=0 - captures are only sent to Telegram)")
        lines.append(
            f"Record mode: {record_mode.upper()} | "
            f"Telegram notifications: {'ON' if self.get_notify() else 'OFF'}"
        )
        lines.append(
            f"Total Logged Events: {st.get('total_events', 0)} "
            f"(Person: {st.get('person_events', 0)}, Motion: {st.get('motion_events', 0)})"
        )
        last_ev = st.get("last_event")
        if last_ev:
            lines.append(f"Last Event: {last_ev.get('ts', '?')} [{last_ev.get('type', '?')}] - {last_ev.get('detail', '')}")
        else:
            lines.append("Last Event: None recorded yet")
        recent = (st.get("recent_events") or [])[-3:]
        if recent:
            lines.append("")
            lines.append("Recent Detections:")
            for ev in reversed(recent):
                lines.append(f"- {ev.get('ts', '?')} | {ev.get('type', '?')} | {ev.get('detail', '')}")
        lines.append("")
        lines.append("Commands: /security_on | /security_off | /snapshot | /snap")
        return "\n".join(lines)

    def _archive_cctv_segment(self, seg_path, tag="continuous"):
        """Store a 24/7 CCTV segment (continuous/ or motion/) and remove the temp file."""
        try:
            if self._media_dir:
                subdir = os.path.join(self._media_dir, "motion" if tag == "motion" else "continuous")
                archive_security_media_file(
                    seg_path, tag, media_dir=subdir,
                    max_pct=self._media_max_pct, target_pct=self._media_target_pct,
                    keep_hours=self._cctv_keep_hours,
                )
        except Exception as e:
            print(f"[cctv archive error] {e}", file=sys.stderr, flush=True)
        finally:
            try:
                os.remove(seg_path)
            except Exception:
                pass

    def _send_clip_segment(self, token, chat_id, seg_path, caption, part_no):
        """Send one finished video part, re-encoding it first when it exceeds the limit."""
        send_path = seg_path
        reenc_tmps = []
        try:
            if not os.path.exists(seg_path) or os.path.getsize(seg_path) < 512:
                return False
            # Too big for Telegram? Re-encode with lower quality/resolution instead of skipping.
            for crf, scale in _clip_reencode_attempts():
                if not _clip_needs_reencode(os.path.getsize(send_path)):
                    break
                dst = f"{seg_path}.re{crf}.mp4"
                reenc_tmps.append(dst)
                got = _reencode_clip(send_path, dst, crf=crf, scale_factor=scale)
                if got:
                    send_path = got
            size_mb = os.path.getsize(send_path) / (1024.0 * 1024.0)
            if _clip_needs_reencode(os.path.getsize(send_path)):
                self._safe_send(
                    token, chat_id, send_message,
                    f"Security clip part {part_no} skipped: still {size_mb:.0f} MB after re-encoding.",
                )
                return False
            dur = 0.0
            try:
                out = subprocess.run(
                    ["ffprobe", "-v", "error", "-show_entries", "format=duration",
                     "-of", "default=nw=1:nk=1", send_path],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10,
                ).stdout.decode("utf-8", "ignore").strip()
                dur = float(out or 0)
            except Exception:
                dur = 0.0
            with open(send_path, "rb") as f:
                data = f.read()
            if self._media_dir:
                archive_security_media(
                    data, ".mp4", f"clip{part_no:02d}",
                    media_dir=os.path.join(self._media_dir, "motion"),
                    max_pct=self._media_max_pct, target_pct=self._media_target_pct,
                )
            if self.get_notify():
                self._safe_send(
                    token, chat_id, send_video, data,
                    caption=_clip_caption_part(caption, part_no, dur),
                    duration=max(1, int(round(dur))),
                    width=self._clip_w,
                    height=self._clip_h,
                    timeout=120,
                )
            return True
        except Exception as e:
            print(f"[security clip send error] {e}", file=sys.stderr, flush=True)
            return False
        finally:
            for tmp in reenc_tmps + [seg_path]:
                try:
                    os.remove(tmp)
                except Exception:
                    pass

    def _finalize_and_send_clip(self, recorder, token, chat_id, caption, part_start=1):
        parts, err = recorder.finish()
        if err:
            print(f"[security clip error] {err}", file=sys.stderr, flush=True)
        for i, seg in enumerate(parts):
            self._send_clip_segment(token, chat_id, seg, caption, part_start + i)
        recorder.cleanup()

    def _monitor_loop(self, cfg, token, chat_id, resolved, ready_evt, start_status):
        fps = max(3.0, min(10.0, float(cfg.get("SECURITY_FPS", 6.0) or 6.0)))
        cooldown = self._cooldown_sec
        clip_sec = self._clip_sec
        clip_mode = self._clip_mode
        idle_sec = self._idle_sec
        max_clip_sec = self._max_clip_sec
        segment_sec = self._segment_sec
        min_free_mb = self._min_free_mb
        min_area_small = max(180, int(cfg.get("SECURITY_MIN_AREA", 1800) or 1800) // 4)

        # Dynamic resolution: probe what this camera + transport really delivers.
        want = parse_res_spec(cfg.get("SECURITY_STREAM_RES", "auto"))
        stream_w, stream_h = choose_stream_mode(probe_camera_capabilities(resolved), *(want or (0, 0)))
        self._clip_w, self._clip_h = stream_w, stream_h

        stream = None
        recorder = None
        recorder_start_ts = 0.0
        recorder_end_ts = None
        recorder_caption = ""
        part_no = 1
        last_motion_ts = 0.0
        record_mode = self._record_mode
        cctv_rec = None
        cctv_motion = False

        with self._cam_lock:
            try:
                stream, first_fr, open_err = _open_security_stream(
                    resolved, width=stream_w, height=stream_h, fps=fps, retries=2
                )
                if stream is None or first_fr is None:
                    start_status["err"] = open_err or f"cannot open {resolved}"
                    ready_evt.set()
                    return
                with self._lock:
                    self._stream = stream
                start_status["ok"] = True
                ready_evt.set()

                bg_sub = cv2.createBackgroundSubtractorMOG2(history=120, varThreshold=32, detectShadows=True)
                kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
                hog = cv2.HOGDescriptor()
                hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())
                night_auto = str(cfg.get("SECURITY_NIGHT_AUTO", "1")).strip() != "0"
                try:
                    dark_luma = float(cfg.get("SECURITY_DARK_LUMA", 40) or 40)
                    bright_luma = float(cfg.get("SECURITY_BRIGHT_LUMA", 170) or 170)
                except ValueError:
                    dark_luma, bright_luma = 40.0, 170.0

                # 24/7 CCTV mode: one always-on encoder; segments are archived as
                # continuous/, and any segment that saw motion is also kept as motion/.
                if record_mode == "continuous":
                    cctv_rec = _ClipRecorder(
                        stream_w, stream_h, fps=fps, segment_seconds=max(60, segment_sec or 120)
                    )

                # Optional object/animal tagging on motion frames (cv2.dnn, model not bundled).
                obj_detector = None
                obj_model = str(cfg.get("SECURITY_OBJECT_MODEL", "") or "").strip()
                if obj_model:
                    try:
                        obj_detector = load_object_detector(
                            obj_model,
                            str(cfg.get("SECURITY_OBJECT_WEIGHTS", "") or ""),
                            conf=float(cfg.get("SECURITY_OBJECT_CONF", 0.35) or 0.35),
                            classes=tuple(
                                k.strip().lower()
                                for k in str(cfg.get("SECURITY_OBJECT_CLASSES", "")).split(",")
                                if k.strip()
                            ),
                        )
                    except (TypeError, ValueError):
                        obj_detector = None
                    if obj_detector is not None:
                        print(f"[objects] detector loaded: {obj_model}", file=sys.stderr, flush=True)

                pre_buf = deque(maxlen=max(6, int(round(fps * 1.8))))
                warmup_left = 10
                motion_hits = 0
                motion_tracks = []
                pending_fr = first_fr

                while not self._stop_evt.is_set():
                    if pending_fr is not None:
                        ok, frame = True, pending_fr
                        pending_fr = None
                    else:
                        ok, frame = stream.read()
                    t_loop = time.time()

                    if not ok or frame is None:
                        if self._stop_evt.is_set():
                            break
                        # Transient USB/camera hiccups are common: reopen before giving up.
                        reopen_err = "no frames"
                        recovered = False
                        for _attempt in range(3):
                            time.sleep(1.5)
                            if self._stop_evt.is_set():
                                break
                            try:
                                stream.close()
                            except Exception:
                                pass
                            new_stream, new_fr, open_err = _open_security_stream(
                                resolved, width=stream_w, height=stream_h, fps=fps, retries=1
                            )
                            if new_stream is not None and new_fr is not None:
                                stream = new_stream
                                with self._lock:
                                    self._stream = stream
                                pending_fr = new_fr
                                recovered = True
                                break
                            reopen_err = open_err or reopen_err
                        if not recovered:
                            if not self._stop_evt.is_set():
                                self._safe_send(
                                    token,
                                    chat_id,
                                    send_message,
                                    f"Security Alert: USB webcam stream ended ({resolved}: {reopen_err}). Disarming.",
                                )
                            break
                        print(f"[security] stream recovered after reopen ({resolved})", file=sys.stderr, flush=True)
                        continue

                    with self._frame_lock:
                        self._latest_frame = frame.copy()
                        self._latest_ts = t_loop

                    pre_buf.append((t_loop, frame.copy()))

                    if cctv_rec is not None:
                        cctv_rec.write_frame(frame)

                    # Active clip recording phase - write the frame only; the stop
                    # decision happens after motion analysis so motion extends the clip.
                    if recorder is not None:
                        rec_fr = _stamp_security_frame(frame, "RECORDING SECURITY CLIP", bar_color=(127, 29, 29))
                        recorder.write_frame(rec_fr)

                    # OpenCV motion + conditional HOG person detection
                    small = cv2.resize(frame, (320, 240))
                    gray_small = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
                    mean_luma = float(gray_small.mean())
                    is_dark, area_mult, use_hog = _night_detection_params(mean_luma, dark_luma, night_auto)
                    fg_cut, bright_area_mult = _adaptive_fg_threshold(mean_luma, dark_luma, bright_luma)
                    if is_dark:
                        # Low light: normalize contrast + stronger blur to suppress gain noise
                        blur = cv2.GaussianBlur(_get_clahe().apply(gray_small), (7, 7), 0)
                    else:
                        blur = cv2.GaussianBlur(small, (5, 5), 0)
                    fg = bg_sub.apply(blur, learningRate=0.08 if warmup_left > 0 else 0.015)

                    if warmup_left > 0:
                        warmup_left -= 1
                        continue

                    fg_bin = ((fg > fg_cut).astype(np.uint8)) * 255
                    fg_bin = cv2.erode(fg_bin, kernel, iterations=1)
                    fg_bin = cv2.dilate(fg_bin, kernel, iterations=2)
                    cnt_res = cv2.findContours(fg_bin, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                    contours = cnt_res[0] if len(cnt_res) == 2 else cnt_res[1]

                    # Detection runs on a 320x240 resize; scale boxes back to the real
                    # stream size (dynamic resolution: 640x480, 1280x720, ...).
                    sx = frame.shape[1] / 320.0
                    sy = frame.shape[0] / 240.0
                    motion_boxes = []
                    total_area = 0.0
                    eff_min_area = min_area_small * area_mult * bright_area_mult
                    for c in contours:
                        area = cv2.contourArea(c)
                        if area < eff_min_area:
                            continue
                        total_area += area
                        x, y, bw, bh = cv2.boundingRect(c)
                        motion_boxes.append((int(x * sx), int(y * sy), int(bw * sx), int(bh * sy)))

                    # Wind/leaves flicker without coherent movement: only blobs that
                    # persist and actually shift are treated as motion.
                    motion_tracks, motion_boxes = _update_motion_tracks(motion_tracks, motion_boxes)

                    motion_frac = total_area / float(320 * 240)
                    if motion_boxes and motion_frac < 0.90:
                        motion_hits += 1
                        last_motion_ts = t_loop
                        if cctv_rec is not None:
                            cctv_motion = True
                    else:
                        motion_hits = 0

                    # Dispatch finished CCTV segments (archive off the capture loop)
                    if cctv_rec is not None:
                        for seg in cctv_rec.take_ready_segments():
                            threading.Thread(
                                target=self._archive_cctv_segment,
                                args=(seg, "motion" if cctv_motion else "continuous"),
                                daemon=True,
                            ).start()
                            cctv_motion = False

                    if (
                        motion_hits >= 2
                        and recorder is None
                        and (t_loop - self._last_alert_ts) >= cooldown
                    ):
                        motion_hits = 0
                        self._last_alert_ts = t_loop
                        self._session_events += 1

                        if use_hog:
                            rects, weights = hog.detectMultiScale(
                                small, winStride=(8, 8), padding=(4, 4), scale=1.08
                            )
                        else:
                            rects, weights = [], None  # dark frame: HOG can't see texture
                        person_boxes = []
                        if len(rects) > 0:
                            w_arr = list(weights) if weights is not None else []
                            for idx_r, (rx, ry, rw, rh) in enumerate(rects):
                                wt = float(np.asarray(w_arr[idx_r]).item()) if idx_r < len(w_arr) else 1.0
                                if wt >= 0.25:
                                    person_boxes.append((int(rx * sx), int(ry * sy), int(rw * sx), int(rh * sy)))

                        obj_labels = []
                        obj_boxes = []
                        if obj_detector is not None:
                            t_obj = time.time()
                            try:
                                for label, _oconf, (ox1, oy1, ox2, oy2) in obj_detector.detect(frame):
                                    obj_labels.append(label.upper())
                                    obj_boxes.append((ox1, oy1, ox2 - ox1, oy2 - oy1, label.upper(), (244, 114, 182)))
                            except Exception as oe:
                                print(f"[objects] detect error: {oe}", file=sys.stderr, flush=True)
                            infer_ms = (time.time() - t_obj) * 1000.0
                            if infer_ms > 500:
                                print(f"[objects] slow inference: {infer_ms:.0f} ms", file=sys.stderr, flush=True)

                        draw_boxes = []
                        for x, y, bw, bh in motion_boxes[:5]:
                            draw_boxes.append((x, y, bw, bh, "MOTION", (0, 195, 255)))
                        for x, y, bw, bh in person_boxes[:4]:
                            draw_boxes.append((x, y, bw, bh, "PERSON", (34, 197, 94)))
                        draw_boxes.extend(obj_boxes[:6])

                        ev_type = "PERSON" if person_boxes else ("OBJECT" if obj_boxes else "MOTION")
                        ts_disp = datetime.datetime.now().strftime("%d %b %Y, %I:%M:%S %p")
                        detail_s = (
                            f"{len(person_boxes)} person box(es), {len(motion_boxes)} motion zone(s), "
                            f"coverage={motion_frac * 100:.1f}%"
                            + (f" objects={','.join(sorted(set(obj_labels)))}" if obj_labels else "")
                            + (" \u00b7 night" if is_dark else "")
                        )
                        banner = (
                            f"PERSON DETECTED ({len(person_boxes)})"
                            if person_boxes
                            else f"MOTION DETECTED ({motion_frac * 100:.1f}%)"
                        )
                        annotated = _stamp_security_frame(_tone_map_frame(frame), banner, bar_color=(153, 27, 27), boxes=draw_boxes)
                        ok_jpg, jpg_buf = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, 85])
                        snap_caption = f"SECURITY ALERT: {banner}\nTime: {ts_disp}\nCamera: USB HD Webcam"
                        if obj_labels:
                            snap_caption += f"\nObjects: {', '.join(sorted(set(obj_labels)))}"
                        threading.Thread(
                            target=push_dash_security_alert,
                            args=(cfg, f"{banner} ({ts_disp[-11:]})", "SECURITY", "urgent", 90),
                            daemon=True,
                        ).start()
                        if ok_jpg:
                            if self._media_dir:
                                threading.Thread(
                                    target=archive_security_media,
                                    args=(jpg_buf.tobytes(), ".jpg", ev_type.lower()),
                                    kwargs={
                                        "media_dir": os.path.join(self._media_dir, "motion"),
                                        "max_pct": self._media_max_pct,
                                        "target_pct": self._media_target_pct,
                                    },
                                    daemon=True,
                                ).start()
                            try:
                                # Keep the last alert frame for the Security wall slide
                                snap_path = os.path.join(SECURITY_WORK_DIR, "last_snapshot.jpg")
                                tmp_path = snap_path + ".tmp"
                                with open(tmp_path, "wb") as f:
                                    f.write(jpg_buf.tobytes())
                                os.replace(tmp_path, snap_path)
                            except Exception as se:
                                print(f"[security snapshot save error] {se}", file=sys.stderr, flush=True)
                            if self.get_notify():
                                threading.Thread(
                                    target=self._safe_send,
                                    args=(token, chat_id, send_photo, jpg_buf.tobytes()),
                                    kwargs={"caption": snap_caption},
                                    daemon=True,
                                ).start()

                        _append_security_event(ev_type, detail_s, snapshot_sent=ok_jpg, clip_sec=clip_sec)

                        try:
                            rec = _ClipRecorder(frame.shape[1], frame.shape[0], fps=fps, segment_seconds=segment_sec)
                            for _, p_fr in list(pre_buf)[:-1]:
                                rec.write_frame(_stamp_security_frame(p_fr, "PRE-EVENT BUFFER", bar_color=(30, 41, 59)))
                            rec.write_frame(annotated)
                            recorder = rec
                            recorder_start_ts = t_loop
                            last_motion_ts = t_loop
                            part_no = 1
                            recorder_end_ts = (t_loop + max(3.5, float(clip_sec) - 1.5)) if clip_mode == "fixed" else None
                            recorder_caption = f"Security Clip | {ev_type} @ {ts_disp}"
                        except Exception as e:
                            print(f"[security recorder start error] {e}", file=sys.stderr, flush=True)

                    # Send finished video parts and decide whether the recording stops
                    # (fixed duration, motion idle timeout, max length or low disk).
                    if recorder is not None:
                        for seg in recorder.take_ready_segments():
                            threading.Thread(
                                target=self._send_clip_segment,
                                args=(token, chat_id, seg, recorder_caption, part_no),
                                daemon=True,
                            ).start()
                            part_no += 1
                        fixed_end = recorder_end_ts if clip_mode == "fixed" else None
                        stop_now = self._stop_evt.is_set() or _clip_should_stop(
                            t_loop, recorder_start_ts, last_motion_ts, idle_sec, max_clip_sec,
                            fixed_end_ts=fixed_end,
                        )
                        if not stop_now and _clip_disk_low(min_free_mb):
                            stop_now = True
                            self._safe_send(
                                token, chat_id, send_message,
                                f"Security recording stopped: free disk below {min_free_mb} MB.",
                            )
                        if stop_now:
                            rec_done = recorder
                            cap_done = recorder_caption
                            p_no = part_no
                            recorder = None
                            threading.Thread(
                                target=self._finalize_and_send_clip,
                                args=(rec_done, token, chat_id, cap_done, p_no),
                                daemon=True,
                            ).start()
            except Exception as e:
                print(f"[security monitor error] {e}", file=sys.stderr, flush=True)
                start_status["err"] = str(e)
                ready_evt.set()
            finally:
                if cctv_rec is not None:
                    try:
                        rem_segs, _err = cctv_rec.finish()
                        for seg in rem_segs:
                            self._archive_cctv_segment(seg, "motion" if cctv_motion else "continuous")
                            cctv_motion = False
                        cctv_rec.cleanup()
                    except Exception as ce:
                        print(f"[cctv finalize error] {ce}", file=sys.stderr, flush=True)
                if recorder is not None:
                    self._finalize_and_send_clip(
                        recorder,
                        token,
                        chat_id,
                        recorder_caption or "Security Clip (stopped)",
                        part_no,
                    )
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
                with self._lock:
                    self._stream = None
                    self._armed = False
                _set_security_armed_flag(False)


SECURITY_MONITOR = SecurityMonitor()


def cmd_help(_cfg):
    return (
        f"vickyhome Telegram Bot v{BOT_VERSION} (Interactive Remote + Security)\n\n"
        "Interactive Remote & Wall Dashboard:\n"
        "/menu (or /dash) - Open tap-button Remote Panel (Play, Pause, Slides, Security)\n"
        "/play / /pause - Explicitly Play or Pause wall slide rotation\n"
        "/slide <1-6|name|next|prev|play|pause> - Switch or control slides\n"
        "/theme <auto|day|evening|night|oled> - Change display theme\n"
        "/celebrate <auto|newyear|christmas|diwali|pongal|tricolor|eid|birthday|off> - Festival theme & fireworks\n"
        "/heal [report|ai] - AI Auto-Healer status, history & live health audit\n"
        "/banner <text|clear> - Show banner (!prefix = urgent red)\n"
        "/brightness <20-100> - Adjust wall screen brightness\n"
        "/timer <mins|cancel> - Start/cancel wall countdown timer\n"
        "/night <on|off|toggle> - Minimal Night Clock screen\n"
        "/radar [5|10|25|50|100|in|out] - Flight radar range & zoom\n"
        "/location [lat,lon|clear] - Share current location (or send a Telegram Location pin)\n"
        "/ops - Remote maintenance menu (update, backup, cleanup, reload camera, restart, reboot)\n\n"
        "Security Camera (Auto-detect: external USB webcam, then built-in):\n"
        "/security_on (or send 'security') - Arm motion & person detection\n"
        "/security_off - Disarm monitoring & turn camera off\n"
        "/security_notify <on|off> - Telegram notifications (local recording continues)\n"
        "/security_status - Check armed status, cameras & event log\n"
        "/snapshot - Capture instant security photo from auto-detected webcam\n\n"
        "System, AI & Sky:\n"
        "/health - Unified 0-100 server health score & active warnings\n"
        "/snap - Capture live photo from auto-detected webcam\n"
        "/ai <question> - Ask Gemini AI (or send plain text)\n"
        "/clear - Clear short-term AI chat memory\n"
        "/flights - Live planes within 10 km of Chennai\n"
        "/recap - Today's 10 km flight recap & special sightings\n"
        "/sky - Local sky: Sun/Moon, ISS overhead & ISRO\n"
        "/briefing - Local weather, server health & AdGuard summary\n"
        "/status - Full server health overview\n"
        "/temp - CPU & thermal sensor temps\n"
        "/ram - RAM, swap & top memory apps\n"
        "/top - Top CPU processes\n"
        "/disk - Disk & storage space\n"
        "/services - Service & daemon statuses\n"
        "/adguard - AdGuard Home DNS & block stats\n"
        "/technews [on|off|feeds] - Tech/AI/OSS news digest (hourly push)\n"
        "/trending - Top GitHub repos of the week (Sunday digest)\n"
        "/help - Show this command list"
    )


SLIDE_ALIASES = {
    "1": 0, "main": 0, "home": 0, "clock": 0,
    "2": 4, "sky": 4, "iss": 4, "space": 4, "dome": 4,
    "3": 5, "flight": 5, "flights": 5, "radar": 5,
    "7": 7, "security": 7, "sec": 7, "camera": 7,
}


def dash_api(cfg, path, method="GET", payload=None, timeout=4):
    dash_url = cfg.get("DASH_URL", "http://127.0.0.1:8765").rstrip("/")
    dash_tok = cfg.get("DASH_TOKEN", "")
    if not dash_url or not dash_tok:
        return None, "DASH_URL or DASH_TOKEN not configured in /etc/vickyhome-tgbot.conf"
    q = urllib.parse.urlencode({"token": dash_tok})
    sep = "&" if "?" in path else "?"
    url = f"{dash_url}{path}{sep}{q}"
    headers = {"X-Dash-Token": dash_tok, "Connection": "close"}
    body = None
    if method.upper() == "POST":
        body = json.dumps(payload or {}).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8")), None
    except urllib.error.HTTPError as e:
        return None, f"Dashboard HTTP {e.code}"
    except Exception as e:
        return None, f"Dashboard unreachable ({e})"


def push_dash_security_alert(cfg, message, kind="SECURITY", priority="urgent", duration=90):
    dash_api(
        cfg,
        "/api/alert/security",
        method="POST",
        payload={"message": message, "kind": kind, "priority": priority, "duration": duration},
        timeout=3,
    )


def cmd_dash(cfg):
    data, err = dash_api(cfg, "/api/status", method="GET")
    if err:
        return f"Wall Dashboard offline: {err}"
    sys_d = data.get("system") or {}
    w_d = data.get("weather") or {}
    bri = int(round(float(data.get("brightness", 1.0)) * 100))
    tmr = data.get("timer_remaining")
    tmr_line = f"\nTimer: {tmr // 60:02d}:{tmr % 60:02d}" if tmr is not None else ""
    sleep_tag = " [NIGHT CLOCK]" if data.get("night_sleep") else ""
    pause_tag = " [PAUSED]" if data.get("rotation_paused") else ""
    cel_mode = str(data.get("celebration_mode", "auto")).upper()
    return (
        f"Wall Dashboard v{data.get('version', '?')}\n"
        f"Health: {data.get('health_score', '--')}/100 ({data.get('health_grade', '--')})\n"
        f"Slide: {data.get('active_page_name', '--')}{pause_tag}{sleep_tag}\n"
        f"Celebration: {cel_mode}\n"
        f"Theme: {str(data.get('theme', 'auto')).upper()} | Brightness: {bri}%\n"
        f"Weather: {w_d.get('temp', '--')} ({w_d.get('cond', '--')})\n"
        f"System: CPU {sys_d.get('cpu_percent', '--')}% ({sys_d.get('cpu_temp', '--')}C) | "
        f"RAM {sys_d.get('ram_percent', '--')}% | Disk {sys_d.get('disk_free_gb', '--')} GB free"
        f"{tmr_line}"
    )


def cmd_health(cfg):
    data, err = dash_api(cfg, "/api/health", method="GET")
    if not err and isinstance(data, dict):
        issues = data.get("issues") or []
        svcs = data.get("services") or {}
        down = [k for k, ok in svcs.items() if not ok]
        lines = [
            f"vickyhome Health Score: {data.get('score', '--')}/100 ({data.get('grade', '--')})",
            f"CPU: {data.get('cpu_percent', '--')}% ({data.get('cpu_temp', '--')}C) | RAM: {data.get('ram_percent', '--')}% | Disk: {data.get('disk_percent', '--')}%",
            f"Internet: {data.get('inet_ping', '--')} | Uptime: {data.get('uptime_str', '--')}",
            f"Security Cam: {'ARMED' if data.get('security_armed') else 'Standby'}",
        ]
        if issues:
            lines.append("Warnings: " + "; ".join(issues))
        else:
            lines.append("Warnings: None (all systems healthy)")
        if down:
            lines.append("Down services: " + ", ".join(down))
        return "\n".join(lines)

    # Local fallback if dashboard is closed
    uptime_s, load_s = read_uptime_load()
    temps = read_temps()
    mem = read_memory()
    down = [lbl for lbl, unit in MONITORED_SERVICES if service_state(unit) != "active"]
    lines = [
        "vickyhome Health (local fallback — dashboard offline)",
        f"Uptime: {uptime_s} | Load: {load_s}",
        f"RAM: {mem.get('used_mb', '?')}/{mem.get('total_mb', '?')} MB ({mem.get('pct', '?')}%)",
    ]
    if temps:
        lines.append(f"Temp: {temps[0][0]} = {temps[0][1]:.1f}C")
    lines.append("Down services: " + (", ".join(down) if down else "None"))
    return "\n".join(lines)


def dash_set_rotation(cfg, paused):
    """Explicitly set dashboard rotation paused=True (Pause) or paused=False (Play)."""
    res, err = dash_api(cfg, "/api/rotate/set", method="POST", payload={"paused": bool(paused)})
    if not err and isinstance(res, dict) and not res.get("error"):
        return res.get("status", "Rotation paused" if paused else "Rotation playing")
    # Graceful fallback for older v1.2/v1.3 dashboards that only have /api/rotate/toggle
    st, st_err = dash_api(cfg, "/api/status", method="GET")
    if st_err:
        return f"Dashboard error: {st_err}"
    cur_paused = bool(st.get("rotation_paused", False))
    if cur_paused == bool(paused):
        return "Already paused" if paused else "Already playing"
    res2, err2 = dash_api(cfg, "/api/rotate/toggle", method="POST", payload={})
    if err2:
        return f"Dashboard error: {err2}"
    return "Rotation paused" if paused else "Rotation playing"


def cmd_play(cfg):
    return dash_set_rotation(cfg, paused=False)


def cmd_pause(cfg):
    return dash_set_rotation(cfg, paused=True)


def cmd_slide(cfg, arg):
    tok = (arg or "").strip().lower()
    if not tok:
        return "Usage: /slide <1-4 | main | sky | flight | security | next | prev | play | pause>"
    if tok in ("next", "prev", "previous"):
        delta = 1 if tok == "next" else -1
        res, err = dash_api(cfg, "/api/page/step", method="POST", payload={"delta": delta})
        return f"Dashboard error: {err}" if err else res.get("status", "Updated slide")
    if tok in ("play", "resume", "start"):
        return dash_set_rotation(cfg, paused=False)
    if tok in ("pause", "stop"):
        return dash_set_rotation(cfg, paused=True)
    if tok == "toggle":
        res, err = dash_api(cfg, "/api/rotate/toggle", method="POST", payload={})
        return f"Dashboard error: {err}" if err else res.get("status", "Toggled rotation")
    if tok in SLIDE_ALIASES:
        res, err = dash_api(cfg, "/api/page", method="POST", payload={"page": SLIDE_ALIASES[tok]})
        if err:
            return f"Dashboard error: {err}"
        if isinstance(res, dict) and res.get("error"):
            return res["error"]
        return res.get("status", "Switched slide") if isinstance(res, dict) else "Switched slide"
    return "Unknown slide. Use 1-4, main, sky, flight, security, next, prev, play, or pause."


def cmd_radar(cfg, arg):
    a = (arg or "").strip().lower()
    if a in ("in", "+", "zoom in", "zoom_in"):
        payload = {"step": 1}
    elif a in ("out", "-", "zoom out", "zoom_out"):
        payload = {"step": -1}
    elif a:
        try:
            payload = {"km": float(a)}
        except ValueError:
            return "Usage: /radar [5|10|25|50|100] | in | out"
    else:
        st, err = dash_api(cfg, "/api/flights", method="GET")
        if err:
            return f"Dashboard error: {err}"
        try:
            cur = f"{float(st.get('radius_km', 0)):g}"
        except (TypeError, ValueError):
            cur = str(st.get("radius_km", "--"))
        return f"Radar range: {cur} km\nUse /radar 5 | 10 | 25 | 50 | 100 | in | out"
    res, err = dash_api(cfg, "/api/flights/radius", method="POST", payload=payload)
    if err:
        return f"Dashboard error: {err}"
    if isinstance(res, dict) and res.get("error"):
        return res["error"]
    return res.get("status", "Radar updated") if isinstance(res, dict) else "Radar updated"


def cmd_location(cfg, arg):
    a = (arg or "").strip()
    if a.lower() in ("clear", "reset", "home", "off"):
        res, err = dash_api(cfg, "/api/location", method="POST", payload={"clear": True})
        return f"Dashboard error: {err}" if err else res.get("status", "Location reset")
    if a:
        parts = a.replace(" ", ",").split(",")
        try:
            lat, lon = float(parts[0]), float(parts[1])
        except (IndexError, ValueError):
            return "Usage: /location <lat>,<lon> | /location clear - or send a Telegram Location pin"
        res, err = dash_api(cfg, "/api/location", method="POST", payload={"lat": lat, "lon": lon})
        if err:
            return f"Dashboard error: {err}"
        return res.get("status", "Location set") if isinstance(res, dict) else "Location set"
    st, err = dash_api(cfg, "/api/location", method="GET")
    if err:
        return f"Dashboard error: {err}"
    src = "shared" if st.get("override") else "home"
    try:
        coords = f"{float(st.get('lat')):.4f}, {float(st.get('lon')):.4f}"
    except (TypeError, ValueError):
        coords = "--"
    exp = st.get("expires_in_hours")
    if src == "shared" and exp is not None:
        valid = f"expires in {exp}h"
    else:
        valid = f"valid for {st.get('ttl_hours')}h after sharing"
    return (
        f"Location: {st.get('name')} ({coords}) [{src}]\n"
        f"{valid} | Send a Location pin, /location <lat>,<lon> or /location clear"
    )


def cmd_theme(cfg, arg):
    th = (arg or "").strip().lower()
    if th not in ("auto", "day", "evening", "night", "oled"):
        return "Usage: /theme <auto | day | evening | night | oled>"
    res, err = dash_api(cfg, "/api/theme", method="POST", payload={"theme": th})
    return f"Dashboard error: {err}" if err else res.get("status", f"Theme set to {th}")


def cmd_celebrate(cfg, arg):
    # Normalize: drop invisible Unicode chars (zero-width spaces from mobile keyboards/
    # autocorrect) so "/celebrate newyear" never looks invalid on the first try.
    raw = (arg or "").strip().lower()
    mode = "".join(ch for ch in raw if ch.isprintable()).strip()
    mode = {"new year": "newyear", "new_year": "newyear", "new-year": "newyear", "xmas": "christmas"}.get(mode, mode)
    valid = ("auto", "newyear", "christmas", "diwali", "pongal", "tricolor", "eid", "birthday", "festival", "off")
    if mode not in valid:
        return "Usage: /celebrate <auto | newyear | christmas | diwali | pongal | tricolor | eid | birthday | off>"
    res, err = dash_api(cfg, "/api/celebration", method="POST", payload={"mode": mode})
    return f"Dashboard error: {err}" if err else res.get("status", f"Celebration set to {mode}")


def cmd_heal(cfg, arg=""):
    sub = (arg or "").strip().lower()
    healer_bin = "/usr/local/bin/vickyhome-ai-healer.py"
    state_path = "/var/lib/vickyhome-ai-healer/state.json"

    if sub in ("report", "history", "log", "logs"):
        if os.path.isfile(state_path):
            try:
                with open(state_path, "r", encoding="utf-8") as f:
                    st = json.load(f)
                ts = st.get("last_check_ts", 0)
                when = datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S") if ts else "never"
                lines = [
                    "🩺 VickyHome AI Auto-Healer Report",
                    f"Last Check: {when} ({st.get('last_status', 'unknown')})",
                    f"Last Brain: {st.get('last_provider', 'Local SRE Engine')}",
                ]
                hist = st.get("history") or []
                if hist:
                    lines.append("\nRecent Auto-Heal Events:")
                    for h in hist[-6:]:
                        acts = ", ".join(h.get("actions") or [])
                        lines.append(f"• {h.get('ts')} [{h.get('severity')}] {h.get('summary')}" + (f" -> {acts}" if acts else ""))
                else:
                    lines.append("\nNo abnormalities recorded — server has stayed healthy!")
                return "\n".join(lines)
            except Exception as e:
                return f"Could not read healer state: {e}"
        return "AI Auto-Healer has not recorded a check yet. Run install_ai_healer.sh first."

    if os.path.isfile(healer_bin):
        try:
            proc = subprocess.run(
                ["/usr/bin/python3", "-B", healer_bin, "--check-only"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                universal_newlines=True,
                timeout=20,
            )
            out = (proc.stdout or "").strip()
            if sub == "ai" and out:
                ai_reply = ask_gemini(
                    cfg,
                    "Review this live home server health report and reply in 4 short bullet points "
                    "(overall health, any risk, quick tip):\n" + out,
                )
                return out + "\n\n🤖 AI Summary:\n" + ai_reply
            if out:
                return out
        except Exception as e:
            return f"AI Healer check error: {e}"

    return "AI Auto-Healer is not installed yet (/usr/local/bin/vickyhome-ai-healer.py)."


def cmd_banner(cfg, arg):
    txt = (arg or "").strip()
    if not txt:
        return "Usage: /banner <message>  (prefix with ! for urgent red, or /banner clear)"
    if txt.lower() in ("clear", "off", "none"):
        res, err = dash_api(cfg, "/api/message/clear", method="POST", payload={})
        return f"Dashboard error: {err}" if err else res.get("status", "Banner cleared")
    prio = "info"
    if txt.startswith("!"):
        prio = "urgent"
        txt = txt[1:].strip()
    elif txt.startswith("?"):
        prio = "warn"
        txt = txt[1:].strip()
    res, err = dash_api(cfg, "/api/message", method="POST", payload={"text": txt[:160], "duration": 180, "priority": prio})
    return f"Dashboard error: {err}" if err else res.get("status", "Banner displayed")


def cmd_brightness(cfg, arg):
    raw = (arg or "").strip().rstrip("%")
    try:
        pct = int(raw)
    except ValueError:
        return "Usage: /brightness <20-100>"
    pct = max(20, min(100, pct))
    res, err = dash_api(cfg, "/api/brightness", method="POST", payload={"level": round(pct / 100.0, 2)})
    return f"Dashboard error: {err}" if err else res.get("status", f"Brightness set to {pct}%")


def cmd_timer(cfg, arg):
    raw = (arg or "").strip().lower()
    if not raw:
        return "Usage: /timer <minutes>  (e.g. /timer 10) or /timer cancel"
    if raw in ("cancel", "stop", "off", "clear"):
        res, err = dash_api(cfg, "/api/timer/cancel", method="POST", payload={})
        return f"Dashboard error: {err}" if err else res.get("status", "Timer canceled")
    try:
        mins = float(raw.rstrip("m"))
        secs = max(5, min(10800, int(round(mins * 60))))
    except ValueError:
        return "Usage: /timer <minutes> or /timer cancel"
    res, err = dash_api(cfg, "/api/timer", method="POST", payload={"seconds": secs})
    return f"Dashboard error: {err}" if err else res.get("status", "Timer started")


def cmd_night(cfg, arg):
    raw = (arg or "").strip().lower()
    if raw in ("on", "sleep", "1", "true"):
        payload = {"enabled": True}
    elif raw in ("off", "wake", "0", "false"):
        payload = {"enabled": False}
    else:
        payload = {}
    res, err = dash_api(cfg, "/api/night_sleep", method="POST", payload=payload)
    return f"Dashboard error: {err}" if err else res.get("status", "Night clock updated")


def build_dash_keyboard():
    return {
        "inline_keyboard": [
            [
                {"text": "◀ Prev", "callback_data": "dash:prev"},
                {"text": "▶ Play", "callback_data": "dash:play"},
                {"text": "⏸ Pause", "callback_data": "dash:pause"},
                {"text": "Next ▶", "callback_data": "dash:next"},
            ],
            [
                {"text": "Main", "callback_data": "dash:p0"},
                {"text": "Sky", "callback_data": "dash:p4"},
                {"text": "Radar", "callback_data": "dash:p5"},
                {"text": "Night Clock", "callback_data": "dash:night"},
            ],
            [
                {"text": "🔄 Refresh", "callback_data": "dash:refresh"},
            ],
            [
                {"text": "🎆 2027 Fireworks", "callback_data": "cel:newyear"},
                {"text": "🎄 Christmas", "callback_data": "cel:christmas"},
                {"text": "✨ Auto Event", "callback_data": "cel:auto"},
            ],
            [
                {"text": "Sec ON", "callback_data": "sec:on"},
                {"text": "Sec OFF", "callback_data": "sec:off"},
                {"text": "🩺 AI Health", "callback_data": "heal:check"},
            ],
            [
                {"text": "📷 Snap", "callback_data": "cam:snap"},
                {"text": "🛡 Snapshot", "callback_data": "cam:snapshot"},
            ],
        ]
    }


def parse_security_schedule(spec):
    """Parse 'HH:MM-HH:MM' into ((sh, sm), (eh, em)) or return None if disabled/invalid."""
    s = (spec or "").strip()
    if not s or "-" not in s:
        return None
    parts = s.split("-", 1)
    try:
        sh, sm = [int(x) for x in parts[0].strip().split(":", 1)]
        eh, em = [int(x) for x in parts[1].strip().split(":", 1)]
        if 0 <= sh <= 23 and 0 <= sm <= 59 and 0 <= eh <= 23 and 0 <= em <= 59:
            return (sh * 60 + sm, eh * 60 + em)
    except Exception:
        pass
    return None


def is_in_schedule(now_minutes, start_minutes, end_minutes):
    if start_minutes == end_minutes:
        return False
    if start_minutes < end_minutes:
        return start_minutes <= now_minutes < end_minutes
    return now_minutes >= start_minutes or now_minutes < end_minutes


def security_schedule_worker(cfg, token, chat_id):
    sched = parse_security_schedule(cfg.get("SECURITY_SCHEDULE", ""))
    if not sched:
        return
    start_m, end_m = sched
    prev_in = None
    while True:
        try:
            now = datetime.datetime.now()
            cur_m = now.hour * 60 + now.minute
            in_win = is_in_schedule(cur_m, start_m, end_m)
            if prev_in is None:
                prev_in = in_win
                # Started inside the window: arm right away instead of waiting for the next edge.
                if in_win and not SECURITY_MONITOR.is_armed():
                    ok, msg = SECURITY_MONITOR.arm(cfg, token, chat_id)
                    if ok:
                        send_message(token, chat_id, f"[Scheduled Security] Auto-armed ({cfg.get('SECURITY_SCHEDULE')}).\n{msg}")
            elif in_win and not prev_in:
                prev_in = True
                if not SECURITY_MONITOR.is_armed():
                    ok, msg = SECURITY_MONITOR.arm(cfg, token, chat_id)
                    if ok:
                        send_message(token, chat_id, f"[Scheduled Security] Auto-armed ({cfg.get('SECURITY_SCHEDULE')}).\n{msg}")
            elif not in_win and prev_in:
                prev_in = False
                if SECURITY_MONITOR.is_armed():
                    msg = SECURITY_MONITOR.disarm()
                    send_message(token, chat_id, f"[Scheduled Security] Auto-disarmed.\n{msg}")
        except Exception as e:
            _log_throttled("sec_sched", f"[security schedule error] {e}", min_interval=300)
        time.sleep(60)


def cmd_temp(_cfg):
    temps = read_temps()
    uptime_str, load_str = read_uptime_load()
    mhz_list = []
    try:
        with open("/proc/cpuinfo", "r", encoding="utf-8") as f:
            for line in f:
                if line.lower().startswith("cpu mhz"):
                    mhz_list.append(float(line.split(":", 1)[1].strip()))
    except Exception:
        pass

    lines = ["vickyhome Temperature & CPU", ""]
    if temps:
        max_t = max(t for _, t in temps)
        badge = "Cool" if max_t < 60 else ("Warm" if max_t < 75 else "HOT!")
        lines.append(f"Status: {badge} (peak {max_t:.1f} C)")
        for name, val in temps:
            lines.append(f"- {name}: {val:.1f} C")
    else:
        lines.append("No thermal sensors found.")

    if mhz_list:
        lines.append(f"CPU Freq: {', '.join(f'{m:.0f} MHz' for m in mhz_list)}")
    lines.append(f"Load (1/5/15m): {load_str}")
    lines.append(f"Uptime: {uptime_str}")
    return "\n".join(lines)


def cmd_ram(_cfg):
    mem, swap = read_memory()
    _, ps_out, _ = run_cmd(["ps", "-eo", "pid,user,%mem,rss,comm", "--sort=-rss"])
    top_lines = ps_out.splitlines()[1:6]
    lines = ["vickyhome Memory & Top Apps", ""]
    if mem:
        lines.append(f"RAM: {mem['used']} / {mem['total']} MiB used ({mem['avail']} MiB available)")
    if swap:
        lines.append(f"Swap: {swap['used']} / {swap['total']} MiB used")
    lines.append("")
    lines.append("Top 5 by RAM:")
    for row in top_lines:
        parts = row.split(None, 4)
        if len(parts) == 5:
            _pid, user, pmem, rss_kb, comm = parts
            rss_mb = int(rss_kb) / 1024.0
            lines.append(f"- {comm} ({user}): {rss_mb:.1f} MiB [{pmem}%]")
    return "\n".join(lines)


def cmd_top(_cfg):
    _, ps_cpu, _ = run_cmd(["ps", "-eo", "pid,user,%cpu,%mem,comm", "--sort=-%cpu"])
    lines = ["vickyhome Top CPU Processes", ""]
    for row in ps_cpu.splitlines()[1:6]:
        parts = row.split(None, 4)
        if len(parts) == 5:
            _pid, user, pcpu, pmem, comm = parts
            lines.append(f"- {comm} ({user}): CPU {pcpu}% | RAM {pmem}%")
    return "\n".join(lines)


def cmd_disk(_cfg):
    _, df_out, _ = run_cmd(["df", "-h", "-x", "tmpfs", "-x", "devtmpfs", "-x", "overlay"])
    _, lsblk_out, _ = run_cmd(["lsblk", "-o", "NAME,SIZE,MOUNTPOINT"])
    return f"vickyhome Storage\n\n{df_out}\n\nBlock Devices:\n{lsblk_out}"


def cmd_services(_cfg):
    lines = ["vickyhome Services", ""]
    for label, unit in MONITORED_SERVICES:
        st = service_state(unit)
        icon = "OK" if st == "active" else st.upper()
        lines.append(f"- {label} ({unit}): {icon}")

    rc_dash, dash_pid, _ = run_cmd(["pgrep", "-f", "/home/vicky/newdash25.py"])
    lines.append(
        f"- Dashboard (newdash25.py): {'OK (PID ' + dash_pid.splitlines()[0] + ')' if rc_dash == 0 and dash_pid else 'STOPPED'}"
    )

    _, failed_out, _ = run_cmd(["systemctl", "--failed", "--no-legend", "--no-pager"])
    if failed_out:
        lines.append("")
        lines.append("Failed systemd units:")
        for fl in failed_out.splitlines():
            unit_name = fl.lstrip("● ").split()[0]
            lines.append(f"- {unit_name}")
    return "\n".join(lines)


def agh_get(cfg, path):
    base = cfg.get("ADGUARD_URL", "http://127.0.0.1:8081").rstrip("/")
    user = cfg.get("ADGUARD_USER", "")
    pwd = cfg.get("ADGUARD_PASS", "")
    headers = {}
    if user or pwd:
        token = base64.b64encode(f"{user}:{pwd}".encode("utf-8")).decode("ascii")
        headers["Authorization"] = f"Basic {token}"
    req = urllib.request.Request(f"{base}/control/{path}", headers=headers)
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode("utf-8"))


def cmd_adguard(cfg):
    try:
        st = agh_get(cfg, "status")
        flt = agh_get(cfg, "filtering/status")
        stats = agh_get(cfg, "stats")
        sb = agh_get(cfg, "safebrowsing/status")
    except Exception as e:
        return f"AdGuard API error: {e}"

    enabled_lists = [f for f in flt.get("filters", []) if f.get("enabled")]
    total_rules = sum(f.get("rules_count", 0) for f in enabled_lists)
    queries = stats.get("num_dns_queries", sum(stats.get("dns_queries", [])))
    blocked = stats.get("num_blocked_filtering", sum(stats.get("blocked_filtering", [])))
    pct = (blocked / queries * 100.0) if queries else 0.0

    return (
        "vickyhome AdGuard Home\n\n"
        f"Protection: {'ON' if st.get('protection_enabled') else 'OFF'}\n"
        f"Safe Browsing: {'ON' if sb.get('enabled') else 'OFF'}\n"
        f"Active Filter Lists: {len(enabled_lists)}\n"
        f"Total Compiled Rules: {total_rules:,}\n"
        f"24h DNS Queries: {queries:,}\n"
        f"24h Blocked: {blocked:,} ({pct:.1f}%)"
    )


def cmd_status(_cfg):
    uptime_str, load_str = read_uptime_load()
    temps = read_temps()
    mem, swap = read_memory()
    _, df_root, _ = run_cmd(["df", "-h", "/"])
    disk_line = df_root.splitlines()[-1].split() if len(df_root.splitlines()) >= 2 else []
    disk_summary = f"{disk_line[2]} / {disk_line[1]} used ({disk_line[4]}, {disk_line[3]} free)" if len(disk_line) >= 5 else "?"

    core_units = [
        ("AdGuardHome", "AdGuardHome.service"),
        ("Tailscale", "tailscaled.service"),
        ("SSH", "ssh.service"),
        ("AuthAlert", "vickyhome-auth-alert.service"),
        ("Bot", "vickyhome-telegram-bot.service"),
        ("Watchdog", "vickyhome-watchdog.timer"),
        ("Healer", "vickyhome-ai-healer.timer"),
    ]
    svc_parts = [f"{name}:{'OK' if service_state(u) == 'active' else 'DOWN'}" for name, u in core_units]
    temp_summary = ", ".join(f"{n}:{t:.1f}C" for n, t in temps) if temps else "n/a"

    sec_state = "ARMED" if SECURITY_MONITOR.is_armed() else "Inactive"
    return (
        "vickyhome Status\n\n"
        f"Uptime: {uptime_str}\n"
        f"Load: {load_str}\n"
        f"Temp: {temp_summary}\n"
        f"RAM: {mem.get('used', '?')}/{mem.get('total', '?')} MiB ({mem.get('avail', '?')} MiB avail)\n"
        f"Swap: {swap.get('used', '?')}/{swap.get('total', '?')} MiB\n"
        f"Disk (/): {disk_summary}\n"
        f"Security Cam: {sec_state}\n"
        f"Services: {' | '.join(svc_parts)}"
    )


def _fmt_hhmm_ampm(iso_str):
    if not iso_str or "T" not in iso_str:
        return "?"
    try:
        dt = datetime.datetime.strptime(iso_str[:16], "%Y-%m-%dT%H:%M")
        return dt.strftime("%I:%M %p").lstrip("0")
    except Exception:
        return iso_str.split("T", 1)[1][:5]


def moon_phase_info(dt_utc=None):
    if dt_utc is None:
        dt_utc = datetime.datetime.now(datetime.timezone.utc)
    elif dt_utc.tzinfo is None:
        dt_utc = dt_utc.replace(tzinfo=datetime.timezone.utc)
    ref = datetime.datetime(2000, 1, 6, 18, 14, tzinfo=datetime.timezone.utc)
    synodic = 29.53058867
    phase_days = ((dt_utc - ref).total_seconds() / 86400.0) % synodic
    frac = phase_days / synodic
    index = int(frac * 8.0 + 0.5) % 8
    names = (
        "New Moon",
        "Waxing Crescent",
        "First Quarter",
        "Waxing Gibbous",
        "Full Moon",
        "Waning Gibbous",
        "Last Quarter",
        "Waning Crescent",
    )
    illum = int(round((1.0 - math.cos(2.0 * math.pi * frac)) * 50.0))
    return names[index], int(round(phase_days)), illum


def fetch_local_weather_and_sun():
    """Fetch current weather, forecast, and sunrise/sunset for Chennai/Chennai from Open-Meteo."""
    for attempt in range(2):
        try:
            with urllib.request.urlopen(LOCAL_WEATHER_URL, timeout=8) as r:
                data = json.loads(r.read().decode("utf-8"))
            cur = data.get("current", {})
            daily = data.get("daily", {})
            c_temp = cur.get("temperature_2m", "?")
            c_hum = cur.get("relative_humidity_2m", "?")
            c_wind = cur.get("wind_speed_10m", "?")
            c_desc = WMO_CODES.get(cur.get("weather_code"), "Mixed")

            t_min = daily.get("temperature_2m_min", ["?"])[0]
            t_max = daily.get("temperature_2m_max", ["?"])[0]
            rain_p = daily.get("precipitation_probability_max", ["?"])[0]
            d_desc = WMO_CODES.get(daily.get("weather_code", [None])[0], c_desc)
            sr = _fmt_hhmm_ampm((daily.get("sunrise") or [""])[0])
            ss = _fmt_hhmm_ampm((daily.get("sunset") or [""])[0])
            dl_sec = (daily.get("daylight_duration") or [None])[0]
            dl_txt = ""
            if dl_sec is not None:
                mins = int(round(float(dl_sec) / 60.0))
                dl_txt = f" ({mins // 60}h {mins % 60}m daylight)"

            m_name, m_day, m_illum = moon_phase_info()
            weather_lines = [
                f"- Now: {c_temp} C, {c_desc} (Humidity {c_hum}%, Wind {c_wind} km/h)",
                f"- Today: {t_min} - {t_max} C | {d_desc} | Rain chance {rain_p}%",
            ]
            sky_lines = [
                f"- Sun: Sunrise {sr} | Sunset {ss}{dl_txt}",
                f"- Moon: {m_name} (Day {m_day}, ~{m_illum}% lit)",
            ]
            return weather_lines, sky_lines
        except Exception as e:
            if attempt == 0:
                time.sleep(2)
            else:
                m_name, m_day, m_illum = moon_phase_info()
                return [f"- Weather unavailable ({e})"], [f"- Moon: {m_name} (Day {m_day}, ~{m_illum}% lit)"]


def fetch_local_weather():
    weather_lines, _ = fetch_local_weather_and_sun()
    return weather_lines


def cmd_briefing(cfg):
    now_str = datetime.datetime.now().strftime("%a, %d %b %Y (%I:%M %p)")
    uptime_str, load_str = read_uptime_load()
    temps = read_temps()
    mem, swap = read_memory()
    _, df_root, _ = run_cmd(["df", "-h", "/"])
    disk_line = df_root.splitlines()[-1].split() if len(df_root.splitlines()) >= 2 else []
    disk_summary = (
        f"{disk_line[2]} / {disk_line[1]} used ({disk_line[4]}, {disk_line[3]} free)"
        if len(disk_line) >= 5 else "?"
    )

    core_units = [
        ("AdGuardHome", "AdGuardHome.service"),
        ("Tailscale", "tailscaled.service"),
        ("SSH", "ssh.service"),
        ("AuthAlert", "vickyhome-auth-alert.service"),
        ("TelegramBot", "vickyhome-telegram-bot.service"),
        ("Watchdog", "vickyhome-watchdog.timer"),
        ("AIHealer", "vickyhome-ai-healer.timer"),
    ]
    down = [name for name, unit in core_units if service_state(unit) != "active"]
    svc_summary = (
        f"{len(core_units)}/{len(core_units)} core OK"
        if not down else f"{len(core_units) - len(down)}/{len(core_units)} OK (DOWN: {', '.join(down)})"
    )
    temp_summary = ", ".join(f"{n} {t:.1f} C" for n, t in temps) if temps else "n/a"

    weather_lines, sky_lines = fetch_local_weather_and_sun()
    try:
        sp_note = get_briefing_sky_note()
        if sp_note:
            sky_lines.append(f"- Space: {sp_note}")
    except Exception:
        pass

    try:
        flt = agh_get(cfg, "filtering/status")
        stats = agh_get(cfg, "stats")
        sb = agh_get(cfg, "safebrowsing/status")
        enabled_lists = [f for f in flt.get("filters", []) if f.get("enabled")]
        total_rules = sum(f.get("rules_count", 0) for f in enabled_lists)
        queries = stats.get("num_dns_queries", sum(stats.get("dns_queries", [])))
        blocked = stats.get("num_blocked_filtering", sum(stats.get("blocked_filtering", [])))
        pct = (blocked / queries * 100.0) if queries else 0.0
        top_doms = []
        for item in stats.get("top_blocked_domains", [])[:3]:
            if isinstance(item, dict):
                for dom, cnt in item.items():
                    top_doms.append(f"{dom} ({cnt})")
        agh_lines = [
            f"- Queries: {queries:,} | Blocked: {blocked:,} ({pct:.1f}%)",
            f"- Safe Browsing: {'ON' if sb.get('enabled') else 'OFF'} | Active Rules: {total_rules:,}",
        ]
        if top_doms:
            agh_lines.append(f"- Top blocked: {', '.join(top_doms)}")
    except Exception as e:
        agh_lines = [f"- AdGuard stats unavailable ({e})"]

    lines = [
        f"Morning Briefing - {now_str}",
        "",
        "Local Weather",
        *weather_lines,
        "",
        "Chennai Sky",
        *sky_lines,
        "",
        "Server Health (vickyhome)",
        f"- Uptime: {uptime_str} (Load: {load_str})",
        f"- Temp: {temp_summary}",
        f"- RAM: {mem.get('used', '?')}/{mem.get('total', '?')} MiB ({mem.get('avail', '?')} MiB avail) | Swap: {swap.get('used', '?')}/{swap.get('total', '?')} MiB",
        f"- Disk (/): {disk_summary}",
        f"- Services: {svc_summary}",
        "",
        "AdGuard Home (Last 24h)",
        *agh_lines,
    ]
    return "\n".join(lines)


HOME_LAT = 13.0827
HOME_LON = 80.2707
FLIGHT_RADIUS_KM = 10.0
FLIGHT_LOG_PATH = os.path.join(_STATE_BASE, "flights_log.json")
FLIGHT_LOG_LOCK = threading.Lock()
LOW_ALT_FT = 10000

KNOWN_AIRLINE_PREFIXES = {
    "IGO": "IndiGo",
    "AXB": "Air India Express",
    "AIC": "Air India",
    "SEJ": "SpiceJet",
    "AKJ": "Akasa Air",
    "VTI": "Vistara",
    "LLR": "Alliance Air",
    "ALK": "SriLankan Airlines",
    "UAE": "Emirates",
    "ETD": "Etihad Airways",
    "QTR": "Qatar Airways",
    "SIA": "Singapore Airlines",
    "MAS": "Malaysia Airlines",
    "GFA": "Gulf Air",
    "OMA": "Oman Air",
    "SVA": "Saudia",
    "KAC": "Kuwait Airways",
    "FDB": "flydubai",
    "ABY": "Air Arabia",
    "THY": "Turkish Airlines",
    "BAW": "British Airways",
    "DLH": "Lufthansa",
}

HELI_RE = re.compile(
    r"\b(helicopter|heli|robinson|r44|r66|aw139|aw-139|agusta|ec135|ec145|h125|h135|h145|s-76|dhruv|cheetak|cheetah|mi-17|chinook|apache)\b",
    re.I,
)
MIL_RE = re.compile(
    r"\b(c-17|c-130|hercules|an-32|antonov|il-76|p-8|poseidon|dornier|do-228|netra|tejas|su-30|rafale|mirage|mig-)\b",
    re.I,
)
BIZ_AC_RE = re.compile(
    r"\b(falcon|gulfstream|challenger|global\s+\d+|global\s+express|learjet|citation|hawker|phenom|praetor|legacy|king\s+air|beech|pilatus|pc-12|pc-24|cessna|piper|cirrus|mooney|diamond|hondajet|emb-135|embraer\s+135|f2th|fa20|fa50|fa7x|fa8x|glf4|glf5|glf6|g200|g280|g550|g650|glex|cl30|cl35|cl60|lj35|lj45|lj60|c25a|c25b|c56x|c680|h25b|be20|be30|b350|pc12|pc24)\b",
    re.I,
)


def infer_airline_name(fl):
    airline = (fl.get("airline") or "").strip()
    if airline:
        return airline
    cs = (fl.get("callsign") or "").strip().upper()
    if len(cs) >= 4 and cs[:3] in KNOWN_AIRLINE_PREFIXES and cs[3:4].isdigit():
        return KNOWN_AIRLINE_PREFIXES[cs[:3]]
    return ""


def classify_flight_tags(fl):
    tags = []
    alt_val = fl.get("alt_ft")
    if alt_val is None:
        alt_val = fl.get("min_alt_ft")
    if alt_val is not None and int(alt_val) < LOW_ALT_FT:
        tags.append("Low Altitude (< 10,000 ft)")

    ac_lower = (fl.get("aircraft") or "").lower()
    cs = (fl.get("callsign") or "").strip().upper()
    reg_norm = (fl.get("reg") or "").replace("-", "").strip().upper()
    has_airline = bool(infer_airline_name(fl) or (fl.get("iata") or "").strip())
    is_reg_cs = bool(reg_norm and cs == reg_norm) or bool(re.match(r"^VT[A-Z]{3}$", cs))

    if HELI_RE.search(ac_lower):
        tags.append("Helicopter")
    elif MIL_RE.search(ac_lower) or cs.startswith("IFC"):
        tags.append("Military / Govt")
    elif BIZ_AC_RE.search(ac_lower) or (is_reg_cs and not has_airline):
        tags.append("Private / Business Jet")
    return tags


def _atomic_json_read(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, type(default)) else default
    except Exception:
        return default


def _atomic_json_write(path, data, prefix="st_", mode=0o600):
    parent = os.path.dirname(path)
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=prefix, suffix=".json", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise


def load_flight_log():
    return _atomic_json_read(FLIGHT_LOG_PATH, {})


def save_flight_log(store):
    keep_dates = sorted(store.keys())[-7:]
    trimmed = {d: store[d] for d in keep_dates}
    _atomic_json_write(FLIGHT_LOG_PATH, trimmed, prefix="fl_")


def record_flight_crossing(fl, now_ts=None):
    if now_ts is None:
        now_ts = time.time()
    hx = (fl.get("hex") or fl.get("callsign") or "").strip().upper()
    if not hx:
        return
    date_key = datetime.datetime.fromtimestamp(now_ts).strftime("%Y-%m-%d")
    alt_val = int(fl["alt_ft"]) if fl.get("alt_ft") is not None else None
    dist_val = float(fl["dist_km"]) if fl.get("dist_km") is not None else None
    compass = (fl.get("compass") or "").strip()
    tags_now = classify_flight_tags(fl)
    airline = infer_airline_name(fl)

    with FLIGHT_LOG_LOCK:
        store = load_flight_log()
        visits = store.setdefault(date_key, [])
        match = None
        for v in reversed(visits):
            if v.get("hex") == hx and abs(now_ts - float(v.get("last_seen", 0))) < 1500:
                match = v
                break

        changed = False
        if match is None:
            visits.append(
                {
                    "hex": hx,
                    "callsign": (fl.get("callsign") or hx).strip().upper(),
                    "iata": (fl.get("iata") or "").strip(),
                    "reg": (fl.get("reg") or "").strip().upper(),
                    "airline": airline,
                    "aircraft": (fl.get("aircraft") or "").strip(),
                    "orig_code": (fl.get("orig_code") or "").strip(),
                    "orig_city": (fl.get("orig_city") or "").strip(),
                    "dst_code": (fl.get("dst_code") or "").strip(),
                    "dst_city": (fl.get("dst_city") or "").strip(),
                    "min_alt_ft": alt_val,
                    "min_dist_km": dist_val,
                    "min_dist_compass": compass,
                    "first_seen": now_ts,
                    "last_seen": now_ts,
                    "tags": tags_now,
                }
            )
            changed = True
        else:
            if alt_val is not None and (match.get("min_alt_ft") is None or alt_val < match["min_alt_ft"]):
                match["min_alt_ft"] = alt_val
                changed = True
            if dist_val is not None and (match.get("min_dist_km") is None or dist_val < match["min_dist_km"]):
                match["min_dist_km"] = dist_val
                match["min_dist_compass"] = compass
                changed = True
            for k, val in (
                ("airline", airline),
                ("iata", (fl.get("iata") or "").strip()),
                ("reg", (fl.get("reg") or "").strip().upper()),
                ("aircraft", (fl.get("aircraft") or "").strip()),
                ("orig_code", (fl.get("orig_code") or "").strip()),
                ("orig_city", (fl.get("orig_city") or "").strip()),
                ("dst_code", (fl.get("dst_code") or "").strip()),
                ("dst_city", (fl.get("dst_city") or "").strip()),
            ):
                if val and not match.get(k):
                    match[k] = val
                    changed = True
            merged_tags = sorted(set(match.get("tags") or []) | set(tags_now))
            if merged_tags != (match.get("tags") or []):
                match["tags"] = merged_tags
                changed = True
            if now_ts - float(match.get("last_seen", 0)) >= 60:
                match["last_seen"] = now_ts
                changed = True

        if changed:
            save_flight_log(store)


def _haversine_km_bearing(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    km = 6371.0 * 2 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    brng = (math.degrees(math.atan2(y, x)) + 360.0) % 360.0
    dirs = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
    return round(km, 1), dirs[int((brng + 22.5) // 45) % 8]


def _direct_adsb_fallback(radius_km=FLIGHT_RADIUS_KM):
    scan_nm = max(6, int(math.ceil(float(radius_km) / 1.852)) + 1)
    url = f"https://opendata.adsb.fi/api/v2/lat/{HOME_LAT}/lon/{HOME_LON}/dist/{scan_nm}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=8) as r:
        ac_list = json.loads(r.read().decode("utf-8")).get("ac") or []

    flights = []
    for a in ac_list:
        a_lat, a_lon = a.get("lat"), a.get("lon")
        alt_raw = a.get("alt_baro")
        if a_lat is None or a_lon is None or alt_raw in (None, "ground"):
            continue
        alt_ft = int(round(float(alt_raw)))
        if alt_ft < 100:
            continue
        dist_km, compass = _haversine_km_bearing(HOME_LAT, HOME_LON, float(a_lat), float(a_lon))
        if dist_km > radius_km:
            continue
        cs = (a.get("flight") or "").strip().upper()
        gs_kt = a.get("gs")
        fl = {
            "hex": (a.get("hex") or cs or "UNK").upper(),
            "callsign": cs or (a.get("r") or a.get("hex") or "UNKNOWN").upper(),
            "raw_callsign": cs,
            "reg": (a.get("r") or "").strip().upper(),
            "aircraft": (a.get("desc") or a.get("t") or "Aircraft").strip(),
            "alt_ft": alt_ft,
            "speed_kmh": int(round(float(gs_kt) * 1.852)) if gs_kt is not None else None,
            "dist_km": dist_km,
            "compass": compass,
            "track": int(round(float(a["track"]))) if a.get("track") is not None else None,
        }
        if len(cs) >= 3 and cs.isalnum():
            try:
                rreq = urllib.request.Request(
                    f"https://api.adsbdb.com/v0/callsign/{cs}",
                    headers={"User-Agent": "Mozilla/5.0"},
                )
                with urllib.request.urlopen(rreq, timeout=4) as rr:
                    fr = (json.loads(rr.read().decode("utf-8")).get("response") or {}).get("flightroute") or {}
                orig = fr.get("origin") or {}
                dst = fr.get("destination") or {}
                fl["airline"] = (fr.get("airline") or {}).get("name") or ""
                fl["iata"] = fr.get("callsign_iata") or ""
                fl["orig_code"] = orig.get("iata_code") or orig.get("icao_code") or ""
                fl["orig_city"] = orig.get("municipality") or ""
                fl["dst_code"] = dst.get("iata_code") or dst.get("icao_code") or ""
                fl["dst_city"] = dst.get("municipality") or ""
                if fl["orig_code"] or fl["dst_code"]:
                    fl["route_valid"] = True
            except Exception:
                pass
        flights.append(fl)

    flights.sort(key=lambda x: x["dist_km"])
    return {
        "location": "Chennai",
        "radius_km": radius_km,
        "radius_nm": round(radius_km / 1.852, 2),
        "flights": flights[:5],
        "preview_flights": flights[:5],
    }


def fetch_flights_data(cfg):
    dash_url = cfg.get("DASH_URL", "http://127.0.0.1:8765").rstrip("/")
    dash_tok = cfg.get("DASH_TOKEN", "")
    if dash_url and dash_tok:
        try:
            q = urllib.parse.urlencode({"token": dash_tok})
            req = urllib.request.Request(f"{dash_url}/api/flights?{q}")
            with urllib.request.urlopen(req, timeout=3) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception:
            pass
    return _direct_adsb_fallback(FLIGHT_RADIUS_KM)


def _format_route_line(fl):
    oc = fl.get("orig_code") or ""
    dc = fl.get("dst_code") or ""
    if oc or dc:
        o_txt = f"{oc} ({fl['orig_city']})" if fl.get("orig_city") else oc
        d_txt = f"{dc} ({fl['dst_city']})" if fl.get("dst_city") else dc
        return f"{o_txt or '?'} -> {d_txt or '?'}"
    return "Unavailable"


def format_flight_card(fl, location="Chennai"):
    cs = fl.get("callsign") or "UNKNOWN"
    iata = fl.get("iata") or ""
    title_cs = f"{iata} ({cs})" if iata and iata != cs else cs
    tags = classify_flight_tags(fl)
    airline = infer_airline_name(fl) or ("Private / Unlisted" if any(t != "Low Altitude (< 10,000 ft)" for t in tags) else "Unknown / Private")
    aircraft = fl.get("aircraft") or "Aircraft"
    alt = f"{int(fl['alt_ft']):,} ft" if fl.get("alt_ft") is not None else "?"
    spd = f"{fl['speed_kmh']} km/h" if fl.get("speed_kmh") is not None else "?"
    dist = f"{fl.get('dist_km', '?')} km {fl.get('compass', '')}".strip()
    track_txt = f" (Heading {fl['track']} deg)" if fl.get("track") is not None else ""
    header = (
        f"[SPECIAL: {', '.join(tags)}] Flight Over {location} "
        if tags
        else f"Flight Over {location} "
    )
    highlight_line = f"Highlight: {', '.join(tags)}\n" if tags else ""
    return (
        f"{header}\n\n"
        f"{highlight_line}"
        f"Flight: {title_cs}\n"
        f"Airline: {airline}\n"
        f"Route: {_format_route_line(fl)}\n"
        f"Aircraft: {aircraft}\n"
        f"Altitude: {alt} | Speed: {spd}\n"
        f"Distance: {dist}{track_txt}"
    )


def cmd_flights(cfg):
    try:
        data = fetch_flights_data(cfg)
    except Exception as e:
        return f"Flight radar unavailable ({e})."

    loc = data.get("location") or "Chennai"
    radius_km = float(data.get("radius_km") or FLIGHT_RADIUS_KM)
    radius_lbl = f"{int(radius_km) if radius_km.is_integer() else radius_km} km"
    overhead = [
        fl for fl in (data.get("flights") or [])
        if fl.get("dist_km") is None or float(fl["dist_km"]) <= radius_km
    ]

    if overhead:
        cards = [format_flight_card(fl, loc) for fl in overhead[:3]]
        return "\n\n---\n\n".join(cards)

    return f"No flights within {radius_lbl} of {loc}  right now."


def build_flight_recap(date_str=None):
    now = datetime.datetime.now()
    if date_str is None:
        date_str = now.strftime("%Y-%m-%d")
    try:
        date_lbl = datetime.datetime.strptime(date_str, "%Y-%m-%d").strftime("%a, %d %b %Y")
    except ValueError:
        date_lbl = date_str

    with FLIGHT_LOG_LOCK:
        all_visits = list(load_flight_log().get(date_str, []))
    visits = [
        v for v in all_visits
        if v.get("min_dist_km") is None or float(v["min_dist_km"]) <= FLIGHT_RADIUS_KM
    ]

    radius_lbl = f"{int(FLIGHT_RADIUS_KM) if float(FLIGHT_RADIUS_KM).is_integer() else FLIGHT_RADIUS_KM} km"
    header = f"Chennai Flight Recap - {date_lbl}"
    if not visits:
        return f"{header}\n\nNo aircraft crossed inside {radius_lbl} today yet."

    lines = [header, "", f"Total Overhead Crossings ({radius_lbl}): {len(visits)}", ""]

    specials = []
    airline_counts = Counter()
    routes_seen = set()
    lowest_alt_v = None
    closest_v = None

    for v in visits:
        tags = sorted(set(v.get("tags") or []) | set(classify_flight_tags(v)))
        if tags:
            specials.append((v, tags))
        airline = infer_airline_name(v)
        if airline:
            airline_counts[airline] += 1
        elif any(t != "Low Altitude (< 10,000 ft)" for t in tags):
            airline_counts["Private / Unlisted"] += 1
        else:
            airline_counts["Unlisted Carrier"] += 1

        oc = v.get("orig_code") or ""
        dc = v.get("dst_code") or ""
        if oc and dc:
            routes_seen.add(f"{oc} -> {dc}")

        alt_v = v.get("min_alt_ft")
        if alt_v is not None and (lowest_alt_v is None or alt_v < lowest_alt_v["min_alt_ft"]):
            lowest_alt_v = v

        dist_v = v.get("min_dist_km")
        if dist_v is not None and (closest_v is None or dist_v < closest_v["min_dist_km"]):
            closest_v = v

    if specials:
        lines.append(f"Special & Interesting Sightings ({len(specials)})")
        for v, tags in specials[:10]:
            cs = v.get("iata") or v.get("callsign") or "UNKNOWN"
            ac = v.get("aircraft") or "Aircraft"
            oc, dc = v.get("orig_code") or "", v.get("dst_code") or ""
            rt = f"{oc} -> {dc}" if oc or dc else "Route Unavailable"
            alt_txt = f"{int(v['min_alt_ft']):,} ft" if v.get("min_alt_ft") is not None else "Alt n/a"
            dist_txt = f"{v['min_dist_km']} km {v.get('min_dist_compass', '')}".strip() if v.get("min_dist_km") is not None else "?"
            lines.append(f"- {cs} | {ac} | {rt} | {alt_txt} | {dist_txt} [{', '.join(tags)}]")
    else:
        lines.append("Special & Interesting Sightings: None today (all standard cruisers)")

    lines.append("")
    lines.append("Top Airlines")
    for name, cnt in airline_counts.most_common(5):
        lines.append(f"- {name}: {cnt}")

    lines.append("")
    if lowest_alt_v is not None:
        cs = lowest_alt_v.get("iata") or lowest_alt_v.get("callsign") or "UNKNOWN"
        al = infer_airline_name(lowest_alt_v) or "Private"
        oc, dc = lowest_alt_v.get("orig_code") or "", lowest_alt_v.get("dst_code") or ""
        rt = f" | {oc} -> {dc}" if oc or dc else ""
        lines.append("Lowest Altitude Recorded")
        lines.append(f"- {cs} ({al}): {int(lowest_alt_v['min_alt_ft']):,} ft{rt}")
    else:
        lines.append("Lowest Altitude Recorded: Pending live crossing")

    if closest_v is not None:
        cs = closest_v.get("iata") or closest_v.get("callsign") or "UNKNOWN"
        al = infer_airline_name(closest_v) or "Private"
        oc, dc = closest_v.get("orig_code") or "", closest_v.get("dst_code") or ""
        rt = f" | {oc} -> {dc}" if oc or dc else ""
        lines.append("")
        lines.append("Closest Pass")
        lines.append(f"- {cs} ({al}): {closest_v['min_dist_km']} km {closest_v.get('min_dist_compass', '')}".strip() + rt)

    lines.append("")
    if routes_seen:
        sorted_routes = sorted(routes_seen)
        shown = sorted_routes[:20]
        extra = f" (+{len(sorted_routes) - 20} more)" if len(sorted_routes) > 20 else ""
        lines.append(f"Unique Routes Seen ({len(sorted_routes)})")
        lines.append("- " + ", ".join(shown) + extra)
    else:
        lines.append("Unique Routes Seen: None resolved yet")

    return "\n".join(lines)


def cmd_flight_recap(_cfg):
    return build_flight_recap()


_COMPASS_ANGLES = {
    "N": 0, "NNE": 22.5, "NE": 45, "ENE": 67.5, "E": 90, "ESE": 112.5, "SE": 135, "SSE": 157.5,
    "S": 180, "SSW": 202.5, "SW": 225, "WSW": 247.5, "W": 270, "WNW": 292.5, "NW": 315, "NNW": 337.5,
}


MAP_TILE_CACHE = os.path.join(_STATE_BASE, "map_tiles")
MAP_TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
MAP_TILE_UA = {"User-Agent": "vickyhome-flight-bot/1.0 (home server; personal use)"}


def _latlon_to_world_px(lat, lon, zoom):
    """Web-Mercator world pixel coordinates at a zoom level."""
    lat = max(-85.0511, min(85.0511, float(lat)))
    n = 256.0 * (2 ** int(zoom))
    x = (float(lon) + 180.0) / 360.0 * n
    y = (1.0 - math.log(math.tan(math.radians(lat)) + 1.0 / math.cos(math.radians(lat))) / math.pi) / 2.0 * n
    return x, y


def _pick_map_zoom(span_km, lat, target_px=420, min_z=8, max_z=17):
    """Zoom level where span_km covers roughly target_px on screen."""
    span_m = max(0.5, float(span_km)) * 1000.0
    mpp0 = 156543.03392 * math.cos(math.radians(max(-85.0, min(85.0, float(lat)))))
    try:
        z = math.log2(max(1e-9, mpp0 * float(target_px) / span_m))
    except (ValueError, ZeroDivisionError):
        return 13
    return int(max(min_z, min(max_z, round(z))))


def _fetch_map_tile(z, x, y, timeout=8):
    """Cached OSM tile PNG bytes, or None."""
    path = os.path.join(MAP_TILE_CACHE, str(z), str(x), f"{y}.png")
    try:
        with open(path, "rb") as f:
            return f.read()
    except Exception:
        pass
    try:
        req = urllib.request.Request(MAP_TILE_URL.format(z=z, x=x, y=y), headers=MAP_TILE_UA)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
        return data
    except Exception:
        return None


def _progressive_points(points, frac, min_points=2):
    """Pure: reveal a growing share of a polyline (animated trail)."""
    if not points:
        return []
    try:
        f = max(0.0, min(1.0, float(frac)))
    except (TypeError, ValueError):
        f = 1.0
    n = max(int(min_points), int(len(points) * (0.25 + 0.75 * f)))
    return points[:max(1, min(n, len(points)))]


def render_flight_map_animation(fl, loc="Chennai", size=(640, 480), frames=12):
    """Animated OSM map of the flight with a moving trail, as an MP4. None = fallback."""
    try:
        from io import BytesIO as _BIO
        from PIL import Image, ImageDraw, ImageFont
    except Exception:
        return None
    try:
        W, H = size
        plane_lat, plane_lon = float(fl.get("lat")), float(fl.get("lon"))
    except (TypeError, ValueError):
        return None
    dist = max(0.1, float(fl.get("dist_km") or 0.1))
    brg = math.radians(_COMPASS_ANGLES.get(str(fl.get("compass") or "N").upper(), 0.0))
    home_lat = plane_lat - (dist / 111.32) * math.cos(brg)
    home_lon = plane_lon - (dist / (111.32 * max(0.2, math.cos(math.radians(plane_lat))))) * math.sin(brg)

    mid_lat, mid_lon = (home_lat + plane_lat) / 2.0, (home_lon + plane_lon) / 2.0
    zoom = _pick_map_zoom(max(2.0, dist * 2.4), mid_lat, target_px=min(W, H) * 0.7)
    mx, my = _latlon_to_world_px(mid_lat, mid_lon, zoom)
    x0, y0 = mx - W / 2.0, my - H / 2.0

    base = Image.new("RGB", (W, H), (14, 22, 36))
    pasted = 0
    t_x0, t_y0 = int(x0 // 256), int(y0 // 256)
    t_x1, t_y1 = int((x0 + W) // 256), int((y0 + H) // 256)
    if (t_x1 - t_x0 + 1) * (t_y1 - t_y0 + 1) > 24:
        return None  # too many tiles - something is off, fall back
    for tx in range(t_x0, t_x1 + 1):
        for ty in range(t_y0, t_y1 + 1):
            raw = _fetch_map_tile(zoom, tx, ty)
            if not raw:
                continue
            try:
                tile = Image.open(_BIO(raw)).convert("RGB")
                base.paste(tile, (int(tx * 256 - x0), int(ty * 256 - y0)))
                pasted += 1
            except Exception:
                continue
    if pasted == 0:
        return None  # offline or tiles blocked - use the radar card instead

    def to_xy(lat, lon):
        wx, wy = _latlon_to_world_px(lat, lon, zoom)
        return wx - x0, wy - y0

    hx, hy = to_xy(home_lat, home_lon)
    px, py = to_xy(plane_lat, plane_lon)

    try:
        f_big = ImageFont.truetype("DejaVuSans-Bold.ttf", 20)
        f_small = ImageFont.truetype("DejaVuSans.ttf", 11)
    except Exception:
        f_big = f_small = ImageFont.load_default()

    tmpdir = tempfile.mkdtemp(prefix="flightanim_", dir=SECURITY_WORK_DIR if os.path.isdir(SECURITY_WORK_DIR) else None)
    try:
        for i in range(frames):
            frac = i / float(max(1, frames - 1))
            img = base.copy().convert("RGBA")
            ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            d = ImageDraw.Draw(ov)
            d.rectangle((0, 0, W, 34), fill=(6, 13, 26, 235))
            d.rectangle((0, H - 44, W, H), fill=(6, 13, 26, 235))
            d.text((14, 8), "FLIGHT MAP", font=f_big, fill=(56, 189, 248, 255))
            d.text((W - 14, 12), f"from {loc}", font=f_small, fill=(148, 163, 184, 255), anchor="ra")

            # Trail: the real tracked path when the dashboard sent one, else a growing line
            trail_xy = []
            for tp in (fl.get("trail") or []):
                try:
                    trail_xy.append(to_xy(float(tp[0]), float(tp[1])))
                except (TypeError, ValueError, IndexError):
                    continue
            if len(trail_xy) >= 2:
                trail_xy.append((px, py))
                revealed = _progressive_points(trail_xy, frac)
                if len(revealed) >= 2:
                    d.line(revealed, fill=(245, 158, 11, 255), width=3)
            else:
                tx_, ty_ = hx + (px - hx) * frac, hy + (py - hy) * frac
                d.line((hx, hy, tx_, ty_), fill=(245, 158, 11, 255), width=3)
            # Home
            d.ellipse((hx - 6, hy - 6, hx + 6, hy + 6), fill=(239, 68, 68, 255), outline=(254, 240, 138, 255), width=2)
            d.text((hx + 9, hy + 7), "HOME", font=f_small, fill=(252, 165, 165, 255))
            # Plane pulses
            pr = 8 + (i % 4) * 2
            d.ellipse((px - pr, py - pr, px + pr, py + pr), outline=(56, 189, 248, 200), width=2)
            d.ellipse((px - 7, py - 7, px + 7, py + 7), fill=(56, 189, 248, 255), outline=(255, 255, 255, 255), width=2)

            code = fl.get("iata") or fl.get("callsign") or "Aircraft"
            d.text((14, H - 38), f"{code}  \u2022  {dist:.1f} km {fl.get('compass', '')}  \u2022  {int(fl.get('alt_ft') or 0):,} ft",
                   font=f_small, fill=(248, 250, 252, 255))
            # OSM tile usage policy requires attribution
            d.text((W - 8, H - 6), "\u00a9 OpenStreetMap contributors", font=f_small,
                   fill=(120, 130, 150, 255), anchor="rs")
            img.alpha_composite(ov)
            img.convert("RGB").save(os.path.join(tmpdir, f"f{i:03d}.png"))
        out_path = os.path.join(tmpdir, "anim.mp4")
        res = subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-framerate", "5",
             "-i", os.path.join(tmpdir, "f%03d.png"),
             "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "libx264",
             "-preset", "ultrafast", "-threads", "2", "-crf", "26",
             "-pix_fmt", "yuv420p", "-movflags", "+faststart", out_path],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120,
        )
        if res.returncode != 0 or not os.path.exists(out_path):
            print(f"[flight anim] ffmpeg failed: {(res.stderr or b'')[-160:]}", file=sys.stderr, flush=True)
            return None
        with open(out_path, "rb") as f:
            return f.read()
    except Exception as e:
        print(f"[flight anim] {e}", file=sys.stderr, flush=True)
        return None
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def render_flight_location_card(fl, loc="Chennai", size=(640, 480)):
    """Radar-style card showing an aircraft relative to home. Returns JPEG bytes or None."""
    try:
        from io import BytesIO as _BIO
        from PIL import Image, ImageDraw, ImageFont
    except Exception:
        return None
    try:
        W, H = size
        img = Image.new("RGB", (W, H), (6, 13, 26))
        d = ImageDraw.Draw(img)
        try:
            f_big = ImageFont.truetype("DejaVuSans-Bold.ttf", 20)
            f_med = ImageFont.truetype("DejaVuSans-Bold.ttf", 14)
            f_small = ImageFont.truetype("DejaVuSans.ttf", 11)
        except Exception:
            f_big = f_med = f_small = ImageFont.load_default()

        cx, cy = W // 2, H // 2 + 14
        max_r = min(W, H) // 2 - 46
        dist = max(0.0, float(fl.get("dist_km") or 0.0))
        radius = max(dist * 1.3, 3.0)
        px_per_km = max_r / radius

        d.text((14, 10), "FLIGHT LOCATION", font=f_big, fill=(56, 189, 248))
        d.text((W - 14, 16), f"from {loc}", font=f_small, fill=(148, 163, 184), anchor="ra")

        # Range rings with km labels
        for frac in (0.25, 0.5, 0.75, 1.0):
            r = int(max_r * frac)
            d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(30, 58, 95), width=1)
            d.text((cx + 4, cy - r - 13), f"{radius * frac:.0f} km", font=f_small, fill=(100, 116, 139))
        # Crosshair + compass
        d.line((cx - max_r, cy, cx + max_r, cy), fill=(22, 45, 76))
        d.line((cx, cy - max_r, cx, cy + max_r), fill=(22, 45, 76))
        for lbl, dx, dy in (("N", 0, -max_r - 14), ("S", 0, max_r + 2), ("E", max_r + 4, -6), ("W", -max_r - 14, -6)):
            d.text((cx + dx, cy + dy), lbl, font=f_small, fill=(100, 116, 139))

        # Home position
        d.ellipse((cx - 6, cy - 6, cx + 6, cy + 6), fill=(239, 68, 68), outline=(254, 240, 138), width=2)
        d.text((cx + 9, cy + 7), "HOME", font=f_small, fill=(252, 165, 165))

        # Aircraft by compass direction + distance
        ang = math.radians(_COMPASS_ANGLES.get(str(fl.get("compass") or "N").upper(), 0.0))
        ax = max(16, min(W - 16, cx + math.sin(ang) * dist * px_per_km))
        ay = max(46, min(H - 40, cy - math.cos(ang) * dist * px_per_km))
        d.line((cx, cy, ax, ay), fill=(245, 158, 11), width=2)
        d.ellipse((ax - 8, ay - 8, ax + 8, ay + 8), fill=(56, 189, 248), outline=(255, 255, 255), width=2)

        # Footer info
        code = fl.get("iata") or fl.get("callsign") or "Aircraft"
        d.text(
            (14, H - 52),
            f"{code}  \u2022  {dist:.1f} km {fl.get('compass', '')}  \u2022  {int(fl.get('alt_ft') or 0):,} ft",
            font=f_med, fill=(248, 250, 252),
        )
        d.text(
            (14, H - 30),
            f"{fl.get('aircraft', 'Aircraft')}  \u2022  Speed {fl.get('speed_kmh', '--')} km/h",
            font=f_small, fill=(148, 163, 184),
        )

        buf = _BIO()
        img.save(buf, "JPEG", quality=85)
        return buf.getvalue()
    except Exception as e:
        print(f"[flight card error] {e}", file=sys.stderr, flush=True)
        return None


def flight_alert_worker(cfg, token, chat_id):
    seen = {}
    today_key = datetime.datetime.now().strftime("%Y-%m-%d")
    now0 = time.time()
    with FLIGHT_LOG_LOCK:
        for v in load_flight_log().get(today_key, []):
            hx = (v.get("hex") or "").upper()
            ts = float(v.get("last_seen", 0))
            if hx and now0 - ts < 1500:
                seen[hx] = ts

    while True:
        try:
            live_cfg = load_conf()
            now = time.time()
            for hx in [k for k, ts in seen.items() if now - ts > 1800]:
                seen.pop(hx, None)
            data = fetch_flights_data(live_cfg)
            loc = data.get("location") or "Chennai"
            max_km = float(data.get("radius_km") or FLIGHT_RADIUS_KM)
            for fl in data.get("flights") or []:
                if fl.get("dist_km") is not None and float(fl["dist_km"]) > max_km:
                    continue
                record_flight_crossing(fl, now)
                if live_cfg.get("FLIGHT_ALERTS", "1") != "1":
                    continue
                hx = (fl.get("hex") or fl.get("callsign") or "").upper()
                if not hx or (now - seen.get(hx, 0)) < 1500:
                    continue
                seen[hx] = now
                card = format_flight_card(fl, loc)
                sent = False
                # Preferred: short animated map clip (falls back to the radar photo, then text)
                if str(live_cfg.get("FLIGHT_MAP_MEDIA", "1")).strip() != "0":
                    vid = render_flight_map_animation(fl, loc)
                    if vid:
                        try:
                            send_video(token, chat_id, vid, caption=card[:1024], duration=3,
                                       width=640, height=480, timeout=90)
                            sent = True
                        except Exception as ve:
                            print(f"[flight video error] {ve}", file=sys.stderr, flush=True)
                if not sent:
                    img = render_flight_location_card(fl, loc)
                    if img:
                        try:
                            send_photo(token, chat_id, img, caption=card[:1024])
                            sent = True
                        except Exception as pe:
                            print(f"[flight photo error] {pe}", file=sys.stderr, flush=True)
                if not sent:
                    send_message(token, chat_id, card)
        except Exception as e:
            _log_throttled("flight_alert", f"[flight alert error] {e}", min_interval=180)
        time.sleep(20)


SPACE_CACHE_PATH = os.path.join(_STATE_BASE, "space_cache.json")
SPACE_CACHE_LOCK = threading.Lock()
EARTH_MU = 398600.4418
EARTH_RE = 6378.137
EARTH_J2 = 1.08262668e-3
WGS84_F = 1.0 / 298.257223563
WGS84_E2 = WGS84_F * (2.0 - WGS84_F)


def _deg_to_compass(deg):
    dirs = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
    return dirs[int((float(deg) + 22.5) // 45) % 8]


def _fmt_countdown(sec):
    sec = max(0, int(round(sec)))
    if sec < 3600:
        return f"{max(1, sec // 60)}m"
    hrs, rem = divmod(sec // 60, 60)
    if hrs < 48:
        return f"{hrs}h {rem}m"
    return f"{hrs // 24}d {hrs % 24}h"


def _parse_iss_tle(l1, l2):
    yy = int(l1[18:20])
    year = (2000 + yy) if yy < 57 else (1900 + yy)
    doy = float(l1[20:32])
    epoch_ts = (datetime.datetime(year, 1, 1, tzinfo=datetime.timezone.utc) + datetime.timedelta(days=doy - 1.0)).timestamp()
    return (
        epoch_ts,
        float(l1[33:43]),
        math.radians(float(l2[8:16])),
        math.radians(float(l2[17:25])),
        float("0." + l2[26:33].strip()),
        math.radians(float(l2[34:42])),
        math.radians(float(l2[43:51])),
        float(l2[52:63]),
    )


def _iss_pos_sun_at(tp, ts):
    epoch_ts, ndot, incl, raan0, ecc, argp0, m0, n_rev_day = tp
    dt = ts - epoch_ts
    n0 = n_rev_day * 2.0 * math.pi / 86400.0
    a1 = (EARTH_MU / (n0 ** 2)) ** (1.0 / 3.0)
    cos_i = math.cos(incl)
    k_c = 0.75 * EARTH_J2 * (3.0 * cos_i * cos_i - 1.0) / ((1.0 - ecc ** 2) ** 1.5)
    d1 = k_c * ((EARTH_RE / a1) ** 2)
    a0 = a1 * (1.0 - d1 / 3.0 - d1 * d1 - (134.0 / 81.0) * (d1 ** 3))
    d0 = k_c * ((EARTH_RE / a0) ** 2)
    n_b = n0 / (1.0 + d0)
    a = a0 / (1.0 - d0)
    p = a * (1.0 - ecc * ecc)
    fac = -1.5 * n_b * EARTH_J2 * ((EARTH_RE / p) ** 2)
    raan = raan0 + fac * cos_i * dt
    argp = argp0 + (-0.5 * fac) * (5.0 * cos_i * cos_i - 1.0) * dt
    M = (m0 + n0 * dt + (ndot * 2.0 * math.pi / (86400.0 ** 2)) * dt * dt) % (2.0 * math.pi)
    E = M
    for _ in range(6):
        E -= (E - ecc * math.sin(E) - M) / (1.0 - ecc * math.cos(E))
    x_orb = a * (math.cos(E) - ecc)
    y_orb = a * math.sqrt(max(0.0, 1.0 - ecc * ecc)) * math.sin(E)
    cr, sr = math.cos(raan), math.sin(raan)
    ca, sa = math.cos(argp), math.sin(argp)
    si = math.sin(incl)
    x_eci = x_orb * (cr * ca - sr * sa * cos_i) + y_orb * (-cr * sa - sr * ca * cos_i)
    y_eci = x_orb * (sr * ca + cr * sa * cos_i) + y_orb * (-sr * sa + cr * ca * cos_i)
    z_eci = x_orb * (sa * si) + y_orb * (ca * si)

    d_j2 = ts / 86400.0 + 2440587.5 - 2451545.0
    gmst = math.radians((280.46061837 + 360.98564736629 * d_j2) % 360.0)
    cg, sg = math.cos(gmst), math.sin(gmst)
    sat_ef = (x_eci * cg + y_eci * sg, -x_eci * sg + y_eci * cg, z_eci)

    sun_l = math.radians((280.460 + 0.9856474 * d_j2) % 360.0)
    sun_g = math.radians((357.528 + 0.9856003 * d_j2) % 360.0)
    lam = sun_l + math.radians(1.915) * math.sin(sun_g) + math.radians(0.020) * math.sin(2.0 * sun_g)
    eps = math.radians(23.439 - 0.0000004 * d_j2)
    s_eci = (math.cos(lam), math.cos(eps) * math.sin(lam), math.sin(eps) * math.sin(lam))
    proj = x_eci * s_eci[0] + y_eci * s_eci[1] + z_eci * s_eci[2]
    sunlit = True if proj >= 0 else (x_eci * x_eci + y_eci * y_eci + z_eci * z_eci - proj * proj) > (EARTH_RE * EARTH_RE)
    sun_ef = (s_eci[0] * cg + s_eci[1] * sg, -s_eci[0] * sg + s_eci[1] * cg, s_eci[2])
    return sat_ef, sunlit, sun_ef


def _obs_frame(lat_deg=HOME_LAT, lon_deg=HOME_LON, alt_km=0.14):
    lr, ln = math.radians(lat_deg), math.radians(lon_deg)
    sl, cl = math.sin(lr), math.cos(lr)
    sn, cn = math.sin(ln), math.cos(ln)
    n_val = EARTH_RE / math.sqrt(1.0 - WGS84_E2 * sl * sl)
    ox = (n_val + alt_km) * cl * cn
    oy = (n_val + alt_km) * cl * sn
    oz = (n_val * (1.0 - WGS84_E2) + alt_km) * sl
    return ox, oy, oz, sl, cl, sn, cn


def _topocentric_metrics(sat_ef, sun_ef, obs):
    ox, oy, oz, sl, cl, sn, cn = obs
    dx, dy, dz = sat_ef[0] - ox, sat_ef[1] - oy, sat_ef[2] - oz
    south = sl * cn * dx + sl * sn * dy - cl * dz
    east = -sn * dx + cn * dy
    zen = cl * cn * dx + cl * sn * dy + sl * dz
    rng = math.sqrt(dx * dx + dy * dy + dz * dz)
    el = math.degrees(math.asin(max(-1.0, min(1.0, zen / max(1e-9, rng)))))
    az = (math.degrees(math.atan2(east, -south)) + 360.0) % 360.0
    sun_zen = cl * cn * sun_ef[0] + cl * sn * sun_ef[1] + sl * sun_ef[2]
    sun_el = math.degrees(math.asin(max(-1.0, min(1.0, sun_zen))))
    return el, az, sun_el, rng


def _fetch_iss_tle():
    hdrs = {"User-Agent": "Mozilla/5.0 vickyhome"}
    try:
        req = urllib.request.Request("https://api.wheretheiss.at/v1/satellites/25544/tles", headers=hdrs)
        with urllib.request.urlopen(req, timeout=8) as r:
            d = json.loads(r.read().decode("utf-8"))
        if d.get("line1") and d.get("line2"):
            return d["line1"].strip(), d["line2"].strip()
    except Exception:
        pass
    req = urllib.request.Request("https://celestrak.org/NORAD/elements/gp.php?CATNR=25544&FORMAT=tle", headers=hdrs)
    with urllib.request.urlopen(req, timeout=8) as r:
        lines = [ln.strip() for ln in r.read().decode("utf-8").splitlines() if ln.strip()]
    l1 = next(ln for ln in lines if ln.startswith("1 25544"))
    l2 = next(ln for ln in lines if ln.startswith("2 25544"))
    return l1, l2


def predict_iss_passes(days=21, force=False):
    now = time.time()
    with SPACE_CACHE_LOCK:
        cache = _atomic_json_read(SPACE_CACHE_PATH, {})
        cached_iss = cache.get("iss_scan") or {}
        if not force and cached_iss and (now - cached_iss.get("fetched_at", 0)) < 21600 and cached_iss.get("scan_end", 0) > now + 86400:
            passes = [p for p in cached_iss.get("passes", []) if p.get("end", 0) > now]
            return passes

    l1, l2 = _fetch_iss_tle()
    tp = _parse_iss_tle(l1, l2)
    obs = _obs_frame(HOME_LAT, HOME_LON, 0.14)
    start_ts = int(now)
    end_ts = start_ts + days * 86400

    # Two-stage scan: 60s coarse scan, then 10s edge/peak refinement per pass
    sin_10 = math.sin(math.radians(10.0))
    brackets = []
    b_start = None
    for t in range(start_ts, end_ts, 60):
        sat_ef, _, _ = _iss_pos_sun_at(tp, t)
        dx, dy, dz = sat_ef[0] - obs[0], sat_ef[1] - obs[1], sat_ef[2] - obs[2]
        zen = obs[4] * obs[6] * dx + obs[4] * obs[5] * dy + obs[3] * dz
        if zen > 0 and (zen * zen) >= (sin_10 * sin_10) * (dx * dx + dy * dy + dz * dz):
            if b_start is None:
                b_start = max(start_ts, t - 60)
        else:
            if b_start is not None:
                brackets.append((b_start, min(end_ts, t + 60)))
                b_start = None
    if b_start is not None:
        brackets.append((b_start, end_ts))

    passes = []
    for bs, be in brackets:
        cur = None
        for t in range(bs, be + 1, 10):
            sat_ef, lit, sun_ef = _iss_pos_sun_at(tp, t)
            el, az, sun_el, _ = _topocentric_metrics(sat_ef, sun_ef, obs)
            if el >= 10.0:
                if cur is None:
                    cur = {
                        "start": t,
                        "start_az": az,
                        "max_el": el,
                        "max_t": t,
                        "max_az": az,
                        "end": t,
                        "end_az": az,
                        "vis_pts": 0,
                        "sun_el": sun_el,
                        "lit": lit,
                    }
                if el > cur["max_el"]:
                    cur["max_el"] = round(el, 1)
                    cur["max_t"] = t
                    cur["max_az"] = round(az, 1)
                    cur["sun_el"] = round(sun_el, 1)
                    cur["lit"] = lit
                cur["end"] = t
                cur["end_az"] = round(az, 1)
                if lit and sun_el <= -5.5:
                    cur["vis_pts"] += 1
            elif cur is not None:
                cur["start_az"] = round(cur["start_az"], 1)
                cur["max_el"] = round(cur["max_el"], 1)
                cur["visible"] = cur["vis_pts"] >= 2
                passes.append(cur)
                cur = None
        if cur is not None:
            cur["start_az"] = round(cur["start_az"], 1)
            cur["max_el"] = round(cur["max_el"], 1)
            cur["visible"] = cur["vis_pts"] >= 2
            passes.append(cur)

    with SPACE_CACHE_LOCK:
        cache = _atomic_json_read(SPACE_CACHE_PATH, {})
        cache["iss_scan"] = {"fetched_at": now, "scan_end": end_ts, "passes": passes}
        _atomic_json_write(SPACE_CACHE_PATH, cache, prefix="sp_")
    return [p for p in passes if p.get("end", 0) > now]


def fetch_live_iss():
    req = urllib.request.Request("https://api.wheretheiss.at/v1/satellites/25544", headers={"User-Agent": "Mozilla/5.0 vickyhome"})
    with urllib.request.urlopen(req, timeout=6) as r:
        d = json.loads(r.read().decode("utf-8"))
    lat = float(d["latitude"])
    lon = float(d["longitude"])
    alt = float(d["altitude"])
    vel = int(round(float(d["velocity"])))
    dist_km, compass = _haversine_km_bearing(HOME_LAT, HOME_LON, lat, lon)
    return {
        "lat": lat,
        "lon": lon,
        "alt_km": round(alt, 1),
        "speed_kmh": vel,
        "dist_km": int(round(dist_km)),
        "compass": compass,
        "visibility": d.get("visibility") or "unknown",
    }


def _parse_utc_iso(iso_s):
    if not iso_s:
        return None
    try:
        dt = datetime.datetime.strptime(iso_s[:19], "%Y-%m-%dT%H:%M:%S")
        return dt.replace(tzinfo=datetime.timezone.utc).timestamp()
    except Exception:
        return None


def _simplify_launch(item):
    return {
        "id": item.get("id") or "",
        "name": item.get("name") or "Unknown Mission",
        "lsp": (item.get("launch_service_provider") or {}).get("name") or "",
        "pad": ((item.get("pad") or {}).get("location") or {}).get("name") or "",
        "net_ts": _parse_utc_iso(item.get("net")),
        "status": (item.get("status") or {}).get("abbrev") or "?",
    }


def fetch_launches(force=False):
    now = time.time()
    with SPACE_CACHE_LOCK:
        cache = _atomic_json_read(SPACE_CACHE_PATH, {})
        cached_l = cache.get("launches") or {}
        if not force and cached_l and (now - cached_l.get("fetched_at", 0)) < 14400:
            return cached_l

    hdrs = {"User-Agent": "Mozilla/5.0 vickyhome"}
    isro_list = []
    with urllib.request.urlopen(urllib.request.Request("https://ll.thespacedevs.com/2.2.0/launch/upcoming/?limit=5&location__ids=14", headers=hdrs), timeout=10) as r:
        for it in (json.loads(r.read().decode("utf-8")).get("results") or []):
            isro_list.append(_simplify_launch(it))

    res = {"fetched_at": now, "isro": isro_list}
    with SPACE_CACHE_LOCK:
        cache = _atomic_json_read(SPACE_CACHE_PATH, {})
        cache["launches"] = res
        _atomic_json_write(SPACE_CACHE_PATH, cache, prefix="sp_")
    return res


def format_iss_pass_line(p):
    ist = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
    st = datetime.datetime.fromtimestamp(p["start"], ist).strftime("%a %d %b, %I:%M %p")
    et = datetime.datetime.fromtimestamp(p["end"], ist).strftime("%I:%M %p")
    dur = max(10, int(p["end"] - p["start"]))
    az_path = f"{_deg_to_compass(p['start_az'])} -> {_deg_to_compass(p['end_az'])}"
    return f"{st} - {et} IST ({dur // 60}m {dur % 60}s) | Max {p['max_el']:.0f} deg | {az_path}"


def get_briefing_sky_note():
    now = time.time()
    parts = []
    try:
        passes = [
            p for p in predict_iss_passes(days=21)
            if p.get("visible") and p.get("max_el", 0) >= 25.0 and 0 < (p["start"] - now) <= 86400
        ]
        if passes:
            parts.append(f"Visible ISS pass over Home: {format_iss_pass_line(passes[0])}")
    except Exception:
        pass
    try:
        ln = fetch_launches()
        for x in (ln.get("isro") or []):
            nt = x.get("net_ts")
            if nt and 0 < (nt - now) <= 86400 and x.get("status") in ("Go", "TBC"):
                parts.append(f"ISRO launch in {_fmt_countdown(nt - now)}: {x['name']}")
                break
    except Exception:
        pass
    return " | ".join(parts)


def cmd_sky(_cfg):
    now = time.time()
    ist = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
    lines = ["Chennai Sky Report ", ""]

    _, sky_lines = fetch_local_weather_and_sun()
    lines.append("Sun & Moon Today")
    lines.extend(sky_lines)
    lines.append("")

    lines.append("ISS Over Home Now")
    try:
        live = fetch_live_iss()
        if live["dist_km"] <= 1600:
            lines.append(
                f"- OVERHEAD SKY: {live['dist_km']:,} km {live['compass']} of Chennai "
                f"({live['alt_km']} km alt, {live['speed_kmh']:,} km/h, {live['visibility']})"
            )
        else:
            lines.append("- Not over Home horizon right now")
    except Exception as e:
        lines.append(f"- ISS check unavailable ({e})")

    lines.append("")
    lines.append("Visible ISS Passes Over Home (Max >= 25 deg)")
    try:
        all_p = predict_iss_passes(days=21)
        vis_p = [
            p for p in all_p
            if p.get("visible") and p.get("max_el", 0) >= 25.0 and p.get("start", 0) > now
        ]
        if vis_p:
            for p in vis_p[:3]:
                lines.append(f"- {format_iss_pass_line(p)} (in {_fmt_countdown(p['start'] - now)})")
        else:
            lines.append("- None in the next 21 days (orbits hit daylight/Earth shadow)")
            hi_p = [p for p in all_p if p.get("max_el", 0) >= 30.0 and p.get("start", 0) > now]
            if hi_p:
                nx = hi_p[0]
                why = "daytime" if nx.get("sun_el", 0) > -5.5 else "Earth shadow"
                lines.append(f"- Next non-visible Local pass ({why}): {format_iss_pass_line(nx)}")
    except Exception as e:
        lines.append(f"- ISS pass scan unavailable ({e})")

    lines.append("")
    lines.append("ISRO Launches (Sriharikota East Sky)")
    try:
        ln = fetch_launches()
        isro_items = [x for x in (ln.get("isro") or []) if not x.get("net_ts") or x["net_ts"] > now - 1800]
        if isro_items:
            for x in isro_items[:3]:
                nt = x.get("net_ts")
                t_str = datetime.datetime.fromtimestamp(nt, ist).strftime("%d %b %Y, %I:%M %p IST") if nt else "TBD"
                if x.get("status") == "TBD" and nt:
                    t_str = datetime.datetime.fromtimestamp(nt, ist).strftime("~%b %Y (TBD)")
                lines.append(f"- {x['name']} | {t_str} [{x['status']}]")
        else:
            lines.append("- No upcoming Sriharikota launches listed")
    except Exception as e:
        lines.append(f"- ISRO schedule unavailable ({e})")

    return "\n".join(lines)


def space_alert_worker(cfg, token, chat_id):
    time.sleep(15)
    while True:
        try:
            live_cfg = load_conf()
            if live_cfg.get("SPACE_ALERTS", "1") == "1":
                now = time.time()
                with SPACE_CACHE_LOCK:
                    cache = _atomic_json_read(SPACE_CACHE_PATH, {})
                alerted_iss = [ts for ts in cache.get("alerted_iss", []) if now - ts < 7 * 86400]
                alerted_ln = dict(cache.get("alerted_launches", {}))

                for p in predict_iss_passes(days=21):
                    if not p.get("visible") or p.get("max_el", 0) < 25.0:
                        continue
                    dt_s = p["start"] - now
                    if 300 <= dt_s <= 1800 and not any(abs(a - p["start"]) < 900 for a in alerted_iss):
                        msg = (
                            f"ISS Visible Pass Over Chennai in ~{max(1, int(round(dt_s / 60)))} min!\n\n"
                            f"Window: {format_iss_pass_line(p)}\n"
                            f"Look {_deg_to_compass(p['start_az'])} -> {_deg_to_compass(p['end_az'])} (clear dark sky)."
                        )
                        send_message(token, chat_id, msg)
                        alerted_iss.append(p["start"])

                ln = fetch_launches()
                for x in (ln.get("isro") or []):
                    lid = x.get("id")
                    nt = x.get("net_ts")
                    if lid and nt and x.get("status") == "Go":
                        dt_l = nt - now
                        if 900 <= dt_l <= 5400 and lid not in alerted_ln:
                            ist = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
                            t_str = datetime.datetime.fromtimestamp(nt, ist).strftime("%I:%M %p IST")
                            msg = (
                                f"ISRO Rocket Launch in ~{max(1, int(round(dt_l / 60)))} min!\n\n"
                                f"Mission: {x['name']}\n"
                                f"Pad: {x.get('pad') or 'Satish Dhawan Space Centre'}\n"
                                f"Liftoff (NET): {t_str} [Go]"
                            )
                            send_message(token, chat_id, msg)
                            alerted_ln[lid] = int(now)

                # Prune old launch keys (> 30 days)
                alerted_ln = {k: v for k, v in alerted_ln.items() if now - v < 30 * 86400}
                with SPACE_CACHE_LOCK:
                    c2 = _atomic_json_read(SPACE_CACHE_PATH, {})
                    c2["alerted_iss"] = alerted_iss
                    c2["alerted_launches"] = alerted_ln
                    _atomic_json_write(SPACE_CACHE_PATH, c2, prefix="sp_")
        except Exception as e:
            _log_throttled("space_alert", f"[space alert error] {e}", min_interval=300)
        time.sleep(300)


def cmd_security_status(cfg):
    return SECURITY_MONITOR.status_text(cfg)


# ---------------------------------------------------------------- tech news digest
def technews_run(cfg, dry_run=False, force=False):
    """One tech-news cycle: fetch, dedup, mark seen and return the digest text ('' = nothing)."""
    if not load_news_settings().get("enabled", True) and not force and not dry_run:
        print("tech news disabled via /technews off", file=sys.stderr, flush=True)
        return ""
    now = datetime.datetime.now()
    rng = parse_hour_range(cfg.get("TECH_NEWS_QUIET_HOURS", "22-7"))
    if rng and not force and not dry_run and is_in_schedule(now.hour * 60 + now.minute, *rng):
        print("tech news quiet hours - skipped", file=sys.stderr, flush=True)
        return ""
    fresh, fetched = collect_tech_news(cfg)
    if not fresh:
        print(f"tech news: no new items ({fetched} fetched)", file=sys.stderr, flush=True)
        return ""
    try:
        limit = max(1, int(cfg.get("TECH_NEWS_MAX_PER_RUN", "5") or 5))
        per_feed = max(1, int(cfg.get("TECH_NEWS_MAX_PER_FEED", "2") or 2))
    except ValueError:
        limit, per_feed = 5, 2
    if not dry_run:
        seen = load_news_seen()
        now_ts = time.time()
        for it in fresh:
            seen[it["key"]] = now_ts
            seen[it["title_key"]] = now_ts
        save_news_seen(seen)
    return format_technews_digest(_pick_balanced(fresh, limit, per_feed))


# Weekly GitHub trending digest (reuses the tech-news timer system with its own weekly timer).
def cmd_trending(_cfg):
    repos, err = fetch_trending_repos()
    if not repos:
        return f"Could not fetch GitHub trending right now ({err})."
    return format_trending_digest(repos)


COMMANDS = {
    "/start": cmd_help,
    "/help": cmd_help,
    "/dash": cmd_dash,
    "/play": cmd_play,
    "/pause": cmd_pause,
    "/health": cmd_health,
    "/security_status": cmd_security_status,
    "/flights": cmd_flights,
    "/recap": cmd_flight_recap,
    "/flightrecap": cmd_flight_recap,
    "/sky": cmd_sky,
    "/iss": cmd_sky,
    "/space": cmd_sky,
    "/launches": cmd_sky,
    "/briefing": cmd_briefing,
    "/status": cmd_status,
    "/temp": cmd_temp,
    "/ram": cmd_ram,
    "/mem": cmd_ram,
    "/top": cmd_top,
    "/disk": cmd_disk,
    "/storage": cmd_disk,
    "/services": cmd_services,
    "/adguard": cmd_adguard,
    "/trending": cmd_trending,
}

LAST_CMD_TS = 0.0
AI_HISTORY = deque(maxlen=6)

AI_SYSTEM_PROMPT = (
    "You are a helpful, concise personal AI assistant running on the user's "
    "vickyhome Telegram bot. Keep replies clear and under 1500 characters unless "
    "more detail is asked for. You may receive a SERVER CONTEXT block with real "
    "machine data - use it to diagnose problems. You cannot run commands yourself. "
    "If a maintenance action would help, end your reply with exactly one marker "
    "[[ACTION:<name>]] where <name> is one of: update, backup, cleanup, reload_camera, "
    "restart_bot, reboot. The user must confirm before it runs. Never invent other actions."
)


def _reply_with_photo(token, owner_chat_id, capture_fn, caption):
    try:
        tg_api(token, "sendChatAction", {"chat_id": owner_chat_id, "action": "upload_photo"}, timeout=5)
    except Exception:
        pass
    jpg_bytes, err = capture_fn()
    if jpg_bytes is None:
        send_message(token, owner_chat_id, err or "Camera capture failed.")
        return
    try:
        send_photo(token, owner_chat_id, jpg_bytes, caption=caption)
    except Exception as e:
        print(f"[sendPhoto error] {e}", file=sys.stderr, flush=True)
        send_message(token, owner_chat_id, f"Failed to send photo ({e}).")


def ask_gemini(cfg, prompt):
    api_key = cfg.get("GEMINI_API_KEY", "")
    if not api_key:
        return "GEMINI_API_KEY is not configured."

    primary = cfg.get("GEMINI_MODEL", "gemini-flash-latest")
    models = []
    for m in (primary, "gemini-flash-lite-latest", "gemini-3-flash-preview", "gemini-2.5-flash"):
        if m and m not in models:
            models.append(m)

    prompt_sent = prompt
    if str(cfg.get("AI_SYSTEM_CONTEXT", "1")).strip() != "0":
        try:
            ctx_txt = build_ai_context()
        except Exception:
            ctx_txt = ""
        if ctx_txt:
            prompt_sent = prompt + "\n\n[SERVER CONTEXT - real data from this machine]\n" + ctx_txt
    contents = list(AI_HISTORY) + [{"role": "user", "parts": [{"text": prompt_sent}]}]
    payload = {
        "systemInstruction": {"parts": [{"text": AI_SYSTEM_PROMPT}]},
        "contents": contents,
        "generationConfig": {"maxOutputTokens": 1500, "temperature": 0.7},
    }
    body = json.dumps(payload).encode("utf-8")

    last_err = "Unknown error"
    for model in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                data = json.loads(r.read().decode("utf-8"))
            cands = data.get("candidates") or []
            if not cands:
                return "AI returned no response (blocked or empty)."
            parts = cands[0].get("content", {}).get("parts") or []
            answer = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
            if not answer:
                answer = "".join(p.get("text", "") for p in parts).strip()
            if not answer:
                return "AI returned an empty answer."
            AI_HISTORY.append({"role": "user", "parts": [{"text": prompt}]})
            AI_HISTORY.append({"role": "model", "parts": [{"text": answer}]})
            return answer
        except urllib.error.HTTPError as e:
            err_body = ""
            try:
                err_body = e.read().decode("utf-8", errors="ignore")[:180]
            except Exception:
                pass
            last_err = f"HTTP {e.code}"
            print(f"[gemini error {model}] {e.code} {err_body}", file=sys.stderr, flush=True)
            if e.code in (401, 403):
                return "AI API key rejected (401/403). Please check Gemini API key."
            if e.code not in (404, 429, 500, 503):
                break
        except Exception as e:
            last_err = str(e)
            print(f"[gemini exc {model}] {e}", file=sys.stderr, flush=True)
    return f"AI is temporarily busy/offline ({last_err}). Try again shortly."


def handle_message(cfg, token, owner_chat_id, msg):
    global LAST_CMD_TS
    chat = msg.get("chat", {})
    frm = msg.get("from", {})

    # Strict private-chat owner-only authorization and anti-forward guard.
    if (
        chat.get("type") != "private"
        or str(chat.get("id", "")) != owner_chat_id
        or str(frm.get("id", "")) != owner_chat_id
        or frm.get("is_bot", False)
        or "forward_from" in msg
        or "forward_sender_name" in msg
        or "via_bot" in msg
    ):
        print(
            f"[ignored unauthorized] type={chat.get('type')} chat={chat.get('id')} from={frm.get('id')}",
            file=sys.stderr,
            flush=True,
        )
        return

    # Telegram Location pin: the wall follows you while travelling (TTL)
    loc = msg.get("location")
    if isinstance(loc, dict):
        try:
            lat, lon = float(loc.get("latitude")), float(loc.get("longitude"))
        except (TypeError, ValueError):
            send_message(token, owner_chat_id, "Could not read that location.")
            return
        res, err = dash_api(cfg, "/api/location", method="POST", payload={"lat": lat, "lon": lon})
        if err:
            send_message(token, owner_chat_id, f"Location share failed: {err}")
        else:
            msg_loc = res.get("status", "Location updated") if isinstance(res, dict) else "Location updated"
            send_message(token, owner_chat_id, msg_loc + "\nRadar & weather follow this until the TTL expires.")
        return

    text = (msg.get("text") or "").strip()
    if not text:
        return
    if len(text) > 1500:
        send_message(token, owner_chat_id, "Message too long (max 1500 characters).")
        return

    now = time.monotonic()
    if now - LAST_CMD_TS < 1.0:
        return
    LAST_CMD_TS = now

    parts = text.split(None, 1)
    head = parts[0].lower().split("@", 1)[0]
    rest = parts[1].strip() if len(parts) > 1 else ""
    norm_text = " ".join(text.lower().split())

    ai_prompt = None
    reply_markup = None
    if head in ("/menu", "menu", "/remote"):
        reply = cmd_dash(cfg)
        reply_markup = build_dash_keyboard()
    elif head == "/dash":
        reply = cmd_dash(cfg)
        reply_markup = build_dash_keyboard()
    elif head in ("hi", "hello", "hey", "?"):
        reply = cmd_help(cfg)
    elif head in ("/security_on", "/security") or norm_text in ("security", "security on"):
        _, reply = SECURITY_MONITOR.arm(cfg, token, owner_chat_id)
    elif head == "/security_off" or norm_text == "security off":
        reply = SECURITY_MONITOR.disarm()
    elif norm_text == "security status":
        reply = cmd_security_status(cfg)
    elif head == "/security_notify":
        val = rest.strip().lower()
        if val in ("on", "1", "true", "yes"):
            SECURITY_MONITOR.set_notify(True)
            reply = "Security Telegram notifications ENABLED."
        elif val in ("off", "0", "false", "no"):
            SECURITY_MONITOR.set_notify(False)
            reply = "Security Telegram notifications DISABLED (local recording continues)."
        else:
            reply = (
                f"Security notifications are {'ENABLED' if SECURITY_MONITOR.get_notify() else 'DISABLED'}.\n"
                "Usage: /security_notify on | /security_notify off"
            )
    elif head == "/snapshot":
        stamp = datetime.datetime.now().strftime("%d %b %Y, %I:%M %p")
        sec_cam, _ = detect_webcam(cfg.get("SECURITY_DEVICE", ""))
        cam_label = f" - {sec_cam['name']}" if sec_cam else ""
        _reply_with_photo(
            token,
            owner_chat_id,
            lambda: SECURITY_MONITOR.capture_instant_snapshot(cfg),
            f"vickyhome Security Webcam Snapshot{cam_label} ({stamp})",
        )
        return
    elif head in ("/snap", "/cam", "/photo"):
        dev = cfg.get("SNAP_DEVICE", "")
        cam, cam_err = detect_webcam(dev)
        if not cam:
            send_message(token, owner_chat_id, cam_err or NO_CAMERA_MSG)
            return
        stamp = datetime.datetime.now().strftime("%d %b %Y, %I:%M %p")
        _reply_with_photo(
            token,
            owner_chat_id,
            lambda: capture_snapshot(device=dev),
            f"vickyhome Snapshot: {cam['name']} ({stamp})",
        )
        return
    elif head == "/clear":
        AI_HISTORY.clear()
        reply = "AI conversation memory cleared."
    elif head == "/slide":
        reply = cmd_slide(cfg, rest)
    elif head == "/theme":
        reply = cmd_theme(cfg, rest)
    elif head == "/celebrate":
        reply = cmd_celebrate(cfg, rest)
    elif head == "/heal":
        reply = cmd_heal(cfg, rest)
    elif head == "/banner":
        reply = cmd_banner(cfg, rest)
    elif head == "/brightness":
        reply = cmd_brightness(cfg, rest)
    elif head == "/timer":
        reply = cmd_timer(cfg, rest)
    elif head == "/night":
        reply = cmd_night(cfg, rest)
    elif head == "/technews":
        reply = cmd_technews(cfg, rest)
    elif head == "/radar":
        reply = cmd_radar(cfg, rest)
    elif head == "/location":
        reply = cmd_location(cfg, rest)
    elif head in ("/ops", "/maintenance"):
        reply = "Remote ops - choose an action (allowlisted, confirmation required):"
        reply_markup = build_ops_menu_keyboard()
    elif head == "/cinema":
        reply = "Projector Cinema is not part of this lean profile (archived, not installed)."
    elif head == "/ai":
        if not rest:
            reply = "Usage: /ai <your question>\nTip: you can also send normal text without / to ask AI!"
        else:
            ai_prompt = rest
    elif head in COMMANDS:
        reply = COMMANDS[head](cfg)
    elif text.startswith("/"):
        reply = "Unknown command.\nSend /help to see allowed commands."
    else:
        ai_prompt = text

    if ai_prompt is not None:
        try:
            tg_api(token, "sendChatAction", {"chat_id": owner_chat_id, "action": "typing"}, timeout=5)
        except Exception:
            pass
        reply = ask_gemini(cfg, ai_prompt)
        reply, ai_actions = extract_ai_actions(reply)
        if ai_actions:
            reply_markup = build_ops_confirm_keyboard(ai_actions[0])
            if not reply:
                reply = f"Suggested action: {REMOTE_ACTIONS[ai_actions[0]]['label']}"

    send_message(token, owner_chat_id, reply, reply_markup=reply_markup)


def _handle_ops_callback(token, owner_chat_id, cbq, data):
    """Inline buttons for the remote ops menu (owner-only guard already passed)."""
    cb_id = cbq.get("id", "")
    msg_id = (cbq.get("message") or {}).get("message_id")
    if data == "ops:cancel":
        answer_callback(token, cb_id, "Canceled")
        if msg_id is not None:
            edit_message(token, owner_chat_id, msg_id, "Action canceled.")
        return
    parts = data.split(":", 2)
    if len(parts) != 3:
        answer_callback(token, cb_id, "Bad action")
        return
    _, step, action = parts
    spec = REMOTE_ACTIONS.get(action)
    if spec is None:
        answer_callback(token, cb_id, "Not allowed")
        return
    if step == "ask":
        answer_callback(token, cb_id, "Confirm below")
        send_message(token, owner_chat_id, spec["confirm"], reply_markup=build_ops_confirm_keyboard(action))
    elif step == "run":
        answer_callback(token, cb_id, f"Running: {spec['label']}")
        if msg_id is not None:
            edit_message(token, owner_chat_id, msg_id, f"\u23f3 {spec['label']}...")
        result = _run_remote_action(action)
        send_message(token, owner_chat_id, result)
    else:
        answer_callback(token, cb_id, "Unknown step")


def handle_callback_query(cfg, token, owner_chat_id, cbq):
    frm = cbq.get("from", {})
    msg = cbq.get("message", {})
    chat = msg.get("chat", {})
    cb_id = cbq.get("id", "")
    data = (cbq.get("data") or "").strip()

    # Strict private-chat owner-only guard on inline button callbacks
    if (
        chat.get("type") != "private"
        or str(chat.get("id", "")) != owner_chat_id
        or str(frm.get("id", "")) != owner_chat_id
        or frm.get("is_bot", False)
    ):
        answer_callback(token, cb_id, "Unauthorized")
        return

    if data.startswith("ops:"):
        _handle_ops_callback(token, owner_chat_id, cbq, data)
        return

    msg_id = msg.get("message_id")
    toast = "Done"
    panel = "dash"

    if data == "dash:play":
        toast = cmd_play(cfg)
    elif data == "dash:pause":
        toast = cmd_pause(cfg)
    elif data == "dash:prev":
        toast = cmd_slide(cfg, "prev")
    elif data == "dash:next":
        toast = cmd_slide(cfg, "next")
    elif data.startswith("dash:p") and data[6:].isdigit():
        idx = int(data[6:])
        res, err = dash_api(cfg, "/api/page", method="POST", payload={"page": idx})
        toast = f"Error: {err}" if err else res.get("status", f"Slide {idx + 1}")
    elif data == "dash:night":
        toast = cmd_night(cfg, "toggle")
    elif data == "dash:refresh":
        toast = "Dashboard refreshed"
    elif data.startswith("cel:"):
        toast = cmd_celebrate(cfg, data[4:])
    elif data == "sec:on":
        _, toast = SECURITY_MONITOR.arm(cfg, token, owner_chat_id)
    elif data == "sec:off":
        toast = SECURITY_MONITOR.disarm()
    elif data == "heal:check":
        panel = "heal"
        toast = "AI Health checked"
    elif data in ("cam:snap", "cam:snapshot"):
        if data == "cam:snap":
            jpg, cap_err = capture_snapshot(device=cfg.get("SNAP_DEVICE", ""))
            cap_label = "vickyhome Snapshot"
        else:
            jpg, cap_err = SECURITY_MONITOR.capture_instant_snapshot(cfg)
            cap_label = "vickyhome Security Snapshot"
        if jpg:
            try:
                send_photo(token, owner_chat_id, jpg, caption=cap_label)
                toast = "Photo sent"
            except Exception as e:
                toast = f"Send failed ({e})"[:150]
        else:
            toast = (cap_err or "Camera capture failed")[:150]

    answer_callback(token, cb_id, toast)
    if msg_id is not None:
        if panel == "heal":
            edit_message(token, owner_chat_id, msg_id, cmd_heal(cfg, ""), reply_markup=build_dash_keyboard())
        else:
            edit_message(token, owner_chat_id, msg_id, cmd_dash(cfg), reply_markup=build_dash_keyboard())


def _send_scheduled_report(token, chat_id, text, label):
    for attempt in range(3):
        try:
            tg_api(token, "sendMessage", {"chat_id": chat_id, "text": text}, timeout=15)
            return
        except Exception as e:
            print(f"[{label} send error attempt={attempt + 1}] {e}", file=sys.stderr, flush=True)
            time.sleep(5)
    sys.exit(1)


# ================= REMOTE OPS (allowlisted actions + AI context) =================
# The AI can only ever trigger these reviewed actions - never arbitrary commands.
# Actions are requests only: the bot (sandboxed, NoNewPrivileges) writes
# /var/lib/vickyhome-tgbot/ops_request.json and a root path unit
# (vickyhome-ops.path -> vickyhome-ops.service) validates and executes them.
REMOTE_ACTIONS = {
    "update": {
        "label": "Update laptop",
        "request": "update",
        "confirm": "Pull and deploy the latest version on the laptop? Tests run afterwards and it auto-rolls back on failure.",
    },
    "backup": {
        "label": "Backup configs",
        "request": "backup",
        "confirm": "Run the config backup now?",
    },
    "cleanup": {
        "label": "Disk cleanup",
        "request": "cleanup",
        "confirm": "Run the safe disk cleanup now?",
    },
    "reload_camera": {
        "label": "Reload camera",
        "internal": True,
        "confirm": "Disarm and re-arm the security camera?",
    },
    "restart_bot": {
        "label": "Restart bot",
        "request": "restart_bot",
        "confirm": "Restart the Telegram bot service? It reconnects in a few seconds.",
    },
    "reboot": {
        "label": "Reboot laptop",
        "request": "reboot",
        "confirm": "Reboot the laptop now? The bot stays offline until it boots again.",
    },
}
OPS_REQUEST_PATH = os.path.join(_STATE_BASE, "ops_request.json")

_ACTION_RE = re.compile(r"\[\[ACTION:([a-z_]+)\]\]", re.IGNORECASE)


def extract_ai_actions(text):
    """Split AI text into (clean_text, [allowlisted actions])."""
    actions = []
    for m in _ACTION_RE.finditer(text or ""):
        act = m.group(1).lower()
        if act in REMOTE_ACTIONS and act not in actions:
            actions.append(act)
    return _ACTION_RE.sub("", text or "").strip(), actions


def build_ops_menu_keyboard():
    keys = list(REMOTE_ACTIONS.keys())
    rows = []
    for i in range(0, len(keys), 2):
        rows.append([{"text": REMOTE_ACTIONS[k]["label"], "callback_data": f"ops:ask:{k}"} for k in keys[i:i + 2]])
    return {"inline_keyboard": rows}


def build_ops_confirm_keyboard(action):
    spec = REMOTE_ACTIONS.get(action) or {}
    return {
        "inline_keyboard": [[
            {"text": f"\u25b6 Run: {spec.get('label', action)}", "callback_data": f"ops:run:{action}"},
            {"text": "\u2716 Cancel", "callback_data": "ops:cancel"},
        ]]
    }


def _run_remote_action(action):
    """Execute one allowlisted remote action. Returns a result string."""
    spec = REMOTE_ACTIONS.get(action)
    if not spec:
        return "Unknown action."
    if spec.get("internal"):
        try:
            SECURITY_MONITOR.disarm()
            cfg = load_conf()
            ok, msg = SECURITY_MONITOR.arm(cfg, cfg.get("TELEGRAM_BOT_TOKEN", ""), cfg.get("TELEGRAM_CHAT_ID", ""))
            return ("Camera reloaded.\n" if ok else "Camera reload failed: ") + msg[:300]
        except Exception as e:
            return f"Camera reload error: {e}"
    try:
        _atomic_json_write(
            OPS_REQUEST_PATH,
            {"action": spec["request"], "ts": int(time.time())},
            prefix="opsreq_", mode=0o644,
        )
    except Exception as e:
        return f"{spec['label']}: error ({e})"
    extra = " The result will arrive as a message when it finishes." if action == "update" else ""
    return f"{spec['label']}: queued.{extra}"


def build_ai_context():
    """Compact factual context about this machine for /ai (no news, no credentials)."""
    lines = []
    try:
        cams = sorted(glob.glob("/dev/v4l/by-id/*-video-index0")) or sorted(glob.glob("/dev/video*"))
        lines.append(f"Camera: {os.path.basename(cams[0]) if cams else 'none detected'} ({len(cams)} node(s))")
    except Exception:
        pass
    try:
        mon = SECURITY_MONITOR
        with mon._frame_lock:
            age = (time.time() - mon._latest_ts) if mon._latest_ts else None
        lines.append(
            f"Security: armed={mon.is_armed()} notify={mon.get_notify()} mode={getattr(mon, '_record_mode', '?')}"
            + (f" stream_age={age:.0f}s" if age else "")
        )
    except Exception:
        pass
    try:
        mem = read_memory()
        du = shutil.disk_usage(_STATE_BASE)
        lines.append(f"RAM: {mem.get('used_mb', '?')}/{mem.get('total_mb', '?')} MB | Disk free: {du.free // (1024 ** 3)} GB")
    except Exception:
        pass
    try:
        with open("/proc/uptime", "r", encoding="utf-8") as f:
            lines.append(f"Uptime: {int(float(f.read().split()[0]) // 60)} min")
    except Exception:
        pass
    try:
        st = _atomic_json_read(os.path.join(_STATE_BASE, "update_status.json"), {})
        if isinstance(st, dict) and st:
            when = datetime.datetime.fromtimestamp(float(st.get("ts", 0))).strftime("%d %b %H:%M")
            lines.append(f"Last update: {'OK' if st.get('ok') else 'FAILED'} at {when} - {str(st.get('message', ''))[:120]}")
    except Exception:
        pass
    try:
        if os.path.exists(SECURITY_LOG_PATH):
            with open(SECURITY_LOG_PATH, "r", encoding="utf-8", errors="ignore") as fh:
                tail = fh.readlines()[-5:]
            if tail:
                lines.append("Recent security events:")
                lines.extend("  " + ln.strip()[:160] for ln in tail)
    except Exception:
        pass
    return "\n".join(lines)[:2000]


def report_last_update(token, chat_id, attempts=8, delay=15):
    """Announce an update that finished while the bot was restarting.

    update.sh writes the result AFTER it restarts the bot, so retry briefly
    instead of checking only once at startup.
    """
    path = os.path.join(_STATE_BASE, "update_status.json")
    for _attempt in range(max(1, int(attempts))):
        st = _atomic_json_read(path, {})
        if isinstance(st, dict) and not st.get("reported"):
            try:
                ts = float(st.get("ts", 0))
            except (TypeError, ValueError):
                ts = 0.0
            if time.time() - ts <= 2 * 3600:
                try:
                    send_message(token, chat_id, f"\U0001F504 Update result: {st.get('message', '?')}")
                    st["reported"] = True
                    _atomic_json_write(path, st, prefix="updst_", mode=0o644)
                except Exception:
                    pass
                return
        time.sleep(delay)


# ================= OFFLINE CONTROL PANEL (local API + notification queue) =================
# The desktop panel on the laptop talks to this localhost API (works without internet).
PANEL_API_PORT = 8766
PANEL_API_BIND = "127.0.0.1"
_TELEGRAM_ONLINE = {"ok": False, "ts": 0.0}

NOTIFY_QUEUE_PATH = os.path.join(_STATE_BASE, "notify_queue.json")
NOTIFY_QUEUE_MAX = 50
NOTIFY_QUEUE_TTL_HOURS = 48
_NOTIFY_QUEUE_LOCK = threading.Lock()


def _is_offline_error(exc):
    """Heuristic: was this send failure caused by no internet connection?"""
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in (502, 503, 504)
    return isinstance(exc, (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError))


def load_notify_queue():
    items = _atomic_json_read(NOTIFY_QUEUE_PATH, [])
    return [q for q in items if isinstance(q, dict)] if isinstance(items, list) else []


def save_notify_queue(items):
    try:
        _atomic_json_write(NOTIFY_QUEUE_PATH, list(items)[-NOTIFY_QUEUE_MAX:], prefix="nq_")
    except Exception as e:
        print(f"[notify queue save error] {e}", file=sys.stderr, flush=True)


def queue_notification(text, jpg_bytes=None, ts=None):
    """Store an alert that could not be delivered (offline) for a later summary."""
    now = float(ts or time.time())
    with _NOTIFY_QUEUE_LOCK:
        cutoff = now - NOTIFY_QUEUE_TTL_HOURS * 3600
        items = [q for q in load_notify_queue() if float(q.get("ts", 0)) >= cutoff]
        entry = {"ts": now, "text": str(text or "")[:400]}
        if jpg_bytes:
            entry["jpg"] = base64.b64encode(jpg_bytes).decode("ascii")
        items.append(entry)
        save_notify_queue(items)
        return len(items)


def build_notify_summary(items, now=None):
    """One catch-up message for queued offline alerts."""
    if not items:
        return ""
    stamps = [float(q.get("ts", 0)) for q in items]
    first = datetime.datetime.fromtimestamp(min(stamps))
    last = datetime.datetime.fromtimestamp(max(stamps))
    span = f"{first.strftime('%d %b %H:%M')} - {last.strftime('%d %b %H:%M')}"
    lines = [f"\U0001F4E1 Back online: {len(items)} security alert(s) while offline ({span})."]
    latest = (items[-1].get("text") or "").strip()
    if latest:
        lines.append(f"Latest: {latest}")
    lines.append("Clips & photos are saved locally in the security archive.")
    return "\n".join(lines)


def flush_notify_queue(token, chat_id):
    """Send one catch-up summary when online again. Returns True when the queue was cleared."""
    with _NOTIFY_QUEUE_LOCK:
        items = load_notify_queue()
    if not items:
        return False
    try:
        tg_api(token, "sendMessage", {"chat_id": chat_id, "text": build_notify_summary(items)}, timeout=15)
    except Exception:
        return False
    with _NOTIFY_QUEUE_LOCK:
        save_notify_queue([])
    return True


def notify_queue_worker(token, chat_id):
    while True:
        try:
            if _TELEGRAM_ONLINE["ok"]:
                flush_notify_queue(token, chat_id)
        except Exception as e:
            _log_throttled("notify_queue", f"[notify queue] {e}", min_interval=600)
        time.sleep(60)


def _panel_status_payload():
    mon = SECURITY_MONITOR
    with mon._frame_lock:
        last_ts = mon._latest_ts
    cfg = load_conf()
    media_dir, max_pct, target_pct, keep_hours, mode = _media_settings_from_cfg(cfg)
    mode = getattr(mon, "_record_mode", mode)
    disk = {}
    try:
        du = shutil.disk_usage(media_dir or _STATE_BASE)
        disk = {"percent": round(du.used * 100.0 / max(1, du.total), 1), "free_gb": round(du.free / (1024 ** 3), 1)}
    except Exception:
        pass
    cams = sorted(glob.glob("/dev/v4l/by-id/*-video-index0")) or sorted(glob.glob("/dev/video*"))
    with _NOTIFY_QUEUE_LOCK:
        queued = len(load_notify_queue())
    return {
        "ok": True,
        "version": BOT_VERSION,
        "armed": mon.is_armed(),
        "camera": os.path.basename(cams[0]) if cams else "",
        "camera_nodes": len(cams),
        "stream_age_sec": round(max(0.0, time.time() - last_ts), 1) if last_ts else None,
        "record_mode": mode,
        "notify": mon.get_notify(),
        "archive_dir": media_dir,
        "archive_max_pct": max_pct,
        "archive_target_pct": target_pct,
        "archive_keep_hours": keep_hours,
        "disk": disk,
        "queue": queued,
        "telegram_online": bool(_TELEGRAM_ONLINE["ok"]),
    }


class _PanelApiHandler(BaseHTTPRequestHandler):
    """Localhost control API for the offline desktop panel (works without internet)."""

    def log_message(self, fmt, *args):
        pass

    def _send_json(self, payload, status=200):
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _send_jpeg(self, data):
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _authorized(self, parsed):
        expected = load_conf().get("DASH_TOKEN", "")
        if not expected:
            return True  # localhost API with no token configured
        tok = (self.headers.get("X-Panel-Token") or "").strip()
        if not tok:
            tok = (urllib.parse.parse_qs(parsed.query).get("token", [""])[0] or "").strip()
        return hmac.compare_digest(tok, expected)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if not self._authorized(parsed):
            self._send_json({"error": "Unauthorized"}, status=401)
            return
        if parsed.path == "/api/status":
            self._send_json(_panel_status_payload())
        elif parsed.path == "/api/snap":
            cfg = load_conf()
            jpg, err = SECURITY_MONITOR.capture_instant_snapshot(cfg)
            if jpg:
                self._send_jpeg(jpg)
            else:
                self._send_json({"error": err or "capture failed"}, status=503)
        else:
            self._send_json({"error": "Unknown endpoint"}, status=404)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        if not self._authorized(parsed):
            self._send_json({"error": "Unauthorized"}, status=401)
            return
        length = min(65536, max(0, int(self.headers.get("Content-Length", 0))))
        body = self.rfile.read(length)
        try:
            data = json.loads(body.decode("utf-8")) if body else {}
        except Exception:
            data = {}
        cfg = load_conf()
        path = parsed.path
        if path == "/api/security":
            action = str(data.get("action", "")).strip().lower()
            token = cfg.get("TELEGRAM_BOT_TOKEN", "")
            chat_id = cfg.get("TELEGRAM_CHAT_ID", "")
            if action in ("on", "arm", "start"):
                ok, msg = SECURITY_MONITOR.arm(cfg, token, chat_id)
            elif action in ("off", "disarm", "stop"):
                ok, msg = True, SECURITY_MONITOR.disarm()
            else:
                ok, msg = False, "action must be on or off"
            self._send_json({"ok": bool(ok), "message": msg})
        elif path == "/api/mode":
            mode = str(data.get("mode", "")).strip().lower()
            if mode not in ("motion", "continuous"):
                self._send_json({"error": "mode must be motion or continuous"}, status=400)
                return
            was_armed = SECURITY_MONITOR.is_armed()
            SECURITY_MONITOR._record_mode = mode
            try:
                st = _atomic_json_read(SECURITY_STATE_PATH, {})
                st["record_mode"] = mode
                _atomic_json_write(SECURITY_STATE_PATH, st, prefix="secst_", mode=0o644)
            except Exception as e:
                print(f"[panel mode save error] {e}", file=sys.stderr, flush=True)
            msg = f"Record mode: {mode.upper()}"
            if was_armed:
                SECURITY_MONITOR.disarm()
                ok, _ = SECURITY_MONITOR.arm(cfg, cfg.get("TELEGRAM_BOT_TOKEN", ""), cfg.get("TELEGRAM_CHAT_ID", ""))
                msg += " (restarted to apply)" if ok else " (restart failed - check /security_on)"
            self._send_json({"ok": True, "message": msg, "record_mode": mode})
        elif path == "/api/notify":
            enabled = bool(data.get("enabled", True))
            SECURITY_MONITOR.set_notify(enabled)
            self._send_json({"ok": True, "message": f"Notifications {'ON' if enabled else 'OFF'}", "notify": enabled})
        else:
            self._send_json({"error": "Unknown endpoint"}, status=404)


def start_panel_api():
    port = int(load_conf().get("PANEL_API_PORT", PANEL_API_PORT) or PANEL_API_PORT)
    try:
        srv = ThreadingHTTPServer((PANEL_API_BIND, port), _PanelApiHandler)
        srv.daemon_threads = True
        print(f"[panel] local control API on http://{PANEL_API_BIND}:{port}", file=sys.stderr, flush=True)
        srv.serve_forever()
    except Exception as e:
        print(f"[panel] API error ({PANEL_API_BIND}:{port}): {e}", file=sys.stderr, flush=True)


def main():
    cfg = load_conf()
    token = cfg.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = cfg.get("TELEGRAM_CHAT_ID", "")
    if not token or not chat_id:
        print("TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID missing in /etc/vickyhome-tgbot.conf", file=sys.stderr, flush=True)
        time.sleep(30)
        sys.exit(1)

    if "--send-briefing" in sys.argv[1:]:
        _send_scheduled_report(token, chat_id, cmd_briefing(cfg), "briefing")
        return

    if "--send-flight-recap" in sys.argv[1:]:
        _send_scheduled_report(token, chat_id, build_flight_recap(), "flight-recap")
        return

    if "--send-technews" in sys.argv[1:]:
        dry_run = "--dry-run" in sys.argv[1:]
        text = technews_run(cfg, dry_run=dry_run)
        if not text:
            return
        if dry_run:
            print(text)
        else:
            _send_scheduled_report(token, chat_id, text, "technews")
        return

    if "--send-trending" in sys.argv[1:]:
        repos, err = fetch_trending_repos()
        if not repos:
            print(f"trending fetch failed: {err}", file=sys.stderr, flush=True)
            sys.exit(1)
        text = format_trending_digest(repos)
        if "--dry-run" in sys.argv[1:]:
            print(text)
        else:
            _send_scheduled_report(token, chat_id, text, "trending")
        return

    _set_security_armed_flag(False)

    for _ in range(6):
        try:
            tg_api(token, "setMyCommands", {"commands": BOT_COMMANDS}, timeout=10)
            break
        except Exception:
            time.sleep(5)

    try:
        with open("/proc/uptime", "r", encoding="utf-8") as f:
            up_sec = float(f.read().split()[0])
        if up_sec < 300:
            send_message(token, chat_id, "vickyhome is back online!\nSend /status or /help.")
    except Exception:
        pass

    # If an update finished while the bot was restarting, announce its result once.
    threading.Thread(target=report_last_update, args=(token, chat_id), daemon=True).start()

    threading.Thread(
        target=flight_alert_worker,
        args=(cfg, token, chat_id),
        daemon=True,
    ).start()

    threading.Thread(
        target=space_alert_worker,
        args=(cfg, token, chat_id),
        daemon=True,
    ).start()

    threading.Thread(
        target=security_schedule_worker,
        args=(cfg, token, chat_id),
        daemon=True,
    ).start()

    # Offline control panel: localhost API + catch-up queue (works without internet)
    threading.Thread(target=start_panel_api, daemon=True).start()
    threading.Thread(target=notify_queue_worker, args=(token, chat_id), daemon=True).start()

    # Arm the security camera at startup when configured (SECURITY_AUTO_ARM=1).
    try:
        if _auto_arm_enabled(cfg, has_schedule=bool(parse_security_schedule(cfg.get("SECURITY_SCHEDULE", "")))):
            def _auto_arm():
                time.sleep(6)  # let the camera enumerate after boot
                ok, msg = SECURITY_MONITOR.arm(load_conf(), token, chat_id)
                print(f"[auto-arm] {'armed' if ok else 'failed'}: {msg.splitlines()[0]}", file=sys.stderr, flush=True)

            threading.Thread(target=_auto_arm, daemon=True).start()
    except Exception as e:
        print(f"[auto-arm] error: {e}", file=sys.stderr, flush=True)

    offset = load_offset()
    poll_backoff = 3
    while True:
        try:
            params = {"timeout": 25, "allowed_updates": ["message", "callback_query"]}
            if offset is not None:
                params["offset"] = offset
            res = tg_api(token, "getUpdates", params, timeout=35)
            poll_backoff = 3
            _TELEGRAM_ONLINE["ok"] = True
            _TELEGRAM_ONLINE["ts"] = time.time()
            for upd in res.get("result", []):
                uid = upd.get("update_id")
                if uid is not None:
                    offset = uid + 1
                    save_offset(offset)
                cbq = upd.get("callback_query")
                if cbq:
                    handle_callback_query(cfg, token, chat_id, cbq)
                    continue
                msg = upd.get("message")
                if msg:
                    handle_message(cfg, token, chat_id, msg)
        except urllib.error.HTTPError as e:
            _TELEGRAM_ONLINE["ok"] = False
            _log_throttled("tg_http", f"[tg http error] {e.code} {e.reason}", min_interval=120)
            time.sleep(poll_backoff)
            poll_backoff = min(poll_backoff * 2, 30)
        except Exception as e:
            _TELEGRAM_ONLINE["ok"] = False
            _log_throttled("tg_poll", f"[tg poll error] {e}", min_interval=120)
            time.sleep(poll_backoff)
            poll_backoff = min(poll_backoff * 2, 30)


if __name__ == "__main__":
    main()
