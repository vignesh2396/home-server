#!/usr/bin/env python3
"""vickyhome Offline Control Panel - desktop app for the security camera.

Talks to the bot's localhost API (default http://127.0.0.1:8766), so it works
with no internet at all:
  * Security ON / OFF (arm / disarm the camera)
  * Recording mode: Motion or Continuous
  * Telegram notifications ON / OFF (recording continues either way)
  * Snap test (captures a photo and shows it right here)
  * Open the local archive folder

Status badges show whether the bot, camera, stream and Telegram are working.
"""

import json
import os
import subprocess
import sys
import threading
import tkinter as tk
import urllib.error
import urllib.request
from pathlib import Path

APP_TITLE = "vickyhome Panel"
API_DEFAULT = "http://127.0.0.1:8766"
CONFIG_PATH = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")) / "vickyhome-panel.json"
DASH_CONFIG = Path.home() / "dashboard_config.json"

BG = "#0b1220"
PANEL = "#111a2c"
PANEL2 = "#16233b"
FG = "#e2e8f0"
MUT = "#64748b"
ACC = "#38bdf8"
OK = "#22c55e"
BAD = "#ef4444"
WARN = "#f59e0b"


def load_panel_cfg():
    cfg = {"api": API_DEFAULT, "token": ""}
    try:
        if CONFIG_PATH.exists():
            cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")) or {})
    except Exception:
        pass
    if not cfg.get("token"):
        try:
            dash = json.loads(DASH_CONFIG.read_text(encoding="utf-8"))
            cfg["token"] = (dash.get("phone_control") or {}).get("token", "")
        except Exception:
            pass
    return cfg


def save_panel_cfg(cfg):
    try:
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    except Exception:
        pass


