#!/usr/bin/env bash
# Fresh tracker pages into FileDB. sync.jacred.stream does not serve fbd on this JacRed.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT" 2>/dev/null || true

if [[ -f "$ROOT/docker-compose.yml" && -f "$ROOT/.env" ]]; then
    set -a
    # shellcheck disable=SC1091
    source "$ROOT/.env"
    set +a
fi

JACRED="${JACRED_URL:-http://127.0.0.1:${JACRED_PORT:-9118}}"
DATA_DIR="${ROOT}/data/jacred"
if [[ -d "$DATA_DIR" ]]; then
    LOCK="${DATA_DIR}/.refresh.lock"
    LOG="${JACRED_REFRESH_LOG:-${DATA_DIR}/refresh.log}"
else
    LOCK="/tmp/santorr-jacred-refresh.lock"
    LOG="${JACRED_REFRESH_LOG:-${HOME}/santorr-jacred-refresh.log}"
fi
mkdir -p "$(dirname "$LOG")" "$(dirname "$LOCK")"

exec 9>"$LOCK"
if ! flock -n 9; then
    echo "$(date '+%F %T') already running" >>"$LOG"
    exit 0
fi

if [[ -f "$LOG" ]]; then
    size="$(wc -c <"$LOG" | tr -d ' ')"
    if [[ "${size:-0}" -gt 1048576 ]]; then
        tail -n 300 "$LOG" >"${LOG}.tmp" && mv "${LOG}.tmp" "$LOG"
    fi
fi

log() { echo "$(date '+%F %T') $*"; echo "$(date '+%F %T') $*" >>"$LOG"; }

parse() {
    local path="$1"
    local timeout="${2:-180}"
    local out rc=0
    out="$(curl -fsS --max-time "$timeout" "${JACRED}${path}" 2>&1)" || rc=$?
    local brief
    brief="$(printf '%s' "$out" | tr '\n' ' ' | cut -c1-160)"
    if [[ "$rc" -eq 0 ]]; then
        log "ok $path $brief"
    else
        log "fail $path rc=$rc $brief"
    fi
}

if ! curl -fsS --max-time 8 "${JACRED}/health" >/dev/null; then
    log "jacred down"
    exit 1
fi

FAST_TIMEOUT="${JACRED_PARSE_TIMEOUT:-240}"
MEGA_TIMEOUT="${JACRED_MEGAPEER_TIMEOUT:-600}"

pids=()
run() { parse "$1" "$2" & pids+=("$!"); }

# Fast trackers — in parallel.
run /cron/rutor/parse "$FAST_TIMEOUT"
run /cron/torrentby/parse "$FAST_TIMEOUT"
run /cron/bitru/parse "$FAST_TIMEOUT"
run /cron/kinozal/parse "$FAST_TIMEOUT"
run /cron/nnmclub/parse "$FAST_TIMEOUT"
run /cron/lostfilm/parse "$FAST_TIMEOUT"
run /cron/rutracker/parse "$FAST_TIMEOUT"

for pid in "${pids[@]}"; do
    wait "$pid" || true
done

# Megapeer (megapeer.vip) takes 7–10 min to parse — separately, with a long timeout.
parse /cron/megapeer/parse "$MEGA_TIMEOUT"

log "lastupdatedb $(curl -fsS --max-time 8 "${JACRED}/lastupdatedb" || true)"
