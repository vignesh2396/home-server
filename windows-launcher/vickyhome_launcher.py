#!/usr/bin/env python3
"""vickyhome Windows Launcher - a small control panel for the WSL2 testbed.

Buttons:
  * Wall window  - stops the headless service and shows the dashboard in a real
                   window on this PC (starts VcXsrv if needed).
  * Headless     - closes the window instance and restarts the systemd service.
  * Telegram bot - start / restart / stop vickyhome-telegram-bot.service.
  * Webcam       - attaches the USB webcam to WSL via usbipd-win.
  * Open Remote  - opens the Phone Remote UI in the default browser.

Everything Linux-side runs inside the WSL distro; this app only drives it.
"""

import base64
import json
import os
import subprocess
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path

APP_TITLE = "vickyhome Launcher"
DISTRO_DEFAULT = "Ubuntu-24.04"
VCXSRV = r"C:\Program Files\VcXsrv\vcxsrv.exe"
USBIPD = r"C:\Program Files\usbipd-win\usbipd.exe"
WEBCAM_HWID = "046d:094c"  # Logitech Brio 100 (VID:PID)
CREATE_NO_WINDOW = 0x08000000
CONFIG_PATH = Path(os.environ.get("APPDATA") or Path.home()) / "vickyhome-launcher.json"

BG = "#0b1220"
PANEL = "#111a2c"
PANEL2 = "#16233b"
FG = "#e2e8f0"
MUT = "#64748b"
ACC = "#38bdf8"
OK = "#22c55e"
BAD = "#ef4444"
WARN = "#f59e0b"

STATUS_SCRIPT = """
echo "DASH=$(systemctl is-active vickyhome-dash.service 2>/dev/null)"
echo "BOT=$(systemctl is-active vickyhome-telegram-bot.service 2>/dev/null)"
echo "PROC=$(pgrep -fc newdash25.py 2>/dev/null || echo 0)"
echo "CAM=$(ls /dev/video* 2>/dev/null | wc -l)"
"""

SHOW_WINDOW_SCRIPT = """
set -u
sudo -n systemctl stop vickyhome-dash.service 2>/dev/null || true
sudo -n pkill -f newdash25.py 2>/dev/null || true
sleep 1
HOSTIP=$(ip route show default | awk '{print $3}')
export DISPLAY="$HOSTIP:0"
setsid nohup python3 "$HOME/home-server/dashboard/newdash25.py" >/tmp/dash_x.log 2>&1 &
sleep 2
if pgrep -f newdash25.py >/dev/null; then
    echo "Dashboard window started on DISPLAY=$DISPLAY"
else
    echo "Dashboard failed to start:"
    tail -n 5 /tmp/dash_x.log
fi
"""

HEADLESS_SCRIPT = """
sudo -n pkill -f newdash25.py 2>/dev/null || true
sleep 1
sudo -n systemctl start vickyhome-dash.service
sleep 1
echo "vickyhome-dash.service: $(systemctl is-active vickyhome-dash.service)"
"""

BOT_SCRIPT = """
sudo -n systemctl {action} vickyhome-telegram-bot.service
sleep 1
echo "vickyhome-telegram-bot.service: $(systemctl is-active vickyhome-telegram-bot.service)"
"""

WEBCAM_SCRIPT = """
sudo -n modprobe vhci-hcd uvcvideo 2>/dev/null || true
sleep 1
ls /dev/video* 2>/dev/null || echo "no video devices yet"
"""

TOKEN_SCRIPT = """
sudo -n awk -F= '/^DASH_TOKEN=/{print $2; exit}' /etc/vickyhome-tgbot.conf 2>/dev/null
"""


