#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

set -a
# shellcheck disable=SC1091
source .env
set +a

if [[ -z "${TMDB_PUBLIC_HOST:-}" ]]; then
    TMDB_PUBLIC_HOST="${PUBLIC_HOST:-127.0.0.1:${TMDB_PORT:-8888}}"
fi

if [[ -z "${TMDB_API_KEY:-}" ]]; then
    echo "предупреждение: TMDB_API_KEY пустой — постеры в веб-UI TorrServer будут хуже" >&2
fi

BASE="http://127.0.0.1:${TS_PORT:-8090}"

raw="$(curl -fsS -H 'Content-Type: application/json' -d '{"action":"get"}' "${BASE}/settings")"

payload="$(
    TMDB_API_KEY="${TMDB_API_KEY:-}" \
    TMDB_PUBLIC_HOST="$TMDB_PUBLIC_HOST" \
    BT_PORT="${BT_PORT:-6881}" \
    python3 -c 'import json,os,sys
sets=json.loads(sys.stdin.read())
if "CacheSize" not in sets and isinstance(sets, dict) and "sets" in sets:
    sets=sets["sets"]
# Кэш выделяется на каждую раздачу, а контейнер ограничен 20 ГБ:
# 4 ГБ держат четыре одновременных потока, 16 ГБ убивали второй.
sets["CacheSize"]=4294967296
# Прелоад в процентах от кэша: 1% = 41 МБ, около 10 секунд ожидания
# перед стартом вместо 20 при 2%. Для 1.5-Мбитных рипов это 3 минуты запаса.
sets["PreloadCache"]=1
sets["ReaderReadAHead"]=95
sets["UseDisk"]=False
sets["ResponsiveMode"]=True
sets["ConnectionsLimit"]=400
sets["RetrackersMode"]=1
sets["EnableRutorSearch"]=False
sets["EnableTorznabSearch"]=False
sets["EnableDLNA"]=False
sets["EnableBonjour"]=False
sets["EnableLPD"]=False
sets["DisableUPNP"]=True
sets["DisableUpload"]=False
sets["DisableDHT"]=False
sets["DisablePEX"]=False
sets["PeersListenPort"]=int(os.environ["BT_PORT"])
sets["TorrentDisconnectTimeout"]=600
img="http://%s/tmdb-img" % os.environ["TMDB_PUBLIC_HOST"]
tmdb=sets.get("TMDBSettings") or {}
tmdb["APIKey"]=os.environ.get("TMDB_API_KEY") or ""
tmdb["APIURL"]="https://api.themoviedb.org"
tmdb["ImageURL"]=img
tmdb["ImageURLRu"]=img
sets["TMDBSettings"]=tmdb
sets["TorznabUrls"]=[]
print(json.dumps({"action":"set","sets":sets}))
' <<<"$raw"
)"

curl -fsS --max-time 15 -H 'Content-Type: application/json' -d "$payload" "${BASE}/settings" >/dev/null || echo "settings API не ответил — всё равно перезапуск"
docker restart santorr-torrserver >/dev/null
echo "настройки TorrServer записаны, кэш 4G на раздачу, прелоад 1%, таймаут 10 мин, TMDB через ${TMDB_PUBLIC_HOST}"
