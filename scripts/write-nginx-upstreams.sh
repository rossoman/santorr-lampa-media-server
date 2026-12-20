#!/usr/bin/env bash
set -euo pipefail

SNIPPET="${1:-/etc/nginx/snippets/santorr-upstreams.conf}"
TS_PORT="${TS_PORT:-8090}"
JACRED_PORT="${JACRED_PORT:-9118}"
TMDB_PORT="${TMDB_PORT:-8888}"
BOT_HTTP_PORT="${BOT_HTTP_PORT:-8091}"
JACKETT_PORT="${JACKETT_PORT:-9117}"

mkdir -p "$(dirname "$SNIPPET")"
cat >"$SNIPPET" <<EOF
upstream santorr_ts { server 127.0.0.1:${TS_PORT}; }
upstream santorr_jacred { server 127.0.0.1:${JACRED_PORT}; }
upstream santorr_tmdb { server 127.0.0.1:${TMDB_PORT}; }
upstream santorr_bot { server 127.0.0.1:${BOT_HTTP_PORT}; }
upstream santorr_jackett { server 127.0.0.1:${JACKETT_PORT}; }
EOF
