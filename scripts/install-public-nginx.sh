#!/usr/bin/env bash
# Hook the public front :8880 into the host's nginx (sites-available + sites-enabled).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ ! -f .env ]]; then
    echo "no .env" >&2
    exit 1
fi

set -a
# shellcheck disable=SC1091
source .env
set +a

if [[ "$(id -u)" -ne 0 ]]; then
    echo "root required" >&2
    exit 1
fi

SITE_DST=/etc/nginx/sites-available/santorr.conf
SITE_LINK=/etc/nginx/sites-enabled/santorr.conf

./scripts/write-nginx-upstreams.sh
chmod +x "$ROOT/scripts/render-public-nginx.sh"
"$ROOT/scripts/render-public-nginx.sh" "$SITE_DST"
ln -sfn "$SITE_DST" "$SITE_LINK"

nginx -t
systemctl reload nginx
echo "nginx: :8880 + Host ${PUBLIC_HOST%%:*} / ${WAN_IP} -> santorr"