class Launcher(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.configure(bg=BG)
        self.geometry("560x560")
        self.minsize(520, 520)
        self._busy = False
        self._fetched_token = ""
        self._cfg = self._load_cfg()
        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(300, self._poll)
        self.after(600, self._fetch_token)

    # ---------------- config ----------------
    def _load_cfg(self):
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _save_cfg(self):
        try:
            CONFIG_PATH.write_text(
                json.dumps(
                    {
                        "distro": self.distro_var.get().strip() or DISTRO_DEFAULT,
                        "token": self.token_var.get().strip(),
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
        except Exception:
            pass

    def _on_close(self):
        self._save_cfg()
        self.destroy()

    # ---------------- helpers ----------------
    def _wsl(self, script, timeout=120):
        b64 = base64.b64encode(script.encode("utf-8")).decode("ascii")
        distro = self.distro_var.get().strip() or DISTRO_DEFAULT
        return subprocess.run(
            ["wsl.exe", "-d", distro, "--", "bash", "-lc", f"echo {b64} | base64 -d | bash"],
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )

    def _win(self, args, timeout=60):
        return subprocess.run(
            args, capture_output=True, text=True, timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )

    def _log(self, text):
        self.log.configure(state="normal")
        self.log.insert("end", text.rstrip() + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _action(self, title, fn):
        """Run fn in a worker thread, keeping the UI responsive."""
        if self._busy:
            return
        self._busy = True
        self._set_buttons("disabled")
        self._log(f"--- {title} ---")

        def work():
            try:
                fn()
            except Exception as ex:  # noqa: BLE001 - show any failure in the log
                msg = f"ERROR: {ex}"
                self.after(0, lambda m=msg: self._log(m))
            finally:
                self.after(0, self._done)

        threading.Thread(target=work, daemon=True).start()

    def _done(self):
        self._busy = False
        self._set_buttons("normal")

    # ---------------- UI ----------------
    def _build_ui(self):
        hdr = tk.Frame(self, bg=BG)
        hdr.pack(fill="x", padx=14, pady=(12, 6))
        tk.Label(hdr, text="vickyhome", font=("Segoe UI", 18, "bold"), fg=ACC, bg=BG).pack(side="left")
        tk.Label(hdr, text="  launcher", font=("Segoe UI", 12), fg=MUT, bg=BG).pack(side="left")

        settings = tk.Frame(self, bg=BG)
        settings.pack(fill="x", padx=14)
        tk.Label(settings, text="WSL distro:", fg=MUT, bg=BG, font=("Segoe UI", 9)).pack(side="left")
        self.distro_var = tk.StringVar(value=self._cfg.get("distro") or DISTRO_DEFAULT)
        tk.Entry(settings, textvariable=self.distro_var, width=16, bg=PANEL, fg=FG,
                 insertbackground=FG, relief="flat").pack(side="left", padx=(4, 12))
        tk.Label(settings, text="Remote token:", fg=MUT, bg=BG, font=("Segoe UI", 9)).pack(side="left")
        self.token_var = tk.StringVar(value=self._cfg.get("token") or "")
        tk.Entry(settings, textvariable=self.token_var, width=18, show="*", bg=PANEL, fg=FG,
                 insertbackground=FG, relief="flat").pack(side="left", padx=4)

        self.badges = {}
        badge_row = tk.Frame(self, bg=BG)
        badge_row.pack(fill="x", padx=14, pady=(10, 4))
        for key, label in (
            ("wall", "Wall display"),
            ("bot", "Telegram bot"),
            ("cam", "Webcam"),
            ("vcx", "VcXsrv"),
        ):
            b = tk.Label(badge_row, text=f"{label}: ?", bg=PANEL, fg=MUT, padx=8, pady=3,
                         font=("Segoe UI", 9, "bold"))
            b.pack(side="left", padx=(0, 6))
            self.badges[key] = b

        # --- wall display group ---
        g1 = self._group("Wall display")
        self.btn_window = self._button(g1, "Show window (VcXsrv)", self._show_window)
        self.btn_headless = self._button(g1, "Back to headless", self._headless)

        # --- bot group ---
        g2 = self._group("Telegram bot")
        self.btn_bot_start = self._button(g2, "Start", lambda: self._bot("start"))
        self.btn_bot_restart = self._button(g2, "Restart", lambda: self._bot("restart"))
        self.btn_bot_stop = self._button(g2, "Stop", lambda: self._bot("stop"))

        # --- webcam group ---
        g3 = self._group("Webcam (USB passthrough to WSL)")
        self.btn_cam = self._button(g3, f"Attach webcam ({WEBCAM_HWID})", self._attach_cam)

        # --- remote group ---
        g4 = self._group("Phone Remote")
        self.btn_remote = self._button(g4, "Open in browser (:8765)", self._open_remote)

        self.log = tk.Text(self, height=9, bg="#070d18", fg="#94a3b8", insertbackground=FG,
                           relief="flat", font=("Consolas", 9), state="disabled")
        self.log.pack(fill="both", expand=True, padx=14, pady=(8, 12))

    def _group(self, title):
        outer = tk.Frame(self, bg=BG)
        outer.pack(fill="x", padx=14, pady=(8, 0))
        tk.Label(outer, text=title.upper(), fg=MUT, bg=BG,
                 font=("Segoe UI", 8, "bold")).pack(anchor="w")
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
        return [
            self.btn_window, self.btn_headless, self.btn_bot_start,
            self.btn_bot_restart, self.btn_bot_stop, self.btn_cam, self.btn_remote,
        ]

    def _set_buttons(self, state):
        for b in self._all_buttons():
            b.configure(state=state)

    # ---------------- actions ----------------
    def _ensure_vcxsrv(self):
        if not Path(VCXSRV).exists():
            msg = f"VcXsrv not found at {VCXSRV} - install: winget install --id marha.VcXsrv --exact"
            self.after(0, lambda: self._log(msg))
            return False
        tl = self._win(["tasklist", "/FI", "IMAGENAME eq vcxsrv.exe", "/NH"]).stdout.lower()
        if "vcxsrv.exe" not in tl:
            subprocess.Popen(
                [VCXSRV, ":0", "-ac", "-screen", "0", "1024x576x24", "+xinerama", "-wgl", "-clipboard"],
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
            )
            time.sleep(2)
            self.after(0, lambda: self._log("Started VcXsrv on display :0"))
        return True

    def _show_window(self):
        def run():
            if not self._ensure_vcxsrv():
                return
            res = self._wsl(SHOW_WINDOW_SCRIPT)
            self.after(0, lambda: self._log((res.stdout or "") + (res.stderr or "")))
        self._action("Show wall window", run)

    def _headless(self):
        def run():
            self._win(["taskkill", "/IM", "vcxsrv.exe", "/F"])
            res = self._wsl(HEADLESS_SCRIPT)
            self.after(0, lambda: self._log((res.stdout or "") + (res.stderr or "")))
        self._action("Back to headless", run)

    def _bot(self, action):
        def run():
            res = self._wsl(BOT_SCRIPT.format(action=action))
            self.after(0, lambda: self._log((res.stdout or "") + (res.stderr or "")))
        self._action(f"Telegram bot: {action}", run)

    def _attach_cam(self):
        def run():
            if Path(USBIPD).exists():
                res = self._win([USBIPD, "attach", "--wsl", "--hardware-id", WEBCAM_HWID])
                out = (res.stdout or "") + (res.stderr or "")
                self.after(0, lambda: self._log(out.strip() or "usbipd attach finished"))
            else:
                self.after(0, lambda: self._log(
                    "usbipd-win not installed - run: winget install --id dorssel.usbipd-win --exact"))
            res = self._wsl(WEBCAM_SCRIPT)
            self.after(0, lambda: self._log((res.stdout or "") + (res.stderr or "")))
        self._action("Attach webcam", run)

    def _open_remote(self):
        token = self.token_var.get().strip() or self._fetched_token
        url = "http://localhost:8765/"
        if token:
            url += "?token=" + token
        webbrowser.open(url)
        self._log(f"Opened {url if not token else url.replace(token, '***')}")

    def _fetch_token(self):
        if self.token_var.get().strip():
            return

        def work():
            try:
                res = self._wsl(TOKEN_SCRIPT, timeout=30)
                tok = (res.stdout or "").strip()
                if tok:
                    self._fetched_token = tok
                    self.after(0, lambda: self._log("Dashboard token loaded from WSL config"))
            except Exception:
                pass

        threading.Thread(target=work, daemon=True).start()

    # ---------------- status polling ----------------
    def _poll(self):
        def work():
            info = {"DASH": "?", "BOT": "?", "PROC": "0", "CAM": "0", "VCX": "?", "USB": "?"}
            try:
                res = self._wsl(STATUS_SCRIPT, timeout=30)
                for line in (res.stdout or "").splitlines():
                    if "=" in line:
                        k, v = line.split("=", 1)
                        info[k.strip()] = v.strip()
            except Exception:
                pass
            try:
                tl = self._win(["tasklist", "/FI", "IMAGENAME eq vcxsrv.exe", "/NH"], timeout=15).stdout
                info["VCX"] = "yes" if "vcxsrv.exe" in tl.lower() else "no"
            except Exception:
                pass
            try:
                if Path(USBIPD).exists():
                    ul = self._win([USBIPD, "list"], timeout=20).stdout
                    state = "absent"
                    for line in ul.splitlines():
                        if WEBCAM_HWID.upper() in line.upper():
                            low = line.lower()
                            state = "attached" if "attached" in low else ("shared" if "shared" in low else "not shared")
                    info["USB"] = state
            except Exception:
                pass
            self.after(0, lambda: self._apply_status(info))

        threading.Thread(target=work, daemon=True).start()

    def _apply_status(self, info):
        self.after(5000, self._poll)
        try:
            self._apply_status_badges(info)
        except Exception as e:  # noqa: BLE001 - never let a status glitch kill the UI
            self._log(f"status update error: {e}")

    def _apply_status_badges(self, info):
        try:
            proc = int(info.get("PROC", "0") or 0)
        except ValueError:
            proc = 0
        if info.get("DASH") == "active":
            wall = ("headless running", OK)
        elif proc > 0:
            wall = ("window running", OK)
        else:
            wall = ("stopped", BAD)
        self._badge("wall", "Wall display", *wall)

        bot = info.get("BOT", "?")
        self._badge("bot", "Telegram bot",
                    "running" if bot == "active" else bot, OK if bot == "active" else BAD)

        try:
            cam = int(info.get("CAM", "0") or 0)
        except ValueError:
            cam = 0
        usb = info.get("USB", "?")
        if cam > 0:
            self._badge("cam", "Webcam", f"{cam} node(s), {usb}", OK)
        else:
            self._badge("cam", "Webcam", f"none, usb {usb}", BAD if usb != "attached" else WARN)

        vcx = info.get("VCX", "?")
        self._badge("vcx", "VcXsrv", vcx, OK if vcx == "yes" else MUT)

    def _badge(self, key, label, value, color):
        self.badges[key].configure(text=f"{label}: {value}", fg=color)


def main():
    app = Launcher()
    app.mainloop()


if __name__ == "__main__":
    main()
