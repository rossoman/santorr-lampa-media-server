#!/usr/bin/env python3
"""Runs a list of films through our stack and a rented TorrServer.

The list is the big releases of 2026 (Russian titles, the way Lampa searches
them). For each film the top torrent from our JacRed is taken and the same
magnet is fed to both servers from a cold start.

We measure the time until file_stats appears: that is what the spinner in
Lampa waits for.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.parse
import urllib.request

# SANTORR_BASE=http://<server address>:8880  SANTORR_HOST=<public front name, if we connect by IP>
# RENTED_BASE=http://<rented server>:8880
if not os.environ.get("SANTORR_BASE") or not os.environ.get("RENTED_BASE"):
    sys.exit("set SANTORR_BASE and RENTED_BASE (and SANTORR_HOST if SANTORR_BASE is an IP)")
OURS = {"n": "ours", "b": os.environ["SANTORR_BASE"].rstrip("/"), "h": os.environ.get("SANTORR_HOST") or None}
THEIRS = {"n": "rented", "b": os.environ["RENTED_BASE"].rstrip("/"), "h": None}

DEADLINE = 40.0

# title, year, is_serial ("1" film, "2" series) — the way Lampa sends them
TITLES = [
    ("Мстители: Судный день", "2026", "1"),
    ("Человек-паук: Новый день", "2026", "1"),
    ("Одиссея", "2026", "1"),
    ("Дюна: Часть третья", "2026", "1"),
    ("Супер Марио: Галактическое кино", "2026", "1"),
    ("История игрушек 5", "2026", "1"),
    ("Мандалорец и Грогу", "2026", "1"),
    ("Проект «Аве Мария»", "2026", "1"),
    ("Майкл", "2026", "1"),
    ("Супергёрл", "2026", "1"),
    ("Дьявол носит Prada 2", "2026", "1"),
    ("Миньоны 3", "2026", "1"),
    ("Голодные игры: Рассвет жатвы", "2026", "1"),
    ("Мортал Комбат 2", "2026", "1"),
]


def post(srv, path, payload=None, timeout=30, raw=False):
    body = json.dumps(payload).encode() if payload is not None else None
    r = urllib.request.Request(srv["b"] + path, data=body, method="POST" if body else "GET")
    if body:
        r.add_header("Content-Type", "application/json")
    if srv["h"]:
        r.add_header("Host", srv["h"])
    with urllib.request.urlopen(r, timeout=timeout) as resp:
        d = resp.read()
    return d if raw else (json.loads(d) if d else None)


def top_release(title, year, is_serial):
    q = urllib.parse.urlencode({
        "apikey": "", "Query": title, "title": title,
        "title_original": title, "year": year, "is_serial": is_serial,
    })
    try:
        data = post(OURS, "/j/api/v2.0/indexers/all/results?" + q, timeout=40)
    except Exception as e:
        return None, "search failed: %s" % str(e)[:40]
    rows = [r for r in ((data or {}).get("Results") or []) if r.get("MagnetUri")]
    if not rows:
        return None, "no torrents"
    rows.sort(key=lambda r: -(r.get("Seeders") or 0))
    return rows[0], None


def metadata_secs(srv, magnet, h, title):
    try:
        post(srv, "/torrents", {"action": "rem", "hash": h}, timeout=15, raw=True)
    except Exception:
        pass
    time.sleep(0.5)
    t0 = time.perf_counter()
    peak = 0
    try:
        post(srv, "/torrents", {
            "action": "add", "link": magnet,
            "title": "[BENCH] " + title[:50],
            "save_to_db": False, "category": "movie",
        }, timeout=30)
    except Exception as e:
        return None, 0, str(e)[:40]
    while time.perf_counter() - t0 < DEADLINE:
        try:
            j = post(srv, "/torrents", {"action": "get", "hash": h}, timeout=15) or {}
        except Exception:
            time.sleep(1)
            continue
        peak = max(peak, j.get("active_peers") or 0)
        if j.get("file_stats"):
            secs = time.perf_counter() - t0
            cleanup(srv, h)
            return secs, peak, None
        time.sleep(1)
    cleanup(srv, h)
    return None, peak, None


def cleanup(srv, h):
    try:
        post(srv, "/torrents", {"action": "rem", "hash": h}, timeout=15, raw=True)
    except Exception:
        pass


def main():
    rows = []
    for title, year, is_serial in TITLES:
        rel, err = top_release(title, year, is_serial)
        if err:
            print("%-34s %s" % (title[:34], err), flush=True)
            rows.append((title, None, None, None, None, err))
            continue
        mag = rel["MagnetUri"]
        h = mag.split("btih:")[1][:40].lower()
        seeds = rel.get("Seeders")
        trackers = (rel.get("Tracker") or "")[:24]

        o_s, o_p, o_e = metadata_secs(OURS, mag, h, title)
        t_s, t_p, t_e = metadata_secs(THEIRS, mag, h, title)

        def f(v):
            return "—" if v is None else "%.1f s" % v

        print("%-34s seeds %-5s %-24s | ours %-8s (peers %-2s) | rented %-8s (peers %-2s)" % (
            title[:34], seeds, trackers, f(o_s), o_p, f(t_s), t_p), flush=True)
        rows.append((title, o_s, t_s, o_p, t_p, trackers))

    print()
    print("=" * 72)
    ok_o = [r[1] for r in rows if r[1] is not None]
    ok_t = [r[2] for r in rows if r[2] is not None]
    print("done within %.0f s:   ours %d/%d   rented %d/%d" % (
        DEADLINE, len(ok_o), len(rows), len(ok_t), len(rows)))
    if ok_o:
        print("metadata median, ours:   %.1f s" % sorted(ok_o)[len(ok_o) // 2])
    if ok_t:
        print("metadata median, rented: %.1f s" % sorted(ok_t)[len(ok_t) // 2])

    faster_t = [r[0] for r in rows if r[1] is not None and r[2] is not None and r[2] < r[1] - 1]
    faster_o = [r[0] for r in rows if r[1] is not None and r[2] is not None and r[1] < r[2] - 1]
    only_o = [r[0] for r in rows if r[1] is not None and r[2] is None]
    only_t = [r[0] for r in rows if r[2] is not None and r[1] is None]
    print()
    print("where rented is more than a second faster:", ", ".join(faster_t) or "nowhere")
    print("where ours is more than a second faster:  ", ", ".join(faster_o) or "nowhere")
    print("opened only on ours:                      ", ", ".join(only_o) or "—")
    print("opened only on rented:                    ", ", ".join(only_t) or "—")


if __name__ == "__main__":
    sys.exit(main())
