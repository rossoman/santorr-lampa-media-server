#!/usr/bin/env python3
"""Live timings for Jackett indexers and TorrServer add. Run on the server."""
from __future__ import annotations

import base64
import json
import time
import urllib.parse
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed

jackett_cfg = json.load(open("/opt/santorr/data/jackett/Jackett/ServerConfig.json"))
API = jackett_cfg["APIKey"]
JACKETT = "http://127.0.0.1:9117"

env = {}
for line in open("/opt/santorr/.env"):
    line = line.strip()
    if not line or line.startswith("#") or "=" not in line:
        continue
    k, v = line.split("=", 1)
    env[k] = v.strip().strip("\"'")
TS_USER = env.get("TS_USER", "")
TS_PASS = env.get("TS_PASSWORD", "")
TS = "http://127.0.0.1:%s" % env.get("TS_PORT", "8090")

INDEXERS = ["rutor", "noname-clubl", "rutracker-ru", "rutracker", "kinozal"]


def jackett_search(indexer, query, timeout=60):
    q = urllib.parse.urlencode({"apikey": API, "Query": query})
    url = f"{JACKETT}/api/v2.0/indexers/{indexer}/results?{q}"
    t0 = time.perf_counter()
    err = None
    n = 0
    magnets = 0
    links = 0
    trackers = {}
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            data = json.loads(r.read().decode())
        results = data.get("Results") or data.get("results") or []
        n = len(results)
        for el in results:
            if el.get("MagnetUri") or el.get("magnet"):
                magnets += 1
            if el.get("Link"):
                links += 1
            tr = el.get("Tracker") or indexer
            trackers[tr] = trackers.get(tr, 0) + 1
    except Exception as e:
        err = f"{type(e).__name__}: {e}"
    ms = int((time.perf_counter() - t0) * 1000)
    return {
        "indexer": indexer,
        "query": query,
        "ms": ms,
        "n": n,
        "magnets": magnets,
        "links": links,
        "err": err,
        "trackers": trackers,
    }


print("=== configured indexers ===")
try:
    with urllib.request.urlopen(f"{JACKETT}/api/v2.0/indexers?apikey={API}", timeout=30) as r:
        idxs = json.loads(r.read().decode())
    configured = [i for i in idxs if i.get("configured")]
    for i in configured:
        print(
            f"  {i.get('id'):20} type={i.get('type')} site={i.get('site_link')} err={i.get('last_error')}"
        )
except Exception as e:
    print("list error", e)

cold_queries = {
    "rutor": "Брат 1997",
    "noname-clubl": "Левиафан 2014",
    "rutracker-ru": "Бумер 2003",
    "rutracker": "Остров 2006",
    "kinozal": "Легенда 17 2013",
}
print("\n=== COLD per-indexer ===")
for idx, q in cold_queries.items():
    row = jackett_search(idx, q)
    print(
        f"  {idx:16} {row['ms']:6}ms  n={row['n']:3} mag={row['magnets']:3} "
        f"link={row['links']:3} {row['err'] or ''}"
    )

print("\n=== COLD all-indexers ===")
all_q = "Движение вверх 2017"
all_cold = jackett_search("all", all_q)
print(
    f"  all              {all_cold['ms']:6}ms  n={all_cold['n']:3} mag={all_cold['magnets']:3} "
    f"link={all_cold['links']:3} {all_cold['err'] or ''}"
)
print(f"  by tracker: {all_cold['trackers']}")

print("\n=== WARM all-indexers (same query) ===")
all_warm = jackett_search("all", all_q)
print(f"  all              {all_warm['ms']:6}ms  n={all_warm['n']:3}")

print("\n=== PARALLEL fan-out (fresh query) ===")
fan_q = "Экипаж 2016"
t0 = time.perf_counter()
fan_rows = []
with ThreadPoolExecutor(max_workers=5) as ex:
    futs = {ex.submit(jackett_search, idx, fan_q): idx for idx in INDEXERS}
    for fut in as_completed(futs):
        row = fut.result()
        fan_rows.append(row)
        print(f"  done {row['indexer']:16} {row['ms']:6}ms n={row['n']} {row['err'] or ''}")
wall = int((time.perf_counter() - t0) * 1000)


def cutoff(rows, limit_ms):
    got = [r for r in rows if r["ms"] <= limit_ms]
    n = sum(r["n"] for r in got)
    names = [r["indexer"] for r in got]
    return n, names


