#!/usr/bin/env python3
"""vickyhome_news - tech news digest and GitHub trending helpers for the vickyhome bot.

Moved out of vickyhome-telegram-bot.py (modularization). Self-contained: local JSON
helpers and a throttled error logger, so it has no dependency on the bot module.
"""

import datetime
import html
import json
import os
import re
import tempfile
import threading
import time
import urllib.parse
import urllib.request

TECH_NEWS_CONFIG_PATH = "/etc/vickyhome-technews.json"
TECH_NEWS_STATE_PATH = "/var/lib/vickyhome-tgbot/news_seen.json"
TECH_NEWS_SETTINGS_PATH = "/var/lib/vickyhome-tgbot/news_settings.json"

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
    print(f"{msg}{suffix}", file=__import__("sys").stderr, flush=True)


def _json_read(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, type(default)) else default
    except Exception:
        return default


def _json_write(path, data, prefix="news_", mode=0o600):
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


TECH_NEWS_KEEP_DAYS = 30
TECH_NEWS_MAX_SEEN = 3000

# Used when /etc/vickyhome-technews.json is missing (see config/vickyhome-technews.json.example).
DEFAULT_TECH_NEWS_FEEDS = [
    {"label": "HN", "url": "https://hnrss.org/frontpage"},
    {"label": "GITHUB", "url": "https://mshibanami.github.io/GitHubTrendingRSS/daily/all.xml"},
    {"label": "AI", "url": "https://techcrunch.com/category/artificial-intelligence/feed/"},
    {"label": "AI", "url": "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml"},
    {"label": "AI", "url": "https://blog.google/technology/ai/rss/"},
    {"label": "AGENTIC", "url": "https://blog.langchain.dev/rss/"},
    {"label": "LLM", "url": "https://simonwillison.net/atom/everything/"},
    {"label": "TECH", "url": "https://feeds.arstechnica.com/arstechnica/index"},
    {"label": "TECH", "url": "https://www.theregister.com/feed/"},
    {"label": "FOSS", "url": "https://itsfoss.com/feed/"},
    {"label": "OSS", "url": "https://opensource.com/feed"},
    {"label": "DEV", "url": "https://lobste.rs/rss"},
    {"label": "GITHUB", "url": "https://github.blog/feed/"},
    {"label": "HACK", "url": "https://hackaday.com/feed/"},
]


def _local_tag(tag):
    return str(tag).rsplit("}", 1)[-1].lower()


def _strip_html(text, limit=200):
    """'<p>Hello &amp; bye</p>' -> 'Hello & bye' (tags removed, entities decoded, capped)."""
    txt = re.sub(r"<[^>]+>", " ", text or "")
    txt = html.unescape(txt)
    return " ".join(txt.split())[:limit]


def parse_feed_xml(xml_text):
    """Parse RSS 2.0 / RDF / Atom with the stdlib. Returns [{title, link, published, summary}]."""
    import xml.etree.ElementTree as ET

    out = []
    try:
        root = ET.fromstring(xml_text)
    except Exception:
        return out
    for node in root.iter():
        if _local_tag(node.tag) not in ("item", "entry"):
            continue
        title, link, pub, summary = "", "", "", ""
        for child in node:
            name = _local_tag(child.tag)
            if name == "title" and not title:
                title = " ".join((child.text or "").split())
            elif name == "link" and not link:
                if child.attrib.get("rel", "alternate") == "alternate":
                    link = (child.attrib.get("href") or child.text or "").strip()
            elif name in ("pubdate", "published", "updated", "date") and not pub:
                pub = (child.text or "").strip()
            elif name in ("description", "summary", "content") and not summary:
                summary = _strip_html(child.text or "")
        if title:
            out.append({"title": title, "link": link, "published": pub, "summary": summary})
    return out


def _parse_pub_ts(pub):
    if not pub:
        return None
    try:
        import email.utils

        dt = email.utils.parsedate_to_datetime(pub)
        if dt is not None:
            return dt.timestamp()
    except Exception:
        pass
    try:
        return datetime.datetime.fromisoformat(pub.replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def _canonical_link(link):
    """Normalize a URL for de-duplication (drops utm_*/tracking params)."""
    try:
        p = urllib.parse.urlsplit((link or "").strip())
        drop = ("utm_", "fbclid", "gclid", "ref", "source", "campaign")
        q = [
            (k, v)
            for k, v in urllib.parse.parse_qsl(p.query)
            if not any(k.lower().startswith(d) or k.lower() == d for d in drop)
        ]
        path = p.path.rstrip("/") or "/"
        return f"{p.netloc.lower()}{path}" + (("?" + urllib.parse.urlencode(q)) if q else "")
    except Exception:
        return (link or "").strip().lower()


def _norm_title(title):
    return re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()


def _http_get_text(url, timeout=15):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (vickyhome news bot)",
            "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read(2_000_000)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1", errors="replace")


