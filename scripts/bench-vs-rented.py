#!/usr/bin/env python3
"""Identical benchmark of our stack and a rented TorrServer: search, metadata, stream.

Run it from a client (Mac) so the numbers include the same network Lampa uses.
The same magnet is used for both, and the torrent is removed from both servers before
the measurement so that neither has a warm cache.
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
OURS = {"name": "ours", "base": os.environ["SANTORR_BASE"].rstrip("/"), "host": os.environ.get("SANTORR_HOST") or None}
THEIRS = {"name": "rented", "base": os.environ["RENTED_BASE"].rstrip("/"), "host": None}

QUERY = "Одиссея"
YEAR = "2026"
METADATA_DEADLINE = 120
STREAM_BYTES = 40 * 1024 * 1024


def req(srv, path, data=None, timeout=30, raw=False, headers=None):
    url = srv["base"] + path
    body = json.dumps(data).encode() if data is not None else None
    r = urllib.request.Request(url, data=body, method="POST" if body else "GET")
    if body:
        r.add_header("Content-Type", "application/json")
    if srv["host"]:
        r.add_header("Host", srv["host"])
    for k, v in (headers or {}).items():
        r.add_header(k, v)
    with urllib.request.urlopen(r, timeout=timeout) as resp:
        payload = resp.read()
    return payload if raw else (json.loads(payload) if payload else None)


def search(srv):
    q = urllib.parse.urlencode({
        "apikey": "", "Query": QUERY, "title": QUERY,
        "title_original": QUERY, "year": YEAR, "is_serial": "0",
    })
    t0 = time.perf_counter()
    try:
        data = req(srv, "/j/api/v2.0/indexers/all/results?" + q, timeout=40)
    except Exception as e:
        return None, None, "%s: %s" % (type(e).__name__, str(e)[:60])
    ms = (time.perf_counter() - t0) * 1000
    rows = (data or {}).get("Results") or []
    return ms, rows, None


def ts_get(srv, h):
    return req(srv, "/torrents", {"action": "get", "hash": h}, timeout=20)


def metadata_time(srv, magnet, h, title):
    # cold start: remove the torrent if it is already in the database
    try:
        req(srv, "/torrents", {"action": "rem", "hash": h}, timeout=15, raw=True)
    except Exception:
        pass
    time.sleep(1)

    t0 = time.perf_counter()
    try:
        req(srv, "/torrents", {
            "action": "add", "link": magnet,
            "title": "[BENCH] " + title[:60],
            "save_to_db": True, "category": "movie",
        }, timeout=30)
    except Exception as e:
        return None, "add failed: %s" % str(e)[:60]

    peers_seen = 0
    while time.perf_counter() - t0 < METADATA_DEADLINE:
        try:
            j = ts_get(srv, h) or {}
        except Exception:
            time.sleep(1)
            continue
        peers_seen = max(peers_seen, j.get("active_peers") or 0)
        if j.get("file_stats"):
            return (time.perf_counter() - t0, peers_seen), None
        time.sleep(1)
    return None, "no metadata within %ds" % METADATA_DEADLINE


def stream_speed(srv, h, path):
    name = path.split("/")[-1]
    url = "/stream/%s?link=%s&index=1&play" % (urllib.parse.quote(name), h)
    t0 = time.perf_counter()
    got = 0
    try:
        full = srv["base"] + url
        r = urllib.request.Request(full)
        if srv["host"]:
            r.add_header("Host", srv["host"])
        r.add_header("Range", "bytes=0-%d" % (STREAM_BYTES - 1))
        with urllib.request.urlopen(r, timeout=90) as resp:
            while got < STREAM_BYTES:
                chunk = resp.read(1 << 16)
                if not chunk:
                    break
                got += len(chunk)
    except Exception as e:
        if got == 0:
            return None, "%s: %s" % (type(e).__name__, str(e)[:50])
    dt = time.perf_counter() - t0
    return (got / dt / 1024 / 1024, got / 1024 / 1024, dt), None


def cleanup(srv, h):
    try:
        req(srv, "/torrents", {"action": "rem", "hash": h}, timeout=15, raw=True)
    except Exception:
        pass


def settings(srv):
    try:
        s = req(srv, "/settings", {"action": "get"}, timeout=20) or {}
        return {
            "cache_gib": round(s.get("CacheSize", 0) / 1024 ** 3, 2),
            "preload": s.get("PreloadCache"),
            "readahead": s.get("ReaderReadAHead"),
            "conns": s.get("ConnectionsLimit"),
        }
    except Exception as e:
        return {"err": str(e)[:40]}


def main():
    # the same magnet for both — taken from our JacRed
    ms, rows, err = search(OURS)
    if err or not rows:
        print("could not get a magnet from our JacRed:", err)
        return
    top = rows[0]
    magnet = top.get("MagnetUri")
    h = magnet.split("btih:")[1][:40].lower()
    print("torrent for the benchmark:", (top.get("Title") or "")[:60])
    print("hash:", h, "| size: %.2f GB | seeders per tracker: %s" % (
        (top.get("Size") or 0) / 1024 ** 3, top.get("Seeders")))
    print()

    results = {}
    for srv in (OURS, THEIRS):
        n = srv["name"]
        print("=" * 46, n)
        print("settings:", settings(srv))

        ms, rows, err = search(srv)
        if err:
            print("search: ERROR", err)
            results[n] = {"search": None}
        else:
            print("search: %.0f ms, %d results" % (ms, len(rows)))
            results[n] = {"search": ms, "found": len(rows)}

        md, err = metadata_time(srv, magnet, h, top.get("Title") or "bench")
        if err:
            print("metadata: ERROR —", err)
            results[n]["meta"] = None
        else:
            secs, peers = md
            print("metadata: %.1f s (peak peers: %d)" % (secs, peers))
            results[n]["meta"] = secs

        try:
            j = ts_get(srv, h) or {}
            fpath = (j.get("file_stats") or [{}])[0].get("path") or ""
        except Exception:
            fpath = ""
        if fpath:
            sp, err = stream_speed(srv, h, fpath)
            if err:
                print("stream: ERROR", err)
                results[n]["speed"] = None
            else:
                mbs, got, dt = sp
                print("stream: %.2f MB/s (%.0f MB in %.1f s)" % (mbs, got, dt))
                results[n]["speed"] = mbs
        else:
            results[n]["speed"] = None

        cleanup(srv, h)
        print()

    print("=" * 60)
    print("%-22s %-14s %-14s" % ("", "ours", "rented"))
    o, t = results.get("ours", {}), results.get("rented", {})

    def fmt(v, unit, digits=1):
        return "—" if v is None else ("%.*f %s" % (digits, v, unit))

    print("%-22s %-14s %-14s" % ("search", fmt(o.get("search"), "ms", 0), fmt(t.get("search"), "ms", 0)))
    print("%-22s %-14s %-14s" % ("metadata", fmt(o.get("meta"), "s"), fmt(t.get("meta"), "s")))
    print("%-22s %-14s %-14s" % ("stream", fmt(o.get("speed"), "MB/s", 2), fmt(t.get("speed"), "MB/s", 2)))


if __name__ == "__main__":
    main()
