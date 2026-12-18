#!/usr/bin/env python3
"""vickyhome_media - shared media/RSS helpers for the vickyhome wall dashboard.

Contains the fresh-photo gallery sources (Bing daily wallpapers, Wallhaven,
Wikimedia picture of the day, NASA image library, Picsum) and the news ticker
RSS parser.

The dashboard injects its runtime dependencies once at startup:

    import vickyhome_media
    vickyhome_media.configure(cache_dir=IMG_CACHE_DIR, session=HTTP_SESSION,
                              logger=log_net_error, sanitizer=safe_tcl)

All fetch functions are keyless (no API keys required).
"""

import os
import random
import time
import urllib.parse
from io import BytesIO

import feedparser
from PIL import Image, ImageOps

try:
    RESAMPLE_MODE = Image.Resampling.LANCZOS
except AttributeError:  # older Pillow
    RESAMPLE_MODE = Image.ANTIALIAS

PHOTO_HEADERS = {"User-Agent": "Mozilla/5.0"}
# Bing serves a different daily wallpaper per market - rotate through all of them.
PHOTO_BING_MARKETS = ["en-IN", "en-US", "ja-JP", "en-GB", "de-DE", "fr-FR", "es-ES", "pt-BR", "zh-CN", "en-AU"]
# Gallery source rotation on the Main slide (wallpaper, art, encyclopedic, space, random).
PHOTO_SOURCE_CYCLE = ["bing", "wallhaven", "wikimedia", "nasa", "picsum"]
NASA_PHOTO_TOPICS = ["nebula", "galaxy", "astronaut", "earth from space", "mars", "saturn", "aurora", "satellite"]

_PHOTO_BING_STATE = {"market_idx": 0, "seen": set()}
_RUNTIME = {"cache_dir": "", "session": None, "logger": None, "sanitizer": None}


def configure(cache_dir=None, session=None, logger=None, sanitizer=None):
    """Inject the dashboard's runtime dependencies (call once at startup)."""
    if cache_dir is not None:
        _RUNTIME["cache_dir"] = cache_dir
    if session is not None:
        _RUNTIME["session"] = session
    if logger is not None:
        _RUNTIME["logger"] = logger
    if sanitizer is not None:
        _RUNTIME["sanitizer"] = sanitizer


def _cache_dir():
    return _RUNTIME["cache_dir"] or os.path.join(os.path.expanduser("~"), "slides")


def _session():
    if _RUNTIME["session"] is None:  # standalone use (tests, scripts)
        import requests

        sess = requests.Session()
        sess.headers.update(PHOTO_HEADERS)
        _RUNTIME["session"] = sess
    return _RUNTIME["session"]


def _safe(text):
    sanitizer = _RUNTIME["sanitizer"]
    return sanitizer(text) if sanitizer is not None else text


def _save_fit_jpeg(raw_bytes, dst_path, img_width, img_height):
    img = Image.open(BytesIO(raw_bytes))
    if img.mode != "RGB":
        img = img.convert("RGB")
    img = ImageOps.fit(img, (img_width, img_height), method=RESAMPLE_MODE)
    tmp_p = dst_path + ".tmp"
    img.save(tmp_p, "JPEG", quality=84, optimize=True)
    os.replace(tmp_p, dst_path)


def _save_photo_bytes(raw_bytes, prefix, img_width, img_height):
    dst = os.path.join(_cache_dir(), f"{prefix}_{int(time.time())}_{random.randint(100, 999)}.jpg")
    _save_fit_jpeg(raw_bytes, dst, img_width, img_height)
    return True


def fetch_bing_photo(img_width, img_height):
    """Bing daily wallpaper, rotating through all configured markets."""
    mkt = PHOTO_BING_MARKETS[_PHOTO_BING_STATE["market_idx"] % len(PHOTO_BING_MARKETS)]
    _PHOTO_BING_STATE["market_idx"] += 1
    bing_api = f"https://www.bing.com/HPImageArchive.aspx?format=js&idx=0&n=8&mkt={mkt}"
    rb = _session().get(bing_api, timeout=(5, 10), headers=PHOTO_HEADERS)
    if rb.status_code != 200:
        return False
    cache_dir = _cache_dir()
    existing = {os.path.basename(f) for f in os.listdir(cache_dir)} if os.path.isdir(cache_dir) else set()
    for item in rb.json().get("images", []):
        urlbase = item.get("urlbase", "")
        sd = item.get("startdate", str(int(time.time())))
        h_tag = str(abs(hash(urlbase)) % 100000)
        fname = f"bing_{sd}_{h_tag}.jpg"
        if fname in existing or fname in _PHOTO_BING_STATE["seen"]:
            continue
        ri = _session().get("https://www.bing.com" + item["url"], timeout=(6, 12), headers=PHOTO_HEADERS)
        if ri.status_code == 200 and len(ri.content) > 4096:
            _save_fit_jpeg(ri.content, os.path.join(cache_dir, fname), img_width, img_height)
            _PHOTO_BING_STATE["seen"].add(fname)
            if len(_PHOTO_BING_STATE["seen"]) > 120:
                _PHOTO_BING_STATE["seen"].clear()
            return True
    return False