def load_tech_news_feeds():
    data = _json_read(TECH_NEWS_CONFIG_PATH, {})
    feeds = data.get("feeds") if isinstance(data, dict) else None
    if feeds is not None and not isinstance(feeds, list):
        _log_throttled(
            "technews_cfg",
            f"[technews config] 'feeds' must be a list in {TECH_NEWS_CONFIG_PATH} - using defaults",
            min_interval=3600,
        )
        feeds = None
    if not feeds:
        feeds = DEFAULT_TECH_NEWS_FEEDS
    out = []
    for idx, f in enumerate(feeds):
        if isinstance(f, dict) and f.get("url"):
            url = str(f["url"])
            if not url.startswith(("http://", "https://")):
                _log_throttled(f"technews_bad_{idx}", f"[technews config] feed {idx} url is not http(s): {url!r} - skipped", min_interval=3600)
                continue
            if f.get("enabled", True):
                out.append({"label": str(f.get("label") or "NEWS")[:12].upper(), "url": url})
        elif isinstance(f, str) and f.startswith("http"):
            out.append({"label": "NEWS", "url": f})
        else:
            _log_throttled(f"technews_bad_{idx}", f"[technews config] feed {idx} is invalid - skipped", min_interval=3600)
    return out


TECH_NEWS_FETCH_WORKERS = 4


def _fetch_one_feed(feed):
    """Fetch and parse a single feed; never raises (errors are logged and isolated)."""
    try:
        parsed = parse_feed_xml(_http_get_text(feed["url"]))[:8]
    except Exception as e:
        _log_throttled("technews_" + feed["url"], f"[technews fetch error] {feed['url']}: {e}", min_interval=600)
        return []
    for it in parsed:
        it["label"] = feed["label"]
    return parsed


def fetch_tech_news_items(feeds=None):
    """Fetch all feeds concurrently (per-feed timeouts kept, failing feeds isolated)."""
    feeds = feeds if feeds is not None else load_tech_news_feeds()
    if not feeds:
        return []
    workers = max(1, min(TECH_NEWS_FETCH_WORKERS, len(feeds)))
    if workers == 1:
        return _fetch_one_feed(feeds[0])
    from concurrent.futures import ThreadPoolExecutor

    items = []
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="news-feed") as pool:
        for chunk in pool.map(_fetch_one_feed, feeds):
            items.extend(chunk)
    return items


def load_news_seen():
    st = _json_read(TECH_NEWS_STATE_PATH, {})
    if not isinstance(st, dict):
        return {}
    cutoff = time.time() - TECH_NEWS_KEEP_DAYS * 86400
    return {k: float(v) for k, v in st.items() if isinstance(v, (int, float)) and float(v) >= cutoff}


def save_news_seen(seen):
    trimmed = dict(sorted(seen.items(), key=lambda kv: kv[1], reverse=True)[:TECH_NEWS_MAX_SEEN])
    _json_write(TECH_NEWS_STATE_PATH, trimmed, prefix="news_")


def load_news_settings():
    st = _json_read(TECH_NEWS_SETTINGS_PATH, {})
    return {"enabled": bool(st.get("enabled", True))}


def save_news_settings(settings):
    _json_write(TECH_NEWS_SETTINGS_PATH, settings, prefix="newsset_")


def parse_hour_range(spec):
    """'22-7' or '22:30-07:00' -> (start_minutes, end_minutes), None if invalid."""
    m = re.match(r"^\s*(\d{1,2})\s*(?::(\d{2}))?\s*-\s*(\d{1,2})\s*(?::(\d{2}))?\s*$", spec or "")
    if not m:
        return None
    h1, m1, h2, m2 = int(m.group(1)), int(m.group(2) or 0), int(m.group(3)), int(m.group(4) or 0)
    if h1 > 23 or h2 > 23 or m1 > 59 or m2 > 59:
        return None
    return h1 * 60 + m1, h2 * 60 + m2


def collect_tech_news(cfg, ignore_seen=False):
    """Fetch all feeds and return (fresh items newest first, fetched count)."""
    items = fetch_tech_news_items()
    seen = {} if ignore_seen else load_news_seen()
    now = time.time()
    try:
        max_age_h = float(cfg.get("TECH_NEWS_MAX_AGE_HOURS", "48") or 48)
    except ValueError:
        max_age_h = 48.0
    inc = [k.strip().lower() for k in (cfg.get("TECH_NEWS_INCLUDE", "") or "").split(",") if k.strip()]
    exc = [k.strip().lower() for k in (cfg.get("TECH_NEWS_EXCLUDE", "") or "").split(",") if k.strip()]
    fresh = []
    batch = set()
    for it in items:
        ts = _parse_pub_ts(it.get("published"))
        if ts is None:
            ts = now
        if now - ts > max_age_h * 3600:
            continue
        link_key = _canonical_link(it.get("link"))
        title_key = "t:" + _norm_title(it.get("title"))
        if (link_key and (link_key in seen or link_key in batch)) or title_key in seen or title_key in batch:
            continue
        text_l = (it.get("title") or "").lower()
        if exc and any(k in text_l for k in exc):
            continue
        if inc and not any(k in text_l for k in inc):
            continue
        if link_key:
            batch.add(link_key)
        batch.add(title_key)
        fresh.append(dict(it, key=link_key or title_key, title_key=title_key, ts=ts))
    fresh.sort(key=lambda x: x["ts"], reverse=True)
    return fresh, len(items)


