#!/usr/bin/env python3
import json
import os
from pathlib import Path


def load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        os.environ.setdefault(key.strip(), val.strip())


load_dotenv(Path(".env"))

public = (
    os.environ.get("PUBLIC_HOST", "").strip()
    or os.environ.get("TMDB_PUBLIC_HOST", "").strip()
)
if not public:
    wan = os.environ.get("WAN_IP", "").strip()
    if wan:
        public = "%s:%s" % (wan, os.environ.get("PUBLIC_PORT", "8880"))
    else:
        public = "127.0.0.1:%s" % os.environ.get("TMDB_PORT", "8888")

use_jacred = os.environ.get("USE_JACRED", "1") != "0"
base = "http://%s" % public
key = os.environ.get("JACRED_APIKEY", "") if use_jacred else ""
if not use_jacred:
    cfg = Path("data/jackett/Jackett/ServerConfig.json")
    if cfg.is_file():
        key = json.loads(cfg.read_text(encoding="utf-8")).get("APIKey") or ""

santorr = {
    "jackettUrl": base + "/j",
    "jackettKey": key,
    "tsUrl": base,
    "botUrl": base + "/santorr-bot",
    "botToken": os.environ.get("BOT_API_TOKEN") or "",
}
tpl = Path("tmdb/tmdb.template.js").read_text(encoding="utf-8")
tpl = tpl.replace("__SANTORR_CFG__", json.dumps(santorr, ensure_ascii=False))
Path("tmdb/html/tmdb.js").write_text(tpl, encoding="utf-8")
print("tmdb.js: %s/tmdb.js jackett %s ts %s" % (base, santorr["jackettUrl"], santorr["tsUrl"]))
