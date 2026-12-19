"""vickyhome_util - small pure helpers shared by the wall dashboard."""

import datetime

def safe_tcl(text):
    if not isinstance(text, str):
        text = str(text)
    return "".join(c for c in text if ord(c) <= 0xFFFF)


def _countdown_label(days_left):
    if days_left == 0:
        return "TODAY"
    if days_left == 1:
        return "Tomorrow"
    return f"in {days_left}d"


def get_moon_phase(dt=None):
    if dt is None:
        dt = datetime.datetime.now()
    diff = dt - datetime.datetime(2000, 1, 6, 18, 14)
    days = diff.total_seconds() / 86400.0
    phase_days = days % 29.53058867
    index = int((phase_days / 29.53058867) * 8 + 0.5) % 8
    phases = [
        ("New Moon", "O"),
        ("Waxing Crescent", ")"),
        ("First Quarter", "(|"),
        ("Waxing Gibbous", "(O"),
        ("Full Moon", "(*)"),
        ("Waning Gibbous", "O)"),
        ("Last Quarter", "|)"),
        ("Waning Crescent", "(")
    ]
    return phases[index]


def _format_rate(kbs):
    val = max(0.0, float(kbs or 0.0))
    if val >= 1024.0:
        return f"{val / 1024.0:.1f} MB/s"
    if val >= 100.0:
        return f"{int(round(val))} KB/s"
    return f"{val:.1f} KB/s"
