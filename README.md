<div align="center">

# 🎬 San Torr

### Self-hosted media server for Lampa — a plugin plus TorrServer, JacRed, Jackett and a Telegram bot behind one port

**English** · [Русский](README.ru.md)

[![Release](https://img.shields.io/github/v/release/rossoman/santorr-lampa-media-server?style=flat-square)](https://github.com/rossoman/santorr-lampa-media-server/releases/latest)
[![License: MIT](https://img.shields.io/github/license/rossoman/santorr-lampa-media-server?style=flat-square)](LICENSE)
[![Stars](https://img.shields.io/github/stars/rossoman/santorr-lampa-media-server?style=flat-square)](https://github.com/rossoman/santorr-lampa-media-server/stargazers)
[![Last commit](https://img.shields.io/github/last-commit/rossoman/santorr-lampa-media-server?style=flat-square)](https://github.com/rossoman/santorr-lampa-media-server/commits/main)
<br>
![Lampa](https://img.shields.io/badge/Lampa-plugin-e0a100?style=flat-square)
![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED?style=flat-square&logo=docker&logoColor=white)
![Telegram](https://img.shields.io/badge/Telegram-bot-26A5E4?style=flat-square&logo=telegram&logoColor=white)
![Platforms](https://img.shields.io/badge/Mac%20%7C%20Windows%20%7C%20Android%20TV-lightgrey?style=flat-square)

[**🚀 Quick start**](#start) ·
[**📺 Lampa**](#lampa) ·
[**🔒 Security**](#security) ·
[**❓ FAQ**](#faq) ·
[**💖 Donate**](#donate)

</div>

---

You use [Lampa](https://github.com/yumata/lampa) and rent a TorrServer — or run your own and watch strangers
find it. **San Torr** (`santorr`) is a ready Docker Compose stack for your own server: a Lampa plugin and
everything it needs on the server side. Add one plugin link in Lampa and it configures the rest.

| | |
|---|---|
| 🔌 **Lampa plugin `tmdb.js`** | one link; sets up the parser, TorrServer and posters from the address it was loaded from |
| ⚡ **TorrServer** | streaming with a 4 GB RAM cache per torrent, 1% preload, up to 400 peers |
| 🔎 **JacRed + Jackett** | search over your own torrent database, refreshed from trackers every hour |
| 🖼️ **TMDB proxy** | metadata and posters through your own nginx with a cache |
| 🤖 **Telegram bot** | approves new devices, shows what is playing, reports new episodes |
| 🚪 **One open port** | only `:8880` faces the internet; TorrServer is closed to devices the bot has not approved |
| 🌍 **Relay for blocked networks** | optional nginx relay on a second server when the main one is unreachable |

> [!IMPORTANT]
> San Torr is glue around other people's open-source software for a **personal** media server.
> It contains and distributes no content. What you search for and watch, and whether that is legal
> where you live, is your responsibility.

<a id="start"></a>

## 🚀 Quick start

You need a server with a public IP, Docker, nginx, python3 and curl.

**1. Clone and configure**

```bash
git clone https://github.com/rossoman/santorr-lampa-media-server.git /opt/santorr
cd /opt/santorr
cp .env.example .env
```

Fill in `.env`:

| Variable | What it is |
|---|---|
| `TMDB_API_KEY` | your [TMDB API key](https://www.themoviedb.org/settings/api) |
| `PUBLIC_HOST` | server name or IP with the port, e.g. `media.example.com:8880` |
| `WAN_IP` | the server's public IP |
| `TELEGRAM_BOT_TOKEN` | bot token from @BotFather |

**2. Start** (as root)

```bash
chmod +x scripts/*.sh
./scripts/install-public-nginx.sh
./scripts/up.sh
```

`up.sh` starts the containers, generates `BOT_API_TOKEN`, builds the plugin and installs cron jobs.
Check: `http://<PUBLIC_HOST>/tmdb.js` must return the plugin.

**3. Firewall** — open `8880/tcp` (public front) and `6881/tcp`, `6881/udp` (BitTorrent).
Do **not** publish 8090, 9117, 9118, 8888 or 8091.

**4. Jackett** — open `http://127.0.0.1:9117` on the server (for example through `ssh -L`) and add the
trackers that pass Test: public ones such as RuTor, The Pirate Bay, YTS, EZTV, Nyaa, 1337x (FlareSolverr is
already wired in), private ones (RuTracker, Kinozal, NNM-Club) with your own logins or cookies.
Then run `./scripts/apply-torrserver-settings.sh` once more so TorrServer picks up the Jackett key.

**5. Bot** — add the bot to a group and send `/start`: the chat binds itself. The bot listens only to that
chat and to private messages from its members. Commands are in `/help`.

To start after a reboot, run `./scripts/up.sh` again or use systemd:

```bash
cp contrib/santorr.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now santorr
```

The unit and cron file assume `/opt/santorr`; for another path edit `contrib/santorr.service` and
`contrib/cron.d-santorr-jacred`.

> [!NOTE]
> The interface is in English and Russian. The bot's language is `BOT_LANG` in `.env` (`ru` by default, `en` for
> English); the plugin follows the language set in Lampa — Russian for ru/uk/be, English otherwise.

<a id="lampa"></a>

## 📺 Lampa

1. Torrent player: **IINA** on Mac, **PotPlayer** on Windows, **Just Player** on Android TV (Shield).
2. Extensions → add plugin `http://<PUBLIC_HOST>/tmdb.js`.
3. The bot asks in Telegram whether to let the new device in — press the allow button.
4. Search → card → torrents → play.

The 18+ mode is switched on in the plugin settings, separately on each device. It needs trackers
tagged `adult` in Jackett.

## 🔄 Updating

On the server, one command pulls the code and restarts only what changed (plugin, bot, nginx, cron):

```bash
./scripts/deploy.sh
```

To deploy from your own machine, put the server into `.env` of your local clone —
`DEPLOY_SSH="-p 22 root@media.example.com"` — and run the same command there: it pushes `main` and
runs the update on the server over SSH. If the new nginx config fails `nginx -t`, the previous one is
put back and nginx is not reloaded.

## 🧩 What runs where

| Service | Listens on | From outside |
|---|---|---|
| Public front (host nginx) | — | `:8880`, only with the Host from `PUBLIC_HOST` or the server IP |
| TorrServer | `127.0.0.1:8090` | closed; BitTorrent peers on `:6881` are open |
| JacRed | `127.0.0.1:9118` | closed, served as `/j` on the public front |
| Jackett + FlareSolverr | `127.0.0.1:9117`, `:8191` | closed |
| TMDB proxy and `tmdb.js` | `127.0.0.1:8888` | closed, served through the public front |
| Bot | `127.0.0.1:8091` | closed, served as `/santorr-bot/` |

Cache size and limits live in `scripts/apply-torrserver-settings.sh` and `docker-compose.yml` —
the defaults assume a server with 20+ GB of RAM, so adjust them to yours.

<a id="security"></a>

## 🔒 How TorrServer is closed

TorrServer serves `/stream/` without a password: whoever knows the address and a torrent hash watches at
your expense, and such servers are scanned all the time. Here:

- the public front answers only on `:8880` with the right Host, everyone else gets 404; internal ports
  listen on `127.0.0.1`;
- nginx lets a request through to TorrServer only from an IP where a trusted device has polled the bot
  from the plugin within the last 7 days (`auth_request` → bot `/ts-allow`);
- the plugin token sits in the public `tmdb.js`, so it is not enough on its own: a new device is admitted
  only after you press the allow button in Telegram; `/devices` lists and revokes them;
- someone else's Lampa with your address typed in by hand gets 403;
- from outside `/settings` is read-only and `/shutdown` is closed;
- if the bot is down, TorrServer is unreachable from outside too — on purpose.

Individual addresses can be shut out completely with `DENY_IPS` in `.env`.

## 🌍 If the server is unreachable from your network

Some ISPs do not open a foreign server at all, while through a VPN it works at once. For such devices
there is a relay for a second server: `contrib/nginx-santorr-proxy.conf`, port 8880.

1. On the relay: put your addresses into the config, place it in `sites-available`, enable it, open port 8880.
2. On the main server: set `SANTORR_PROXY_IP=<relay address>` in `.env` and run
   `./scripts/render-public-nginx.sh` — nginx will take the real client address from `X-Real-IP`, but only
   from the relay. Without this the bot would see the relay instead of the device.
3. In Lampa on the device: plugin `http://<relay address>:8880/tmdb.js`.

Other devices keep going direct. Video passes through the relay; BitTorrent peers see only the main server.

<a id="faq"></a>

## ❓ FAQ

<details>
<summary><b>Do I need a VPN or Tailscale on the TV?</b></summary>

No. Everything goes through `:8880` on the server's public address; access is controlled by the bot.
</details>

<details>
<summary><b>Another site already lives on this server</b></summary>

The public front takes only `:8880` and does not touch 80/443. If the public front's name resolves to a
server where another site already owns 443, set `HTTPS_REDIRECT_HOST=<that site>` — `https://<your name>`
will redirect to it with its own Let's Encrypt certificate.
</details>

<details>
<summary><b>Can I use it without the Telegram bot?</b></summary>

No: the bot is what lets devices through to TorrServer. Without it nginx answers 500 on purpose.
</details>

<details>
<summary><b>A Samsung (Tizen) TV gets 403</b></summary>

The nginx config blocks Tizen user agents — that is how a stranger's TV was using the server.
If you have a Tizen TV of your own, remove that line from the `map` in `contrib/nginx-santorr.conf`.
</details>

<details>
<summary><b>How do I compare it with a rented TorrServer?</b></summary>

`scripts/bench-vs-rented.py` and `scripts/bench-watchlist.py` time search, metadata and streaming on both
from your client:

```bash
SANTORR_BASE=http://<server>:8880 RENTED_BASE=http://<rented server>:8880 python3 scripts/bench-vs-rented.py
```

`scripts/bench-search.py` times Jackett indexers and is run on the server.
</details>

## 📚 Links

- [Lampa](https://github.com/yumata/lampa) · [TorrServer](https://github.com/YouROK/TorrServer) ·
  [Jackett](https://github.com/Jackett/Jackett) · [FlareSolverr](https://github.com/FlareSolverr/FlareSolverr)
- [TMDB API](https://developer.themoviedb.org/docs)
- Found a bug or have an idea? [Open an issue](https://github.com/rossoman/santorr-lampa-media-server/issues)

<a id="donate"></a>

## 💖 Donate

<div align="center">

**San Torr replaced your rented server? A small tip keeps the project alive.** 🙏

<table>
  <tr>
    <th>₿ Bitcoin</th>
    <th>Ξ Ethereum & EVM</th>
    <th>₮ USDT · Tron</th>
  </tr>
  <tr>
    <td align="center"><img src=".github/assets/qr-btc.svg" width="160" alt="Bitcoin QR"></td>
    <td align="center"><img src=".github/assets/qr-evm.svg" width="160" alt="Ethereum QR"></td>
    <td align="center"><img src=".github/assets/qr-tron.svg" width="160" alt="Tron QR"></td>
  </tr>
  <tr>
    <td align="center"><sub>BTC</sub></td>
    <td align="center"><sub>ETH · USDT · USDC<br>ERC-20 · BEP-20 · Polygon · Arbitrum · Base</sub></td>
    <td align="center"><sub>USDT TRC-20 · TRX</sub></td>
  </tr>
</table>

</div>

```text
BTC          bc1qvlc3kjnrg760qzgsjqxzn23gerrararlq0gtxr
ETH / EVM    0x52ef63516b3a899b1de9ff2d8a01471fbbaf5fc7
USDT TRC-20  TM7LEeLqwnxTh6JjAsSq9Vud16Zbh2geXH
```

> [!WARNING]
> Check the network before sending: **TRC-20 only to the `T…` address**, EVM tokens only to the `0x…` address.

⭐ Can't donate? **Star the repo** — it helps other people find San Torr.

## 📄 License

[MIT](LICENSE)
