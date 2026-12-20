#!/usr/bin/env bash
# Jackett re-logs in to the private trackers, the cookies are copied into JacRed.
# Search in Lampa stays on FileDB — Jackett only keeps the sessions alive.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ -f .env ]]; then
    set -a
    # shellcheck disable=SC1091
    source .env
    set +a
fi

cfg='data/jackett/Jackett/ServerConfig.json'
if [[ ! -f "$cfg" ]]; then
    echo "no $cfg — Jackett has not been started yet" >&2
    exit 0
fi

API="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("APIKey",""))' "$cfg")"
if [[ -z "$API" ]]; then
    echo "empty Jackett API key" >&2
    exit 1
fi

port="${JACKETT_PORT:-9117}"
indexers=(rutracker kinozal noname-clubl lostfilm)

cookies_sig() {
    python3 scripts/render-jacred-init.py >/dev/null
    python3 - <<'PY'
from pathlib import Path
p = Path("data/jacred/config/init.yaml")
text = p.read_text(encoding="utf-8") if p.is_file() else ""
keys = ("cookie:",)
sig = []
for line in text.splitlines():
    if "cookie:" in line:
        sig.append(line.strip())
print("\n".join(sig))
PY
}

before="$(cookies_sig)"

for id in "${indexers[@]}"; do
    url="http://127.0.0.1:${port}/api/v2.0/indexers/${id}/results?apikey=${API}&Query=linux&Limit=1"
    if curl -fsS --max-time 180 "$url" >/dev/null; then
        echo "$id ok"
    else
        echo "$id fail" >&2
    fi
done

after="$(cookies_sig)"
if chown 1000:1000 data/jacred/config/init.yaml 2>/dev/null; then
    chmod 640 data/jacred/config/init.yaml
else
    chmod 644 data/jacred/config/init.yaml
fi

if [[ "$before" == "$after" ]]; then
    echo "JacRed cookies unchanged"
    exit 0
fi

docker restart santorr-jacred >/dev/null
echo "cookies updated, JacRed restarted"
