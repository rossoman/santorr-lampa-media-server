#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ ! -f .env ]]; then
    echo "no .env — copy .env.example and fill in TMDB_API_KEY" >&2
    exit 1
fi

set -a
# shellcheck disable=SC1091
source .env
set +a

if [[ -z "${TMDB_API_KEY:-}" ]]; then
    echo "set TMDB_API_KEY in .env" >&2
    exit 1
fi

PUBLIC_HOST="${PUBLIC_HOST:?set PUBLIC_HOST in .env, e.g. media.example.com:8880}"
export PUBLIC_HOST
TMDB_PUBLIC_HOST="$PUBLIC_HOST"
export TMDB_PUBLIC_HOST

mkdir -p data/torrserver/config data/torrserver/log data/torrserver/torrents data/jackett data/jacred/config data/jacred/data data/bot tmdb/html

if ! grep -q '^BOT_API_TOKEN=.\+' .env 2>/dev/null; then
    tok="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
    python3 -c '
from pathlib import Path
p = Path(".env")
tok = """'"$tok"'"""
lines = p.read_text().splitlines()
out, seen = [], False
for line in lines:
    if line.startswith("BOT_API_TOKEN="):
        out.append("BOT_API_TOKEN=" + tok)
        seen = True
    else:
        out.append(line)
if not seen:
    out.append("BOT_API_TOKEN=" + tok)
p.write_text("\n".join(out) + "\n")
'
    set -a
    # shellcheck disable=SC1091
    source .env
    set +a
    echo "generated BOT_API_TOKEN"
fi

umask 077
printf '{}' > data/torrserver/config/accs.db
python3 scripts/render-tmdb-js.py
python3 scripts/render-jacred-init.py
chmod 644 tmdb/html/tmdb.js
chown -R 1000:1000 data/jacred
chmod 755 data/jacred data/jacred/config data/jacred/data || true
chmod 640 data/jacred/config/init.yaml || true
./scripts/bootstrap-jacred-db.sh

docker compose up -d

echo "waiting for TorrServer on 127.0.0.1:${TS_PORT:-8090}"
for _ in $(seq 1 60); do
    if curl -fsS "http://127.0.0.1:${TS_PORT:-8090}/echo" >/dev/null 2>&1; then
        break
    fi
    sleep 2
done

echo "waiting for JacRed on 127.0.0.1:${JACRED_PORT:-9118}"
for _ in $(seq 1 180); do
    if curl -fsS "http://127.0.0.1:${JACRED_PORT:-9118}/health" >/dev/null 2>&1; then
        break
    fi
    sleep 2
done

echo "waiting for Jackett on 127.0.0.1:${JACKETT_PORT:-9117}"
for _ in $(seq 1 60); do
    if curl -fsS "http://127.0.0.1:${JACKETT_PORT:-9117}/" >/dev/null 2>&1; then
        break
    fi
    sleep 2
done
./scripts/configure-jackett.sh

python3 scripts/render-jacred-init.py
python3 scripts/render-tmdb-js.py
chmod 644 tmdb/html/tmdb.js
chown -R 1000:1000 data/jacred
chmod 755 data/jacred data/jacred/config data/jacred/data || true
chmod 640 data/jacred/config/init.yaml || true
./scripts/apply-torrserver-settings.sh
./scripts/install-cron.sh
if [[ "$(id -u)" -eq 0 ]]; then
    ./scripts/write-nginx-upstreams.sh
    if [[ -f /etc/nginx/sites-enabled/santorr.conf ]]; then
        ./scripts/render-public-nginx.sh
        nginx -t
        systemctl reload nginx
    fi
fi

cat <<EOF

santorr is up without Tailscale:

  plugin     http://${PUBLIC_HOST}/tmdb.js
  JacRed     http://${PUBLIC_HOST}/j
  TorrServer http://${PUBLIC_HOST}

from the public IP ${WAN_IP:-?} only :8880 + Host ${PUBLIC_HOST%%:*} or ${WAN_IP:-?}.
BT peer port ${BT_PORT:-6881} on WAN is expected.

Mac / Lampa: player IINA, plugin http://${PUBLIC_HOST}/tmdb.js
EOF