def fetch_wallhaven_photo(img_width, img_height):
    """Random SFW wallpaper from Wallhaven (no API key needed for general search)."""
    r = _session().get(
        "https://wallhaven.cc/api/v1/search?sorting=random&purity=100&categories=100&ratios=16x9",
        timeout=(5, 12), headers=PHOTO_HEADERS,
    )
    if r.status_code != 200:
        return False
    data = r.json().get("data") or []
    if not data:
        return False
    ri = _session().get(data[0]["path"], timeout=(6, 15), headers=PHOTO_HEADERS)
    if ri.status_code == 200 and len(ri.content) > 4096:
        return _save_photo_bytes(ri.content, "wallhaven", img_width, img_height)
    return False


def fetch_wikimedia_photo(img_width, img_height):
    """Wikimedia 'picture of the day' (featured feed REST API, no key)."""
    day = time.strftime("%Y/%m/%d")
    r = _session().get(
        f"https://api.wikimedia.org/feed/v1/wikipedia/en/featured/{day}",
        timeout=(5, 10), headers=PHOTO_HEADERS,
    )
    if r.status_code != 200:
        return False
    img = r.json().get("image") or {}
    src = (img.get("thumbnail") or {}).get("source") or (img.get("image") or {}).get("source")
    if not src:
        return False
    ri = _session().get(src, timeout=(6, 15), headers=PHOTO_HEADERS)
    if ri.status_code == 200 and len(ri.content) > 4096:
        return _save_photo_bytes(ri.content, "wiki", img_width, img_height)
    return False


def fetch_nasa_photo(img_width, img_height):
    """NASA image library (no API key): random space topic."""
    q = urllib.parse.quote(random.choice(NASA_PHOTO_TOPICS))
    r = _session().get(
        f"https://images-api.nasa.gov/search?q={q}&media_type=image&page_size=10",
        timeout=(5, 10), headers=PHOTO_HEADERS,
    )
    if r.status_code != 200:
        return False
    items = (r.json().get("collection") or {}).get("items") or []
    random.shuffle(items)
    for it in items[:5]:
        links = it.get("links") or []
        href = links[0].get("href") if links else ""
        if not href:
            continue
        ri = _session().get(href, timeout=(6, 15), headers=PHOTO_HEADERS)
        if ri.status_code == 200 and len(ri.content) > 4096:
            return _save_photo_bytes(ri.content, "nasa", img_width, img_height)
    return False


def fetch_picsum_photo(img_width, img_height):
    rand_id = random.randint(1000, 9999999)
    r = _session().get(
        f"https://picsum.photos/{img_width}/{img_height}?random={rand_id}",
        timeout=(5, 12), headers=PHOTO_HEADERS, allow_redirects=True,
    )
    if r.status_code == 200 and len(r.content) > 4096:
        dst = os.path.join(_cache_dir(), f"fresh_{int(time.time())}_{rand_id}.jpg")
        _save_fit_jpeg(r.content, dst, img_width, img_height)
        return True
    return False


def fetch_online_photo(source, img_width, img_height):
    """Download one fresh gallery photo from the given source. Returns True on success."""
    fetchers = {
        "bing": fetch_bing_photo,
        "wallhaven": fetch_wallhaven_photo,
        "wikimedia": fetch_wikimedia_photo,
        "nasa": fetch_nasa_photo,
        "picsum": fetch_picsum_photo,
    }
    fn = fetchers.get(source)
    if fn is None:
        return False
    try:
        return fn(img_width, img_height)
    except Exception as fe:
        logger = _RUNTIME["logger"]
        if logger is not None:
            logger(f"photo_{source}", f"{source} photo fetch error: {fe}")
        return False


def parse_news_feed(source_name, rss_bytes, max_per_feed=5, hide_words=(), high_words=(), seen_titles=None):
    """Parse one RSS feed into ticker items. Pure (no network) so it can be unit tested."""
    items = []
    seen_titles = seen_titles if seen_titles is not None else set()
    feed = feedparser.parse(rss_bytes)
    count = 0
    for entry in feed.entries:
        if count >= max_per_feed:
            break
        raw_title = _safe(entry.title.strip())
        clean_title = " ".join(raw_title.split())
        title_lower = clean_title.lower()
        if any(hw in title_lower for hw in hide_words):
            continue
        sim_key = clean_title.lower()[:40]
        if sim_key in seen_titles:
            continue
        seen_titles.add(sim_key)
        is_new = False
        if hasattr(entry, "published_parsed") and entry.published_parsed:
            # published_parsed is UTC - convert as UTC (time.mktime would assume local time)
            import datetime

            entry_ts = datetime.datetime(*entry.published_parsed[:6], tzinfo=datetime.timezone.utc).timestamp()
            if time.time() - entry_ts < 1800:
                is_new = True
        items.append({
            "source": source_name,
            "title": clean_title,
            "is_new": is_new,
            "highlight": any(hw in title_lower for hw in high_words),
        })
        count += 1
    return items
