#!/usr/bin/env python3
"""vickyhome_camera - USB/V4L2 camera detection for the vickyhome bot."""

import os
import re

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
