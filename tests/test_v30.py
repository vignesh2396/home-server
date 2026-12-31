#!/usr/bin/env python3
"""Automated verification suite for homeserver_2026 v2.0 (Dashboard, Remote, Bot, Auth & Projector Cinema)."""

import ast
import datetime
import importlib.util
import io
import json
import os
import py_compile
import shutil
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_module(name, path, stub_missing=False):
    import sys

    if stub_missing:
        for mod_name in (
            "PIL", "PIL.Image", "PIL.ImageTk", "PIL.ImageOps", "PIL.ImageEnhance", "PIL.ImageFilter",
            "requests", "requests.adapters", "urllib3", "urllib3.util", "urllib3.util.retry",
            "feedparser", "tkinter",
        ):
            if mod_name not in sys.modules:
                try:
                    __import__(mod_name)
                except Exception:
                    stub = types.ModuleType(mod_name)
                    if mod_name == "PIL.Image":
                        class _Resampling:
                            LANCZOS = 1
                        stub.Resampling = _Resampling
                    elif mod_name == "requests":
                        class _Session:
                            def __init__(self):
                                self.headers = {}
                            def mount(self, *a, **kw):
                                pass
                        stub.Session = _Session
                    elif mod_name == "requests.adapters":
                        class _HTTPAdapter:
                            def __init__(self, *a, **kw):
                                pass
                        stub.HTTPAdapter = _HTTPAdapter
                    elif mod_name == "urllib3.util.retry":
                        class _Retry:
                            def __init__(self, *a, **kw):
                                pass
                        stub.Retry = _Retry
                    elif mod_name == "tkinter":
                        stub.Canvas = object
                        stub.Frame = object
                        stub.Label = object
                    sys.modules[mod_name] = stub
        if "PIL" in sys.modules and "PIL.Image" in sys.modules:
            sys.modules["PIL"].Image = sys.modules["PIL.Image"]
            sys.modules["PIL"].ImageTk = sys.modules.get("PIL.ImageTk")
            sys.modules["PIL"].ImageOps = sys.modules.get("PIL.ImageOps")
            sys.modules["PIL"].ImageEnhance = sys.modules.get("PIL.ImageEnhance")
            sys.modules["PIL"].ImageFilter = sys.modules.get("PIL.ImageFilter")

    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestSyntaxAndBMP(unittest.TestCase):
    def test_python_files_compile(self):
        targets = [
            REPO_ROOT / "dashboard" / "newdash25.py",
            REPO_ROOT / "dashboard" / "vickyhome_media.py",
            REPO_ROOT / "dashboard" / "vickyhome_theme.py",
            REPO_ROOT / "dashboard" / "vickyhome_util.py",
            REPO_ROOT / "dashboard" / "vickyhome_push.py",
            REPO_ROOT / "cinema" / "vickyhome-cinema.py",
            REPO_ROOT / "telegram-bot" / "vickyhome-telegram-bot.py",
            REPO_ROOT / "telegram-bot" / "vickyhome_news.py",
            REPO_ROOT / "telegram-bot" / "vickyhome_camera.py",
            REPO_ROOT / "telegram-bot" / "vickyhome-auth-alert.py",
            REPO_ROOT / "windows-launcher" / "vickyhome_launcher.py",
        ]
        for path in targets:
            py_compile.compile(str(path), doraise=True)

    def test_dashboard_is_strictly_bmp(self):
        src = (REPO_ROOT / "dashboard" / "newdash25.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        non_bmp = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                for ch in node.value:
                    if ord(ch) > 0xFFFF:
                        non_bmp.append((getattr(node, "lineno", 0), hex(ord(ch))))
        self.assertEqual(non_bmp, [], f"Found non-BMP chars in newdash25.py: {non_bmp[:5]}")

    def test_example_config_json_valid(self):
        cfg_path = REPO_ROOT / "dashboard" / "dashboard_config.example.json"
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        self.assertIn("minimal_clock_screen", data["night_mode"])
        self.assertIn("cpu_temp_warn_c", data["alerts"])
        self.assertIn("ram_warn_percent", data["alerts"])
        self.assertIn("disk_warn_percent", data["alerts"])

    def test_linux_scripts_have_lf_endings_and_shebang(self):
        sh_files = [
            REPO_ROOT / "install.sh",
            REPO_ROOT / "dashboard" / "start_dashboard.sh",
            REPO_ROOT / "scripts" / "health_watchdog.sh",
            REPO_ROOT / "scripts" / "backup_configs.sh",
            REPO_ROOT / "scripts" / "update.sh",
            REPO_ROOT / "scripts" / "install_ai_healer.sh",
            REPO_ROOT / "scripts" / "disk_optimize.sh",
            REPO_ROOT / "scripts" / "optimize_server.sh",
            REPO_ROOT / "scripts" / "migrate_to_new_machine.sh",
            REPO_ROOT / "scripts" / "rotate_dashboard_token.sh",
        ]
        for p in sh_files:
            raw = p.read_bytes()
            self.assertTrue(raw.startswith(b"#!/bin/bash\n"), f"{p.name} must start with LF #!/bin/bash")
            self.assertNotIn(b"\r\n", raw, f"{p.name} contains CRLF line endings")

    def test_lean_profile_installer_and_scripts(self):
        installer = (REPO_ROOT / "install.sh").read_text(encoding="utf-8")
        # Default profile is lean; archived components are only installed behind --profile full
        self.assertIn('PROFILE="lean"', installer)
        full_idx = installer.index('if [ "$PROFILE" = "full" ]; then')
        for archived in ("filebrowser.service", "copyparty.service", "vickyhome-cinema.py", "smbd", "cockpit", "auto_usb_mount"):
            self.assertIn(archived, installer)
            self.assertGreater(installer.index(archived), full_idx)
        for required in (
            "AdGuardHome",
            "tailscaled",
            "ufw",
            "vickyhome-watchdog.timer",
            "install_ai_healer.sh",
            "99-usb-webcam-power.rules",
            "--allow-wsl",
            "--profile",
        ):
            self.assertIn(required, installer)

        updater = (REPO_ROOT / "scripts" / "update.sh").read_text(encoding="utf-8")
        self.assertNotIn("vickyhome-cinema", updater)
        self.assertIn("vickyhome-ai-healer.py", updater)

        backup = (REPO_ROOT / "scripts" / "backup_configs.sh").read_text(encoding="utf-8")
        self.assertNotIn("copyparty", backup)
        self.assertNotIn("smb.conf", backup)
        self.assertIn("vickyhome-ai-healer.conf", backup)

        watchdog = (REPO_ROOT / "scripts" / "health_watchdog.sh").read_text(encoding="utf-8")
        self.assertNotIn("vickyhome-cinema.service", watchdog)
        self.assertNotIn("filebrowser.service", watchdog)
        self.assertIn("vickyhome-ai-healer.timer", watchdog)

        # Gemini default model is the currently supported alias for new API keys
        for p in (
            REPO_ROOT / "config" / "vickyhome-tgbot.conf.example",
            REPO_ROOT / "config" / "vickyhome-ai-healer.conf.example",
        ):
            self.assertIn("GEMINI_MODEL=gemini-flash-latest", p.read_text(encoding="utf-8"))

        # Tech news digest is wired into installer, updater and backup, with a feed example
        self.assertIn("vickyhome-technews.timer", installer)
        self.assertIn("vickyhome-technews.timer", updater)
        self.assertIn("vickyhome-trending.timer", installer)
        self.assertIn("vickyhome-trending.timer", updater)
        self.assertIn("vickyhome-technews.json", backup)
        feeds = json.loads((REPO_ROOT / "config" / "vickyhome-technews.json.example").read_text(encoding="utf-8"))["feeds"]
        self.assertGreaterEqual(len(feeds), 10)
        self.assertTrue(all(f.get("url", "").startswith("https://") for f in feeds))


class TestFullStackV19(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.TemporaryDirectory()
        cls._orig_home = os.environ.get("HOME")
        cls._orig_userprofile = os.environ.get("USERPROFILE")
        os.environ["HOME"] = cls.tmpdir.name
        os.environ["USERPROFILE"] = cls.tmpdir.name
        cls._orig_proxies = {k: os.environ.pop(k, None) for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy")}
        os.environ["NO_PROXY"] = "127.0.0.1,localhost"

        cls.dash = _load_module("newdash25_v19", REPO_ROOT / "dashboard" / "newdash25.py", stub_missing=True)
        cls.cinema = _load_module("cinema_v19", REPO_ROOT / "cinema" / "vickyhome-cinema.py")
        cls.bot = _load_module("tgbot_v19", REPO_ROOT / "telegram-bot" / "vickyhome-telegram-bot.py")
        cls.auth = _load_module("auth_v19", REPO_ROOT / "telegram-bot" / "vickyhome-auth-alert.py")

        # 1. Start isolated Dashboard Phone Remote server
        cls.dash.CONFIG_PATH = os.path.join(cls.tmpdir.name, "dashboard_config.json")
        cls.dash.EVENTS_PATH = os.path.join(cls.tmpdir.name, "dashboard_events.json")
        cls.dash.LOG_PATH = os.path.join(cls.tmpdir.name, "dash.log")
        cls.dash.CONFIG["phone_control"]["token"] = "TEST_SECRET_TOKEN_19"
        cls.dash.CONFIG["adguard"]["password"] = "SUPER_SECRET_AGH"
        cls.dash.save_config_atomic(cls.dash.CONFIG)
        cls.dash.log_msg("v1.9 test log line")

        cls.server = cls.dash._ThreadingHTTPServer(("127.0.0.1", 0), cls.dash.PhoneControlHandler)
        cls.port = cls.server.server_address[1]
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

        # 2. Set up isolated Projector Cinema library + HTTP server
        cls.media_dir = Path(cls.tmpdir.name) / "shared"
        (cls.media_dir / "Movies").mkdir(parents=True)
        (cls.media_dir / "USB-Drive").mkdir(parents=True)
        (cls.media_dir / "Oppo find x9").mkdir(parents=True)
        (cls.media_dir / "Movies" / "Interstellar.2014.mp4").write_bytes(b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ" * 10)
        (cls.media_dir / "Movies" / "Interstellar.2014.en.srt").write_text(
            "1\n00:00:01,500 --> 00:00:04,250\nStay!<script>alert(1)</script>\n",
            encoding="utf-8",
        )
        (cls.media_dir / "USB-Drive" / "Vacation_Clip.mkv").write_bytes(b"MKVDATA" * 40)
        (cls.media_dir / "Oppo find x9" / "VID_20260901_120000.mp4").write_bytes(b"CLIPDATA" * 20)

        cin_cfg = {
            "HOST": "127.0.0.1",
            "PORT": "0",
            "MEDIA_ROOT": str(cls.media_dir),
            "STATE_DIR": os.path.join(cls.tmpdir.name, "cinema_state"),
            "CACHE_DIR": os.path.join(cls.tmpdir.name, "cinema_cache"),
            "DASH_URL": cls.base_url,
            "DASH_TOKEN": "TEST_SECRET_TOKEN_19",
            "POSTER_FETCH_ENABLED": "0",
        }
        cls.cin_engine = cls.cinema.CinemaEngine(cin_cfg)
        cls.cin_engine.has_ffmpeg = False  # deterministic SVG fallback test
        cls.cin_server = cls.cinema._ThreadingCinemaServer(
            ("127.0.0.1", 0), cls.cinema.make_cinema_handler(cls.cin_engine)
        )
        cls.cin_port = cls.cin_server.server_address[1]
        cls.cin_url = f"http://127.0.0.1:{cls.cin_port}"
        cls.cin_thread = threading.Thread(target=cls.cin_server.serve_forever, daemon=True)
        cls.cin_thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.cin_server.shutdown()
        cls.cin_server.server_close()
        cls.server.shutdown()
        cls.server.server_close()
        if cls._orig_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = cls._orig_home
        if cls._orig_userprofile is None:
            os.environ.pop("USERPROFILE", None)
        else:
            os.environ["USERPROFILE"] = cls._orig_userprofile
        for k, v in cls._orig_proxies.items():
            if v is not None:
                os.environ[k] = v
        cls.tmpdir.cleanup()

    def _req(self, path, method="GET", body=None, token="TEST_SECRET_TOKEN_19", use_header=False, base=None, extra_headers=None):
        headers = dict(extra_headers or {})
        url = f"{base or self.base_url}{path}"
        if token is not None and base is None:
            if use_header:
                headers["X-Dash-Token"] = token
            else:
                sep = "&" if "?" in url else "?"
                url = f"{url}{sep}token={token}"
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, dict(r.headers), r.read()

    def test_versions(self):
        self.assertEqual(self.dash.DASHBOARD_VERSION, "3.0")
        self.assertEqual(self.cinema.CINEMA_VERSION, "2.0")
        self.assertEqual(self.bot.BOT_VERSION, "3.0")
        self.assertEqual(self.auth.AUTH_ALERT_VERSION, "2.0")

    def test_event_celebration_and_2027_fireworks(self):
        # Normal day -> None (0% CPU)
        self.assertIsNone(self.dash.detect_active_celebration([], now=datetime.datetime(2026, 12, 16, 14, 0), override_mode="auto"))

        # Christmas 2026
        xmas = self.dash.detect_active_celebration([], now=datetime.datetime(2026, 12, 25, 10, 0))
        self.assertEqual(xmas["key"], "christmas")
        self.assertEqual(xmas["theme"]["effect"], "snow")

        # New Year's Eve 2026 live countdown to 2027
        nye = self.dash.detect_active_celebration([], now=datetime.datetime(2026, 12, 31, 23, 55, 0))
        self.assertEqual(nye["key"], "newyear")
        self.assertIn("COUNTDOWN TO 2027: 00h 05m 00s", nye["greeting"])
        self.assertEqual(nye["theme"]["effect"], "fireworks")

        # New Year's Day 2027 fireworks
        nyd = self.dash.detect_active_celebration([], now=datetime.datetime(2027, 1, 1, 0, 1, 0))
        self.assertEqual(nyd["key"], "newyear")
        self.assertIn("HAPPY NEW YEAR 2027!", nyd["greeting"])

        # Pongal & Republic Day
        self.assertEqual(self.dash.detect_active_celebration([], now=datetime.datetime(2027, 1, 15, 9, 0))["key"], "pongal")
        self.assertEqual(self.dash.detect_active_celebration([], now=datetime.datetime(2027, 1, 26, 9, 0))["key"], "tricolor")

        # Custom events from dashboard_events.json (Diwali & Birthday)
        diwali = self.dash.detect_active_celebration(
            [{"title": "Deepavali 2027", "days_left": 0}],
            now=datetime.datetime(2027, 10, 29, 18, 0),
        )
        self.assertEqual(diwali["key"], "diwali")
        bday = self.dash.detect_active_celebration(
            [{"title": "Vicky Birthday", "days_left": 0}],
            now=datetime.datetime(2027, 5, 10, 9, 0),
        )
        self.assertEqual(bday["key"], "birthday")

        # Manual preview & off overrides
        prev = self.dash.detect_active_celebration([], now=datetime.datetime(2026, 12, 16, 14, 0), override_mode="newyear")
        self.assertEqual(prev["key"], "newyear")
        self.assertIn("2027", prev["greeting"])
        self.assertIsNone(self.dash.detect_active_celebration([], now=datetime.datetime(2027, 1, 1, 0, 1), override_mode="off"))

        # HTTP POST /api/celebration + Telegram /celebrate
        code, _, res_b = self._req("/api/celebration", method="POST", body={"mode": "newyear"})
        self.assertEqual(code, 200)
        self.assertIn("NEWYEAR", json.loads(res_b.decode("utf-8"))["status"])
        self.assertEqual(self.dash.STATE.celebration_mode, "newyear")

    def test_deep_merge_config_and_health_score(self):
        merged = self.dash.deep_merge_config(
            self.dash.DEFAULT_CONFIG,
            {"night_mode": {"start_hour": 22}, "alerts": {"battery_low_threshold": 15}},
        )
        self.assertEqual(merged["night_mode"]["start_hour"], 22)
        self.assertIn("minimal_clock_screen", merged["night_mode"])
        self.assertEqual(merged["alerts"]["cpu_temp_warn_c"], 75.0)

        ok_score, ok_grade, _ = self.dash.compute_health_score(
            {"cpu_temp": 48.0, "ram_percent": 42.0, "disk_percent": 50.0, "inet_ping": "12ms", "services": {"AGH": True}}
        )
        self.assertEqual((ok_score, ok_grade), (100, "OPTIMAL"))

        bad_score, bad_grade, _ = self.dash.compute_health_score(
            {"cpu_temp": 84.0, "ram_percent": 96.0, "disk_percent": 96.0, "inet_ping": "Offline", "services": {"AGH": False}}
        )
        self.assertLess(bad_score, 40)
        self.assertEqual(bad_grade, "CRITICAL")

    def test_photo_gallery_sources(self):
        # Main-slide gallery rotates through multiple keyless image sources
        self.assertEqual(self.dash.PHOTO_SOURCE_CYCLE, ["bing", "wallhaven", "wikimedia", "nasa", "picsum"])
        self.assertGreaterEqual(len(self.dash.PHOTO_BING_MARKETS), 8)
        for region in ("en-IN", "en-US", "de-DE", "fr-FR", "zh-CN"):
            self.assertIn(region, self.dash.PHOTO_BING_MARKETS)
        self.assertTrue(self.dash.NASA_PHOTO_TOPICS)
        # Unknown sources are rejected without touching the network
        self.assertFalse(self.dash.fetch_online_photo("no-such-source", 1024, 462))
        # Phase-1 modularization: media/RSS helpers live in vickyhome_media.py
        self.assertEqual(self.dash.fetch_online_photo.__module__, "vickyhome_media")
        self.assertEqual(self.dash.parse_news_feed.__module__, "vickyhome_media")
        # Phase-2 modularization: themes and pure helpers live in their own modules
        self.assertEqual(self.dash.THEMES, self.dash.vickyhome_theme.THEMES)
        self.assertIn("newyear", self.dash.CELEBRATION_THEMES)
        self.assertEqual(self.dash.safe_tcl.__module__, "vickyhome_util")
        self.assertEqual(self.dash.get_moon_phase.__module__, "vickyhome_util")
        self.assertEqual(self.dash._format_rate.__module__, "vickyhome_util")

    def test_festival_calendar_merge(self):
        today = datetime.date(2026, 12, 20)
        fests = self.dash.get_upcoming_festivals(today=today)
        titles = [f["title"] for f in fests]
        self.assertIn("Christmas", titles)        # 25 Dec
        self.assertIn("New Year", titles)         # 1 Jan (next year, MM-DD repeat)
        self.assertIn("Pongal", titles)           # 14 Jan
        ch = next(f for f in fests if f["title"] == "Christmas")
        self.assertEqual((ch["days_left"], ch["kind"]), (5, "festival"))
        self.assertEqual(fests, sorted(fests, key=lambda x: (x["days_left"], x["title"].lower())))

        # Dedup: a personal event with the same name as a festival appears once
        personal = [{"title": "Pongal", "date": "2027-01-14", "days_left": 25, "badge": "in 25d"}]
        merged = self.dash.merge_upcoming_items(personal, fests)
        self.assertEqual(sum(1 for m in merged if m["title"].lower() == "pongal"), 1)
        self.assertEqual(merged, sorted(merged, key=lambda x: (x["days_left"], x["title"].lower())))
        self.assertTrue(all("badge" in m and "kind" in m for m in merged))

        # Personal entries are classified as reminders or events
        merged2 = self.dash.merge_upcoming_items(
            [{"title": "Pay electricity bill", "date": "2027-01-05", "days_left": 16, "badge": "in 16d"}], []
        )
        self.assertEqual(merged2[0]["kind"], "reminder")
        merged3 = self.dash.merge_upcoming_items(
            [{"title": "Movie night", "date": "2027-01-06", "days_left": 17, "badge": "in 17d"}], []
        )
        self.assertEqual(merged3[0]["kind"], "event")

    def test_thought_bank_daily_rotation(self):
        dash = self.dash
        with tempfile.TemporaryDirectory() as td:
            orig = dash.THOUGHT_HISTORY_PATH
            try:
                dash.THOUGHT_HISTORY_PATH = os.path.join(td, "thought_history.json")
                d1 = datetime.date(2027, 3, 1)
                first = dash.pick_daily_thought(today=d1)
                self.assertIsNotNone(first)
                self.assertIn("text", first)
                # Same day -> stable (dashboard restarts don't change the thought)
                self.assertEqual(dash.pick_daily_thought(today=d1)["text"], first["text"])
                # Following days never repeat until the pool cycles
                pool_size = len(dash.build_thought_pool())
                seen = {first["text"]}
                for i in range(1, min(10, pool_size)):
                    it = dash.pick_daily_thought(today=d1 + datetime.timedelta(days=i))
                    self.assertNotIn(it["text"], seen)
                    seen.add(it["text"])
                # After a full cycle repeats are allowed again
                self.assertIsNotNone(dash.pick_daily_thought(today=d1 + datetime.timedelta(days=pool_size)))
            finally:
                dash.THOUGHT_HISTORY_PATH = orig

        # Category preference filters the pool
        pool = self.dash.build_thought_pool(["technology"])
        self.assertTrue(pool)
        self.assertTrue(all(p["category"] == "technology" for p in pool))
        # Thirukkural entries carry Tamil script + English meaning
        kurals = self.dash.THOUGHT_BANK["tamil"]
        self.assertTrue(kurals)
        self.assertTrue(any(any(0x0B80 <= ord(ch) <= 0x0BFF for ch in q["text"]) for q in kurals))
        self.assertTrue(all("\n" in q["text"] for q in kurals))

    def test_wall_preview_endpoint(self):
        # Unauthorized without a valid token
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._req("/api/preview", token="WRONG")
        self.assertEqual(ctx.exception.code, 401)
        ctx.exception.close()

        orig = self.dash.get_wall_preview
        try:
            self.dash.get_wall_preview = lambda max_age=3.0: (b"\xff\xd8fakejpeg", "image/jpeg", None)
            code, hdrs, body = self._req("/api/preview")
            self.assertEqual(code, 200)
            self.assertEqual(hdrs.get("Content-Type"), "image/jpeg")
            self.assertEqual(body, b"\xff\xd8fakejpeg")

            self.dash.get_wall_preview = lambda max_age=3.0: (None, None, "import not found")
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                self._req("/api/preview")
            self.assertEqual(ctx.exception.code, 503)
            ctx.exception.close()
        finally:
            self.dash.get_wall_preview = orig

        # Preview is throttled: repeated requests within max_age capture only once
        orig_cap = self.dash._capture_wall_png
        calls = {"n": 0}

        def fake_cap():
            calls["n"] += 1
            return b"not-an-image", None

        try:
            self.dash._capture_wall_png = fake_cap
            self.dash._WALL_PREVIEW.update(ts=0.0, data=b"", ctype="")
            d1, c1, e1 = self.dash.get_wall_preview(max_age=60)
            d2, _, _ = self.dash.get_wall_preview(max_age=60)
            self.assertEqual(calls["n"], 1)
            self.assertEqual(d1, d2)
            self.assertEqual((c1, e1), ("image/png", None))
        finally:
            self.dash._capture_wall_png = orig_cap
            self.dash._WALL_PREVIEW.update(ts=0.0, data=b"", ctype="")

    def test_metrics_endpoint_and_history(self):
        # Prometheus text includes the documented gauges
        txt = self.dash.build_metrics_text(
            {"cpu_percent": 12.5, "ram_total_mb": 8000, "ram_used_mb": 4000, "services": {"A": True, "B": False}},
            health_score=77,
        )
        self.assertIn("# TYPE vickyhome_cpu_percent gauge", txt)
        self.assertIn("vickyhome_cpu_percent 12.5", txt)
        self.assertIn("vickyhome_services_up 1", txt)
        self.assertIn("vickyhome_services_down 1", txt)
        self.assertIn("vickyhome_health_score 77", txt)
        self.assertTrue(txt.endswith("\n"))

        # Bounded history: interval throttle, retention trim
        hist = [{"ts": 1000, "cpu": 1}, {"ts": 2000, "cpu": 2}]
        _, changed = self.dash.append_metrics_sample(hist, {"ts": 2100, "cpu": 3}, interval_sec=300, retention_days=7)
        self.assertFalse(changed)
        new_hist, changed = self.dash.append_metrics_sample(hist, {"ts": 2500, "cpu": 3}, interval_sec=300, retention_days=7)
        self.assertTrue(changed)
        self.assertEqual(new_hist[-1]["ts"], 2500)
        trimmed, _ = self.dash.append_metrics_sample(
            [{"ts": 100, "cpu": 9}], {"ts": 8 * 86400, "cpu": 5}, interval_sec=300, retention_days=7
        )
        self.assertEqual([p["ts"] for p in trimmed], [8 * 86400])

        # HTTP: metrics text and history JSON are token protected
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._req("/api/metrics", token="WRONG")
        self.assertEqual(ctx.exception.code, 401)
        ctx.exception.close()
        code, hdrs, body = self._req("/api/metrics")
        self.assertEqual(code, 200)
        self.assertIn("text/plain", hdrs.get("Content-Type", ""))
        self.assertIn("vickyhome_health_score", body.decode("utf-8"))

        orig = self.dash.METRICS_HISTORY_PATH
        try:
            self.dash.METRICS_HISTORY_PATH = os.path.join(tempfile.mkdtemp(), "metrics_history.json")
            now = self.bot.time.time()
            with open(self.dash.METRICS_HISTORY_PATH, "w", encoding="utf-8") as f:
                json.dump([{"ts": int(now - 7200), "cpu": 10}, {"ts": int(now - 60), "cpu": 20}], f)
            _, _, body = self._req("/api/metrics/history?hours=1")
            samples = json.loads(body.decode("utf-8"))["samples"]
            self.assertEqual(len(samples), 1)
            self.assertEqual(samples[0]["cpu"], 20)
        finally:
            self.dash.METRICS_HISTORY_PATH = orig

    def test_push_helpers(self):
        push = self.dash.vickyhome_push
        self.assertEqual(push.b64url_decode(push.b64url(b"hello world")), b"hello world")
        self.assertEqual(push._origin_of("https://fcm.googleapis.com/send/x"), "https://fcm.googleapis.com")
        # Invalid subscriptions are rejected
        self.assertIsNone(push.normalize_subscription({}))
        self.assertIsNone(push.normalize_subscription({"endpoint": "http://insecure", "keys": {}}))
        self.assertIsNone(push.normalize_subscription({"endpoint": "https://p.example/x", "keys": {"p256dh": "x", "auth": "y"}}))
        # A well-formed subscription is normalized (65-byte p256dh, 16-byte auth)
        good = {
            "endpoint": "https://push.example.com/abc",
            "keys": {"p256dh": push.b64url(b"\x04" + b"\x01" * 64), "auth": push.b64url(b"\x02" * 16)},
        }
        norm = push.normalize_subscription(good)
        self.assertEqual(norm["endpoint"], good["endpoint"])
        with tempfile.TemporaryDirectory() as td:
            sub_path = os.path.join(td, "subs.json")
            ok, _, count = push.add_subscription(sub_path, good)
            self.assertTrue(ok)
            self.assertEqual(count, 1)
            ok, _, count = push.add_subscription(sub_path, good)  # same endpoint replaces
            self.assertTrue(ok)
            self.assertEqual(count, 1)

        # Push status endpoint (available depends on cryptography; https off by default in tests)
        code, _, body = self._req("/api/push/status")
        self.assertEqual(code, 200)
        st = json.loads(body.decode("utf-8"))
        self.assertIn("available", st)
        self.assertIn("subscriptions", st)

    def test_flight_radius_api(self):
        try:
            _, _, r_b = self._req("/api/flights/radius", method="POST", body={"km": 25})
            self.assertIn("25 km", json.loads(r_b.decode("utf-8"))["status"])
            _, _, st_b = self._req("/api/flights")
            self.assertEqual(json.loads(st_b.decode("utf-8"))["radius_km"], 25)

            _, _, r_b = self._req("/api/flights/radius", method="POST", body={"step": -1})
            self.assertIn("10 km", json.loads(r_b.decode("utf-8"))["status"])

            _, _, r_b = self._req("/api/flights/radius", method="POST", body={"km": 500})
            self.assertIn("error", json.loads(r_b.decode("utf-8")))
        finally:
            self.dash.apply_flight_radius(10)

    def test_news_ticker_parsing_with_fixture(self):
        now_rfc = datetime.datetime.now(datetime.timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")
        rss = (
            '<rss version="2.0"><channel><title>T</title>'
            f'<item><title>AI breakthrough announced</title><pubDate>{now_rfc}</pubDate></item>'
            '<item><title>Celebrity gossip roundup</title></item>'
            '<item><title>Market update today</title></item>'
            '</channel></rss>'
        ).encode("utf-8")
        items = self.dash.parse_news_feed("TESTFEED", rss, max_per_feed=5, hide_words=["gossip"], high_words=["ai"])
        self.assertEqual([i["title"] for i in items], ["AI breakthrough announced", "Market update today"])
        self.assertEqual(items[0]["source"], "TESTFEED")
        self.assertTrue(items[0]["is_new"])       # published minutes ago (UTC-correct)
        self.assertTrue(items[0]["highlight"])    # contains "ai"
        self.assertFalse(items[1]["is_new"])
        self.assertFalse(items[1]["highlight"])
        # Cross-feed duplicate titles are suppressed via the shared seen set
        seen = set()
        self.dash.parse_news_feed("A", rss, hide_words=["gossip"], seen_titles=seen)
        self.assertEqual(self.dash.parse_news_feed("B", rss, hide_words=["gossip"], seen_titles=seen), [])
        # max_per_feed caps the count
        self.assertEqual(len(self.dash.parse_news_feed("C", rss, max_per_feed=1)), 1)

    def test_api_header_only_mode_and_rate_limit(self):
        # Repeated bad tokens get delayed but never lock the owner out
        for _ in range(6):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                self._req("/api/status", token="WRONG")
            self.assertEqual(ctx.exception.code, 401)
            ctx.exception.close()
        code, _, _ = self._req("/api/status")
        self.assertEqual(code, 200)

        # require_header_token: API calls must use a header, not ?token=
        self.dash.CONFIG["phone_control"]["require_header_token"] = True
        try:
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                self._req("/api/status")
            self.assertEqual(ctx.exception.code, 401)
            ctx.exception.close()
            code, _, _ = self._req("/api/status", use_header=True)
            self.assertEqual(code, 200)
        finally:
            self.dash.CONFIG["phone_control"].pop("require_header_token", None)

    def test_dashboard_config_validation(self):
        cfg = self.dash.deep_merge_config(self.dash.DEFAULT_CONFIG, {
            "pages_enabled": ["main", "nope", "photos"],
            "phone_control": {"port": "abc", "token": "CHANGE_ME_TOKEN", "bind": "not-an-ip", "require_header_token": "yes"},
            "slideshow": {"interval_seconds": -5, "photo_refresh_seconds": 0},
            "news": {"read_time_seconds": 0, "feeds": {"OK": "https://example.com/rss", "BAD": "not-a-url"}},
            "latitude": "north",
        })
        issues = self.dash.validate_config(cfg)
        self.assertEqual(cfg["pages_enabled"], ["main", "photos"])
        self.assertEqual(cfg["phone_control"]["port"], 8765)
        self.assertEqual(cfg["phone_control"]["bind"], "0.0.0.0")
        self.assertNotIn("require_header_token", cfg["phone_control"])
        self.assertEqual(cfg["slideshow"]["interval_seconds"], 15)
        self.assertEqual(cfg["slideshow"]["photo_refresh_seconds"], 90)
        self.assertEqual(cfg["news"]["read_time_seconds"], 10)
        # Deep merge keeps the default feeds, adds ours and drops only the invalid one
        self.assertEqual(cfg["news"]["feeds"].get("OK"), "https://example.com/rss")
        self.assertNotIn("BAD", cfg["news"]["feeds"])
        self.assertIn("WORLD", cfg["news"]["feeds"])
        self.assertTrue(any("pages_enabled" in i for i in issues))
        self.assertTrue(any("token" in i for i in issues))
        self.assertTrue(any("latitude" in i for i in issues))
        # A healthy config produces no issues
        clean = self.dash.deep_merge_config(self.dash.DEFAULT_CONFIG, {"phone_control": {"token": "long-random-secret"}})
        clean_issues = [i for i in self.dash.validate_config(clean) if "latitude" not in i and "longitude" not in i]
        self.assertEqual(clean_issues, [])

    def test_effective_location_override(self):
        dash = self.dash
        with tempfile.TemporaryDirectory() as td:
            orig = dash.LOCATION_OVERRIDE_PATH
            try:
                dash.LOCATION_OVERRIDE_PATH = os.path.join(td, "loc.json")
                cfg = {"latitude": 13.08, "longitude": 80.27, "location_name": "Home", "LOCATION_TTL_HOURS": 24}
                self.assertEqual(dash.effective_location(cfg), (13.08, 80.27, "Home"))
                with open(dash.LOCATION_OVERRIDE_PATH, "w", encoding="utf-8") as f:
                    json.dump({"lat": 19.07, "lon": 72.87, "name": "Mumbai", "ts": time.time()}, f)
                self.assertEqual(dash.effective_location(cfg), (19.07, 72.87, "Mumbai"))
                # Stale override -> home again
                with open(dash.LOCATION_OVERRIDE_PATH, "w", encoding="utf-8") as f:
                    json.dump({"lat": 19.07, "lon": 72.87, "name": "Mumbai", "ts": time.time() - 25 * 3600}, f)
                self.assertEqual(dash.effective_location(cfg)[2], "Home")
                # Invalid coordinates are ignored
                with open(dash.LOCATION_OVERRIDE_PATH, "w", encoding="utf-8") as f:
                    json.dump({"lat": 999, "lon": 0, "name": "Bad", "ts": time.time()}, f)
                self.assertEqual(dash.effective_location(cfg)[2], "Home")
                # Corrupt file -> home
                with open(dash.LOCATION_OVERRIDE_PATH, "w", encoding="utf-8") as f:
                    f.write("{nope")
                self.assertEqual(dash.effective_location(cfg)[2], "Home")
                # TTL 0 = never expires
                with open(dash.LOCATION_OVERRIDE_PATH, "w", encoding="utf-8") as f:
                    json.dump({"lat": 19.07, "lon": 72.87, "name": "Mumbai", "ts": 1}, f)
                self.assertEqual(dash.effective_location(dict(cfg, LOCATION_TTL_HOURS=0))[2], "Mumbai")
                # Nameless override gets a readable fallback name
                with open(dash.LOCATION_OVERRIDE_PATH, "w", encoding="utf-8") as f:
                    json.dump({"lat": 12.9, "lon": 79.9, "ts": time.time()}, f)
                self.assertIn("Shared", dash.effective_location(cfg)[2])
            finally:
                dash.LOCATION_OVERRIDE_PATH = orig

    def test_remote_pwa_events_config_and_logs(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._req("/api/status", token="WRONG_TOKEN")
        self.assertEqual(ctx.exception.code, 401)
        ctx.exception.close()

        code, _, html_b = self._req("/")
        html_s = html_b.decode("utf-8")
        self.assertEqual(code, 200)
        self.assertIn("Wall Dashboard Control v3.0", html_s)
        self.assertIn("AdGuard Home (:8081)", html_s)
        self.assertIn("Tailscale Admin Console", html_s)
        # Lean profile: cinema & archived file apps are not exposed in the remote UI
        for archived in ("Projector Cinema", "Projector Remote", "FileBrowser", "Copyparty", "Cockpit HUD"):
            self.assertNotIn(archived, html_s)
        self.assertIn("setRotationPaused(false)", html_s)
        self.assertIn("setRotationPaused(true)", html_s)
        # Slide switcher only lists enabled slides (Main, Sky Dome, Flight Radar)
        self.assertIn("1. Main", html_s)
        self.assertIn("Sky Dome", html_s)
        for gone_page in (1, 2, 3, 6):
            self.assertNotIn(f'id="pg{gone_page}"', html_s)
        # Live wall preview and location cards are present
        self.assertIn('id="pvImg"', html_s)
        self.assertIn("/api/preview", html_s)
        self.assertIn('id="locLbl"', html_s)
        self.assertIn("shareLocation", html_s)
        # Removed remote cards stay removed
        for gone_card in ("mgCanvas", "Banner Message", "Countdown Timer", "briSlider", "Display, Theme"):
            self.assertNotIn(gone_card, html_s)

        _, _, r_pause = self._req("/api/rotate/set", method="POST", body={"paused": True})
        self.assertIn("paused", json.loads(r_pause.decode("utf-8"))["status"].lower())
        self.assertTrue(self.dash.STATE.rotation_paused)
        _, _, r_play = self._req("/api/rotate/set", method="POST", body={"paused": False})
        self.assertIn("playing", json.loads(r_play.decode("utf-8"))["status"].lower())
        self.assertFalse(self.dash.STATE.rotation_paused)

        _, _, raw_c = self._req("/api/config", use_header=True)
        cfg = json.loads(raw_c.decode("utf-8"))["config"]
        self.assertEqual(cfg["phone_control"]["token"], "***REDACTED***")
        self.assertEqual(cfg["adguard"]["password"], "***REDACTED***")

        self._req("/api/events/add", method="POST", body={"title": "Movie Night", "date": "2027-02-14"})
        _, _, ev_raw = self._req("/api/events")
        self.assertEqual(len(json.loads(ev_raw.decode("utf-8"))["events"]), 1)
        self._req("/api/events/delete", method="POST", body={"index": 0})

        self._req("/api/alert/security", method="POST", body={"kind": "SECURITY", "message": "MOTION TEST", "priority": "urgent"})
        _, _, logs_raw = self._req("/api/logs")
        logs = json.loads(logs_raw.decode("utf-8"))
        self.assertTrue(any("MOTION TEST" in a["message"] for a in logs["alerts"]))

    def test_slide_api_updates_status_immediately_for_bot_panel(self):
        # Lean profile: switching slides reflects immediately in /api/status (no async lag)
        _, _, res = self._req("/api/page", method="POST", body={"page": 4})
        self.assertIn("Switched to slide 5", json.loads(res.decode("utf-8"))["status"])
        _, _, st_b = self._req("/api/status")
        st = json.loads(st_b.decode("utf-8"))
        self.assertEqual((st["active_page"], st["active_page_name"]), (4, "Sky Dome"))

        # Next from the last enabled slide wraps to Main, never to a disabled slide
        self._req("/api/page", method="POST", body={"page": 5})
        _, _, step_b = self._req("/api/page/step", method="POST", body={"delta": 1})
        self.assertIn("Switched to slide 1", json.loads(step_b.decode("utf-8"))["status"])
        _, _, st_b = self._req("/api/status")
        st = json.loads(st_b.decode("utf-8"))
        self.assertEqual((st["active_page"], st["active_page_name"]), (0, "Main"))

        # Disabled slides are rejected (Weather/System/Money/Photos/Security are not
        # part of this wall by default) instead of being silently shown
        for disabled in (1, 2, 3, 6, 7):
            _, _, dis_b = self._req("/api/page", method="POST", body={"page": disabled})
            self.assertIn("disabled", json.loads(dis_b.decode("utf-8"))["error"])
        self._req("/api/page", method="POST", body={"page": 0})

        # Enabled slide order respects pages_enabled
        self.assertEqual(self.dash.enabled_page_indices(), [0, 4, 5])
        self.assertEqual(self.dash.enabled_page_indices({"pages_enabled": ["main", "sky"]}), [0, 4])
        self.assertEqual(self.dash.enabled_page_indices({"pages_enabled": ["main", "security"]}), [0, 7])
        self.assertEqual(self.dash.enabled_page_indices({"pages_enabled": []}), [0])

        # Night Clock reflects immediately so the Telegram panel text changes on first tap
        self._req("/api/night_sleep", method="POST", body={"enabled": False})
        _, _, ns_on = self._req("/api/night_sleep", method="POST", body={})
        self.assertIn("ON", json.loads(ns_on.decode("utf-8"))["status"])
        _, _, st_b = self._req("/api/status")
        self.assertTrue(json.loads(st_b.decode("utf-8"))["night_sleep"])
        _, _, ns_off = self._req("/api/night_sleep", method="POST", body={})
        self.assertIn("OFF", json.loads(ns_off.decode("utf-8"))["status"])
        _, _, st_b = self._req("/api/status")
        self.assertFalse(json.loads(st_b.decode("utf-8"))["night_sleep"])

    def test_telegram_callback_panel_updates_and_not_modified_ignored(self):
        bot_cfg = {"DASH_URL": self.base_url, "DASH_TOKEN": "TEST_SECRET_TOKEN_19"}
        orig_ans = self.bot.answer_callback
        orig_edit = self.bot.edit_message
        edits = []
        toasts = []
        self.bot.answer_callback = lambda token, cb_id, text="": toasts.append(text)
        self.bot.edit_message = lambda token, chat_id, msg_id, text, reply_markup=None: edits.append(text)
        try:
            cbq = {
                "id": "cb1",
                "from": {"id": 123, "is_bot": False},
                "message": {"message_id": 77, "chat": {"id": 123, "type": "private"}},
                "data": "dash:p4",
            }
            self.bot.handle_callback_query(bot_cfg, "TOKEN", "123", cbq)
        finally:
            self.bot.answer_callback = orig_ans
            self.bot.edit_message = orig_edit
            self._req("/api/page", method="POST", body={"page": 0})
        self.assertEqual(toasts, ["Switched to slide 5"])
        self.assertEqual(len(edits), 1)
        self.assertIn("Slide: Sky Dome", edits[0])

        # editMessageText "message is not modified" must be swallowed, not logged as an error
        orig_api = self.bot.tg_api
        calls = []

        def fake_tg_api(token, method, data=None, timeout=35):
            calls.append((method, data))
            if len(calls) == 1:
                body = io.BytesIO(
                    b'{"ok":false,"error_code":400,"description":"Bad Request: message is not modified: '
                    b'specified new message content and reply markup are exactly the same"}'
                )
                raise urllib.error.HTTPError("https://api.telegram.org/botX/editMessageText", 400, "Bad Request", {}, body)
            return {"ok": True}

        self.bot.tg_api = fake_tg_api
        try:
            self.bot.edit_message("tok", "1", 42, "same", {"inline_keyboard": []})
            self.bot.edit_message("tok", "1", 42, "changed", {"inline_keyboard": []})
        finally:
            self.bot.tg_api = orig_api
        self.assertEqual([c[0] for c in calls], ["editMessageText", "editMessageText"])
        self.assertEqual(calls[1][1]["text"], "changed")

    def test_cinema_library_streaming_subtitles_and_progress(self):
        # 1. Theater UI loads cleanly
        code, _, html_b = self._req("/", base=self.cin_url, token=None)
        html_s = html_b.decode("utf-8")
        self.assertEqual(code, 200)
        self.assertIn("VickyHome Cinema", html_s)
        self.assertIn("Open in VLC", html_s)
        self.assertIn("MX Player", html_s)

        # 2. Library scan separates Movies from Personal Clips, finds USB & .srt subtitles
        code, _, lib_b = self._req("/api/library?refresh=1", base=self.cin_url, token=None)
        self.assertEqual(code, 200)
        lib = json.loads(lib_b.decode("utf-8"))
        self.assertEqual(lib["total"], 3)
        self.assertEqual(lib["movies_count"], 2)
        self.assertEqual(lib["clips_count"], 1)
        self.assertEqual(len(lib["usb_movies"]), 1)
        movie = [i for i in lib["items"] if i["ext"] == "MP4" and not i["is_clip"]][0]
        self.assertEqual(movie["title"], "Interstellar (2014)")
        self.assertEqual(
            self.cinema.pretty_title("isaiDub.io_-_Collision_Course_2026_Original_1080p_HD.mp4"),
            "Collision Course (2026)",
        )
        self.assertEqual(
            self.cinema.pretty_title("Moviesda.Mobi_-_Sigma_2026_Original_1080p_HD_(3.6_GB).mp4"),
            "Sigma (2026)",
        )
        self.assertEqual(
            self.cinema.pretty_title("isaiDub.io_-_The_Raid_2026_Original_1080p_HD_1.5_GB_.mp4"),
            "The Raid (2026)",
        )
        self.assertEqual(len(movie["subtitles"]), 1)

        # 3. Byte-range streaming (206 Partial Content) & path traversal blocked (404)
        q_movie = urllib.parse.quote(movie["rel"])
        code, hdrs, chunk = self._req(
            f"/stream?path={q_movie}",
            base=self.cin_url,
            token=None,
            extra_headers={"Range": "bytes=10-19"},
        )
        self.assertEqual(code, 206)
        self.assertEqual(chunk, b"ABCDEFGHIJ")
        self.assertIn("bytes 10-19/360", hdrs.get("Content-Range", ""))

        with self.assertRaises(urllib.error.HTTPError) as ctx_trav:
            self._req("/stream?path=../../etc/passwd", base=self.cin_url, token=None)
        self.assertEqual(ctx_trav.exception.code, 404)
        ctx_trav.exception.close()

        # 4. .srt -> WebVTT on-the-fly conversion (with script tag stripped)
        q_sub = urllib.parse.quote(movie["subtitles"][0]["rel"])
        code, hdrs, vtt_b = self._req(f"/subtitle?path={q_sub}", base=self.cin_url, token=None)
        vtt_s = vtt_b.decode("utf-8")
        self.assertEqual(code, 200)
        self.assertIn("WEBVTT", vtt_s)
        self.assertIn("00:00:01.500 --> 00:00:04.250", vtt_s)
        self.assertNotIn("<script>", vtt_s)

        # 5. .m3u playlist & fallback SVG thumbnail
        code, _, m3u_b = self._req(f"/playlist.m3u?path={q_movie}", base=self.cin_url, token=None)
        self.assertEqual(code, 200)
        self.assertIn("#EXTM3U", m3u_b.decode("utf-8"))

        code, hdrs, thumb_b = self._req(f"/thumb?path={q_movie}", base=self.cin_url, token=None)
        self.assertEqual(code, 200)
        self.assertIn("<svg", thumb_b.decode("utf-8"))

        # 5b. Automatic poster title/year parsing, mocked online poster cache & refresh endpoint
        self.assertEqual(self.cinema.split_title_and_year("The Odyssey (2026)"), ("The Odyssey", 2026))
        self.assertEqual(self.cinema.split_title_and_year("Sigma (2026)"), ("Sigma", 2026))
        orig_lookup = self.cinema._lookup_imdb_poster
        orig_http = self.cinema._http_get_bytes
        try:
            self.cin_engine.poster_fetch_enabled = True
            self.cinema._lookup_imdb_poster = lambda title, yr=None: {
                "url": "https://example.invalid/poster.jpg",
                "title": title,
                "year": yr,
                "cast": "Matthew McConaughey, Anne Hathaway",
                "source": "imdb",
            }
            self.cinema._http_get_bytes = lambda url, timeout=6, max_bytes=2000000: (b"\xff\xd8\xff\xe0" + b"J" * 2048, "image/jpeg")
            code, hdrs, poster_b = self._req(f"/thumb?path={q_movie}", base=self.cin_url, token=None)
            self.assertEqual(code, 200)
            self.assertTrue(poster_b.startswith(b"\xff\xd8"))
            meta = self.cin_engine.get_cached_meta("Interstellar (2014)")
            self.assertIn("Matthew McConaughey", meta.get("cast", ""))
            code_r, _, ref_b = self._req("/api/posters/refresh", method="POST", base=self.cin_url, token=None)
            self.assertEqual(code_r, 200)
            self.assertTrue(json.loads(ref_b.decode("utf-8"))["ok"])
        finally:
            self.cinema._lookup_imdb_poster = orig_lookup
            self.cinema._http_get_bytes = orig_http
            self.cin_engine.poster_fetch_enabled = False

        # 6. Watch progress persistence -> Continue Watching
        self._req(
            "/api/progress",
            method="POST",
            body={"path": movie["rel"], "position": 185.0, "duration": 3600.0},
            base=self.cin_url,
            token=None,
        )
        _, _, lib2_b = self._req("/api/library", base=self.cin_url, token=None)
        lib2 = json.loads(lib2_b.decode("utf-8"))
        self.assertEqual(len(lib2["continue_watching"]), 1)
        self.assertEqual(lib2["continue_watching"][0]["position"], 185.0)

        self._req("/api/progress/clear", method="POST", body={"path": movie["rel"]}, base=self.cin_url, token=None)
        _, _, lib3_b = self._req("/api/library", base=self.cin_url, token=None)
        self.assertEqual(len(json.loads(lib3_b.decode("utf-8"))["continue_watching"]), 0)

        # 7. Cinema Mode dims Wall Dashboard via real HTTP bridge
        code, _, cm_b = self._req(
            "/api/cinema_mode",
            method="POST",
            body={"enabled": True, "title": "Interstellar (2014)"},
            base=self.cin_url,
            token=None,
        )
        self.assertEqual(code, 200)
        cm = json.loads(cm_b.decode("utf-8"))
        self.assertTrue(cm["cinema_mode"])
        self.assertIn("wall screen dimmed", cm["status"])
        self.assertTrue(self.dash.STATE.night_sleep_toggle_req)

        # 8. v2.0 Phone Remote page, Favorites & Live Remote Command Queue
        code_rm, _, rm_html = self._req("/remote", base=self.cin_url, token=None)
        self.assertEqual(code_rm, 200)
        self.assertIn("Projector Remote", rm_html.decode("utf-8"))

        code_fv, _, fv_b = self._req("/api/favorites", method="POST", body={"path": movie["rel"]}, base=self.cin_url, token=None)
        self.assertEqual(code_fv, 200)
        self.assertTrue(json.loads(fv_b.decode("utf-8"))["favorite"])

        self._req("/api/remote/cmd", method="POST", body={"action": "play"}, base=self.cin_url, token=None)
        self._req("/api/remote/cmd", method="POST", body={"action": "pause"}, base=self.cin_url, token=None)
        _, _, poll_b = self._req("/api/remote/poll?after=0", base=self.cin_url, token=None)
        cmds = json.loads(poll_b.decode("utf-8"))["commands"]
        self.assertEqual([c["action"] for c in cmds[-2:]], ["play", "pause"])

        self._req("/api/remote/state", method="POST", body={"playing": True, "paused": False, "title": "Interstellar (2014)", "position": 42}, base=self.cin_url, token=None)
        _, _, st_b = self._req("/api/remote/state", base=self.cin_url, token=None)
        self.assertEqual(json.loads(st_b.decode("utf-8"))["title"], "Interstellar (2014)")

        # 9. 4K Clarity Engine (WebGL CAS + Split Compare + Stats HUD) & Zero-Loss Range Caching
        req_rng = urllib.request.Request(
            self.cin_url + "/stream?path=" + urllib.parse.quote(movie["rel"]),
            headers={"Range": "bytes=0-15"},
        )
        with urllib.request.urlopen(req_rng, timeout=5) as r_rng:
            self.assertEqual(r_rng.status, 206)
            body_s = r_rng.read()
            self.assertEqual(len(body_s), 16)
            self.assertTrue(r_rng.headers.get("ETag"))
            self.assertTrue(r_rng.headers.get("Last-Modified"))
            self.assertIn("max-age=", r_rng.headers.get("Cache-Control", ""))

        _, _, home_html = self._req("/", base=self.cin_url, token=None)
        home_txt = home_html.decode("utf-8")
        for marker in ("glCanvas", "initClarityGL", "toggleSplitCompare", "toggleStatsHud", "4K: Ultra", "FidelityFX CAS"):
            self.assertIn(marker, home_txt)
        rem_txt = rm_html.decode("utf-8")
        self.assertIn("4K Clarity Mode", rem_txt)
        self.assertIn("Split A/B", rem_txt)
        st_pic, _, pic_b = self._req("/api/remote/cmd", method="POST", body={"action": "pic_cycle"}, base=self.cin_url, token=None)
        self.assertEqual(st_pic, 200)
        self.assertIn("4K Clarity", json.loads(pic_b.decode("utf-8"))["status"])

    def test_telegram_bot_dashboard_and_cinema_e2e(self):
        bot_cfg = {
            "DASH_URL": self.base_url,
            "DASH_TOKEN": "TEST_SECRET_TOKEN_19",
            "CINEMA_URL": self.cin_url,
        }
        self.assertIn("Wall Dashboard v3.0", self.bot.cmd_dash(bot_cfg))
        self.assertIn("Health Score:", self.bot.cmd_health(bot_cfg))
        self.assertIn("NEWYEAR", self.bot.cmd_celebrate(bot_cfg, "newyear"))
        self.assertIn("Celebration: NEWYEAR", self.bot.cmd_dash(bot_cfg))
        # First-call robustness: invisible chars / spacing variants from mobile keyboards are normalized
        self.assertIn("NEWYEAR", self.bot.cmd_celebrate(bot_cfg, "newyear\u200b"))
        self.assertIn("NEWYEAR", self.bot.cmd_celebrate(bot_cfg, " new year "))
        self.assertIn("Usage: /celebrate", self.bot.cmd_celebrate(bot_cfg, "not-a-mode"))
        self.assertIn("AUTO", self.bot.cmd_celebrate(bot_cfg, "auto"))
        self.assertIn("Celebration: AUTO", self.bot.cmd_dash(bot_cfg))
        self.assertIn("paused", self.bot.cmd_pause(bot_cfg).lower())
        self.assertIn("playing", self.bot.cmd_play(bot_cfg).lower())
        self.assertIn("paused", self.bot.cmd_slide(bot_cfg, "pause").lower())
        self.assertIn("playing", self.bot.cmd_slide(bot_cfg, "play").lower())
        self.assertIn("Switched to slide 5", self.bot.cmd_slide(bot_cfg, "sky"))
        # Slides outside the wall (system/money/photos/...) are not reachable through the bot
        for gone in ("system", "money", "photos", "weather"):
            self.assertIn("Unknown slide", self.bot.cmd_slide(bot_cfg, gone))
        self.assertIn("1-4", self.bot.cmd_slide(bot_cfg, ""))
        self.assertIn("Theme set to OLED", self.bot.cmd_theme(bot_cfg, "oled"))
        self.assertIn("Banner displayed", self.bot.cmd_banner(bot_cfg, "!Movie starting"))
        self.assertIn("Brightness set to 65%", self.bot.cmd_brightness(bot_cfg, "65"))
        self.assertIn("Timer started", self.bot.cmd_timer(bot_cfg, "5"))
        self.assertIn("Timer canceled", self.bot.cmd_timer(bot_cfg, "cancel"))
        self.assertIn("Night Clock ON", self.bot.cmd_night(bot_cfg, "on"))

        dash_kb = json.dumps(self.bot.build_dash_keyboard())
        self.assertIn("dash:play", dash_kb)
        self.assertIn("dash:pause", dash_kb)
        self.assertIn("cel:newyear", dash_kb)
        self.assertIn("heal:check", dash_kb)
        self.assertIn("sec:on", dash_kb)
        # Lean profile: cinema & archived apps are not exposed in bot UI
        self.assertNotIn("cin:", dash_kb)
        self.assertNotIn("dash:p6", dash_kb)
        self.assertFalse(hasattr(self.bot, "cmd_cinema"))
        self.assertFalse(hasattr(self.bot, "build_cinema_keyboard"))
        help_txt = self.bot.cmd_help(bot_cfg)
        self.assertNotIn("/cinema", help_txt)
        self.assertIn("/menu", help_txt)
        # Map math for the animated flight map (Web Mercator + zoom choice)
        self.assertEqual(self.bot._latlon_to_world_px(0, 0, 0), (128.0, 128.0))
        x, y = self.bot._latlon_to_world_px(0, 180, 1)
        self.assertAlmostEqual(x, 512.0)
        self.assertAlmostEqual(y, 256.0)
        z_wide = self.bot._pick_map_zoom(50, 13.08)
        z_close = self.bot._pick_map_zoom(2, 13.08)
        self.assertGreater(z_close, z_wide)          # smaller area -> closer zoom
        self.assertTrue(8 <= z_wide <= 17 and 8 <= z_close <= 17)
        self.assertEqual(self.bot._pick_map_zoom(10, 13.08, min_z=12, max_z=12), 12)
        # Progressive trail reveal for the animation
        pts = [(0, 0), (1, 1), (2, 2), (3, 3), (4, 4)]
        self.assertEqual(self.bot._progressive_points(pts, 0.0), pts[:2])
        self.assertEqual(self.bot._progressive_points(pts, 1.0), pts)
        self.assertEqual(len(self.bot._progressive_points(pts, 0.5)), 3)
        self.assertEqual(self.bot._progressive_points([], 1.0), [])
        self.assertEqual(self.bot._progressive_points(pts, "bad"), pts)

        # Flight alert location card renders a real JPEG (home + aircraft direction/distance)
        card = self.bot.render_flight_location_card(
            {"callsign": "TEST123", "dist_km": 4.2, "compass": "NE", "alt_ft": 12000,
             "speed_kmh": 400, "aircraft": "A320"}, "Chennai"
        )
        self.assertTrue(card and card.startswith(b"\xff\xd8"))

        # Health service list trimmed to lean profile
        svc_pairs = dict(self.bot.MONITORED_SERVICES)
        for archived in ("Projector Cinema", "Copyparty", "FileBrowser", "Samba SMB", "Samba NMB"):
            self.assertNotIn(archived, svc_pairs)
        self.assertIn("AI Healer", svc_pairs)
        self.assertIn("Watchdog", svc_pairs)
        self.assertIn("AdGuardHome", svc_pairs)
        self.assertIn("Tailscale", svc_pairs)

    def test_ai_healer_safety_failover_and_cooldowns(self):
        healer = _load_module("ai_healer_test", REPO_ROOT / "scripts" / "vickyhome-ai-healer.py")

        # 1. Strict allowlist gate rejects dangerous or non-allowlisted actions
        approved, rejected = healer.validate_actions([
            "restart_service:vickyhome-cinema",
            "restart_service:ssh",
            "restart_service:wicd",
            "rm -rf /",
            "reboot",
            "clear_caches",
            "trim_logs_and_tmp",
            "cool_cpu",
            "restart_dashboard",
        ])
        self.assertEqual(approved, ["restart_service:vickyhome-cinema", "clear_caches", "trim_logs_and_tmp", "cool_cpu", "restart_dashboard"])
        self.assertEqual(rejected, ["restart_service:ssh", "restart_service:wicd", "rm -rf /", "reboot"])

        # 2. Secret scrubber strips all key formats before any external AI call.
        # Fixture keys are assembled at runtime (not written as full literals)
        # so committed sources never contain key-shaped strings.
        raw_log = " ".join([
            "Authorization: Bearer abc123",
            "token=secret999",
            "AIzaSy" + "ABCDEF1234567890123456789012345",
            "gsk_" + "secretgroqkey123456789012345",
            "sk-or-v1-" + "secretopenrouterkey1234567890",
        ])
        scrubbed = healer.scrub_secrets(raw_log)
        for leaked in ("abc123", "secret999", "AIzaSyABCDEF", "gsk_secretgroq", "sk-or-v1-secret"):
            self.assertNotIn(leaked, scrubbed)

        # 3. Markdown-fenced JSON parsing from LLMs
        parsed = healer._extract_json_obj('```json\n{"severity":"warn","root_cause":"High RAM","actions":["clear_caches"],"advice":"Monitor"}\n```')
        self.assertEqual(parsed["actions"], ["clear_caches"])

        # 4. Offline SRE fallback works when all API keys are empty
        fake_snap = {
            "timestamp": "2026-12-16 21:35:00",
            "hostname": "vickyhome",
            "mem": {"total_mb": 992, "avail_mb": 55, "swap_total_mb": 1487, "swap_used_mb": 200, "swap_pct": 13.4},
            "temp_c": 89.0,
            "load": {"1m": 1.2, "5m": 1.1, "15m": 0.9},
            "disk": {"total_gb": 145.0, "free_gb": 10.0, "used_pct": 93.1},
            "services": {"vickyhome-cinema": "down"},
            "dashboard": {"running": True, "api_ok": True, "error": ""},
            "anomalies": [
                {"type": "service_down", "target": "vickyhome-cinema", "severity": "warn", "detail": "cinema down"},
                {"type": "low_ram", "target": "memory", "severity": "critical", "detail": "RAM 55 MB"},
                {"type": "high_disk", "target": "/", "severity": "critical", "detail": "Disk 93%"},
                {"type": "high_temp", "target": "cpu", "severity": "critical", "detail": "Temp 89C"},
            ],
            "error_logs": {},
        }
        empty_cfg = dict(healer.DEFAULT_CONFIG)
        diag = healer.diagnose_with_ai(fake_snap, empty_cfg)
        self.assertEqual(diag["severity"], "critical")
        self.assertIn("restart_service:vickyhome-cinema", diag["actions"])
        self.assertIn("clear_caches", diag["actions"])
        self.assertIn("trim_logs_and_tmp", diag["actions"])
        self.assertIn("cool_cpu", diag["actions"])

        # 5. Cooldown + hourly anti-loop cap
        st = {"action_timestamps": {"clear_caches": 1000.0}, "recent_actions": [1100.0]}
        res = healer.execute_allowlisted_plan(["clear_caches", "reboot"], st, {"ACTION_COOLDOWN_SEC": "1800", "MAX_ACTIONS_PER_HOUR": "2"}, dry_run=True, now_ts=1200.0)
        by_act = {r["action"]: r["status"] for r in res}
        self.assertEqual(by_act["clear_caches"], "cooldown")
        self.assertEqual(by_act["reboot"], "blocked_unsafe")

        # 6. Automatic key inheritance from tgbot.conf
        td = Path(tempfile.mkdtemp(prefix="healer_cfg_"))
        try:
            tg_f = td / "tg.conf"
            h_f = td / "h.conf"
            tg_f.write_text("GEMINI_API_KEY=AIzaInheritedKey12345\n", encoding="utf-8")
            h_f.write_text("AUTO_HEAL=1\nGEMINI_API_KEY=\n", encoding="utf-8")
            loaded = healer.load_config(str(h_f), str(tg_f))
            self.assertEqual(loaded["GEMINI_API_KEY"], "AIzaInheritedKey12345")
        finally:
            shutil.rmtree(td, ignore_errors=True)

    def test_dynamic_webcam_detection_priority_and_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            dev = Path(td) / "dev"
            sysv = Path(td) / "sys" / "video4linux"
            by_id = dev / "v4l" / "by-id"
            dev.mkdir()
            sysv.mkdir(parents=True)

            def add_sysfs(idx, name, index="0"):
                d = sysv / f"video{idx}"
                d.mkdir()
                (d / "name").write_text(name, encoding="utf-8")
                (d / "index").write_text(index, encoding="utf-8")
                return d

            # Case 1: nothing connected -> clear warning, no crash
            cam, err = self.bot.detect_webcam("", by_id_dir=str(by_id), sys_dir=str(sysv), dev_dir=str(dev))
            self.assertIsNone(cam)
            self.assertIn("No webcam detected", err)

            # Case 2: built-in only -> built-in selected
            (dev / "video0").write_text("", encoding="utf-8")
            add_sysfs(0, "Lenovo EasyCamera")
            cam, err = self.bot.detect_webcam("", by_id_dir=str(by_id), sys_dir=str(sysv), dev_dir=str(dev))
            self.assertIsNone(err)
            self.assertEqual(cam["kind"], "builtin")
            self.assertEqual(cam["index"], 0)
            self.assertIn("EasyCamera", cam["name"])

            # Case 3: external Logitech + built-in + metadata node -> external wins, metadata skipped
            (dev / "video2").write_text("", encoding="utf-8")
            add_sysfs(2, "HD Pro Webcam C920")
            (dev / "video3").write_text("", encoding="utf-8")
            add_sysfs(3, "UVC metadata", index="1")
            cams = self.bot.list_v4l_cameras(by_id_dir=str(by_id), sys_dir=str(sysv), dev_dir=str(dev))
            self.assertEqual([c["index"] for c in cams], [2, 0])
            self.assertEqual(cams[0]["kind"], "external")
            self.assertEqual(cams[1]["kind"], "builtin")
            cam, err = self.bot.detect_webcam("", by_id_dir=str(by_id), sys_dir=str(sysv), dev_dir=str(dev))
            self.assertIsNone(err)
            self.assertEqual(cam["index"], 2)
            self.assertEqual(cam["kind"], "external")

            # Case 4: external unplugged -> automatic fallback to built-in
            (dev / "video2").unlink()
            (dev / "video3").unlink()
            cam, err = self.bot.detect_webcam("", by_id_dir=str(by_id), sys_dir=str(sysv), dev_dir=str(dev))
            self.assertIsNone(err)
            self.assertEqual(cam["index"], 0)
            self.assertEqual(cam["kind"], "builtin")

            # Case 5: explicit config override wins when the device exists
            (dev / "video2").write_text("", encoding="utf-8")
            cam, err = self.bot.detect_webcam(
                str(dev / "video0"), by_id_dir=str(by_id), sys_dir=str(sysv), dev_dir=str(dev)
            )
            self.assertIsNone(err)
            self.assertEqual(cam["index"], 0)
            self.assertEqual(os.path.realpath(cam["path"]), os.path.realpath(str(dev / "video0")))

            # Capture helpers: resolution parsing (OpenCV-first capture path)
            self.assertEqual(self.bot._parse_resolution("1024x768"), (1024, 768))
            self.assertEqual(self.bot._parse_resolution(" 640 x 480 "), (640, 480))
            self.assertEqual(self.bot._parse_resolution(""), (1280, 720))
            self.assertEqual(self.bot._parse_resolution("bogus"), (1280, 720))

            # Case 6: /dev/v4l/by-id symlink layout (persistent names, metadata index1 ignored)
            (dev / "video2").unlink()
            by_id.mkdir(parents=True)
            (by_id / "usb-Image_Processor_Lenovo_EasyCamera-video-index0").mkdir()
            (by_id / "usb-Image_Processor_Lenovo_EasyCamera-video-index1").mkdir()
            cam, err = self.bot.detect_webcam("", by_id_dir=str(by_id), sys_dir=str(sysv), dev_dir=str(dev))
            self.assertIsNone(err)
            self.assertEqual(cam["index"], 0)
            self.assertEqual(cam["kind"], "builtin")
            self.assertTrue(cam["by_id"].endswith("-video-index0"))

    def test_menu_camera_buttons(self):
        bot = self.bot
        kb = json.dumps(bot.build_dash_keyboard())
        self.assertIn("cam:snap", kb)
        self.assertIn("cam:snapshot", kb)

        sent, toasts, edits = [], [], []
        orig = (bot.capture_snapshot, bot.send_photo, bot.answer_callback, bot.edit_message)
        bot.capture_snapshot = lambda device=None: (b"\xff\xd8fakejpeg", None)
        bot.send_photo = lambda token, chat, jpg, caption="", timeout=25: sent.append((jpg, caption))
        bot.answer_callback = lambda token, cb_id, text="": toasts.append(text)
        bot.edit_message = lambda token, chat, mid, text, reply_markup=None: edits.append(text)
        try:
            cbq = {
                "id": "cb2",
                "from": {"id": 123, "is_bot": False},
                "message": {"message_id": 78, "chat": {"id": 123, "type": "private"}},
                "data": "cam:snap",
            }
            bot.handle_callback_query({"DASH_URL": self.base_url, "DASH_TOKEN": "TEST_SECRET_TOKEN_19"}, "TOKEN", "123", cbq)
        finally:
            bot.capture_snapshot, bot.send_photo, bot.answer_callback, bot.edit_message = orig
        self.assertEqual(sent[0][0], b"\xff\xd8fakejpeg")
        self.assertEqual(toasts, ["Photo sent"])
        self.assertEqual(len(edits), 1)

    def test_technews_parsing_dedup_and_quiet_hours(self):
        bot = self.bot
        # Modularization: news/trending helpers live in vickyhome_news.py
        self.assertEqual(bot.parse_feed_xml.__module__, "vickyhome_news")
        self.assertEqual(bot.fetch_trending_repos.__module__, "vickyhome_news")
        rss = (
            '<rss version="2.0"><channel><title>Feed</title>'
            '<item><title>Agentic AI is here</title><link>https://example.com/a?utm_source=x</link>'
            '<pubDate>Tue, 16 Dec 2026 10:00:00 GMT</pubDate></item>'
            '<item><title>Second story</title><link>https://example.com/b</link></item>'
            '</channel></rss>'
        )
        items = bot.parse_feed_xml(rss)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["title"], "Agentic AI is here")
        atom = (
            '<feed xmlns="http://www.w3.org/2005/Atom">'
            '<entry><title>Atom entry</title><link rel="alternate" href="https://example.org/x"/>'
            '<updated>2026-12-16T08:00:00Z</updated></entry></feed>'
        )
        a = bot.parse_feed_xml(atom)
        self.assertEqual(len(a), 1)
        self.assertEqual(a[0]["link"], "https://example.org/x")

        # Tracking params are stripped so the same story dedups across feeds
        self.assertEqual(
            bot.vickyhome_news._canonical_link("https://Example.com/a/?utm_source=x&id=2"),
            bot.vickyhome_news._canonical_link("https://example.com/a?id=2"),
        )
        self.assertEqual(bot.parse_hour_range("22-7"), (22 * 60, 7 * 60))
        self.assertEqual(bot.parse_hour_range("22:30-07:15"), (22 * 60 + 30, 7 * 60 + 15))
        self.assertIsNone(bot.parse_hour_range("nope"))
        self.assertIsNotNone(bot.vickyhome_news._parse_pub_ts("Tue, 16 Dec 2026 10:00:00 GMT"))
        self.assertIsNotNone(bot.vickyhome_news._parse_pub_ts("2026-12-16T08:00:00Z"))

        dig = bot.format_technews_digest([{"label": "AI", "title": "Hello", "link": "https://example.com/a"}])
        self.assertIn("[AI] Hello", dig)
        self.assertIn("https://example.com/a", dig)

        with tempfile.TemporaryDirectory() as td:
            orig = (bot.vickyhome_news.TECH_NEWS_STATE_PATH, bot.vickyhome_news.TECH_NEWS_SETTINGS_PATH, bot.vickyhome_news.TECH_NEWS_CONFIG_PATH, bot.vickyhome_news.fetch_tech_news_items)
            try:
                bot.vickyhome_news.TECH_NEWS_STATE_PATH = os.path.join(td, "seen.json")
                bot.vickyhome_news.TECH_NEWS_SETTINGS_PATH = os.path.join(td, "settings.json")
                bot.vickyhome_news.TECH_NEWS_CONFIG_PATH = os.path.join(td, "feeds.json")
                fake = [
                    {"title": "Agentic AI news", "link": "https://example.com/a", "published": "", "label": "AI"},
                    {"title": "Agentic AI news", "link": "https://other.com/a", "published": "", "label": "HN"},
                    {"title": "Old story", "link": "https://example.com/old", "published": "", "label": "AI"},
                    {"title": "Horoscope today", "link": "https://example.com/h", "published": "", "label": "AI"},
                ]
                bot.vickyhome_news.fetch_tech_news_items = lambda feeds=None: list(fake)
                cfg = {"TECH_NEWS_EXCLUDE": "horoscope", "TECH_NEWS_QUIET_HOURS": ""}
                fresh, total = bot.collect_tech_news(cfg)
                self.assertEqual(total, 4)
                # duplicate title across feeds and excluded keyword are dropped
                self.assertEqual([f["title"] for f in fresh], ["Agentic AI news", "Old story"])

                # Digest is balanced: max 2 headlines per source label
                many = [
                    {"title": f"GitHub repo {i}", "link": f"https://github.com/x/{i}", "published": "", "label": "GITHUB"}
                    for i in range(4)
                ] + [{"title": "AI headline", "link": "https://ai.example/1", "published": "", "label": "AI"}]
                picked = bot._pick_balanced(many, 5, 2)
                self.assertEqual(sum(1 for p in picked if p["label"] == "GITHUB"), 2)
                self.assertEqual(len(picked), 3)

                digest = bot.technews_run(cfg)
                self.assertIn("Agentic AI news", digest)
                self.assertTrue(os.path.exists(bot.vickyhome_news.TECH_NEWS_STATE_PATH))
                self.assertEqual(bot.technews_run(cfg), "")  # nothing new on the second run

                bot.save_news_settings({"enabled": False})
                bot.vickyhome_news.fetch_tech_news_items = lambda feeds=None: [
                    {"title": "Fresh item", "link": "https://example.com/f", "published": "", "label": "AI"}
                ]
                self.assertEqual(bot.technews_run(cfg), "")  # /technews off disables pushes
                bot.save_news_settings({"enabled": True})

                now = datetime.datetime.now()
                cfg_q = {"TECH_NEWS_QUIET_HOURS": f"{now.hour}-{(now.hour + 1) % 24}"}
                self.assertEqual(bot.technews_run(cfg_q), "")  # quiet hours: skipped, not marked seen
                self.assertIn("Fresh item", bot.technews_run(cfg_q, force=True))
            finally:
                (
                    bot.vickyhome_news.TECH_NEWS_STATE_PATH,
                    bot.vickyhome_news.TECH_NEWS_SETTINGS_PATH,
                    bot.vickyhome_news.TECH_NEWS_CONFIG_PATH,
                    bot.vickyhome_news.fetch_tech_news_items,
                ) = orig

    def test_technews_quiet_hours_boundaries_and_seen_cap(self):
        # 22-7 quiet window boundaries (minutes of day)
        start, end = self.bot.parse_hour_range("22-7")
        self.assertTrue(self.bot.is_in_schedule(22 * 60, start, end))
        self.assertFalse(self.bot.is_in_schedule(21 * 60 + 59, start, end))
        self.assertTrue(self.bot.is_in_schedule(6 * 60 + 59, start, end))
        self.assertFalse(self.bot.is_in_schedule(7 * 60, start, end))

        with tempfile.TemporaryDirectory() as td:
            orig = self.bot.vickyhome_news.TECH_NEWS_STATE_PATH
            try:
                self.bot.vickyhome_news.TECH_NEWS_STATE_PATH = os.path.join(td, "seen.json")
                # save caps the store to the newest TECH_NEWS_MAX_SEEN entries
                self.bot.save_news_seen({f"k{i}": 1000.0 + i for i in range(self.bot.TECH_NEWS_MAX_SEEN + 100)})
                with open(self.bot.vickyhome_news.TECH_NEWS_STATE_PATH, encoding="utf-8") as f:
                    saved = json.load(f)
                self.assertEqual(len(saved), self.bot.TECH_NEWS_MAX_SEEN)
                # load drops entries older than the 30-day window
                now = self.bot.time.time()
                with open(self.bot.vickyhome_news.TECH_NEWS_STATE_PATH, "w", encoding="utf-8") as f:
                    json.dump({"old": now - 40 * 86400, "fresh": now}, f)
                self.assertEqual(list(self.bot.load_news_seen()), ["fresh"])
            finally:
                self.bot.vickyhome_news.TECH_NEWS_STATE_PATH = orig

    def test_parallel_feed_fetch(self):
        bot = self.bot
        orig_get = bot.vickyhome_news._http_get_text
        seen = []

        def fake_get(url, timeout=15):
            seen.append(url)
            time.sleep(0.2)  # 7 feeds sequential would need >= 1.4 s
            if "bad" in url:
                raise RuntimeError("feed down")
            n = url.rsplit("/", 1)[-1]
            return (
                '<rss version="2.0"><channel><item>'
                f'<title>Story {n}</title><link>https://example.com/{n}</link>'
                "</item></channel></rss>"
            )

        try:
            bot.vickyhome_news._http_get_text = fake_get
            feeds = [{"label": f"F{i}", "url": f"https://example.com/{i}"} for i in range(6)]
            feeds.append({"label": "BAD", "url": "https://example.com/bad"})
            started = time.time()
            items = bot.vickyhome_news.fetch_tech_news_items(feeds)
            elapsed = time.time() - started
        finally:
            bot.vickyhome_news._http_get_text = orig_get
        # Every feed is attempted (the failing one is isolated) and yields its items
        self.assertEqual(len(seen), 7)
        self.assertEqual(len(items), 6)
        self.assertEqual({i["label"] for i in items}, {f"F{i}" for i in range(6)})
        # Concurrent fetching: well under the sequential time
        self.assertLess(elapsed, 1.3)

    def test_trending_digest(self):
        bot = self.bot
        # HTML summaries are stripped to plain text (tags removed, entities decoded)
        items = bot.parse_feed_xml(
            b'<rss version="2.0"><channel><item><title>owner/repo</title>'
            b'<link>https://github.com/owner/repo</link>'
            b'<description>&lt;p&gt;A cool &amp;amp; fast tool&lt;/p&gt;</description></item></channel></rss>'
        )
        self.assertEqual(items[0]["summary"], "A cool & fast tool")
        repos = bot._trending_from_items(items)
        self.assertEqual(repos[0]["name"], "owner/repo")
        self.assertEqual(repos[0]["desc"], "A cool & fast tool")
        # Duplicates collapse
        self.assertEqual(len(bot._trending_from_items(items + items)), 1)
        # Adult-content repos are filtered out of the digest
        nsfw = [{"title": "x/hentai-client", "link": "https://github.com/x/hentai-client", "summary": "adult content"}]
        self.assertEqual(bot._trending_from_items(nsfw), [])

        msg = bot.format_trending_digest(
            [{"name": "o/r", "url": "https://github.com/o/r", "desc": "d", "stars": 1234}],
            today=datetime.date(2027, 1, 3),
        )
        self.assertIn("Weekly GitHub Trending", msg)
        self.assertIn("o/r", msg)
        self.assertIn("1,234", msg)

        # RSS failure falls back to the GitHub search API
        orig = bot.vickyhome_news._http_get_text
        calls = []

        def fake_get(url, timeout=15):
            calls.append(url)
            if "GitHubTrendingRSS" in url:
                raise RuntimeError("feed down")
            return json.dumps({"items": [{
                "full_name": "fallback/repo", "html_url": "https://github.com/fallback/repo",
                "description": "x", "stargazers_count": 9,
            }]})

        try:
            bot.vickyhome_news._http_get_text = fake_get
            repos, err = bot.fetch_trending_repos()
        finally:
            bot.vickyhome_news._http_get_text = orig
        self.assertIsNone(err)
        self.assertEqual(repos[0]["name"], "fallback/repo")
        self.assertTrue(any("api.github.com" in u for u in calls))

    def test_security_clip_helpers(self):
        bot = self.bot
        # Resolution specs and dynamic mode choice
        self.assertIsNone(bot.parse_res_spec("auto"))
        self.assertIsNone(bot.parse_res_spec("bogus"))
        self.assertEqual(bot.parse_res_spec("1280x720"), (1280, 720))
        modes = [(1920, 1080), (1280, 720), (640, 480)]
        self.assertEqual(bot.choose_stream_mode(modes), (1280, 720))       # auto caps at 720p
        self.assertEqual(bot.choose_stream_mode(modes, 640, 480), (640, 480))
        self.assertEqual(bot.choose_stream_mode(modes, 800, 600), (640, 480))
        self.assertEqual(bot.choose_stream_mode(modes, 4000, 4000), (1920, 1080))
        self.assertEqual(bot.choose_stream_mode([], 0, 0), (640, 480))

        # Motion-driven recording stop rules
        self.assertFalse(bot._clip_should_stop(now_ts=100, start_ts=90, last_motion_ts=95, idle_sec=10, max_sec=600))
        self.assertTrue(bot._clip_should_stop(now_ts=106, start_ts=90, last_motion_ts=95, idle_sec=10, max_sec=600))
        self.assertFalse(bot._clip_should_stop(now_ts=105, start_ts=90, last_motion_ts=104, idle_sec=10, max_sec=600))
        self.assertTrue(bot._clip_should_stop(now_ts=700, start_ts=90, last_motion_ts=699, idle_sec=10, max_sec=600))
        # Fixed mode keeps the old behavior
        self.assertFalse(bot._clip_should_stop(now_ts=100, start_ts=90, last_motion_ts=95, idle_sec=10, max_sec=600, fixed_end_ts=110))
        self.assertTrue(bot._clip_should_stop(now_ts=110, start_ts=90, last_motion_ts=95, idle_sec=10, max_sec=600, fixed_end_ts=110))

        # Camera mode probe cache: written once, read back fresh, ignored when stale
        with tempfile.TemporaryDirectory() as td:
            orig = bot.CAMERA_PROBE_CACHE_PATH
            orig_mem = dict(bot._CAMERA_CAPS_CACHE)
            try:
                bot.CAMERA_PROBE_CACHE_PATH = os.path.join(td, "camera_modes.json")
                bot._CAMERA_CAPS_CACHE.clear()
                self.assertIsNone(bot._probe_cache_read("/dev/video0"))
                bot._probe_cache_write("/dev/video0", [(1280, 720), (640, 480)])
                bot._CAMERA_CAPS_CACHE.clear()
                self.assertEqual(bot.probe_camera_capabilities("/dev/video0"), [(1280, 720), (640, 480)])
                # Stale entry (older than the TTL) is ignored
                with open(bot.CAMERA_PROBE_CACHE_PATH, "w", encoding="utf-8") as f:
                    json.dump({"/dev/video9": {"modes": [[640, 480]], "ts": 0}}, f)
                self.assertIsNone(bot._probe_cache_read("/dev/video9"))
            finally:
                bot.CAMERA_PROBE_CACHE_PATH = orig
                bot._CAMERA_CAPS_CACHE.clear()
                bot._CAMERA_CAPS_CACHE.update(orig_mem)

        # Segment captions
        self.assertIn("part 2", bot._clip_caption_part("Security Clip", 2, 121.4))
        self.assertIn("121s", bot._clip_caption_part("Security Clip", 2, 121.4))
        self.assertEqual(bot._clip_caption_part("Security Clip", 0, None), "Security Clip")

    def test_update_result_is_reported_once(self):
        bot = self.bot
        with tempfile.TemporaryDirectory() as td:
            orig_base, orig_send = bot._STATE_BASE, bot.send_message
            sent = []
            try:
                bot._STATE_BASE = td
                bot.send_message = lambda token, chat, text, reply_markup=None: sent.append(text)
                path = os.path.join(td, "update_status.json")
                with open(path, "w", encoding="utf-8") as f:
                    json.dump({"ts": bot.time.time(), "ok": True, "message": "Update OK - abc deployed", "reported": False}, f)
                bot.report_last_update("tok", "123", attempts=1, delay=0)
                # Second run must not repeat it (reported flag)
                bot.report_last_update("tok", "123", attempts=1, delay=0)
                # Old results are ignored
                with open(path, "w", encoding="utf-8") as f:
                    json.dump({"ts": bot.time.time() - 3 * 3600, "ok": True, "message": "old", "reported": False}, f)
                bot.report_last_update("tok", "123", attempts=1, delay=0)
            finally:
                bot._STATE_BASE, bot.send_message = orig_base, orig_send
            self.assertEqual(len(sent), 1)
            self.assertIn("Update OK", sent[0])

    def test_remote_ops_helpers(self):
        bot = self.bot
        # Only allowlisted actions can be extracted from AI text
        clean, actions = bot.extract_ai_actions("Camera looks stuck. [[ACTION:reload_camera]]")
        self.assertEqual(actions, ["reload_camera"])
        self.assertNotIn("ACTION", clean)
        self.assertEqual(bot.extract_ai_actions("try [[ACTION:rm_rf]] instead")[1], [])
        _, actions = bot.extract_ai_actions("[[ACTION:update]] and [[ACTION:update]]")
        self.assertEqual(actions, ["update"])
        # Every action is described, confirmable and either internal or request-backed
        for name, spec in bot.REMOTE_ACTIONS.items():
            self.assertTrue(spec.get("label"), name)
            self.assertTrue(spec.get("confirm"), name)
            self.assertTrue(spec.get("internal") or spec.get("request"), name)

        # Request-backed actions only write a request file (the root dispatcher runs it)
        with tempfile.TemporaryDirectory() as td:
            orig = bot.OPS_REQUEST_PATH
            try:
                bot.OPS_REQUEST_PATH = os.path.join(td, "ops_request.json")
                msg = bot._run_remote_action("backup")
                self.assertIn("queued", msg)
                with open(bot.OPS_REQUEST_PATH, encoding="utf-8") as f:
                    req = json.load(f)
                self.assertEqual(req["action"], "backup")
                self.assertIn("ts", req)
                self.assertIn("Unknown action", bot._run_remote_action("nope"))
            finally:
                bot.OPS_REQUEST_PATH = orig
        # Menus contain every action
        kb = json.dumps(bot.build_ops_menu_keyboard())
        for name in bot.REMOTE_ACTIONS:
            self.assertIn(f"ops:ask:{name}", kb)
        self.assertIn("ops:run:update", json.dumps(bot.build_ops_confirm_keyboard("update")))
        # AI context is compact and contains no credentials
        ctx = bot.build_ai_context()
        self.assertLessEqual(len(ctx), 2000)
        self.assertNotIn("TELEGRAM_BOT_TOKEN", ctx)

    def test_offline_notify_queue_and_panel_helpers(self):
        bot = self.bot
        # Offline failures are recognized, other errors are not
        self.assertTrue(bot._is_offline_error(urllib.error.URLError("no route to host")))
        self.assertFalse(bot._is_offline_error(ValueError("bad")))

        # Record-mode precedence: config > panel choice > motion
        self.assertEqual(bot._effective_record_mode({}), "motion")
        self.assertEqual(bot._effective_record_mode({}, "continuous"), "continuous")
        self.assertEqual(bot._effective_record_mode({"SECURITY_RECORD_MODE": "motion"}, "continuous"), "motion")
        self.assertEqual(bot._effective_record_mode({"SECURITY_RECORD_MODE": "bogus"}, "continuous"), "continuous")

        # Auto-arm at startup: off by default, disabled when a schedule exists
        self.assertFalse(bot._auto_arm_enabled({}))
        self.assertTrue(bot._auto_arm_enabled({"SECURITY_AUTO_ARM": "1"}))
        self.assertFalse(bot._auto_arm_enabled({"SECURITY_AUTO_ARM": "1"}, has_schedule=True))
        self.assertFalse(bot._auto_arm_enabled({"SECURITY_AUTO_ARM": "0"}))

        with tempfile.TemporaryDirectory() as td:
            orig = bot.NOTIFY_QUEUE_PATH
            try:
                bot.NOTIFY_QUEUE_PATH = os.path.join(td, "queue.json")
                now = time.time()
                self.assertEqual(bot.load_notify_queue(), [])
                bot.queue_notification("motion alert", jpg_bytes=b"\xff\xd8jpg", ts=now - 100)
                bot.queue_notification("second alert", ts=now - 50)
                q = bot.load_notify_queue()
                self.assertEqual([x["text"] for x in q], ["motion alert", "second alert"])
                self.assertTrue(q[0]["jpg"])
                # Expired entries are dropped when the next item is queued
                bot.queue_notification("fresh alert", ts=now)
                with open(bot.NOTIFY_QUEUE_PATH, "w", encoding="utf-8") as f:
                    json.dump([{"ts": now - 49 * 3600, "text": "old"}, {"ts": now, "text": "fresh alert"}], f)
                bot.queue_notification("newer", ts=now + 1)
                self.assertEqual([x["text"] for x in bot.load_notify_queue()], ["fresh alert", "newer"])
                # The queue is capped
                for i in range(bot.NOTIFY_QUEUE_MAX + 5):
                    bot.queue_notification(f"n{i}", ts=now + 2 + i)
                self.assertEqual(len(bot.load_notify_queue()), bot.NOTIFY_QUEUE_MAX)
                # One-line catch-up summary
                summary = bot.build_notify_summary(bot.load_notify_queue())
                self.assertIn("Back online", summary)
                self.assertIn("security alert(s)", summary)
                self.assertEqual(bot.build_notify_summary([]), "")
            finally:
                bot.NOTIFY_QUEUE_PATH = orig

    def test_motion_confirmation_and_adaptive_thresholds(self):
        bot = self.bot
        # Stationary blob never confirms (static object / steady scene)
        tracks, confirmed = [], []
        for _ in range(6):
            tracks, confirmed = bot._update_motion_tracks(tracks, [(100, 100, 20, 20)])
        self.assertEqual(confirmed, [])
        self.assertEqual(len(tracks), 1)

        # A steadily moving blob confirms after min frames + shift
        tracks, results = [], []
        for i in range(5):
            tracks, confirmed = bot._update_motion_tracks(tracks, [(100 + i * 5, 100, 20, 20)])
            results.append(bool(confirmed))
        self.assertIn(True, results[2:])

        # Erratic jumps (wind flicker) exceed max_dist -> new track each frame -> never confirmed
        tracks, confirmed = [], []
        for pos in (100, 400, 120, 500, 140):
            tracks, confirmed = bot._update_motion_tracks(tracks, [(pos, 100, 20, 20)])
        self.assertEqual(confirmed, [])

        # Two blobs are tracked independently
        tracks, confirmed = [], []
        for i in range(4):
            tracks, confirmed = bot._update_motion_tracks(
                tracks, [(100 + i * 4, 100, 20, 20), (300 - i * 4, 200, 20, 20)]
            )
        self.assertEqual(len(confirmed), 2)

        # Bright light: stricter foreground cutoff and bigger blobs; dark: bigger blobs
        self.assertEqual(bot._adaptive_fg_threshold(200), (230, 1.5))
        self.assertEqual(bot._adaptive_fg_threshold(20), (200, 2.0))
        self.assertEqual(bot._adaptive_fg_threshold(120), (200, 1.0))
        self.assertEqual(bot._adaptive_fg_threshold("bad"), (200, 1.0))

        # Tone-mapping strength grows away from mid-gray
        self.assertAlmostEqual(bot._tone_strength(128), 0.15, places=2)
        self.assertGreater(bot._tone_strength(250), bot._tone_strength(128))
        self.assertGreater(bot._tone_strength(5), bot._tone_strength(128))
        self.assertEqual(bot._tone_strength("bad"), 0.15)

        # Camera exposure/gain config: auto by default, clamped manual values
        self.assertEqual(bot._camera_ctl_values({}), {})
        self.assertEqual(bot._camera_ctl_values({"SECURITY_CAM_EXPOSURE": "auto", "SECURITY_CAM_GAIN": "auto"}), {})
        self.assertEqual(
            bot._camera_ctl_values({"SECURITY_CAM_EXPOSURE": "166", "SECURITY_CAM_GAIN": "100"}),
            {"auto_exposure": 1, "exposure_time_absolute": 166, "gain": 100},
        )
        self.assertEqual(bot._camera_ctl_values({"SECURITY_CAM_EXPOSURE": "5000"})["exposure_time_absolute"], 2500)
        self.assertEqual(bot._camera_ctl_values({"SECURITY_CAM_EXPOSURE": "bad"}), {})

        # v4l2 control parsing finds only the auto-lighting controls
        listing = (
            "             brightness 0x00980900 (int)    : min=0 max=255 step=1 default=128 value=128\n"
            "          backlight_compensation 0x0098091c (int)    : min=0 max=2 step=1 default=1 value=1\n"
            "                 exposure_auto 0x009a0901 (menu)   : min=0 max=3 default=3 value=3\n"
            "          exposure_auto_priority 0x009a0903 (bool)   : default=1 value=1\n"
        )
        self.assertEqual(
            bot._supported_ctrls(listing),
            {"backlight_compensation", "exposure_auto", "exposure_auto_priority"},
        )
        # The Brio names it auto_exposure - both spellings must be recognized
        brio_listing = (
            "    backlight_compensation 0x0098091c (int) : min=0 max=1 step=1 default=1 value=1\n"
            "    auto_exposure 0x009a0901 (menu) : min=0 max=3 default=3 value=3 (Aperture Priority Mode)\n"
            "    exposure_time_absolute 0x009a0902 (int) : min=5 max=2500 step=1 default=156 value=666\n"
        )
        self.assertEqual(
            bot._supported_ctrls(brio_listing),
            {"backlight_compensation", "auto_exposure"},
        )
        self.assertEqual(bot._supported_ctrls(""), set())

    def test_night_detection_params(self):
        bot = self.bot
        self.assertEqual(bot._night_detection_params(80), (False, 1.0, True))
        # Dark frame: larger minimum blob, no HOG pass
        self.assertEqual(bot._night_detection_params(20), (True, 2.0, False))
        self.assertEqual(bot._night_detection_params(20, dark_luma=10), (False, 1.0, True))
        self.assertEqual(bot._night_detection_params(20, night_auto=False), (False, 1.0, True))
        self.assertEqual(bot._night_detection_params("bad"), (False, 1.0, True))

    def test_security_archive_helpers(self):
        bot = self.bot
        # Prune decision is pure: only when above max_pct, deleting oldest until target_pct
        sizes = [100, 100, 100, 100]  # oldest first
        self.assertEqual(bot._archive_delete_count(sizes, used_bytes=400, total_bytes=1000), 0)   # 40% - no prune
        self.assertEqual(bot._archive_delete_count(sizes, used_bytes=850, total_bytes=1000), 2)   # 85% -> <= 70%
        self.assertEqual(bot._archive_delete_count([500, 100], used_bytes=850, total_bytes=1000), 1)  # one big old file
        self.assertEqual(bot._archive_delete_count([10, 10], used_bytes=850, total_bytes=1000), 2)  # can't reach target: all
        self.assertEqual(bot._archive_delete_count([], used_bytes=990, total_bytes=1000), 0)
        self.assertEqual(bot._archive_delete_count(sizes, used_bytes=850, total_bytes=0), 0)

        with tempfile.TemporaryDirectory() as td:
            p1 = bot.archive_security_media(b"\xff\xd8data1", ".jpg", "person", media_dir=td)
            p2 = bot.archive_security_media(b"\xff\xd8data2", ".jpg", "person", media_dir=td)
            self.assertTrue(p1 and p2 and p1 != p2)  # unique names even in the same second
            self.assertTrue(os.path.basename(p1).endswith("_person.jpg"))
            src = os.path.join(td, "src.mp4")
            with open(src, "wb") as f:
                f.write(b"mp4data")
            p3 = bot.archive_security_media_file(src, "clip01", media_dir=td)
            self.assertTrue(p3 and p3.endswith("_clip01.mp4"))
            with open(p3, "rb") as f:
                self.assertEqual(f.read(), b"mp4data")

            # Sub-folders (continuous/ + motion/) are pruned together, oldest first
            sub = os.path.join(td, "continuous")
            os.makedirs(sub, exist_ok=True)
            old_f = os.path.join(sub, "old.mp4")
            with open(old_f, "wb") as f:
                f.write(b"y" * 400)
            os.utime(old_f, (time.time() - 3600, time.time() - 3600))
            real = getattr(os, "statvfs", None)  # Linux only
            class Fake:
                f_blocks = 1000
                f_bfree = 150
                f_frsize = 1
            os.statvfs = lambda path: Fake()
            try:
                self.assertGreaterEqual(bot.prune_media_archive(td, max_pct=80, target_pct=70), 1)
            finally:
                if real is None:
                    del os.statvfs
                else:
                    os.statvfs = real
            self.assertFalse(os.path.exists(old_f))

            # Age-based cleanup for continuous recordings
            aged = os.path.join(sub, "aged.mp4")
            with open(aged, "wb") as f:
                f.write(b"z" * 10)
            os.utime(aged, (time.time() - 90 * 3600, time.time() - 90 * 3600))
            fresh = os.path.join(sub, "fresh.mp4")
            with open(fresh, "wb") as f:
                f.write(b"z" * 10)
            self.assertEqual(bot.prune_media_aged(sub, keep_hours=72), 1)
            self.assertTrue(os.path.exists(fresh))
            self.assertEqual(bot.prune_media_aged(sub, keep_hours=0), 0)  # disabled

        # Effective archive/record settings (shared by arm() and /security_status)
        d, mx, tg, kh, mode = bot._media_settings_from_cfg({})
        self.assertEqual(d, bot.SECURITY_ARCHIVE_DEFAULT_DIR)
        self.assertEqual((mx, tg, kh, mode), (80.0, 70.0, 0.0, "motion"))
        d, mx, tg, kh, mode = bot._media_settings_from_cfg({
            "SECURITY_MEDIA_ARCHIVE": "0", "SECURITY_RECORD_MODE": "continuous",
            "SECURITY_MEDIA_MAX_PCT": "90", "SECURITY_MEDIA_TARGET_PCT": "85",
            "SECURITY_CONTINUOUS_KEEP_HOURS": "48",
        })
        self.assertEqual(d, "")
        self.assertEqual((mx, tg, kh, mode), (90.0, 85.0, 48.0, "continuous"))
        _, mx, tg, _, _ = bot._media_settings_from_cfg({"SECURITY_MEDIA_MAX_PCT": "oops", "SECURITY_MEDIA_TARGET_PCT": "99"})
        self.assertEqual(mx, 80.0)
        self.assertLess(tg, mx)

        # Notification toggle persists in the security state file
        with tempfile.TemporaryDirectory() as td:
            orig_state = bot.SECURITY_STATE_PATH
            try:
                bot.SECURITY_STATE_PATH = os.path.join(td, "security_state.json")
                self.assertTrue(bot._load_notify_setting())
                self.assertTrue(bot._save_notify_setting(False))
                self.assertFalse(bot._load_notify_setting())
                with open(bot.SECURITY_STATE_PATH, encoding="utf-8") as f:
                    self.assertEqual(json.load(f)["notify_enabled"], False)
            finally:
                bot.SECURITY_STATE_PATH = orig_state

    def test_bot_conf_validation(self):
        bot = self.bot
        bot._CONF_WARNED.clear()
        cfg = {
            "TELEGRAM_BOT_TOKEN": "x",
            "FLIGHT_ALERTS": "2",
            "SECURITY_FPS": "fast",
            "SECURITY_SCHEDULE": "25:99-aa",
            "TECH_NEWS_QUIET_HOURS": "banana",
            "SOME_TYPO_KEY": "1",
        }
        self.assertIs(bot.validate_conf(cfg), cfg)
        for key in ("SOME_TYPO_KEY", "FLIGHT_ALERTS", "SECURITY_FPS", "SECURITY_SCHEDULE", "TECH_NEWS_QUIET_HOURS"):
            self.assertIn(key, bot._CONF_WARNED)
        # Inline comments are stripped on load; '#' inside a value is preserved
        with tempfile.TemporaryDirectory() as td:
            orig_conf = bot.CONF_PATH
            try:
                bot.CONF_PATH = os.path.join(td, "bot.conf")
                with open(bot.CONF_PATH, "w", encoding="utf-8") as f:
                    f.write(
                        "TELEGRAM_BOT_TOKEN=abc#def\n"
                        "TECH_NEWS_MAX_PER_RUN=5        # max headlines per digest\n"
                        "SECURITY_FPS=6 # fps\n"
                    )
                loaded = bot.load_conf()
                self.assertEqual(loaded["TELEGRAM_BOT_TOKEN"], "abc#def")
                self.assertEqual(loaded["TECH_NEWS_MAX_PER_RUN"], "5")
                self.assertEqual(loaded["SECURITY_FPS"], "6")
            finally:
                bot.CONF_PATH = orig_conf

        # A healthy config warns about nothing, including all documented optional keys
        bot._CONF_WARNED.clear()
        bot.validate_conf({
            "TELEGRAM_BOT_TOKEN": "x",
            "TECH_NEWS_QUIET_HOURS": "22-7",
            "SECURITY_SCHEDULE": "23:00-06:00",
            "SECURITY_FPS": "6",
            "SECURITY_STREAM_RES": "auto",
            "SECURITY_MEDIA_ARCHIVE": "1",
            "SECURITY_MEDIA_DIR": "/home/shared/security_media",
            "SECURITY_MEDIA_MAX_PCT": "80",
            "SECURITY_MEDIA_TARGET_PCT": "70",
            "SECURITY_RECORD_MODE": "continuous",
            "SECURITY_CONTINUOUS_KEEP_HOURS": "72",
            "SECURITY_CLIP_MODE": "until_motion_stops",
            "SECURITY_MOTION_IDLE_SECONDS": "10",
            "SECURITY_MAX_CLIP_MINUTES": "10",
            "SECURITY_SEGMENT_SECONDS": "120",
            "SECURITY_MIN_FREE_MB": "500",
        })
        self.assertEqual(bot._CONF_WARNED, set())

    def test_technews_feed_config_validation(self):
        with tempfile.TemporaryDirectory() as td:
            cfg_file = Path(td) / "feeds.json"
            orig = self.bot.vickyhome_news.TECH_NEWS_CONFIG_PATH
            try:
                self.bot.vickyhome_news.TECH_NEWS_CONFIG_PATH = str(cfg_file)
                cfg_file.write_text(json.dumps({"feeds": [
                    {"label": "GOOD", "url": "https://example.com/rss"},
                    {"label": "DISABLED", "url": "https://example.com/x", "enabled": False},
                    {"label": "BADURL", "url": "ftp://example.com/rss"},
                    {"label": "NOURL"},
                    "https://example.com/plain",
                    42,
                ]}), encoding="utf-8")
                feeds = self.bot.load_tech_news_feeds()
                self.assertEqual([f["label"] for f in feeds], ["GOOD", "NEWS"])
                self.assertEqual(feeds[1]["url"], "https://example.com/plain")
                # Missing/broken file falls back to the built-in defaults
                cfg_file.write_text("{not json", encoding="utf-8")
                self.assertEqual(len(self.bot.load_tech_news_feeds()), len(self.bot.DEFAULT_TECH_NEWS_FEEDS))
            finally:
                self.bot.vickyhome_news.TECH_NEWS_CONFIG_PATH = orig

    def test_object_detector_helpers(self):
        objs = _load_module("objects_test", REPO_ROOT / "telegram-bot" / "vickyhome_objects.py")
        self.assertAlmostEqual(objs._iou((0, 0, 10, 10), (0, 0, 10, 10)), 1.0)
        self.assertEqual(objs._iou((0, 0, 10, 10), (20, 20, 30, 30)), 0.0)
        boxes = [(0, 0, 10, 10), (1, 1, 11, 11), (50, 50, 60, 60)]
        self.assertEqual(objs._nms(boxes, [0.9, 0.8, 0.7]), [0, 2])

        # MobileNet-SSD rows are [img_id, class_id, conf, x1, y1, x2, y2]:
        # background class skipped, low confidence dropped
        ssd = [[[
            [0, 0, 0.99, 0.1, 0.1, 0.2, 0.2],
            [0, 15, 0.80, 0.1, 0.1, 0.3, 0.3],
            [0, 12, 0.10, 0.5, 0.5, 0.6, 0.6],
        ]]]
        dets = objs.parse_ssd_output(ssd, conf_threshold=0.35)
        self.assertEqual([d[0] for d in dets], ["person"])

        # YOLO: per-column best class above the threshold
        rows = [[100.0, 300.0], [100.0, 300.0], [40.0, 40.0], [40.0, 40.0]]
        rows += [[0.0, 0.0] for _ in range(80)]
        rows[4 + 0] = [0.9, 0.2]    # person
        rows[4 + 16] = [0.1, 0.6]   # dog
        dets = objs.parse_yolo_output([rows], conf_threshold=0.35)
        self.assertEqual([d[0] for d in dets], ["person", "dog"])

        # Class filter and graceful missing-model handling
        self.assertEqual([d[0] for d in objs.filter_classes(dets, ["dog"])], ["dog"])
        self.assertEqual(len(objs.filter_classes(dets, [])), len(dets))
        self.assertIsNone(objs.load_object_detector("/nonexistent/model.onnx"))

    def test_telegram_security_schedule_and_auth_helpers(self):
        sched = self.bot.parse_security_schedule("23:00-06:00")
        self.assertTrue(self.bot.is_in_schedule(23 * 60 + 30, *sched))
        self.assertFalse(self.bot.is_in_schedule(14 * 60, *sched))
        self.assertEqual(self.auth.classify_ip("127.0.0.1"), "Localhost")
        self.assertEqual(self.auth.classify_ip("100.88.12.34"), "Tailscale VPN")
        self.assertEqual(self.auth.classify_ip("192.168.1.50"), "Home LAN")
        self.assertEqual(self.auth.classify_ip("8.8.8.8"), "EXTERNAL INTERNET")


if __name__ == "__main__":
    unittest.main(verbosity=2)
