#!/usr/bin/env python3
"""santorr Telegram bot: now playing, JacRed search, remote control for Lampa."""
from __future__ import annotations

import datetime
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DATA = Path(os.environ.get("BOT_DATA", "/data"))
STATE_PATH = DATA / "state.json"
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
API = "https://api.telegram.org/bot" + TOKEN
JACRED = os.environ.get("JACRED_URL", "http://127.0.0.1:9118").rstrip("/")
TMDB = os.environ.get("TMDB_URL", "http://127.0.0.1:8888").rstrip("/")
TS = os.environ.get("TS_URL", "http://127.0.0.1:8090").rstrip("/")
PUBLIC = os.environ.get("PUBLIC_HOST", "").strip()
# Interface language: "ru" (default) or "en". Every user-facing text goes through tr().
LANG = "en" if os.environ.get("BOT_LANG", "ru").strip().lower().startswith("en") else "ru"


def tr(ru: str, en: str) -> str:
    return en if LANG == "en" else ru


QUALITY_REASON = tr("новая версия качества", "better quality version")
# Headings people put above a pinned list; skipped when reading it (/catalog).
CATALOG_HEADINGS = ("сериал", "сериалы", "фильмы", "каталог", "series", "shows", "movies", "films", "catalog")
BOT_TOKEN = os.environ.get("BOT_API_TOKEN", "").strip()
HTTP_HOST = os.environ.get("BOT_HTTP_HOST", "127.0.0.1")
HTTP_PORT = int(os.environ.get("BOT_HTTP_PORT", "8091"))
CHECK_EVERY = int(os.environ.get("BOT_CHECK_EVERY", "1800"))
NGINX_LOG = os.environ.get("NGINX_ACCESS_LOG", "/var/log/nginx/santorr.access.log")
WAIT_WARN_DAYS = 7
LOCK = threading.RLock()

SE_RE = re.compile(r"(?:^|[^a-z0-9])s(\d{1,2})e(\d{1,3})(?:[^a-z0-9]|$)", re.I)
SEASON_RE = re.compile(r"(?:^|[^\d])(\d{1,2})\s*сезон", re.I)
EP_RE = re.compile(
    r"(?:сери[яи]|эп(?:изод)?)\s*[:.]?\s*(\d{1,3})(?:\s*[-–]\s*(\d{1,3}))?",
    re.I,
)
PACK_RE = re.compile(r"(\d{1,3})\s*[-–]\s*(\d{1,3})\s*(?:сери|из)", re.I)


def log(msg: str) -> None:
    msg = str(msg)
    for secret in (TOKEN, BOT_TOKEN):
        if secret:
            msg = msg.replace(secret, "***")
    print(time.strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True)


def as_dict(v, default=None) -> dict:
    if isinstance(v, dict):
        return v
    return default if default is not None else {}


def as_movie(v) -> dict:
    if isinstance(v, dict):
        return v
    if isinstance(v, str) and v.strip():
        title = v.strip()
        return {"title": title, "name": title}
    return {}


def empty_state() -> dict:
    return {
        "offset": 0,
        "chat_id": os.environ.get("TELEGRAM_CHAT_ID", "").strip() or None,
        "watchlist": {},
        "catalog": [],
        "devices": {},
        "ip_devices": {},
        "device_ips": {},
        "queue": [],
        "releases": {},
        "now_by_device": {},
        "now_at": 0,
        "notified": {},
    }


