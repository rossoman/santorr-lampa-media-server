#!/usr/bin/env python3
"""Гоняет реальный список фильмов по нашему стеку и по арендованному TorrServer.

Список берётся из фактических торрент-поисков в логах nginx, поэтому токен CUB
не нужен. На каждый фильм берётся верхняя раздача из нашего JacRed и один и тот
же магнит скармливается обоим серверам с холодного старта.

Мерим время до file_stats — именно оно даёт спиннер в Lampa.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.parse
import urllib.request

# SANTORR_BASE=http://<адрес сервера>:8880  SANTORR_HOST=<имя витрины, если ходим по IP>
# RENTED_BASE=http://<арендованный сервер>:8880
if not os.environ.get("SANTORR_BASE") or not os.environ.get("RENTED_BASE"):
    sys.exit("задай SANTORR_BASE и RENTED_BASE (и SANTORR_HOST, если SANTORR_BASE — это IP)")
OURS = {"n": "наш", "b": os.environ["SANTORR_BASE"].rstrip("/"), "h": os.environ.get("SANTORR_HOST") or None}
THEIRS = {"n": "аренда", "b": os.environ["RENTED_BASE"].rstrip("/"), "h": None}

DEADLINE = 40.0

# title, year, is_serial — как их искала Lampa
TITLES = [
    ("Человек-паук: Новый день", "2026", "1"),
    ("Два капитана", "1977", "2"),
    ("Человек-паук: Паутина вселенных", "2023", "1"),
    ("Олдскул", "2025", "2"),
    ("Большая фарма", "2026", "2"),
    ("Джентльмены", "2020", "1"),
    ("Осенние соблазны", "1993", "1"),
    ("Трудно быть богом", "2026", "2"),
    ("Призраки", "2021", "2"),
    ("Источник вечной молодости", "2025", "1"),
    ("Кавказская пленница!", "2014", "1"),
    ("Холод", "2026", "2"),
    ("Мэйдэй", "2026", "1"),
    ("Белый снег", "2021", "0"),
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
        return None, "поиск упал: %s" % str(e)[:40]
    rows = [r for r in ((data or {}).get("Results") or []) if r.get("MagnetUri")]
    if not rows:
        return None, "нет раздач"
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
            return "—" if v is None else "%.1f с" % v

        print("%-34s сид %-5s %-24s | наш %-8s (пиров %-2s) | аренда %-8s (пиров %-2s)" % (
            title[:34], seeds, trackers, f(o_s), o_p, f(t_s), t_p), flush=True)
        rows.append((title, o_s, t_s, o_p, t_p, trackers))

    print()
    print("=" * 72)
    ok_o = [r[1] for r in rows if r[1] is not None]
    ok_t = [r[2] for r in rows if r[2] is not None]
    print("успели за %.0f с:   наш %d/%d   аренда %d/%d" % (
        DEADLINE, len(ok_o), len(rows), len(ok_t), len(rows)))
    if ok_o:
        print("медиана метаданных наш:    %.1f с" % sorted(ok_o)[len(ok_o) // 2])
    if ok_t:
        print("медиана метаданных у аренды: %.1f с" % sorted(ok_t)[len(ok_t) // 2])

    faster_t = [r[0] for r in rows if r[1] is not None and r[2] is not None and r[2] < r[1] - 1]
    faster_o = [r[0] for r in rows if r[1] is not None and r[2] is not None and r[1] < r[2] - 1]
    only_o = [r[0] for r in rows if r[1] is not None and r[2] is None]
    only_t = [r[0] for r in rows if r[2] is not None and r[1] is None]
    print()
    print("где аренда быстрее больше чем на секунду:", ", ".join(faster_t) or "нигде")
    print("где мы быстрее больше чем на секунду:    ", ", ".join(faster_o) or "нигде")
    print("открылось только у нас:                  ", ", ".join(only_o) or "—")
    print("открылось только у аренды:               ", ", ".join(only_t) or "—")


if __name__ == "__main__":
    sys.exit(main())