class Panel(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.configure(bg=BG)
        self.geometry("600x640")
        self.minsize(560, 600)
        self.cfg = load_panel_cfg()
        self._busy = False
        self._snap_photo = None
        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(300, self._poll)

    # ---------------- helpers ----------------
    def _api(self, path, method="GET", payload=None, timeout=10):
        url = self.cfg["api"].rstrip("/") + path
        data = None
        headers = {"X-Panel-Token": self.cfg.get("token", "")}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(), r.headers.get("Content-Type", "")

    def _log(self, text):
        self.log.configure(state="normal")
        self.log.insert("end", text.rstrip() + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _action(self, title, fn):
        if self._busy:
            return
        self._busy = True
        self._set_buttons("disabled")
        self._log(f"--- {title} ---")

        def work():
            try:
                fn()
            except urllib.error.HTTPError as e:
                body = ""
                try:
                    body = e.read().decode("utf-8", "ignore")
                    body = json.loads(body).get("error", body)
                except Exception:
                    pass
                msg = f"ERROR {e.code}: {body or e.reason}"
                self.after(0, lambda m=msg: self._log(m))
            except urllib.error.URLError:
                self.after(0, lambda: self._log("Bot API unreachable - is the bot running? (offline panel still works for local actions once it is)"))
            except Exception as e:  # noqa: BLE001 - show every failure
                msg = f"ERROR: {e}"
                self.after(0, lambda m=msg: self._log(m))
            finally:
                self.after(0, self._done)

        threading.Thread(target=work, daemon=True).start()

    def _done(self):
        self._busy = False
        self._set_buttons("normal")

    def _post(self, path, payload):
        raw, _ctype = self._api(path, "POST", payload)
        res = json.loads(raw.decode("utf-8"))
        msg = res.get("message") or res.get("error") or "done"
        self.after(0, lambda: self._log(msg))

    # ---------------- UI ----------------
    def _build_ui(self):
        hdr = tk.Frame(self, bg=BG)
        hdr.pack(fill="x", padx=14, pady=(12, 4))
        tk.Label(hdr, text="vickyhome", font=("Segoe UI", 18, "bold"), fg=ACC, bg=BG).pack(side="left")
        tk.Label(hdr, text="  panel (offline)", font=("Segoe UI", 11), fg=MUT, bg=BG).pack(side="left")

        badge_row = tk.Frame(self, bg=BG)
        badge_row.pack(fill="x", padx=14, pady=(6, 2))
        self.badges = {}
        for key, label in (
            ("bot", "Bot"),
            ("security", "Security"),
            ("camera", "Camera"),
            ("telegram", "Telegram"),
            ("mode", "Mode"),
            ("notify", "Notify"),
            ("disk", "Disk"),
        ):
            b = tk.Label(badge_row, text=f"{label}: ?", bg=PANEL, fg=MUT, padx=8, pady=3,
                         font=("Segoe UI", 9, "bold"))
            b.pack(side="left", padx=(0, 5), pady=2)
            self.badges[key] = b

        g1 = self._group("Security camera")
        self.btn_on = self._button(g1, "Security ON", lambda: self._action("Security ON", lambda: self._post("/api/security", {"action": "on"})))
        self.btn_off = self._button(g1, "Security OFF", lambda: self._action("Security OFF", lambda: self._post("/api/security", {"action": "off"})))

        g2 = self._group("Recording mode")
        self.btn_motion = self._button(g2, "Motion based", lambda: self._action("Motion mode", lambda: self._post("/api/mode", {"mode": "motion"})))
        self.btn_cctv = self._button(g2, "Continuous (24/7)", lambda: self._action("Continuous mode", lambda: self._post("/api/mode", {"mode": "continuous"})))

        g3 = self._group("Telegram notifications")
        self.btn_notify_on = self._button(g3, "Notify ON", lambda: self._action("Notify ON", lambda: self._post("/api/notify", {"enabled": True})))
        self.btn_notify_off = self._button(g3, "Notify OFF", lambda: self._action("Notify OFF", lambda: self._post("/api/notify", {"enabled": False})))

        g4 = self._group("Camera test & archive")
        self.btn_snap = self._button(g4, "Snap test", self._snap)
        self.btn_open = self._button(g4, "Open archive folder", self._open_archive)

        self.snap_canvas = tk.Canvas(self, bg="#050912", height=150, highlightthickness=1,
                                    highlightbackground="#1E293B")
        self.snap_canvas.pack(fill="x", padx=14, pady=(8, 0))

        self.log = tk.Text(self, height=8, bg="#070d18", fg="#94a3b8", relief="flat",
                           font=("Consolas", 9), state="disabled")
        self.log.pack(fill="both", expand=True, padx=14, pady=(8, 12))

    def _group(self, title):
        outer = tk.Frame(self, bg=BG)
        outer.pack(fill="x", padx=14, pady=(8, 0))
        tk.Label(outer, text=title.upper(), fg=MUT, bg=BG, font=("Segoe UI", 8, "bold")).pack(anchor="w")
        inner = tk.Frame(outer, bg=PANEL)
        inner.pack(fill="x", pady=(3, 0))
        return inner

    def _button(self, parent, text, cmd):
        b = tk.Button(parent, text=text, command=cmd, bg=PANEL2, fg=FG, relief="flat",
                      activebackground=ACC, activeforeground="#04121f", cursor="hand2",
                      padx=10, pady=5, font=("Segoe UI", 9))
        b.pack(side="left", padx=4, pady=5)
        return b

    def _all_buttons(self):
        return [self.btn_on, self.btn_off, self.btn_motion, self.btn_cctv,
                self.btn_notify_on, self.btn_notify_off, self.btn_snap, self.btn_open]

    def _set_buttons(self, state):
        for b in self._all_buttons():
            b.configure(state=state)

    # ---------------- actions ----------------
    def _snap(self):
        def run():
            raw, ctype = self._api("/api/snap", timeout=25)
            if "jpeg" not in (ctype or ""):
                self.after(0, lambda: self._log(raw.decode("utf-8", "ignore")[:200]))
                return
            self.after(0, lambda: self._show_snap(raw))
            self.after(0, lambda: self._log(f"snapshot captured ({len(raw)} bytes)"))

        self._action("Snap test", run)

    def _show_snap(self, jpg_bytes):
        try:
            import io

            from PIL import Image, ImageTk

            img = Image.open(io.BytesIO(jpg_bytes)).convert("RGB")
            cw = max(200, self.snap_canvas.winfo_width())
            ch = max(80, self.snap_canvas.winfo_height())
            img.thumbnail((cw - 8, ch - 8))
            self._snap_photo = ImageTk.PhotoImage(img)
            self.snap_canvas.delete("all")
            self.snap_canvas.create_image(cw // 2, ch // 2, image=self._snap_photo)
        except Exception as e:  # noqa: BLE001 - display failure only
            self._log(f"could not display snapshot: {e}")

    def _open_archive(self):
        def run():
            raw, _ = self._api("/api/status")
            st = json.loads(raw.decode("utf-8"))
            folder = st.get("archive_dir") or ""
            if not folder:
                self.after(0, lambda: self._log("archive is OFF in the bot config"))
                return
            opener = "xdg-open" if os.name != "nt" else "explorer"
            subprocess.Popen([opener, folder])
            self.after(0, lambda: self._log(f"opened {folder}"))

        self._action("Open archive", run)

    # ---------------- status polling ----------------
    def _poll(self):
        def work():
            try:
                raw, _ = self._api("/api/status", timeout=6)
                self.after(0, lambda: self._apply_status(json.loads(raw.decode("utf-8"))))
            except Exception:
                self.after(0, self._apply_offline)

        threading.Thread(target=work, daemon=True).start()
        self.after(4000, self._poll)

    def _badge(self, key, label, value, color):
        self.badges[key].configure(text=f"{label}: {value}", fg=color)

    def _apply_status(self, st):
        self._badge("bot", "Bot", "running", OK)
        armed = bool(st.get("armed"))
        self._badge("security", "Security", "ARMED" if armed else "off", BAD if armed else MUT)
        cam = st.get("camera") or ""
        age = st.get("stream_age_sec")
        if cam and (age is None or age < 15):
            self._badge("camera", "Camera", "ok", OK)
        elif cam:
            self._badge("camera", "Camera", f"stale {age:.0f}s", WARN)
        else:
            self._badge("camera", "Camera", "none", BAD)
        self._badge("telegram", "Telegram", "online" if st.get("telegram_online") else "offline",
                    OK if st.get("telegram_online") else WARN)
        mode = (st.get("record_mode") or "?").upper()
        self._badge("mode", "Mode", mode, ACC)
        notify = bool(st.get("notify"))
        self._badge("notify", "Notify", "ON" if notify else "OFF", OK if notify else MUT)
        disk = st.get("disk") or {}
        if disk:
            pct = float(disk.get("percent", 0))
            self._badge("disk", "Disk", f"{pct:.0f}%", BAD if pct >= 80 else OK)
        else:
            self._badge("disk", "Disk", "?", MUT)

    def _apply_offline(self):
        for key, label in (("bot", "Bot"), ("camera", "Camera"), ("telegram", "Telegram")):
            self._badge(key, label, "bot offline", BAD)

    def _on_close(self):
        save_panel_cfg(self.cfg)
        self.destroy()


def main():
    app = Panel()
    app.mainloop()


if __name__ == "__main__":
    main()