def load_state() -> dict:
    st = empty_state()
    if STATE_PATH.is_file():
        try:
            raw = json.loads(STATE_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                st.update(raw)
                legacy = raw.get("now")
                if legacy and isinstance(legacy, dict):
                    did = legacy.get("device") or legacy.get("device_name") or "legacy"
                    st.setdefault("now_by_device", {})[did] = legacy
        except Exception as e:
            log("state read: %s" % e)
    return st


def save_state(st: dict) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(STATE_PATH)


STATE = load_state()


def http_json(url: str, data=None, headers=None, timeout=25):
    body = None
    hdrs = dict(headers or {})
    method = "GET"
    if data is not None:
        method = "POST"
        if isinstance(data, (dict, list)):
            body = json.dumps(data).encode()
            hdrs.setdefault("Content-Type", "application/json")
        elif isinstance(data, str):
            body = data.encode()
        else:
            body = data
    req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            if not raw:
                return None
            return json.loads(raw.decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        err = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError("http %s %s %s" % (e.code, url.split("?", 1)[0], err)) from e


def http_bytes(url: str, timeout=20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "santorr-bot"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def tg(method: str, payload=None, files=None):
    if not TOKEN:
        raise RuntimeError(tr("нет TELEGRAM_BOT_TOKEN", "TELEGRAM_BOT_TOKEN is not set"))
    url = API + "/" + method
    if files:
        boundary = "----santorr" + secrets.token_hex(8)
        chunks = []
        for k, v in (payload or {}).items():
            chunks.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (
                boundary, k, v
            )).encode())
        name, blob, mime = files
        chunks.append(("--%s\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"%s\"\r\nContent-Type: %s\r\n\r\n" % (
            boundary, name, mime
        )).encode())
        chunks.append(blob)
        chunks.append(("\r\n--%s--\r\n" % boundary).encode())
        body = b"".join(chunks)
        req = urllib.request.Request(url, data=body, method="POST")
        req.add_header("Content-Type", "multipart/form-data; boundary=" + boundary)
        with urllib.request.urlopen(req, timeout=40) as resp:
            return json.loads(resp.read().decode())
    return http_json(url, payload or {}, timeout=40)


def esc(s) -> str:
    return html.escape("" if s is None else str(s), quote=False)


# The poster also arrives from the plugin (/api/now), and the bot downloads it. Previously
# any http address was accepted — so the bot could be made to call
# 127.0.0.1:8090/shutdown. Now only a TMDB image path.
TMDB_IMG_RE = re.compile(
    r"^/?(?:t/p/[A-Za-z0-9_]+/)?[A-Za-z0-9_\-][A-Za-z0-9_.\-]*\.(?:jpg|jpeg|png|webp|svg)$",
    re.I,
)


def tmdb_img_rel(path) -> str:
    if not isinstance(path, str) or not TMDB_IMG_RE.match(path):
        return ""
    rel = path.lstrip("/")
    if not rel.startswith("t/p/"):
        rel = "t/p/w500/" + rel
    return rel


def poster_url(path: str) -> str:
    rel = tmdb_img_rel(path)
    if not rel:
        return ""
    return "http://%s/tmdb-img/%s" % (PUBLIC, rel)


def local_poster(path: str) -> str:
    rel = tmdb_img_rel(path)
    if not rel:
        return ""
    return TMDB + "/tmdb-img/" + rel


def movie_title(m) -> str:
    if isinstance(m, str):
        return m.strip()
    m = as_dict(m)
    return (m.get("title") or m.get("name") or m.get("original_title") or m.get("original_name") or "").strip()


def is_tv(m) -> bool:
    m = as_dict(m)
    if not m:
        return False
    if m.get("media_type") == "tv" or m.get("name") or m.get("number_of_seasons"):
        return True
    return bool(m.get("first_air_date") and not m.get("release_date"))


def episode_rank(season, episode) -> int:
    return int(season or 0) * 1000 + int(episode or 0)


def format_date(raw: str) -> str:
    if not raw:
        return ""
    try:
        parts = raw.split("-")
        if len(parts) == 3:
            return "%s.%s.%s" % (parts[2], parts[1], parts[0])
    except Exception:
        pass
    return raw


def parse_air_date(raw: str):
    try:
        parts = (raw or "").split("-")
        if len(parts) >= 3:
            return datetime.date(int(parts[0]), int(parts[1]), int(parts[2]))
    except Exception:
        return None
    return None


def days_until_air(raw: str):
    d = parse_air_date(raw)
    if not d:
        return None
    return (d - datetime.date.today()).days


def season_episode_count(full: dict, season: int) -> int:
    for s in full.get("seasons") or []:
        if int(s.get("season_number") or -1) == int(season):
            return int(s.get("episode_count") or 0)
    return 0


def count_aired_after(full: dict, season: int, episode: int) -> int:
    last = full.get("last_episode_to_air") or {}
    ls = int(last.get("season_number") or 0)
    le = int(last.get("episode_number") or 0)
    if not ls or episode_rank(ls, le) <= episode_rank(season, episode):
        return 0
    seasons = {
        int(s.get("season_number") or 0): int(s.get("episode_count") or 0)
        for s in (full.get("seasons") or [])
        if int(s.get("season_number") or 0) > 0
    }
    cur_s, cur_e = int(season), int(episode)
    count = 0
    while episode_rank(cur_s, cur_e) < episode_rank(ls, le):
        cur_e += 1
        max_e = seasons.get(cur_s, 0)
        if max_e and cur_e > max_e:
            cur_s += 1
            cur_e = 1
        if cur_s > ls or (cur_s == ls and cur_e > le):
            break
        count += 1
    return count


def next_unwatched(full: dict, season, episode):
    nxt = full.get("next_episode_to_air") or {}
    if not nxt.get("air_date"):
        return None
    ns = int(nxt.get("season_number") or 0)
    ne = int(nxt.get("episode_number") or 0)
    if episode_rank(ns, ne) <= episode_rank(season, episode):
        return None
    return nxt


def watch_status(full: dict, season, episode) -> str:
    if not is_tv(full):
        return "watching"
    sn = int(season or 0)
    ep = int(episode or 0)
    sec = season_episode_count(full, sn) if sn else 0
    if sec and ep and ep >= sec:
        return "waiting_season"
    return "watching"


def item_status(it: dict, full: dict) -> str:
    if it.get("shelf"):
        return "waiting_season"
    return watch_status(full, it.get("season"), it.get("episode"))


def wait_date_line(nxt: dict, sn: int) -> str:
    if not nxt:
        return tr("⏳ даты пока нет", "⏳ no date yet")
    days = days_until_air(nxt.get("air_date"))
    label = se_label(nxt.get("season_number"), nxt.get("episode_number"))
    when = format_date(nxt.get("air_date"))
    ns = int(nxt.get("season_number") or 0)
    if days is None:
        return tr("⏳ даты пока нет", "⏳ no date yet")
    if days > WAIT_WARN_DAYS:
        if ns > sn:
            return tr("📅 анонсирован %s — %s", "📅 announced %s — %s") % (label, when)
        return "📅 %s — %s" % (label, when)
    if days > 1:
        return tr("🔔 через %s дн. %s — %s", "🔔 in %s d. %s — %s") % (days, label, when)
    if days == 1:
        return tr("🔔 завтра %s — %s", "🔔 tomorrow %s — %s") % (label, when)
    if days == 0:
        return tr("🔔 сегодня %s", "🔔 today %s") % label
    return tr("▸ дата прошла: %s — %s", "▸ date has passed: %s — %s") % (label, when)


def watch_progress_lines(movie: dict, season, episode, full=None, it=None) -> list[str]:
    full = full if full is not None else tmdb_details(movie)
    if not is_tv(full):
        return []
    sn = int(season or 0)
    ep = int(episode or 0)
    lines = []
    if sn and ep:
        lines.append(tr("▸ смотрели %s", "▸ watched %s") % se_label(sn, ep))
    sec = season_episode_count(full, sn) if sn else 0
    st = item_status(it or {}, full)
    nxt = next_unwatched(full, sn, ep)
    if st == "waiting_season":
        if sec and ep and ep >= sec:
            lines.append(tr("✓ сезон %s закрыт (%s/%s)", "✓ season %s finished (%s/%s)") % (sn, ep, sec))
        else:
            lines.append(tr("✓ отсмотрено", "✓ watched to the end"))
            if sec and ep:
                lines.append(tr("▸ сезон %s: %s/%s", "▸ season %s: %s/%s") % (sn, ep, sec))
        lines.append(wait_date_line(nxt, sn))
        return lines
    if sec and ep:
        left = max(0, sec - ep)
        lines.append(tr("▸ сезон %s: %s/%s, осталось %s", "▸ season %s: %s/%s, %s left") % (sn, ep, sec, left))
    rem = count_aired_after(full, sn, ep) if sn and ep else 0
    if rem:
        lines.append(tr("▸ до вышедших ещё ~%s серий", "▸ ~%s more episodes already aired") % rem)
    if nxt:
        lines.append(
            tr("📅 следующая %s — %s", "📅 next %s — %s") % (
                se_label(nxt.get("season_number"), nxt.get("episode_number")),
                format_date(nxt.get("air_date")),
            )
        )
    return lines


def watch_summary() -> list:
    """The "Watching" list as numbers, for an external assistant; read-only."""
    with LOCK:
        items = list((STATE.get("watchlist") or {}).values())
    out = []
    for it in items:
        it = as_dict(it)
        movie = as_movie(it.get("movie"))
        full = tmdb_details(movie)
        tv = is_tv(full)
        sn = int(it.get("season") or 0)
        ep = int(it.get("episode") or 0)
        nxt = next_unwatched(full, sn, ep) if tv else None
        sec = season_episode_count(full, sn) if tv and sn else 0
        out.append({
            "id": movie.get("id"),
            "title": it.get("title") or movie_title(movie),
            "tv": tv,
            "status": item_status(it, full),
            "season": sn or None,
            "episode": ep or None,
            "season_total": sec or None,
            "aired_unwatched": count_aired_after(full, sn, ep) if tv and sn and ep else 0,
            "next_episode": se_label(nxt.get("season_number"), nxt.get("episode_number")) if nxt else None,
            "next_date": (nxt or {}).get("air_date"),
            "updated": it.get("updated"),
        })
    return out


def se_label(season, episode) -> str:
    if not season and not episode:
        return ""
    if season and episode:
        return "S%02dE%02d" % (int(season), int(episode))
    if season:
        return "S%02d" % int(season)
    return "E%02d" % int(episode)


def parse_episodes(title: str):
    t = title or ""
    found = []
    for m in SE_RE.finditer(t):
        found.append((int(m.group(1)), int(m.group(2)), int(m.group(2))))
    sm = SEASON_RE.search(t)
    season = int(sm.group(1)) if sm else 1
    pm = PACK_RE.search(t)
    if pm:
        found.append((season, int(pm.group(1)), int(pm.group(2))))
    em = EP_RE.search(t)
    if em:
        a = int(em.group(1))
        b = int(em.group(2) or em.group(1))
        found.append((season, a, b))
    return found


def max_ep(title: str):
    hits = parse_episodes(title)
    if not hits:
        return None
    return max(hits, key=lambda x: (x[0], x[2]))


def quality_tier(title: str) -> int:
    t = (title or "").lower()
    if "2160" in t or "4k" in t or "uhd" in t:
        return 4
    if "1080" in t or "fullhd" in t or "bdrip" in t or "blu" in t:
        return 3
    if "720" in t:
        return 2
    if "web" in t:
        return 1
    return 0


def release_score(row: dict) -> int:
    title = row.get("Title") or ""
    seeds = int(row.get("Seeders") or 0)
    size = int(row.get("Size") or 0)
    q = quality_tier(title) * 40 + min(seeds, 80)
    if 200 * 1024 * 1024 < size < 12 * 1024 ** 3:
        q += 8
    return q


def tmdb_get(path: str, **params):
    params.setdefault("language", "en-US" if LANG == "en" else "ru-RU")
    q = urllib.parse.urlencode(params)
    url = "%s/tmdb-api/3/%s?%s" % (TMDB, path.lstrip("/"), q)
    data = http_json(url, timeout=20)
    return data if isinstance(data, dict) else {}


def tmdb_search(query: str, tv=True):
    q = query.strip()
    if not q:
        return []
    kind = "tv" if tv else "movie"
    data = tmdb_get("search/" + kind, query=q, include_adult="false")
    rows = data.get("results") or []
    if not rows:
        data = tmdb_get("search/multi", query=q, include_adult="false")
        rows = [r for r in (data.get("results") or []) if r.get("media_type") in ("tv", "movie")]
    return rows


def tmdb_details(movie) -> dict:
    movie = as_movie(movie)
    mid = movie.get("id")
    if not mid:
        return movie
    kind = "tv" if is_tv(movie) else "movie"
    try:
        full = tmdb_get("%s/%s" % (kind, mid))
        if full and full.get("id"):
            full.setdefault("media_type", kind)
            return full
    except Exception as e:
        log("tmdb details: %s" % e)
    return movie


def jacred_search(title: str, year="", serial=True, original=""):
    params = {
        "apikey": "",
        "Query": title,
        "title": title,
        "is_serial": "2" if serial else "1",
    }
    if original:
        params["title_original"] = original
    if year:
        params["year"] = str(year)[:4]
        params["Query"] = "%s %s" % (title, year[:4]) if year[:4] not in title else title
    url = JACRED + "/api/v2.0/indexers/all/results?" + urllib.parse.urlencode(params)
    try:
        data = http_json(url, timeout=35)
        if not isinstance(data, dict):
            data = {}
    except Exception as e:
        log("jacred: %s" % e)
        return []
    rows = [r for r in (data.get("Results") or []) if isinstance(r, dict) and (r.get("MagnetUri") or r.get("Link"))]
    if year:
        y = year[:4]
        hit = [r for r in rows if y in (r.get("Title") or "")]
        if hit:
            rows = hit
    rows.sort(key=release_score, reverse=True)
    return rows


def size_h(n) -> str:
    try:
        n = int(n or 0)
    except Exception:
        return ""
    if n < 1024:
        return "%s B" % n
    for unit, div in (("GB", 1024 ** 3), ("MB", 1024 ** 2), ("KB", 1024)):
        if n >= div:
            val = n / div
            return ("%.1f %s" % (val, unit)).replace(".0 ", " ")
    return str(n)


def store_release(row: dict, movie: dict, season=None, episode=None) -> str:
    rid = secrets.token_hex(4)
    with LOCK:
        STATE["releases"][rid] = {
            "magnet": row.get("MagnetUri") or "",
            "link": row.get("Link") or "",
            "title": row.get("Title") or "",
            "seeders": row.get("Seeders") or 0,
            "size": row.get("Size") or 0,
            "tracker": row.get("Tracker") or "",
            "movie": slim_movie(movie),
            "season": season,
            "episode": episode,
            "at": time.time(),
        }
        if len(STATE["releases"]) > 80:
            old = sorted(STATE["releases"].items(), key=lambda kv: kv[1].get("at") or 0)
            for k, _ in old[: len(STATE["releases"]) - 80]:
                STATE["releases"].pop(k, None)
        save_state(STATE)
    return rid


def slim_movie(m) -> dict:
    m = as_movie(m)
    if not m:
        return {}
    keys = (
        "id", "title", "name", "original_title", "original_name",
        "poster_path", "backdrop_path", "first_air_date", "release_date",
        "number_of_seasons", "overview", "media_type", "source",
    )
    out = {k: m[k] for k in keys if k in m and m[k] not in (None, "")}
    for k in ("poster_path", "backdrop_path"):
        if k in out and not tmdb_img_rel(out[k]):
            out.pop(k)
    for k in ("title", "name", "original_title", "original_name"):
        if k in out:
            out[k] = str(out[k])[:300]
    if "overview" in out:
        out["overview"] = str(out["overview"])[:2000]
    out.setdefault("source", "tmdb")
    if is_tv(m):
        out.setdefault("name", movie_title(m))
        out.setdefault("media_type", "tv")
    else:
        out.setdefault("title", movie_title(m))
        out.setdefault("media_type", "movie")
    return out


def chat_id():
    with LOCK:
        cid = STATE.get("chat_id")
    if cid:
        try:
            return int(cid)
        except Exception:
            return cid
    return None


def bind_chat(cid, title="") -> None:
    with LOCK:
        prev = STATE.get("chat_id")
        STATE["chat_id"] = cid
        save_state(STATE)
    if str(prev) != str(cid):
        log("chat bound %s %s" % (cid, title))


# Previously any group the bot was added to re-bound chat_id, and commands
# and buttons worked from any chat. Now: binding happens only while there is no chat,
# after that we listen to our own chat and to private messages from its members.
MEMBER_CACHE: dict = {}


def is_chat_member(bound, uid) -> bool:
    now = time.time()
    hit = MEMBER_CACHE.get(uid)
    if hit and now - hit[1] < (600 if hit[0] else 120):
        return hit[0]
    ok = False
    try:
        res = as_dict(as_dict(tg("getChatMember", {"chat_id": bound, "user_id": uid})).get("result"))
        status = res.get("status")
        ok = status in ("creator", "administrator", "member") or (
            status == "restricted" and bool(res.get("is_member"))
        )
    except Exception as e:
        log("getChatMember %s: %s" % (uid, e))
    if len(MEMBER_CACHE) > 500:
        MEMBER_CACHE.clear()
    MEMBER_CACHE[uid] = (ok, now)
    return ok


def chat_allowed(chat: dict, user: dict) -> bool:
    bound = chat_id()
    if bound is None:
        return True
    cid = as_dict(chat).get("id")
    if str(cid) == str(bound):
        return True
    uid = as_dict(user).get("id")
    if as_dict(chat).get("type") == "private" and uid:
        return is_chat_member(bound, uid)
    return False


def online_devices():
    now = time.time()
    with LOCK:
        items = list((STATE.get("devices") or {}).items())
    live = []
    for did, info in items:
        info = as_dict(info)
        if now - (info.get("seen") or 0) < 90:
            live.append((did, info))
    live.sort(key=lambda x: -x[1].get("seen", 0))
    return live


def enqueue_play(release: dict, device_id=None) -> bool:
    cmd = {
        "id": secrets.token_hex(4),
        "action": "play",
        "movie": release.get("movie") or {},
        "magnet": release.get("magnet") or "",
        "link": release.get("link") or "",
        "release_title": release.get("title") or "",
        "poster": poster_url((release.get("movie") or {}).get("poster_path") or ""),
        "season": release.get("season"),
        "episode": release.get("episode"),
        "device": device_id,
        "until": time.time() + 180,
    }
    with LOCK:
        q = [c for c in STATE.get("queue") or [] if c.get("until", 0) > time.time()]
        q.append(cmd)
        STATE["queue"] = q[-20:]
        save_state(STATE)
    return True


def open_card(title: str) -> dict:
    """Open a card by title on a running Lampa, for a home assistant.

    The same play command without a torrent: the plugin shows the card and starts nothing.
    """
    title = " ".join((title or "").split())[:120]
    if len(title) < 2:
        return {"ok": False, "error": "empty"}
    data = tmdb_get("search/multi", query=title, include_adult="false")
    rows = [r for r in (data.get("results") or []) if r.get("media_type") in ("tv", "movie")]
    if not rows:
        return {"ok": False, "error": "not_found", "query": title}
    movie = tmdb_details(rows[0])
    if movie.get("adult"):
        return {"ok": False, "error": "not_found", "query": title}
    found = {
        "title": movie.get("title") or movie.get("name") or title,
        "year": str(movie.get("release_date") or movie.get("first_air_date") or "")[:4],
        "tv": is_tv(movie),
    }
    live = online_devices()
    if not live:
        return dict(found, ok=False, error="no_device")
    enqueue_play({"movie": movie})
    return dict(found, ok=True, devices=[as_dict(info).get("name") or "Lampa" for _, info in live])


def pop_command(device_id: str):
    now = time.time()
    with LOCK:
        q = STATE.get("queue") or []
        keep, found = [], None
        for cmd in q:
            if cmd.get("until", 0) < now:
                continue
            if found is None and (not cmd.get("device") or cmd.get("device") == device_id):
                found = cmd
            else:
                keep.append(cmd)
        STATE["queue"] = keep
        if found:
            save_state(STATE)
    return found


def remember_device(device_id: str, name: str, ver: str = "") -> None:
    if not device_id:
        return
    with LOCK:
        devices = STATE.setdefault("devices", {})
        # the plugin reports its version only in /api/poll; other callers keep the known one
        ver = ver or as_dict(devices.get(device_id)).get("ver") or ""
        devices[device_id] = {
            "name": name or "Lampa",
            "seen": time.time(),
        }
        if ver:
            devices[device_id]["ver"] = ver
        save_state(STATE)


def remember_device_ip(device_id: str, name: str, ip: str) -> None:
    if not device_id or not ip or ip.startswith("127."):
        return
    now = int(time.time())
    with LOCK:
        ip_devices = STATE.setdefault("ip_devices", {})
        device_ips = STATE.setdefault("device_ips", {})
        seen = STATE.setdefault("ip_seen", {})
        changed = ip_devices.get(ip) != (name or "Lampa") or device_ips.get(device_id) != ip
        stale = now - int(seen.get(ip) or 0) > 600
        ip_devices[ip] = name or "Lampa"
        device_ips[device_id] = ip
        seen[ip] = now
        # poll comes every 4 s — write to disk only what is new, or once every 10 minutes
        if changed or stale:
            save_state(STATE)


# TorrServer is opened to the outside only for IPs from which the santorr plugin polled the bot
# with the correct token. Other people's Lampa installs with our address typed in by hand get 403.
TS_ALLOW_TTL = int(os.environ.get("TS_ALLOW_TTL") or 7 * 86400)


def ip_allowed(ip: str) -> bool:
    if not ip:
        return False
    if ip.startswith("127."):
        return True
    with LOCK:
        last = int((STATE.get("ip_seen") or {}).get(ip) or 0)
    return time.time() - last < TS_ALLOW_TTL


# The plugin token sits in the publicly readable /tmdb.js, so on its own it lets
# nobody in: a new device waits to be let in from the Telegram chat. Devices
# that were already talking to the bot before the check was enabled are trusted right away.
# No Telegram or no chat — nowhere to confirm, so we work as before.
DEVICE_ID_RE = re.compile(r"^[0-9a-z]{10,40}$")
PENDING_TTL = 86400
DENY_TTL = 7 * 86400
ASK_TIMES: list = []


def approval_enabled() -> bool:
    return bool(TOKEN) and chat_id() is not None


def trust_key(did: str, ip: str) -> str:
    did = did or "anon"
    if DEVICE_ID_RE.match(did):
        return did
    # an id not from the plugin (anon etc.) can be guessed — trust it only together with the IP
    return "%s@%s" % (did, ip)


def short_key(key: str) -> str:
    return hashlib.sha1(key.encode("utf-8", "replace")).hexdigest()[:12]


def init_trust() -> None:
    with LOCK:
        if STATE.get("trust_init"):
            return
        trusted = STATE.setdefault("trusted", {})
        devices = as_dict(STATE.get("devices"))
        ips = as_dict(STATE.get("device_ips"))
        for did in set(devices) | set(ips):
            if not isinstance(did, str) or not DEVICE_ID_RE.match(did):
                continue
            info = as_dict(devices.get(did))
            trusted.setdefault(did, {
                "name": info.get("name") or "Lampa",
                "ip": ips.get(did) or "",
                "at": int(info.get("seen") or time.time()),
            })
        STATE["trust_init"] = True
        STATE["trust_announce"] = bool(trusted)
        save_state(STATE)
        n = len(trusted)
    log(tr("доверенные устройства: перенёс %s из старого состояния", "trusted devices: migrated %s from the old state") % n)


def ask_approval(key: str, name: str, ip: str) -> None:
    now = time.time()
    with LOCK:
        pend = STATE.setdefault("pending", {})
        for pid in [p for p, v in pend.items() if now - (as_dict(v).get("at") or 0) > PENDING_TTL]:
            pend.pop(pid, None)
        denied = STATE.setdefault("denied", {})
        for k in [k for k, at in denied.items() if now - (at or 0) > DENY_TTL]:
            denied.pop(k, None)
        if key in denied:
            return
        if any(as_dict(v).get("key") == key for v in pend.values()):
            return
        if sum(1 for v in pend.values() if as_dict(v).get("ip") == ip) >= 2:
            return
        if len(pend) >= 30:
            oldest = min(pend, key=lambda p: as_dict(pend[p]).get("at") or 0)
            pend.pop(oldest, None)
        pid = secrets.token_hex(4)
        pend[pid] = {"key": key, "name": name or "Lampa", "ip": ip, "at": int(now)}
        save_state(STATE)
        # no more than 6 prompts per hour — the rest is visible in /devices
        ASK_TIMES[:] = [t for t in ASK_TIMES if now - t < 3600]
        quiet = len(ASK_TIMES) >= 6
        if not quiet:
            ASK_TIMES.append(now)
    log(tr("новое устройство %r с %s ждёт подтверждения", "new device %r from %s is waiting for approval") % ((name or "Lampa")[:40], ip))
    if quiet:
        return
    text = "\n".join([
        tr("<b>Новое устройство просит доступ</b>", "<b>A new device asks for access</b>"),
        "%s · %s" % (esc(name or "Lampa"), esc(ip)),
        "",
        tr("Пустить к TorrServer и пульту? Если никто из своих сейчас не ставил плагин — «нет».", "Let it use TorrServer and the remote? If none of your people has just installed the plugin, press “no”."),
    ])
    markup = {"inline_keyboard": [[
        {"text": tr("✅ пустить", "✅ allow"), "callback_data": "ok:%s" % pid},
        {"text": tr("⛔ нет", "⛔ no"), "callback_data": "no:%s" % pid},
    ]]}

    def send():
        try:
            send_text(chat_id(), text, markup)
        except Exception as e:
            log("ask approval: %s" % e)

    threading.Thread(target=send, daemon=True).start()


def device_trusted(did: str, name: str, ip: str) -> bool:
    if not approval_enabled():
        return True
    if not ip or ip.startswith("127."):
        return True
    key = trust_key(did, ip)
    with LOCK:
        if key in as_dict(STATE.get("trusted")):
            return True
    ask_approval(key, name, ip)
    return False


def approve_pending(pid: str, allow: bool) -> str:
    with LOCK:
        p = as_dict(as_dict(STATE.get("pending")).pop(pid, None))
        if not p:
            return tr("Запрос уже обработан или протух — см. /devices", "The request is already handled or has expired — see /devices")
        key, name, ip = p.get("key") or "", p.get("name") or "Lampa", p.get("ip") or ""
        if allow:
            STATE.setdefault("trusted", {})[key] = {"name": name, "ip": ip, "at": int(time.time())}
            # let it in right away, without waiting for the next poll
            if ip:
                STATE.setdefault("ip_seen", {})[ip] = int(time.time())
        else:
            STATE.setdefault("denied", {})[key] = int(time.time())
        save_state(STATE)
    log(tr("устройство %r %s: %s", "device %r %s: %s") % (name[:40], ip, tr("пустили", "allowed") if allow else tr("отказ", "denied")))
    if allow:
        return tr("Пустил <b>%s</b> (%s). Отозвать — /devices", "Allowed <b>%s</b> (%s). Revoke in /devices") % (esc(name), esc(ip))
    return tr("Отказал <b>%s</b> (%s), неделю спрашивать не буду.", "Denied <b>%s</b> (%s); I will not ask again for a week.") % (esc(name), esc(ip))


def revoke_device(short: str) -> str:
    with LOCK:
        trusted = as_dict(STATE.get("trusted"))
        key = next((k for k in trusted if short_key(k) == short), None)
        if not key:
            return tr("Такого устройства уже нет.", "That device is no longer there.")
        info = as_dict(trusted.pop(key, None))
        did = key.split("@", 1)[0]
        ip = as_dict(STATE.get("device_ips")).pop(did, None) or info.get("ip") or ""
        as_dict(STATE.get("devices")).pop(did, None)
        if ip:
            as_dict(STATE.get("ip_seen")).pop(ip, None)
            as_dict(STATE.get("ip_devices")).pop(ip, None)
        STATE.setdefault("denied", {})[key] = int(time.time())
        save_state(STATE)
    log(tr("устройство %r %s отозвано", "device %r %s revoked") % (str(info.get("name"))[:40], ip))
    return tr("Отозвал <b>%s</b> (%s).", "Revoked <b>%s</b> (%s).") % (esc(info.get("name") or "Lampa"), esc(ip or tr("IP неизвестен", "IP unknown")))


def cmd_devices(cid) -> None:
    with LOCK:
        trusted = dict(as_dict(STATE.get("trusted")))
        pend = dict(as_dict(STATE.get("pending")))
        devices = dict(as_dict(STATE.get("devices")))
        ips = dict(as_dict(STATE.get("device_ips")))
    if not approval_enabled():
        send_text(cid, tr("Подтверждение устройств выключено: нет привязанного чата.", "Device approval is off: no chat is bound."))
        return
    lines = [tr("<b>Устройства</b>", "<b>Devices</b>"), ""]
    rows = []

    def last_seen(key, info):
        did = key.split("@", 1)[0]
        return as_dict(devices.get(did)).get("seen") or info.get("at") or 0

    items = sorted(trusted.items(), key=lambda kv: -last_seen(kv[0], as_dict(kv[1])))
    for key, info in items[:25]:
        info = as_dict(info)
        name = info.get("name") or "Lampa"
        ip = ips.get(key.split("@", 1)[0]) or info.get("ip") or "?"
        seen = last_seen(key, info)
        when = time.strftime("%d.%m %H:%M", time.localtime(seen)) if seen else "—"
        line = tr("✓ %s · %s · был %s", "✓ %s · %s · seen %s") % (esc(name), esc(ip), when)
        ver = as_dict(devices.get(key.split("@", 1)[0])).get("ver")
        if ver:
            line += tr(" · плагин %s", " · plugin %s") % esc(ver)
        lines.append(line)
        rows.append([{"text": "✖ %s %s" % (name[:20], ip), "callback_data": "rv:%s" % short_key(key)}])
    if not items:
        lines.append(tr("доверенных нет", "no trusted devices"))
    now = time.time()
    waiting = [(pid, as_dict(p)) for pid, p in pend.items() if now - (as_dict(p).get("at") or 0) < PENDING_TTL]
    if waiting:
        lines += ["", tr("<b>Ждут ответа</b>", "<b>Waiting for an answer</b>")]
        for pid, p in waiting[:10]:
            name, ip = p.get("name") or "Lampa", p.get("ip") or "?"
            lines.append("? %s · %s" % (esc(name), esc(ip)))
            rows.append([
                {"text": "✅ %s %s" % (name[:14], ip), "callback_data": "ok:%s" % pid},
                {"text": "⛔", "callback_data": "no:%s" % pid},
            ])
    lines += ["", tr("Кнопка ✖ отзывает доступ.", "The ✖ button revokes access.")]
    send_text(cid, "\n".join(lines), {"inline_keyboard": rows} if rows else None)


def announce_trust() -> None:
    with LOCK:
        if not STATE.get("trust_announce"):
            return
        STATE["trust_announce"] = False
        save_state(STATE)
    cid = chat_id()
    if not cid:
        return
    try:
        send_text(cid, tr("Новые устройства теперь пускаю только после подтверждения здесь. "
                         "Те, что уже были, оставил — проверь список, лишние отзови.",
                         "New devices are now let in only after approval here. "
                         "The ones that were already there are kept — check the list and revoke the extra ones."))
        cmd_devices(cid)
    except Exception as e:
        log("announce: %s" % e)


def fmt_hms(sec: int) -> str:
    sec = max(0, int(sec or 0))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h:
        return "%d:%02d:%02d" % (h, m, s)
    return "%d:%02d" % (m, s)


def format_watch_time(info: dict) -> str:
    pos = int(info.get("position") or 0)
    dur = int(info.get("duration") or 0)
    pct = info.get("percent")
    if pos > 0 and dur > 0:
        bit = "%s / %s" % (fmt_hms(pos), fmt_hms(dur))
        if pct:
            bit += " (%d%%)" % int(float(pct))
        return bit
    started = info.get("started_at") or info.get("at") or 0
    if not started:
        return ""
    sec = int(time.time() - started)
    if sec < 45:
        return tr("только начал", "just started")
    if sec < 3600:
        return tr("уже %d мин", "%d min in") % max(1, sec // 60)
    return tr("уже %d ч %d мин", "%d h %d min in") % (sec // 3600, (sec % 3600) // 60)


def guess_device_from_stream(link_or_hash: str):
    h = (link_or_hash or "").lower()[:20]
    if not h or not os.path.isfile(NGINX_LOG):
        return None, None
    try:
        lines = Path(NGINX_LOG).read_text(encoding="utf-8", errors="replace").splitlines()[-1200:]
    except Exception:
        return None, None
    ip = None
    for line in reversed(lines):
        low = line.lower()
        if "/stream/" not in low or h not in low or "play" not in low:
            continue
        m = re.match(r"^(\S+)", line)
        if m:
            ip = m.group(1)
            break
    if not ip:
        return None, None
    with LOCK:
        name = (STATE.get("ip_devices") or {}).get(ip)
    if name:
        return ip, name
    return ip, None


def subscribe_watch(movie: dict, shelf=False) -> None:
    if not movie or not movie.get("id"):
        return
    key = str(movie["id"])
    with LOCK:
        cur = STATE.setdefault("watchlist", {}).get(key) or {}
        cur.update({
            "movie": slim_movie(movie),
            "title": movie_title(movie),
            "manual": True,
            "updated": time.time(),
        })
        if shelf:
            cur["shelf"] = True
        STATE["watchlist"][key] = cur
        save_state(STATE)


def set_shelf(mid, on: bool) -> str:
    key = str(mid)
    with LOCK:
        cur = (STATE.get("watchlist") or {}).get(key)
        if not cur:
            return ""
        cur["shelf"] = bool(on)
        cur["updated"] = time.time()
        title = cur.get("title") or movie_title(cur.get("movie") or {})
        save_state(STATE)
    return title


def season_exists(movie: dict, season) -> bool:
    """Whether TMDB has this season. If the seasons are unknown, trust the report."""
    known = [
        int(s.get("season_number") or 0)
        for s in (tmdb_details(movie).get("seasons") or [])
    ]
    known = [n for n in known if n > 0]
    return not known or int(season) <= max(known)


def update_watch_progress(movie: dict, season=None, episode=None) -> None:
    if not movie or not movie.get("id"):
        return
    key = str(movie["id"])
    if season and episode:
        with LOCK:
            cur = (STATE.get("watchlist") or {}).get(key) or {}
            ahead = bool(cur.get("manual")) and int(season) > int(cur.get("season") or 0)
        # The plugin used to send the season from an unrelated torrent filter: progress jumped
        # forward and never came back. We check only the switch to a
        # new season, so as not to hit TMDB on every player report.
        if ahead and not season_exists(movie, season):
            log(tr("progress: нет сезона %s у %s, пропускаю", "progress: no season %s for %s, skipping") % (season, key))
            season = episode = None
    with LOCK:
        cur = (STATE.get("watchlist") or {}).get(key)
        if not cur or not cur.get("manual"):
            return
        if season and episode:
            new_r = episode_rank(season, episode)
            old_s = int(cur.get("season") or 0)
            old_r = episode_rank(old_s, cur.get("episode"))
            if new_r >= old_r:
                if int(season) > old_s:
                    cur["shelf"] = False
                cur["season"] = int(season)
                cur["episode"] = int(episode)
        cur["updated"] = time.time()
        save_state(STATE)


def remove_watch(mid) -> bool:
    key = str(mid)
    with LOCK:
        if key not in (STATE.get("watchlist") or {}):
            return False
        STATE["watchlist"].pop(key, None)
        STATE.get("notified", {}).pop(key, None)
        save_state(STATE)
    return True


def in_watchlist(movie: dict) -> bool:
    if not movie or not movie.get("id"):
        return False
    with LOCK:
        cur = (STATE.get("watchlist") or {}).get(str(movie["id"]))
        return bool(cur and cur.get("manual"))


def kb_releases(rows, movie, season=None, episode=None, extra=None):
    compact = extra[:] if extra else []
    for row in rows[:5]:
        rid = store_release(row, movie, season, episode)
        compact.append([{
            "text": "▶ %s · %s" % ((row.get("Title") or "")[:32], row.get("Seeders") or 0),
            "callback_data": "p:" + rid,
        }])
    mid = movie.get("id")
    if mid:
        if in_watchlist(movie):
            compact.append([{"text": tr("отписаться", "unfollow"), "callback_data": "u:%s" % mid}])
        else:
            compact.append([{"text": tr("+ в отслеживание", "+ follow"), "callback_data": "w:%s" % mid}])
    return {"inline_keyboard": compact}


def send_text(cid, text, markup=None):
    payload = {
        "chat_id": cid,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if markup:
        payload["reply_markup"] = json.dumps(markup, ensure_ascii=False)
    return tg("sendMessage", payload)


def send_card(cid, movie: dict, caption: str, markup=None) -> None:
    photo = local_poster(movie.get("poster_path") or "") or poster_url(movie.get("poster_path") or "")
    payload = {
        "chat_id": cid,
        "caption": caption[:1024],
        "parse_mode": "HTML",
    }
    if markup:
        payload["reply_markup"] = json.dumps(markup, ensure_ascii=False)
    if photo:
        try:
            blob = http_bytes(photo, timeout=15)
            tg("sendPhoto", payload, files=("poster.jpg", blob, "image/jpeg"))
            return
        except Exception as e:
            log("photo: %s" % e)
            payload["photo"] = poster_url(movie.get("poster_path") or "")
            try:
                tg("sendPhoto", payload)
                return
            except Exception as e2:
                log("photo url: %s" % e2)
    send_text(cid, caption, markup)


def device_label(info: dict) -> str:
    name = (info.get("device_name") or info.get("name") or "").strip()
    if name in ("Shield", "Mac", "TV", "Android"):
        return name
    if name and name not in ("TorrServer", "Lampa", "неизвестно"):
        return name
    if info.get("device") == "ts" or name in ("неизвестно", "TorrServer"):
        return "Shield"
    return name or "Lampa"


def device_sort_key(info: dict):
    order = {"Shield": 0, "Mac": 1, "TV": 2, "Android": 3, "TorrServer": 8}
    return order.get(device_label(info), 5), device_label(info)


def format_now_line(info: dict) -> str:
    movie = info.get("movie") or {}
    title = esc(movie_title(movie) or info.get("title") or tr("без названия", "untitled"))
    lab = se_label(info.get("season"), info.get("episode"))
    year = ((movie.get("first_air_date") or movie.get("release_date") or "")[:4])
    dev = device_label(info)
    if info.get("client_ip") and dev in ("Lampa", "неизвестно", "TorrServer", "Shield"):
        with LOCK:
            mapped = (STATE.get("ip_devices") or {}).get(info["client_ip"])
        if mapped:
            dev = mapped
    bits = ["<b>%s</b>" % esc(dev), title]
    meta = " · ".join(x for x in (lab, year) if x)
    watch = format_watch_time(info)
    if watch:
        meta = (meta + " · " if meta else "") + watch
    if meta:
        bits.append(meta)
    rel = info.get("release") or ""
    if rel:
        bits.append("<i>%s</i>" % esc(rel[:140]))
    return "\n".join(bits)


def format_now(info: dict) -> str:
    return tr("<b>Сейчас</b>\n", "<b>Now</b>\n") + format_now_line(info)


def remember_now(info: dict) -> None:
    did = info.get("device") or info.get("device_name") or "unknown"
    with LOCK:
        STATE.setdefault("now_by_device", {})[did] = info
        STATE["now_at"] = time.time()
        save_state(STATE)


def active_now_sessions(max_age=6 * 3600):
    now = time.time()
    with LOCK:
        by_dev = dict(STATE.get("now_by_device") or {})
    out = []
    for info in by_dev.values():
        info = as_dict(info)
        if not info:
            continue
        if now - (info.get("at") or 0) <= max_age:
            out.append(info)
    out.sort(key=device_sort_key)
    return out


def handle_now_report(payload: dict) -> None:
    movie = payload.get("movie") or {}
    movie = slim_movie(movie)
    did = payload.get("device") or payload.get("name") or "unknown"
    release = payload.get("release") or ""
    now = time.time()
    with LOCK:
        prev = (STATE.get("now_by_device") or {}).get(did) or {}
        same = (
            (prev.get("movie") or {}).get("id") == movie.get("id")
            and prev.get("release") == release
            and prev.get("season") == payload.get("season")
            and prev.get("episode") == payload.get("episode")
        )
        started_at = prev.get("started_at") if same else now
    info = {
        "movie": movie,
        "title": movie_title(movie) or payload.get("title") or "",
        "season": payload.get("season"),
        "episode": payload.get("episode"),
        "release": release,
        "device": did,
        "device_name": payload.get("name") or "Lampa",
        "client_ip": payload.get("client_ip") or "",
        "position": int(payload.get("position") or 0),
        "duration": int(payload.get("duration") or 0),
        "percent": float(payload.get("percent") or 0),
        "started_at": started_at,
        "at": now,
    }
    remember_device(info["device"], info["device_name"])
    if info.get("client_ip"):
        remember_device_ip(info["device"], info["device_name"], info["client_ip"])
    if is_tv(movie):
        update_watch_progress(movie, info.get("season"), info.get("episode"))
    remember_now(info)


TS_STAT_RE = re.compile(r"#\s*Torrents:\s*(\d+)")
TS_KEEP_DAYS = int(os.environ.get("TS_KEEP_DAYS") or 14)


def ts_active_count():
    """How many torrents are active now, from /stat: a kilobyte instead of the whole list."""
    try:
        raw = http_bytes(TS + "/stat", timeout=5).decode("utf-8", "replace")
    except Exception:
        return None
    m = TS_STAT_RE.search(raw)
    return int(m.group(1)) if m else None


def ts_working():
    # The plugin saves every opened torrent into the TorrServer database, and the list
    # grew to 10 MB. No need to pull it every 15 s: if nothing is active,
    # that is visible from /stat.
    if ts_active_count() == 0:
        return None
    try:
        rows = http_json(TS + "/torrents", {"action": "list"}, timeout=8) or []
    except Exception:
        return None
    if not isinstance(rows, list):
        return None
    live = [t for t in rows if "working" in str(t.get("stat_string") or "").lower()]
    return live[0] if live else None


def prune_ts_db() -> None:
    """Remove the plugin's entries older than TS_KEEP_DAYS days from the TorrServer database.

    These are only rows of the "My torrents" list: there are no files behind them,
    and the plugin adds a torrent again the next time it is opened.
    """
    if TS_KEEP_DAYS <= 0:
        return
    try:
        rows = http_json(TS + "/torrents", {"action": "list"}, timeout=30) or []
    except Exception as e:
        log(tr("prune: список не получен: %s", "prune: could not get the list: %s") % e)
        return
    cutoff = time.time() - TS_KEEP_DAYS * 86400
    old = []
    for t in rows if isinstance(rows, list) else []:
        if not isinstance(t, dict) or not t.get("hash"):
            continue
        if str(t.get("stat_string") or "").lower() != "torrent in db":
            continue
        if not str(t.get("title") or "").startswith("[LAMPA]"):
            continue
        try:
            ts = int(t.get("timestamp") or 0)
        except (TypeError, ValueError):
            continue
        if 0 < ts < cutoff:
            old.append(t["hash"])
    removed = errors = 0
    for h in old:
        try:
            http_json(TS + "/torrents", {"action": "rem", "hash": h}, timeout=10)
            removed += 1
        except Exception as e:
            errors += 1
            if errors >= 5:
                log(tr("prune: остановился на ошибках: %s", "prune: stopped on errors: %s") % e)
                break
        time.sleep(0.02)
    if old:
        log(tr("prune: в базе TorrServer было %s, убрал %s старше %s дн.", "prune: TorrServer database had %s, removed %s older than %s d.") % (len(rows), removed, TS_KEEP_DAYS))


def fallback_now() -> None:
    row = ts_working()
    if not row:
        return
    title = re.sub(r"^\[LAMPA\]\s*", "", row.get("title") or "")
    short = re.split(r"\s*/\s*|\s*\(|\s*\[", title, 1)[0].strip()
    if not short:
        return
    hits = parse_episodes(title)
    season = hits[0][0] if hits else None
    episode = hits[0][1] if hits else None
    with LOCK:
        prev = (STATE.get("now_by_device") or {}).get("ts") or {}
        if (prev.get("title") == short and
                str(prev.get("season")) == str(season) and
                str(prev.get("episode")) == str(episode) and
                time.time() - (prev.get("at") or 0) < 600):
            return
    thash = row.get("hash") or ""
    ip, dev_name = guess_device_from_stream(thash)
    movies = tmdb_search(short, tv=True) or tmdb_search(short, tv=False)
    movie = slim_movie(movies[0]) if movies else {"title": short, "name": short}
    handle_now_report({
        "movie": movie,
        "title": short,
        "season": season,
        "episode": episode,
        "release": title[:180],
        "name": dev_name or "Shield",
        "device": dev_name or ("ip:%s" % ip if ip else "ts"),
        "client_ip": ip or "",
    })


def parse_catalog_text(text: str):
    names = []
    for raw in (text or "").splitlines():
        line = raw.strip().lstrip("•*-–—0123456789.) ").strip()
        if not line or line.startswith("/"):
            continue
        if line.startswith("http") or len(line) < 2:
            continue
        if len(line) > 80:
            continue
        if line.lower() in CATALOG_HEADINGS:
            continue
        names.append(line)
    # unique keep order
    seen, out = set(), []
    for n in names:
        k = n.lower().replace("ё", "е")
        if k in seen:
            continue
        seen.add(k)
        out.append(n)
    return out


def refresh_catalog_from_pin() -> list:
    cid = chat_id()
    if not cid:
        return []
    try:
        chat = as_dict(as_dict(tg("getChat", {"chat_id": cid})).get("result"))
    except Exception as e:
        log("getChat: %s" % e)
        return []
    pin = as_dict(chat.get("pinned_message"))
    text = pin.get("text") or pin.get("caption") or ""
    names = parse_catalog_text(text)
    items = []
    for name in names[:40]:
        rows = tmdb_search(name, tv=True)
        movie = slim_movie(rows[0]) if rows else {"title": name, "name": name}
        items.append({"query": name, "movie": movie})
        time.sleep(0.15)
    with LOCK:
        STATE["catalog"] = items
        save_state(STATE)
    return items


def year_of(movie: dict) -> str:
    return ((movie.get("first_air_date") or movie.get("release_date") or "")[:4])


def search_and_reply(cid, query: str, movie=None) -> None:
    query = (query or "").strip()
    if not movie:
        rows = tmdb_search(query, tv=True)
        if not rows:
            rows = tmdb_search(query, tv=False)
        if not rows:
            send_text(cid, tr("Ничего не нашёл по «%s»", "Nothing found for “%s”") % esc(query))
            return
        movie = tmdb_details(rows[0])
    else:
        movie = tmdb_details(movie)
    movie = slim_movie(movie)
    title = movie_title(movie)
    year = year_of(movie)
    serial = is_tv(movie)
    original = movie.get("original_name") or movie.get("original_title") or ""
    releases = jacred_search(title, year=year, serial=serial, original=original)
    cap = ["<b>%s</b>" % esc(title)]
    if year:
        cap.append(year)
    if movie.get("overview"):
        cap.append(esc(movie["overview"][:280]))
    if not releases:
        cap.append(tr("\nРаздач в JacRed нет", "\nNo torrents in JacRed"))
        send_card(cid, movie, "\n".join(cap))
        return
    top = releases[0]
    se = max_ep(top.get("Title") or "")
    season = se[0] if se else None
    episode = se[2] if se else None
    cap.append("")
    cap.append(tr("топ: <i>%s</i>", "top: <i>%s</i>") % esc((top.get("Title") or "")[:180]))
    cap.append(tr("%s сид · %s · %s", "%s seeds · %s · %s") % (top.get("Seeders") or 0, size_h(top.get("Size")), esc(top.get("Tracker") or "")))
    send_card(cid, movie, "\n".join(cap), kb_releases(releases, movie, season, episode))


def cmd_help(cid) -> None:
    send_text(cid, "\n".join([
        tr("<b>santorr</b> в группе", "<b>santorr</b> in the group"),
        "",
        tr("/now — Shield и Mac отдельно (без спама в чат)", "/now — Shield and Mac separately (no chat spam)"),
        tr("/find название — поиск TMDB + JacRed", "/find title — search TMDB + JacRed"),
        tr("/add название — добавить сериал в /watch", "/add title — add a series to /watch"),
        tr("/watch — сейчас смотрим", "/watch — watching now"),
        tr("/wait — следим, дальняя дата сезона", "/wait — following, next season far away"),
        tr("/wait название — сразу на полку", "/wait title — straight to the shelf"),
        tr("/unwatch — отписаться от сериала", "/unwatch — unfollow a series"),
        tr("/devices — кто подключён к TorrServer, отозвать доступ", "/devices — who is connected to TorrServer, revoke access"),
        "",
        tr("Кнопка ▶ открывает раздачу в Lampе. «+ в отслеживание» / «отписаться» под карточкой.", "The ▶ button opens the torrent in Lampa. “+ follow” / “unfollow” are under the card."),
    ]))


def cmd_now(cid) -> None:
    sessions = active_now_sessions()
    if not sessions:
        if ts_working():
            fallback_now()
            sessions = active_now_sessions()
    if not sessions:
        send_text(cid, tr("Сейчас никто не смотрит.", "Nobody is watching right now."))
        return
    if len(sessions) == 1:
        info = sessions[0]
        movie = info.get("movie") or {}
        markup = None
        if movie.get("id"):
            markup = {"inline_keyboard": [[{"text": tr("найти раздачи", "find torrents"), "callback_data": "f:%s" % movie["id"]}]]}
        send_card(cid, movie, format_now(info), markup)
        return
    lines = [tr("<b>Сейчас</b>", "<b>Now</b>"), ""]
    for info in sessions:
        lines.append(format_now_line(info))
        lines.append("")
    send_text(cid, "\n".join(lines).strip())


def classify_watch_items(items):
    watching, waiting = [], []
    for it in items:
        it = as_dict(it)
        movie = as_movie(it.get("movie"))
        full = tmdb_details(movie)
        st = item_status(it, full)
        mid = movie.get("id")
        if mid:
            with LOCK:
                cur = (STATE.get("watchlist") or {}).get(str(mid))
                if cur:
                    cur["wait"] = st
                    save_state(STATE)
        if st == "waiting_season":
            waiting.append((it, movie, full))
        else:
            watching.append((it, movie, full))
    return watching, waiting


def render_watch_block(rows, mode: str):
    lines = []
    buttons = []
    for it, movie, full in rows:
        mid = movie.get("id")
        title = it.get("title") or movie_title(movie)
        icon = "👁" if mode == "wait" else "▶️"
        lines.append("%s <b>%s</b>" % (icon, esc(title)))
        prog = watch_progress_lines(movie, it.get("season"), it.get("episode"), full, it)
        if prog:
            lines.extend(prog)
        else:
            lines.append(tr("▸ ещё не смотрели в торренте", "▸ not watched from a torrent yet"))
        lines.append("")
        if not mid:
            continue
        short = title[:22] or tr("сериал", "series")
        if mode == "watch":
            buttons.append([
                {"text": "▶ " + short, "callback_data": "f:%s" % mid},
                {"text": tr("✓ отсмотрено", "✓ watched to the end"), "callback_data": "o:%s" % mid},
                {"text": "✕", "callback_data": "u:%s" % mid},
            ])
        else:
            buttons.append([
                {"text": "▶ " + short, "callback_data": "f:%s" % mid},
                {"text": tr("в просмотр", "back to watching"), "callback_data": "b:%s" % mid},
                {"text": "✕", "callback_data": "u:%s" % mid},
            ])
    return lines, buttons


def list_nav_buttons(mode: str, watching: int, waiting: int):
    if mode == "watch" and waiting:
        return [[{"text": tr("👁  следим  ·  %s", "👁  following  ·  %s") % waiting, "callback_data": "lw"}]]
    if mode == "wait":
        label = tr("▶️  смотрим  ·  %s", "▶️  watching  ·  %s") % watching if watching else tr("▶️  смотрим", "▶️  watching")
        return [[{"text": label, "callback_data": "ls"}]]
    return []


def cmd_watch(cid) -> None:
    with LOCK:
        items = [v for v in (STATE.get("watchlist") or {}).values() if v.get("manual")]
    if not items:
        send_text(cid, tr("Список пуст. /add название или кнопка «+ в отслеживание».", "The list is empty. /add title or the “+ follow” button."))
        return
    items.sort(key=lambda x: -(x.get("updated") or 0))
    watching, waiting = classify_watch_items(items)
    nav = list_nav_buttons("watch", len(watching), len(waiting))
    if not watching:
        send_text(
            cid,
            tr("<b>▶️ Смотрим</b>\n\n<i>сейчас ничего не смотрим</i>", "<b>▶️ Watching</b>\n\n<i>nothing at the moment</i>"),
            {"inline_keyboard": nav} if nav else None,
        )
        return
    body, buttons = render_watch_block(watching[:15], "watch")
    buttons.extend(nav)
    send_text(
        cid,
        tr("<b>▶️ Смотрим</b>\n\n", "<b>▶️ Watching</b>\n\n") + "\n".join(body).strip(),
        {"inline_keyboard": buttons} if buttons else None,
    )


def cmd_wait(cid, query: str = "") -> None:
    query = (query or "").strip()
    if query:
        cmd_add(cid, query, shelf=True)
        return
    with LOCK:
        items = [v for v in (STATE.get("watchlist") or {}).values() if v.get("manual")]
    if not items:
        send_text(cid, tr("Полка пуста. Кнопка «отсмотрено» в /watch или /wait название.", "The shelf is empty. Use the “watched to the end” button in /watch or /wait title."))
        return
    items.sort(key=lambda x: -(x.get("updated") or 0))
    watching, waiting = classify_watch_items(items)
    nav = list_nav_buttons("wait", len(watching), len(waiting))
    if not waiting:
        send_text(
            cid,
            tr("<b>👁 Следим</b>\n\n<i>пока нечего ждать</i>", "<b>👁 Following</b>\n\n<i>nothing to wait for yet</i>"),
            {"inline_keyboard": nav} if nav else None,
        )
        return
    body, buttons = render_watch_block(waiting[:15], "wait")
    buttons.extend(nav)
    send_text(
        cid,
        tr("<b>👁 Следим</b>\n\n", "<b>👁 Following</b>\n\n") + "\n".join(body).strip(),
        {"inline_keyboard": buttons} if buttons else None,
    )


def parse_bot_command(text: str):
    parts = (text or "").strip().split(maxsplit=1)
    if not parts or not parts[0].startswith("/"):
        return None, ""
    head = parts[0]
    if "@" in head:
        head = head.split("@", 1)[0]
    return head.lower(), (parts[1] if len(parts) > 1 else "").strip()


def cmd_add(cid, query: str, shelf=False) -> None:
    query = (query or "").strip()
    if not query:
        send_text(cid, tr("Напиши: /wait название", "Type: /wait title") if shelf else tr("Напиши: /add название сериала", "Type: /add series title"))
        return
    rows = tmdb_search(query, tv=True)
    if not rows:
        rows = tmdb_search(query, tv=False)
    if not rows:
        send_text(cid, tr("Не нашёл «%s»", "Could not find “%s”") % esc(query))
        return
    prefix = "h:" if shelf else "w:"
    if len(rows) > 1:
        buttons = []
        for r in rows[:8]:
            mid = r.get("id")
            if not mid:
                continue
            label = movie_title(r)
            y = ((r.get("first_air_date") or r.get("release_date") or "")[:4])
            if y:
                label += " (%s)" % y
            buttons.append([{"text": label[:60], "callback_data": "%s%s" % (prefix, mid)}])
        send_text(cid, tr("Выбери сериал:", "Pick a series:"), {"inline_keyboard": buttons})
        return
    movie = slim_movie(tmdb_details(rows[0]))
    subscribe_watch(movie, shelf=shelf)
    if shelf:
        send_text(cid, tr("На полку: «%s»", "To the shelf: “%s”") % esc(movie_title(movie)))
    else:
        send_text(cid, tr("Добавил «%s» в /watch", "Added “%s” to /watch") % esc(movie_title(movie)))


def cmd_unwatch(cid, query: str = "") -> None:
    query = (query or "").strip()
    if query:
        with LOCK:
            items = list((STATE.get("watchlist") or {}).items())
        if query.isdigit():
            if remove_watch(query):
                send_text(cid, tr("Убрал из отслеживания.", "Unfollowed."))
            else:
                send_text(cid, tr("Нет такого id в списке.", "No such id in the list."))
            return
        q = query.lower().replace("ё", "е")
        for key, it in items:
            title = (it.get("title") or movie_title(it.get("movie") or {})).lower().replace("ё", "е")
            if q in title:
                remove_watch(key)
                send_text(cid, tr("Убрал «%s»", "Removed “%s”") % esc(it.get("title") or title))
                return
        send_text(cid, tr("Не нашёл в списке.", "Not found in the list."))
        return
    cmd_watch(cid)


def cmd_catalog(cid) -> None:
    send_text(cid, tr("Читаю закреплённое сообщение…", "Reading the pinned message…"))
    items = refresh_catalog_from_pin()
    if not items:
        with LOCK:
            items = STATE.get("catalog") or []
    if not items:
        send_text(cid, tr("В закрепе нет списка. Напишите сериалы по одному в строке, закрепите сообщение, снова /catalog.", "The pinned message has no list. Write the series one per line, pin the message, then /catalog again."))
        return
    buttons = []
    for it in items[:20]:
        movie = it.get("movie") or {}
        mid = movie.get("id")
        title = it.get("query") or movie_title(movie)
        if mid:
            buttons.append([{"text": title[:60], "callback_data": "f:%s" % mid}])
    send_text(cid, tr("Нашёл %s названий", "Found %s titles") % len(items), {"inline_keyboard": buttons} if buttons else None)


def devices_markup(rid: str):
    live = online_devices()
    if not live:
        return None
    if len(live) == 1:
        return {"inline_keyboard": [[{"text": tr("▶ включить на %s", "▶ play on %s") % live[0][1].get("name", "Lampa"), "callback_data": "d:%s:%s" % (rid, live[0][0])}]]}
    row = []
    for did, info in live[:3]:
        row.append({"text": info.get("name") or "Lampa", "callback_data": "d:%s:%s" % (rid, did)})
    return {"inline_keyboard": [row]}


def play_release(cid, rid: str, device_id=None) -> None:
    with LOCK:
        rel = (STATE.get("releases") or {}).get(rid)
    if not rel:
        send_text(cid, tr("Раздача уже протухла — найди ещё раз /find", "That torrent has expired — search again with /find"))
        return
    live = online_devices()
    if not live:
        enqueue_play(rel, device_id)
        send_text(cid, tr("Lampa сейчас не на связи. Открой её на Shield или Mac — включу в течение пары минут.", "Lampa is offline right now. Open it on Shield or Mac and I will start it within a couple of minutes."))
        return
    if not device_id and len(live) > 1:
        send_text(cid, tr("Куда включить?", "Where to play?"), devices_markup(rid))
        return
    enqueue_play(rel, device_id or live[0][0])
    where = "Lampa"
    for did, info in live:
        if not device_id or did == device_id:
            where = info.get("name") or "Lampa"
            break
    send_text(cid, tr("Отправил на <b>%s</b>: %s", "Sent to <b>%s</b>: %s") % (esc(where), esc((rel.get("title") or "")[:160])))


def on_callback(cb: dict) -> None:
    cb = as_dict(cb)
    data = cb.get("data") or ""
    msg = as_dict(cb.get("message"))
    cid = as_dict(msg.get("chat")).get("id")
    qid = cb.get("id")
    try:
        tg("answerCallbackQuery", {"callback_query_id": qid})
    except Exception:
        pass
    if not cid:
        return
    if not chat_allowed(msg.get("chat"), cb.get("from")):
        log(tr("чужой чат %s: кнопка %r — игнор", "foreign chat %s: button %r — ignored") % (cid, data[:40]))
        return
    if data.startswith("ok:"):
        send_text(cid, approve_pending(data[3:], True))
        return
    if data.startswith("no:"):
        send_text(cid, approve_pending(data[3:], False))
        return
    if data.startswith("rv:"):
        send_text(cid, revoke_device(data[3:]))
        return
    if data == "lw":
        cmd_wait(cid)
        return
    if data == "ls":
        cmd_watch(cid)
        return
    if data.startswith("p:"):
        play_release(cid, data[2:])
        return
    if data.startswith("d:"):
        _, rid, did = (data.split(":") + ["", ""])[:3]
        play_release(cid, rid, did)
        return
    if data.startswith("w:"):
        mid = data[2:]
        with LOCK:
            it = as_dict((STATE.get("watchlist") or {}).get(mid))
            movie = as_movie(it.get("movie"))
        if not movie.get("id"):
            try:
                movie = slim_movie(tmdb_get("tv/%s" % mid))
            except Exception:
                movie = slim_movie(tmdb_get("movie/%s" % mid))
        subscribe_watch(movie)
        send_text(cid, tr("Слежу за «%s» — /watch", "Following “%s” — /watch") % esc(movie_title(movie) or mid))
        return
    if data.startswith("h:"):
        mid = data[2:]
        with LOCK:
            it = as_dict((STATE.get("watchlist") or {}).get(mid))
            movie = as_movie(it.get("movie"))
        if not movie.get("id"):
            try:
                movie = slim_movie(tmdb_get("tv/%s" % mid))
            except Exception:
                movie = slim_movie(tmdb_get("movie/%s" % mid))
        subscribe_watch(movie, shelf=True)
        send_text(cid, tr("На полку: «%s» — /wait", "To the shelf: “%s” — /wait") % esc(movie_title(movie) or mid))
        return
    if data.startswith("o:"):
        title = set_shelf(data[2:], True)
        if title:
            send_text(cid, tr("«%s» отсмотрено, жду сезон — /wait", "“%s” watched to the end, waiting for a season — /wait") % esc(title))
        else:
            send_text(cid, tr("Нет в списке.", "Not in the list."))
        return
    if data.startswith("b:"):
        title = set_shelf(data[2:], False)
        if title:
            send_text(cid, tr("«%s» снова в просмотре", "“%s” is back in watching") % esc(title))
        else:
            send_text(cid, tr("Нет в списке.", "Not in the list."))
        return
    if data.startswith("u:"):
        mid = data[2:]
        with LOCK:
            title = (STATE.get("watchlist") or {}).get(mid, {}).get("title") or mid
        if remove_watch(mid):
            send_text(cid, tr("Отписался от «%s»", "Unfollowed “%s”") % esc(title))
        else:
            send_text(cid, tr("Уже нет в списке.", "No longer in the list."))
        return
    if data.startswith("f:"):
        mid = data[2:]
        movie = None
        movie = {}
        with LOCK:
            it = as_dict((STATE.get("watchlist") or {}).get(mid))
            if it:
                movie = as_movie(it.get("movie"))
            if not movie.get("id"):
                for c in STATE.get("catalog") or []:
                    c = as_dict(c)
                    m = as_movie(c.get("movie"))
                    if str(m.get("id")) == str(mid):
                        movie = m
                        break
        if not movie.get("id"):
            try:
                movie = slim_movie(tmdb_get("tv/%s" % mid))
            except Exception:
                movie = slim_movie(tmdb_get("movie/%s" % mid))
        search_and_reply(cid, movie_title(movie or {}), movie)
        return


def ingest_catalog_message(text: str) -> None:
    names = parse_catalog_text(text)
    if len(names) < 3:
        return
    with LOCK:
        have = {((x.get("query") or "").lower()) for x in STATE.get("catalog") or []}
        extra = [n for n in names if n.lower() not in have]
        if not extra:
            return
        catalog = list(STATE.get("catalog") or [])
    for name in extra[:20]:
        rows = tmdb_search(name, tv=True)
        movie = slim_movie(rows[0]) if rows else {"title": name, "name": name}
        catalog.append({"query": name, "movie": movie})
        time.sleep(0.1)
    with LOCK:
        STATE["catalog"] = catalog[-60:]
        save_state(STATE)
    log("catalog +%s (total %s)" % (len(extra), len(catalog)))


def on_message(msg: dict) -> None:
    chat = msg.get("chat") or {}
    cid = chat.get("id")
    if not cid:
        return
    bound = chat_id()
    # the group became a supergroup — the id changes, we move along with it
    if msg.get("migrate_to_chat_id") and bound is not None and str(cid) == str(bound):
        bind_chat(msg["migrate_to_chat_id"], chat.get("title") or "")
        return
    if bound is None and chat.get("type") in ("group", "supergroup"):
        bind_chat(cid, chat.get("title") or "")
    if not chat_allowed(chat, msg.get("from")):
        log(tr("чужой чат %s %r (%s) — игнор", "foreign chat %s %r (%s) — ignored") % (cid, (chat.get("title") or "")[:40], chat.get("type")))
        return
    text = (msg.get("text") or msg.get("caption") or "").strip()
    if not text:
        return
    if text.startswith("/"):
        name, arg = parse_bot_command(text)
        if not name:
            return
        if name in ("/start", "/help"):
            cmd_help(cid)
        elif name == "/now":
            cmd_now(cid)
        elif name == "/find":
            if not arg:
                cmd_catalog(cid)
            else:
                search_and_reply(cid, arg)
        elif name in ("/watch", "/list"):
            cmd_watch(cid)
        elif name in ("/wait", "/shelf", "/hold"):
            cmd_wait(cid, arg)
        elif name == "/add":
            cmd_add(cid, arg)
        elif name in ("/unwatch", "/del", "/remove"):
            cmd_unwatch(cid, arg)
        elif name == "/catalog":
            cmd_catalog(cid)
        elif name == "/devices":
            cmd_devices(cid)
        return
    if chat.get("type") in ("group", "supergroup"):
        ingest_catalog_message(text)


def notified_ranks(prev):
    """(episode on TMDB, episode in torrents) already reported; None for an old-style key."""
    if not prev:
        return (0, 0)
    try:
        if prev.startswith("v3|"):
            a, t = prev[3:].split(":")
            return (int(a), int(t))
        if prev.startswith("v2|"):
            # v2|key:air_s:air_e:torrent_s:torrent_e:tier
            p = prev.split(":")[-5:]
            return (episode_rank(p[0], p[1]) if int(p[0]) else 0,
                    episode_rank(p[2], p[3]) if int(p[2]) else 0)
    except (ValueError, IndexError):
        pass
    return None


def check_new_versions() -> None:
    with LOCK:
        items = [(k, v) for k, v in (STATE.get("watchlist") or {}).items() if v.get("manual")]
    cid = chat_id()
    if not cid or not items:
        return
    for key, it in items:
        movie = it.get("movie") or {}
        title = it.get("title") or movie_title(movie)
        if not title:
            continue
        try:
            full = tmdb_details(movie)
            st = item_status(it, full)
            last = full.get("last_episode_to_air") or {}
            nxt = next_unwatched(full, it.get("season"), it.get("episode"))
            next_ep = nxt or {}
            watched_s = int(it.get("season") or 0)
            watched_e = int(it.get("episode") or 0)
            air_s = int(last.get("season_number") or 0)
            air_e = int(last.get("episode_number") or 0)
            if nxt:
                days = days_until_air(nxt.get("air_date"))
                warn_new_season = int(nxt.get("season_number") or 0) > watched_s
                if (
                    days is not None
                    and 0 <= days <= WAIT_WARN_DAYS
                    and (st == "waiting_season" or warn_new_season)
                ):
                    wkey = "w7:%s" % key
                    air = nxt.get("air_date") or ""
                    with LOCK:
                        already = STATE.setdefault("notified", {}).get(wkey)
                    if already != air:
                        with LOCK:
                            STATE["notified"][wkey] = air
                            save_state(STATE)
                        when = format_date(air)
                        label = se_label(nxt.get("season_number"), nxt.get("episode_number"))
                        if days == 0:
                            soon = tr("сегодня", "today")
                        elif days == 1:
                            soon = tr("завтра", "tomorrow")
                        else:
                            soon = tr("через %s дн.", "in %s d.") % days
                        send_text(
                            cid,
                            "«%s»: %s %s — %s" % (esc(title), soon, label, when),
                        )
            releases = jacred_search(
                title,
                year=year_of(full),
                serial=True,
                original=full.get("original_name") or "",
            )
            # The list is sorted by seeders and quality and jumps around from hour to hour,
            # so torrent progress is computed over all of them, not just the first row.
            ranked = []
            for r in releases:
                rse = max_ep(r.get("Title") or "")
                if rse:
                    ranked.append(((rse[0], rse[2]), r))
            top_se = max((x[0] for x in ranked), default=None)
            best = None
            if top_se:
                best = next(r for se_, r in ranked if se_ == top_se)
            elif releases:
                best = releases[0]
            torrent_s = top_se[0] if top_se else 0
            torrent_e = top_se[1] if top_se else 0
            tier_max = 0
            if top_se:
                tier_max = max(quality_tier(r.get("Title") or "") for se_, r in ranked if se_ == top_se)
            reasons = []
            if st == "waiting_season":
                if air_s > watched_s:
                    reasons.append(tr("вышел новый сезон %s", "new season out: %s") % se_label(air_s, air_e))
                if torrent_s > watched_s:
                    reasons.append(tr("в раздачах новый сезон %s", "new season in torrents: %s") % se_label(torrent_s, torrent_e))
            else:
                if watched_s and air_s and (air_s > watched_s or (air_s == watched_s and air_e > watched_e)):
                    reasons.append(tr("на TMDB уже %s", "TMDB already has %s") % se_label(air_s, air_e))
                if watched_s and torrent_s and (torrent_s > watched_s or (torrent_s == watched_s and torrent_e > watched_e)):
                    reasons.append(tr("в раздачах %s", "torrents have %s") % se_label(torrent_s, torrent_e))
            if st != "waiting_season" and best and watched_s and watched_e:
                same = (torrent_s == watched_s and torrent_e >= watched_e)
                seen_tier = max(int(it.get("tier") or 0), quality_tier(it.get("release") or ""))
                if same and tier_max >= 3 and tier_max > seen_tier:
                    reasons.append(QUALITY_REASON)
            if not reasons:
                if next_ep.get("air_date"):
                    with LOCK:
                        STATE["watchlist"][key]["next_air"] = next_ep.get("air_date")
                        save_state(STATE)
                continue
            # jacred results differ from run to run: the best torrent's quality flips
            # 1080p ↔ WEBRip, and TMDB or jacred sometimes do not respond. So we store
            # the furthest episode we have already announced and post only when it
            # has grown; new quality is already monotonic via watchlist[key]["tier"].
            air_r = episode_rank(air_s, air_e) if air_s else 0
            tor_r = episode_rank(torrent_s, torrent_e) if torrent_s else 0
            quality = QUALITY_REASON in reasons
            with LOCK:
                prev = STATE.setdefault("notified", {}).get(key)
                seen = notified_ranks(prev)
                if seen is None:
                    # old key format without episodes: silently remember the current one
                    fresh = not prev
                    seen = (0, 0)
                else:
                    fresh = air_r > seen[0] or tor_r > seen[1] or quality
                STATE["notified"][key] = "v3|%s:%s" % (max(air_r, seen[0]), max(tor_r, seen[1]))
                if fresh and best:
                    STATE["watchlist"][key]["hash"] = ((best.get("MagnetUri") or "")[20:60]).lower()
                    STATE["watchlist"][key]["release"] = best.get("Title") or ""
                    STATE["watchlist"][key]["tier"] = max(int(it.get("tier") or 0), tier_max)
                if STATE["notified"][key] != prev or fresh:
                    save_state(STATE)
            if not fresh:
                continue
            cap = [
                tr("<b>Новое: %s</b>", "<b>New: %s</b>") % esc(title),
                tr("смотрели %s", "watched %s") % (se_label(watched_s, watched_e) or tr("начало", "the beginning")),
                " · ".join(reasons),
            ]
            if best:
                cap.append("<i>%s</i>" % esc((best.get("Title") or "")[:180]))
            season = torrent_s or air_s or watched_s
            episode = torrent_e or air_e or ((watched_e or 0) + 1)
            markup = kb_releases(releases[:4], slim_movie(full), season, episode) if releases else None
            send_card(cid, slim_movie(full), "\n".join(cap), markup)
        except Exception as e:
            log("check %s: %s" % (title, e))
        time.sleep(1.2)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def _auth(self) -> bool:
        got = self.headers.get("X-Santorr-Token") or ""
        q = urllib.parse.urlparse(self.path).query
        qs = urllib.parse.parse_qs(q)
        if not got:
            got = (qs.get("token") or [""])[0]
        return bool(BOT_TOKEN) and hmac.compare_digest(got.encode("utf-8", "replace"), BOT_TOKEN.encode())

    def _ip(self) -> str:
        return (self.headers.get("X-Real-IP") or self.client_address[0] or "")[:64]

    def _cors(self, code=200, body=b"{}", ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "X-Santorr-Token, Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self._cors()

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path.rstrip("/") or "/"
        if path in ("/health", "/santorr-bot/health"):
            self._cors(200, b'{"ok":true}')
            return
        if path == "/ts-allow":
            # nginx auth_request before every request to TorrServer
            ip = (self.headers.get("X-Real-IP") or "")[:64]
            code = 204 if ip_allowed(ip) else 403
            self.send_response(code)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if not self._auth():
            self._cors(403, b'{"error":"forbidden"}')
            return
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        if path.endswith("/api/poll"):
            did = (qs.get("device") or [""])[0][:80]
            name = (qs.get("name") or ["Lampa"])[0][:40]
            ip = self._ip()
            if not device_trusted(did, name, ip):
                # same response as for an empty queue: the plugin will simply poll again
                self._cors(200, b"{}")
                return
            # plugin version, e.g. 1.3.64; plugins before 1.3.64 do not send it
            ver = re.sub(r"[^0-9.]", "", (qs.get("v") or [""])[0])[:16]
            remember_device(did, name, ver)
            remember_device_ip(did, name, ip)
            cmd = pop_command(did) or {}
            self._cors(200, json.dumps(cmd, ensure_ascii=False).encode())
            return
        if path.endswith("/api/watch"):
            # the "Watching" list for the home assistant; not shown to outsiders
            if not ip_allowed(self._ip()):
                self._cors(403, b'{"error":"forbidden"}')
                return
            self._cors(200, json.dumps(watch_summary(), ensure_ascii=False).encode())
            return
        if path.endswith("/api/now"):
            # the plugin does not call this; the response contains device ids, not shown to outsiders
            if not ip_allowed(self._ip()):
                self._cors(403, b'{"error":"forbidden"}')
                return
            with LOCK:
                body = json.dumps(STATE.get("now_by_device") or {}, ensure_ascii=False).encode()
            self._cors(200, body)
            return
        self._cors(404, b'{"error":"no"}')

    def _ts_settings_get(self):
        # From outside, TorrServer's /settings has no password: an outside bot (03.11.2026)
        # wrote "byebye" there with TCP/uTP disabled, and TorrServer kept crashing in a loop.
        # Lampa needs only action=get; writes are done only locally by the script.
        n = int(self.headers.get("Content-Length") or 0)
        if n > 4096:
            self._cors(413, b'{"error":"too big"}')
            return
        raw = self.rfile.read(n) if n else b""
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            payload = None
        if not isinstance(payload, dict) or payload.get("action") != "get":
            ip = (self.headers.get("X-Real-IP") or self.client_address[0] or "")[:64]
            log(tr("ts-settings: отказ %s action=%r", "ts-settings: denied %s action=%r") % (ip, (payload or {}).get("action") if isinstance(payload, dict) else None))
            self._cors(403, b'{"error":"read only"}')
            return
        req = urllib.request.Request(
            TS + "/settings",
            data=b'{"action":"get"}',
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                self._cors(r.status, r.read())
        except urllib.error.HTTPError as e:
            self._cors(e.code, e.read() or b"{}")
        except Exception:
            self._cors(502, b'{"error":"torrserver"}')

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path.rstrip("/") or "/"
        if path == "/ts-settings":
            self._ts_settings_get()
            return
        if not self._auth():
            self._cors(403, b'{"error":"forbidden"}')
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n > 65536:
            self._cors(413, b'{"error":"too big"}')
            return
        raw = self.rfile.read(n) if n > 0 else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            payload = {}
        if path.endswith("/api/now"):
            if not isinstance(payload, dict):
                payload = {}
            ip = self._ip()
            did = str(payload.get("device") or "")[:80]
            name = str(payload.get("name") or "Lampa")[:40]
            if not device_trusted(did, name, ip):
                self._cors(200, b'{"ok":true}')
                return
            payload["device"] = did
            payload["name"] = name
            payload["release"] = str(payload.get("release") or "")[:300]
            payload["title"] = str(payload.get("title") or "")[:300]
            # the IP is taken from the connection: one sent in the body would whitelist anyone
            payload["client_ip"] = "" if ip.startswith("127.") else ip
            try:
                handle_now_report(payload)
            except Exception as e:
                log("now: %s" % e)
            self._cors(200, b'{"ok":true}')
            return
        if path.endswith("/api/open"):
            # home assistant: open a card by title; not allowed for outsiders
            if not ip_allowed(self._ip()):
                self._cors(403, b'{"error":"forbidden"}')
                return
            title = str(payload.get("title") or "") if isinstance(payload, dict) else ""
            try:
                result = open_card(title)
            except Exception as e:
                log("open: %s" % e)
                result = {"ok": False, "error": "tmdb"}
            log("open: %r -> %s" % (title[:60], result.get("title") or result.get("error")))
            self._cors(200, json.dumps(result, ensure_ascii=False).encode())
            return
        self._cors(404, b'{"error":"no"}')


def http_loop() -> None:
    httpd = ThreadingHTTPServer((HTTP_HOST, HTTP_PORT), Handler)
    log("http %s:%s" % (HTTP_HOST, HTTP_PORT))
    httpd.serve_forever()


def checker_loop() -> None:
    time.sleep(20)
    tick = 0
    pruned_at = 0.0
    while True:
        if time.time() - pruned_at > 86400:
            pruned_at = time.time()
            threading.Thread(target=prune_ts_db, daemon=True).start()
        try:
            fallback_now()
        except Exception as e:
            log("fallback: %s" % e)
        if tick % max(1, CHECK_EVERY // 15) == 0:
            try:
                check_new_versions()
            except Exception as e:
                log("checker: %s" % e)
        tick += 1
        time.sleep(15)


def telegram_loop() -> None:
    tg("setMyCommands", {"commands": [
        {"command": "now", "description": tr("Shield / Mac отдельно", "Shield / Mac separately")},
        {"command": "find", "description": tr("поиск и раздачи", "search and torrents")},
        {"command": "add", "description": tr("добавить в /watch", "add to /watch")},
        {"command": "watch", "description": tr("сейчас смотрим", "watching now")},
        {"command": "wait", "description": tr("следим, дальняя дата", "following, far date")},
        {"command": "unwatch", "description": tr("отписаться", "unfollow")},
        {"command": "devices", "description": tr("кто подключён, отозвать доступ", "who is connected, revoke access")},
        {"command": "help", "description": tr("как пользоваться", "how to use")},
    ]})
    log("telegram poll")
    announce_trust()
    while True:
        with LOCK:
            offset = int(STATE.get("offset") or 0)
        try:
            data = http_json(
                API + "/getUpdates",
                {"offset": offset, "timeout": 25, "allowed_updates": ["message", "callback_query"]},
                timeout=35,
            ) or {}
        except Exception as e:
            log("getUpdates: %s" % e)
            time.sleep(4)
            continue
        for upd in data.get("result") or []:
            with LOCK:
                STATE["offset"] = int(upd.get("update_id") or 0) + 1
                save_state(STATE)
            try:
                if upd.get("callback_query"):
                    on_callback(upd["callback_query"])
                elif upd.get("message"):
                    on_message(upd["message"])
            except Exception as e:
                kind = "callback" if upd.get("callback_query") else "message"
                extra = ""
                cb = upd.get("callback_query")
                if isinstance(cb, dict) and cb.get("data"):
                    extra = " data=%s" % cb.get("data")
                log("update %s: %s%s" % (kind, e, extra))


def main() -> None:
    if not BOT_TOKEN:
        log(tr("нет BOT_API_TOKEN — пульт Lampa не подключится", "BOT_API_TOKEN is not set — the Lampa remote will not connect"))
    DATA.mkdir(parents=True, exist_ok=True)
    init_trust()
    threading.Thread(target=http_loop, daemon=True).start()
    threading.Thread(target=checker_loop, daemon=True).start()
    if not TOKEN:
        log(tr("нет TELEGRAM_BOT_TOKEN — http живой, telegram нет", "TELEGRAM_BOT_TOKEN is not set — http is up, telegram is not"))
        while True:
            time.sleep(60)
    telegram_loop()


if __name__ == "__main__":
    main()
