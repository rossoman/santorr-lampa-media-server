#!/usr/bin/env bash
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
echo "ждём Jackett ${cfg}"
for _ in $(seq 1 60); do
    [[ -f "$cfg" ]] && break
    sleep 2
done

if [[ ! -f "$cfg" ]]; then
    echo "Jackett ещё не создал ServerConfig.json — открой UI один раз и повтори ./scripts/configure-jackett.sh" >&2
    exit 1
fi

python3 - "$cfg" <<'PY'
import json, sys
path = sys.argv[1]
with open(path, encoding="utf-8") as f:
    data = json.load(f)
data["FlareSolverrUrl"] = "http://flaresolverr:8191"
# CF на rutracker/kinozal с 17.09 уже не укладывается в 15 с
data["FlareSolverrMaxTimeout"] = 120000
with open(path, "w", encoding="utf-8") as f:
    json.dump(data, f, indent=2)
    f.write("\n")
print("Jackett API key:", data.get("APIKey", ""))
print("FlareSolverr:", data["FlareSolverrUrl"])
PY

docker compose restart jackett
sleep 5
echo "в Jackett добавь публичные индексеры (RuTor, TPB, YTS, EZTV, Nyaa, 1337x) и Test"