def _pick_balanced(fresh, limit, per_feed_cap=2):
    """Pick up to limit items, at most per_feed_cap per source label, for a varied digest."""
    picked = []
    counts = {}
    for it in fresh:
        lbl = it.get("label") or "NEWS"
        if counts.get(lbl, 0) >= per_feed_cap:
            continue
        counts[lbl] = counts.get(lbl, 0) + 1
        picked.append(it)
        if len(picked) >= limit:
            break
    return picked


def format_technews_digest(items):
    lines = [f"\U0001F4F0 Tech News \u00b7 {datetime.datetime.now().strftime('%d %b %H:%M')}"]
    for it in items:
        label = (it.get("label") or "NEWS").upper()[:10]
        title = " ".join((it.get("title") or "").split())[:180]
        lines.append(f"\u2022 [{label}] {title}")
        link = (it.get("link") or "").strip()
        if link:
            lines.append(f"  {link}")
    return "\n".join(lines)


GITHUB_TRENDING_FEEDS = [
    "https://mshibanami.github.io/GitHubTrendingRSS/weekly/all.xml",
    "https://mshibanami.github.io/GitHubTrendingRSS/daily/all.xml",
]
# Keep the digest family-friendly: skip repos whose name/description look adult.
_TRENDING_BLOCK_WORDS = ("hentai", "nsfw", "porn", "adult content", "xxx", "onlyfans", "sex")


def _trending_blocked(text):
    low = (text or "").lower()
    return any(w in low for w in _TRENDING_BLOCK_WORDS)


def _trending_from_items(items, limit=8):
    repos = []
    seen = set()
    for it in items:
        name = (it.get("title") or "").strip()
        url = (it.get("link") or "").strip()
        if not name or not url.startswith("http"):
            continue
        if _trending_blocked(name + " " + (it.get("summary") or "")):
            continue
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        repos.append({"name": name[:60], "url": url, "desc": (it.get("summary") or "")[:150]})
        if len(repos) >= limit:
            break
    return repos


def fetch_trending_repos(limit=8):
    """Top GitHub repos of the week: trending RSS first, GitHub search API as fallback."""
    for url in GITHUB_TRENDING_FEEDS:
        try:
            repos = _trending_from_items(parse_feed_xml(_http_get_text(url)), limit)
            if repos:
                return repos, None
        except Exception as e:
            _log_throttled("trending_" + url, f"[trending] {url}: {e}", min_interval=600)
    try:
        since = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=7)).strftime("%Y-%m-%d")
        raw = _http_get_text(
            "https://api.github.com/search/repositories"
            f"?q=created:%3E{since}+stars:%3E20&sort=stars&order=desc&per_page={int(limit)}"
        )
        items = json.loads(raw).get("items") or []
        repos = [
            {
                "name": it.get("full_name", ""),
                "url": it.get("html_url", ""),
                "desc": (it.get("description") or "")[:150],
                "stars": it.get("stargazers_count", 0),
            }
            for it in items
            if not _trending_blocked((it.get("full_name") or "") + " " + (it.get("description") or ""))
        ]
        return (repos, None) if repos else ([], "empty trending list")
    except Exception as e:
        return [], str(e)


def format_trending_digest(repos, today=None):
    today = today or datetime.date.today()
    lines = [f"\U0001F4C8 Weekly GitHub Trending \u00b7 {today.strftime('%d %b %Y')}", ""]
    for i, rp in enumerate(repos, 1):
        star_txt = f"  \u2b50 {int(rp['stars']):,}" if rp.get("stars") else ""
        lines.append(f"{i}. {rp['name']}{star_txt}")
        if rp.get("desc"):
            lines.append(f"   {rp['desc'][:110]}")
        lines.append(f"   {rp['url']}")
    return "\n".join(lines)


def cmd_technews(cfg, arg=""):
    a = (arg or "").strip().lower()
    if a in ("feeds", "sources", "list"):
        feeds = load_tech_news_feeds()
        st = load_news_settings()
        lines = [f"Tech news feeds ({len(feeds)}) | hourly push: {'ON' if st.get('enabled', True) else 'OFF'}"]
        for f in feeds:
            lines.append(f"- {f['label']}: {f['url']}")
        lines.append("")
        lines.append("Edit /etc/vickyhome-technews.json on the server to add/remove feeds.")
        return "\n".join(lines)
    if a in ("on", "off"):
        st = load_news_settings()
        st["enabled"] = a == "on"
        save_news_settings(st)
        return f"Hourly tech news pushes {'ENABLED' if st['enabled'] else 'DISABLED'}"
    fresh, _ = collect_tech_news(cfg, ignore_seen=True)
    if not fresh:
        return "Could not fetch any tech news right now (no internet or all feeds down). Check /technews feeds."
    return format_technews_digest(_pick_balanced(fresh, 5, 2))
