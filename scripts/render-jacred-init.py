#!/usr/bin/env python3
import json
import os
from pathlib import Path
from urllib.parse import unquote, urlparse
ROOT = Path(__file__).resolve().parents[1]
tpl = (ROOT / "jacred/init.yaml.template").read_text(encoding="utf-8")

ip = os.environ.get("TSURI_HOST", "127.0.0.1")
ts_port = os.environ.get("TS_PORT", "8090")
tsuri = "http://%s:%s" % (ip, ts_port)


def jackett_field(stem, field_id):
    path = ROOT / "data/jackett/Jackett/Indexers" / ("%s.json" % stem)
    if not path.is_file():
        return ""
    data = json.loads(path.read_text(encoding="utf-8"))
    items = data if isinstance(data, list) else [data]
    for item in items:
        if not isinstance(item, dict):
            continue
        if str(item.get("id") or "").lower() == field_id:
            val = item.get("value")
            return "" if val is None else str(val)
    return ""


def yaml_escape(s):
    return s.replace("\\", "\\\\").replace('"', '\\"')


def megapeer_proxy_block():
    raw = (os.environ.get("MEGAPEER_PROXY") or "").strip()
    if not raw:
        return ""
    p = urlparse(raw)
    if not p.hostname:
        return ""
    port = p.port or 8000
    user = unquote(p.username or "")
    pwd = unquote(p.password or "")
    scheme = (p.scheme or "http").lower()
    if scheme.startswith("socks5"):
        proxy_entry = "socks5://%s:%s" % (p.hostname, port)
    else:
        proxy_entry = "%s:%s" % (p.hostname, port)
    use_auth = "true" if user else "false"
    return (
        "\nproxy:\n"
        "  pattern: \"megapeer\\\\.(vip|top)\"\n"
        "  useAuth: %s\n"
        "  BypassOnLocal: true\n"
        "  username: \"%s\"\n"
        "  password: \"%s\"\n"
        "  list:\n"
        "    - \"%s\"\n"
        "\n"
        "Megapeer:\n"
        "  host: https://megapeer.vip\n"
        "  alias: \"\"\n"
        "  useproxy: true\n"
        "  reqMinute: 8\n"
        "  log: true\n"
    ) % (use_auth, yaml_escape(user), yaml_escape(pwd), yaml_escape(proxy_entry))


kinozal = jackett_field("kinozal", "cookieheader")
nnm = jackett_field("noname-clubl", "cookieheader") or jackett_field("noname-clubl", "cookie")
rutracker = jackett_field("rutracker", "cookieheader")
lostfilm = jackett_field("lostfilm", "cookieheader") or jackett_field("lostfilm", "cookie")

out = tpl.replace("__TSURI__", tsuri)
out = out.replace("__KINOZAL_COOKIE__", yaml_escape(kinozal))
out = out.replace("__NNM_COOKIE__", yaml_escape(nnm))
out = out.replace("__RUTRACKER_COOKIE__", yaml_escape(rutracker))
out = out.replace("__LOSTFILM_COOKIE__", yaml_escape(lostfilm))
out = out.replace("__MEGAPEER_PROXY_BLOCK__", megapeer_proxy_block())

dest = ROOT / "data/jacred/config/init.yaml"
dest.parent.mkdir(parents=True, exist_ok=True)
dest.write_text(out, encoding="utf-8")
# JacRed in the image runs as uid 1000, not Jackett's PUID (1023 on the server).
# The file holds tracker cookies and the proxy password: we close it to everyone else on the host,
# but only if JacRed became the owner — otherwise it could not read it itself.
try:
    os.chown(dest, 1000, 1000)
    os.chmod(dest, 0o640)
except PermissionError:
    os.chmod(dest, 0o644)
print("jacred init.yaml ->", dest, "tsuri host", ip)
