#!/usr/bin/env bash
# Render contrib/nginx-santorr.conf → sites-available (WAN_IP, public front name from .env).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
DEST="${1:-/etc/nginx/sites-available/santorr.conf}"

if [[ ! -f .env ]]; then
    echo "no .env" >&2
    exit 1
fi

set -a
# shellcheck disable=SC1091
source .env
set +a

WAN_IP="${WAN_IP:?set WAN_IP in .env}"
PUBLIC_HOST="${PUBLIC_HOST:?set PUBLIC_HOST in .env}"
PUBLIC_NAME="${PUBLIC_HOST%%:*}"

PROXY_IP="${SANTORR_PROXY_IP:-}"
if [[ -n "$PROXY_IP" && ! "$PROXY_IP" =~ ^[0-9a-fA-F.:]+$ ]]; then
    echo "SANTORR_PROXY_IP must be an IP address: $PROXY_IP" >&2
    exit 1
fi
if [[ -n "$PROXY_IP" ]]; then
    proxy_rule=(-e "s/#PROXY# //" -e "s/__PROXY_IP__/${PROXY_IP}/g")
else
    proxy_rule=(-e "/#PROXY# /d")
fi

HTTPS_HOST="${HTTPS_REDIRECT_HOST:-}"
if [[ -n "$HTTPS_HOST" && ! "$HTTPS_HOST" =~ ^[A-Za-z0-9.-]+$ ]]; then
    echo "HTTPS_REDIRECT_HOST must be a host name: $HTTPS_HOST" >&2
    exit 1
fi
if [[ -n "$HTTPS_HOST" ]]; then
    https_rule=(-e "s/#HTTPS# //" -e "s/__HTTPS_HOST__/${HTTPS_HOST}/g")
else
    https_rule=(-e "/#HTTPS# /d")
fi

deny_rules=""
for ip in ${DENY_IPS:-}; do
    if [[ ! "$ip" =~ ^[0-9a-fA-F.:/]+$ ]]; then
        echo "DENY_IPS: does not look like an address: $ip" >&2
        exit 1
    fi
    deny_rules+="deny ${ip}; "
done
if [[ -n "$deny_rules" ]]; then
    deny_rule=(-e "s/#DENY# //" -e "s|__DENY_RULES__|${deny_rules% }|")
else
    deny_rule=(-e "/#DENY# /d")
fi

JACKETT_KEY="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("APIKey") or "")' \
    data/jackett/Jackett/ServerConfig.json 2>/dev/null || true)"
if [[ -n "$JACKETT_KEY" && ! "$JACKETT_KEY" =~ ^[A-Za-z0-9]+$ ]]; then
    echo "odd Jackett APIKey, not enabling /j18" >&2
    JACKETT_KEY=""
fi
if [[ -n "$JACKETT_KEY" ]]; then
    adult_rule=(-e "s/#ADULT# //" -e "s/__JACKETT_KEY__/${JACKETT_KEY}/g")
else
    adult_rule=(-e "/#ADULT# /d")
fi

sed \
    -e "s/__WAN_IP__/${WAN_IP}/g" \
    -e "s/__PUBLIC_NAME__/${PUBLIC_NAME}/g" \
    "${proxy_rule[@]}" \
    "${https_rule[@]}" \
    "${deny_rule[@]}" \
    "${adult_rule[@]}" \
    "$ROOT/contrib/nginx-santorr.conf" >"$DEST"

echo "nginx: ${WAN_IP}:8880 server_name ${PUBLIC_NAME} ${WAN_IP} -> ${DEST}${PROXY_IP:+, client address from proxy ${PROXY_IP}}"