print(f"  wall={wall}ms  total_results={sum(r['n'] for r in fan_rows)}")
for lim in (2000, 4000, 6000, 8000, 12000):
    n, names = cutoff(fan_rows, lim)
    print(f"  if abort@{lim}ms -> {n} results from {names}")

print("\n=== sample result shape (all Движение вверх) ===")
q = urllib.parse.urlencode({"apikey": API, "Query": all_q})
with urllib.request.urlopen(f"{JACKETT}/api/v2.0/indexers/all/results?{q}", timeout=60) as r:
    data = json.loads(r.read().decode())
results = data.get("Results") or []
c = Counter()
for el in results:
    tr = el.get("Tracker") or "?"
    has_m = bool(el.get("MagnetUri"))
    has_l = bool(el.get("Link"))
    c[(tr, "magnet" if has_m else "no-mag", "link" if has_l else "no-link")] += 1
print("  combos:")
for k, v in sorted(c.items(), key=lambda x: -x[1]):
    print(f"    {k}: {v}")

print("  .torrent download by tracker (first result):")
seen_tr = set()
for el in results:
    tr = el.get("Tracker") or "?"
    if tr in seen_tr or not el.get("Link"):
        continue
    seen_tr.add(tr)
    t0 = time.perf_counter()
    try:
        req = urllib.request.Request(el["Link"], method="GET")
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read()
        print(f"    {tr:16} {int((time.perf_counter()-t0)*1000):5}ms  bytes={len(body)}")
    except Exception as e:
        print(f"    {tr:16} FAIL {int((time.perf_counter()-t0)*1000)}ms {e}")


def ts_req(path, payload=None, timeout=30):
    url = TS + path
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if payload is not None else "GET")
    req.add_header("Content-Type", "application/json")
    if TS_USER and TS_PASS:
        token = base64.b64encode(f"{TS_USER}:{TS_PASS}".encode()).decode()
        req.add_header("Authorization", "Basic " + token)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        return json.loads(raw.decode()) if raw else None


print("  envelope keys", list(data.keys()))
if data.get("Indexers"):
    print("  indexers meta", data["Indexers"][:3])

cand = None
scored = []
for el in results:
    seeds = int(el.get("Seeders") or 0)
    size = int(el.get("Size") or 0)
    link = el.get("MagnetUri") or el.get("Link")
    if not link or seeds < 3:
        continue
    if size < 300 * 1024 * 1024 or size > 3 * 1024**3:
        continue
    scored.append((seeds, el))
scored.sort(key=lambda x: -x[0])
cand = scored[0][1] if scored else None

print("\n=== TorrServer add ===")
if cand:
    print(
        f"  pick: {cand.get('Tracker')} seeds={cand.get('Seeders')} "
        f"size={cand.get('Size')} {cand.get('Title','')[:90]}"
    )
    t0 = time.perf_counter()
    try:
        added = ts_req(
            "/torrents",
            {
                "action": "add",
                "link": cand["MagnetUri"],
                "title": cand.get("Title") or "bench",
                "save_to_db": False,
            },
        )
        add_ms = int((time.perf_counter() - t0) * 1000)
        h = (added or {}).get("hash") or (added or {}).get("Hash")
        print(f"  add returned {add_ms}ms hash={h} keys={list((added or {}).keys())[:12]}")
        for i in range(12):
            time.sleep(1)
            try:
                st = ts_req("/torrents", {"action": "get", "hash": h})
            except Exception as e:
                print(f"  t+{i+1}s error {e}")
                continue
            stat = st or {}
            if i in (0, 4, 11):
                print(f"  t+{i+1}s")
                for k in (
                    "stat",
                    "stat_string",
                    "active_peers",
                    "total_peers",
                    "connected_seeders",
                    "download_speed",
                    "preloaded_bytes",
                    "torrent_size",
                    "hash",
                ):
                    if k in stat:
                        print(f"      {k}={stat[k]}")
        try:
            ts_req("/torrents", {"action": "rem", "hash": h})
            print("  removed bench torrent")
        except Exception as e:
            print("  rem", e)
    except Exception as e:
        print("  add FAIL", int((time.perf_counter() - t0) * 1000), "ms", e)
else:
    print("  no magnet candidate")

print("\nDONE")
