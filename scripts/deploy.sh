#!/usr/bin/env bash
# One-command deploy.
#
# On your own machine (DEPLOY_SSH is set in .env or the environment):
#   pushes main, then runs this same script on the server over SSH.
# On the server (no DEPLOY_SSH): pulls the code and restarts only what changed.
#
#   ./scripts/deploy.sh           deploy
#   ./scripts/deploy.sh --all     on the server: redo every step even if nothing changed
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

# Read single variables from .env without sourcing it: on a laptop .env may hold only DEPLOY_*.
env_get() {
    [[ -f .env ]] || return 0
    sed -n "s/^$1=//p" .env | tail -1 | sed -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'$/\1/"
}

DEPLOY_SSH="${DEPLOY_SSH:-$(env_get DEPLOY_SSH)}"
DEPLOY_DIR="${DEPLOY_DIR:-$(env_get DEPLOY_DIR)}"
DEPLOY_DIR="${DEPLOY_DIR:-/opt/santorr}"

# ---------------------------------------------------------------- local side
if [[ -n "$DEPLOY_SSH" ]]; then
    if [[ -n "$(git status --porcelain)" ]]; then
        echo "uncommitted changes — commit or stash them first:" >&2
        git status --short >&2
        exit 1
    fi
    branch="$(git rev-parse --abbrev-ref HEAD)"
    if [[ "$branch" != "main" ]]; then
        echo "on branch $branch, deploy goes from main" >&2
        exit 1
    fi
    echo "==> push main"
    git push origin main
    echo "==> deploy on ${DEPLOY_SSH##* }"
    # shellcheck disable=SC2086,SC2029
    exec ssh $DEPLOY_SSH "cd '$DEPLOY_DIR' && from=\$(git rev-parse HEAD) && git pull -q --ff-only && DEPLOY_SSH= DEPLOY_FROM=\$from ./scripts/deploy.sh $*"
fi

# --------------------------------------------------------------- server side
if [[ "$(id -u)" -ne 0 ]]; then
    echo "run as root on the server (or set DEPLOY_SSH in .env on your machine)" >&2
    exit 1
fi
if [[ ! -f .env ]]; then
    echo "no .env — first install goes through ./scripts/up.sh, see README" >&2
    exit 1
fi

ALL=0
[[ "${1:-}" == "--all" ]] && ALL=1

# Pull first, then re-run: the pull may have replaced this very file.
if [[ -z "${DEPLOY_FROM:-}" ]]; then
    from="$(git rev-parse HEAD)"
    echo "==> git pull"
    git pull --ff-only
    DEPLOY_FROM="$from" DEPLOY_SSH="" exec "$0" "$@"
fi
before="$DEPLOY_FROM"
after="$(git rev-parse HEAD)"
chmod +x scripts/*.sh

changed="$(git diff --name-only "$before" "$after")"
if [[ -z "$changed" && "$ALL" -eq 0 ]]; then
    echo "already up to date: $(git log --oneline -1)"
    exit 0
fi

touched() {
    [[ "$ALL" -eq 1 ]] && return 0
    grep -qE "$1" <<<"$changed"
}

set -a
# shellcheck disable=SC1091
source .env
set +a

did=()

if touched '^(tmdb/tmdb\.js\.template|scripts/render-tmdb-js\.py)$'; then
    echo "==> plugin"
    python3 scripts/render-tmdb-js.py
    chmod 644 tmdb/html/tmdb.js
    did+=("plugin")
fi

if touched '^docker-compose\.yml$'; then
    echo "==> docker compose up (services whose definition changed are recreated)"
    docker compose up -d --build
    did+=("compose")
elif touched '^bot/'; then
    echo "==> bot"
    docker compose up -d --build --no-deps bot
    did+=("bot")
fi

if touched '^tmdb/nginx\.conf$'; then
    echo "==> TMDB proxy"
    docker compose restart tmdb
    did+=("tmdb proxy")
fi

SITE=/etc/nginx/sites-available/santorr.conf
if touched '^(contrib/nginx-santorr\.conf|scripts/(render-public-nginx|write-nginx-upstreams)\.sh)$' \
    && [[ -e /etc/nginx/sites-enabled/santorr.conf ]]; then
    echo "==> nginx"
    cp -a "$SITE" "${SITE}.prev"
    ./scripts/write-nginx-upstreams.sh
    ./scripts/render-public-nginx.sh "$SITE" >/dev/null
    if ! nginx -t; then
        cp -a "${SITE}.prev" "$SITE"
        echo "nginx -t failed — previous config restored, nginx not reloaded" >&2
        exit 1
    fi
    systemctl reload nginx
    did+=("nginx")
fi

if touched '^contrib/cron\.d-santorr-jacred$'; then
    echo "==> cron"
    ./scripts/install-cron.sh
    did+=("cron")
fi

# Things a deploy does not redo on its own: they restart JacRed or TorrServer.
if touched '^(jacred/|scripts/(render-jacred-init\.py|apply-torrserver-settings\.sh|configure-jackett\.sh|up\.sh)$)'; then
    echo "note: JacRed/TorrServer/Jackett setup changed — run ./scripts/up.sh when nobody is watching"
fi

echo "==> check"
ok=1
check() {
    local name="$1" url="$2" code
    code="$(curl -s -o /dev/null -m 10 -w '%{http_code}' "$url" || true)"
    if [[ "$code" == "200" ]]; then
        echo "  ok   $name"
    else
        echo "  FAIL $name ($code)"
        ok=0
    fi
}
sleep 3
check "plugin tmdb.js" "http://127.0.0.1:${TMDB_PORT:-8888}/tmdb.js"
check "TorrServer"     "http://127.0.0.1:${TS_PORT:-8090}/echo"
check "JacRed"         "http://127.0.0.1:${JACRED_PORT:-9118}/health"
if [[ "$(docker inspect -f '{{.State.Running}}' santorr-bot 2>/dev/null)" == "true" ]]; then
    echo "  ok   bot container"
else
    echo "  FAIL bot container"
    ok=0
fi

echo "deployed $(git log --oneline -1) — ${did[*]:-code only}"
[[ "$ok" -eq 1 ]]
