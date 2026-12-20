<div align="center">

# 🎬 San Torr

### Свой медиасервер для Lampa — плагин и TorrServer, JacRed, Jackett, Telegram-бот за одним портом

[English](README.md) · **Русский**

[![Release](https://img.shields.io/github/v/release/rossoman/santorr-lampa-media-server?style=flat-square)](https://github.com/rossoman/santorr-lampa-media-server/releases/latest)
[![License: MIT](https://img.shields.io/github/license/rossoman/santorr-lampa-media-server?style=flat-square)](LICENSE)
[![Stars](https://img.shields.io/github/stars/rossoman/santorr-lampa-media-server?style=flat-square)](https://github.com/rossoman/santorr-lampa-media-server/stargazers)
[![Last commit](https://img.shields.io/github/last-commit/rossoman/santorr-lampa-media-server?style=flat-square)](https://github.com/rossoman/santorr-lampa-media-server/commits/main)
<br>
![Lampa](https://img.shields.io/badge/Lampa-plugin-e0a100?style=flat-square)
![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED?style=flat-square&logo=docker&logoColor=white)
![Telegram](https://img.shields.io/badge/Telegram-bot-26A5E4?style=flat-square&logo=telegram&logoColor=white)
![Platforms](https://img.shields.io/badge/Mac%20%7C%20Windows%20%7C%20Android%20TV-lightgrey?style=flat-square)

[**🚀 Быстрый старт**](#start) ·
[**📺 Lampa**](#lampa) ·
[**🔒 Защита**](#security) ·
[**❓ Вопросы**](#faq) ·
[**💖 Поддержать**](#donate)

</div>

---

Вы смотрите через [Lampa](https://github.com/yumata/lampa) и арендуете TorrServer — или держите свой и
видите, как его находят чужие. **San Torr** (`santorr`) — готовая сборка на Docker Compose для своего
сервера: плагин для Lampa и всё, что ему нужно на стороне сервера. Одна ссылка на плагин в Lampa —
остальное он настроит сам.

| | |
|---|---|
| 🔌 **Плагин Lampa `tmdb.js`** | одна ссылка; сам прописывает парсер, TorrServer и постеры с того адреса, откуда загружен |
| ⚡ **TorrServer** | поток с кэшем 4 ГБ RAM на раздачу, прелоад 1%, до 400 пиров |
| 🔎 **JacRed + Jackett** | поиск по своей базе раздач, свежие раздачи с трекеров каждый час |
| 🖼️ **TMDB-прокси** | описания и постеры через свой nginx с кэшем |
| 🤖 **Telegram-бот** | пускает новые устройства, показывает, что сейчас смотрят, сообщает о новых сериях |
| 🚪 **Один открытый порт** | наружу только `:8880`; TorrServer закрыт для устройств, которые бот не пустил |
| 🌍 **Прокси для закрытых сетей** | по желанию — nginx на втором сервере, если основной из вашей сети недоступен |

> [!IMPORTANT]
> San Torr — обвязка вокруг чужих открытых программ для **личного** медиасервера.
> Он не содержит и не раздаёт контент. За то, что вы ищете и смотрите, и за соблюдение законов
> своей страны отвечаете вы.

<a id="start"></a>

## 🚀 Быстрый старт

Нужен сервер с белым IP, Docker, nginx, python3 и curl.

**1. Клонировать и настроить**

```bash
git clone https://github.com/rossoman/santorr-lampa-media-server.git /opt/santorr
cd /opt/santorr
cp .env.example .env
```

Заполнить в `.env`:

| Переменная | Что это |
|---|---|
| `TMDB_API_KEY` | ваш [ключ TMDB](https://www.themoviedb.org/settings/api) |
| `PUBLIC_HOST` | имя или IP сервера с портом, например `media.example.com:8880` |
| `WAN_IP` | белый IP сервера |
| `TELEGRAM_BOT_TOKEN` | токен бота от @BotFather |

**2. Запустить** (от root)

```bash
chmod +x scripts/*.sh
./scripts/install-public-nginx.sh
./scripts/up.sh
```

`up.sh` поднимает контейнеры, генерирует `BOT_API_TOKEN`, собирает плагин и ставит cron.
Проверка: `http://<PUBLIC_HOST>/tmdb.js` должен отдать плагин.

**3. Firewall** — открыть `8880/tcp` (витрина) и `6881/tcp`, `6881/udp` (BitTorrent).
Порты 8090, 9117, 9118, 8888 и 8091 наружу **не** публиковать.

**4. Jackett** — открыть `http://127.0.0.1:9117` на сервере (например, через `ssh -L`) и добавить трекеры,
которые проходят Test: публичные — RuTor, The Pirate Bay, YTS, EZTV, Nyaa, 1337x (FlareSolverr уже
прописан), закрытые (RuTracker, Kinozal, NNM-Club) — со своими логинами или куками.
Затем ещё раз `./scripts/apply-torrserver-settings.sh`, чтобы TorrServer подхватил ключ Jackett.

**5. Бот** — добавить бота в группу и написать `/start`: чат привяжется сам. Бот слушает только этот чат
и личку его участников. Команды — в `/help`.

После перезагрузки сервера — снова `./scripts/up.sh` или systemd:

```bash
cp contrib/santorr.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now santorr
```

Юнит и cron рассчитаны на каталог `/opt/santorr`; при другом пути поправьте `contrib/santorr.service` и
`contrib/cron.d-santorr-jacred`.

> [!NOTE]
> Интерфейс есть на русском и английском. Язык бота — `BOT_LANG` в `.env` (`ru` по умолчанию, `en` — английский);
> плагин берёт язык из настроек Lampa: русский для ru/uk/be, английский для остальных.

<a id="lampa"></a>

## 📺 Lampa

1. Плеер для торрентов: **IINA** на Mac, **PotPlayer** на Windows, **Just Player** на Android TV (Shield).
2. Расширения → добавить плагин `http://<PUBLIC_HOST>/tmdb.js`.
3. Бот спросит в Telegram, пускать ли новое устройство, — нажать «пустить».
4. Поиск → карточка → торренты → старт.

Режим 18+ включается в настройках плагина, отдельно на каждом устройстве. Для него нужны трекеры
с тегом `adult` в Jackett.

## 🔄 Обновление

На сервере одна команда подтягивает код и перезапускает только то, что изменилось (плагин, бот, nginx, cron):

```bash
./scripts/deploy.sh
```

Чтобы выкладывать со своей машины, впишите сервер в `.env` локального клона —
`DEPLOY_SSH="-p 22 root@media.example.com"` — и запускайте ту же команду у себя: она пушит `main` и
запускает обновление на сервере по SSH. Если новый конфиг nginx не проходит `nginx -t`, возвращается
прежний, и nginx не перезагружается.

## 🧩 Что где работает

| Сервис | Где слушает | Снаружи |
|---|---|---|
| Витрина (nginx на хосте) | — | `:8880`, только с Host из `PUBLIC_HOST` или IP сервера |
| TorrServer | `127.0.0.1:8090` | закрыт; пиры BitTorrent на `:6881` открыты |
| JacRed | `127.0.0.1:9118` | закрыт, доступен как `/j` на витрине |
| Jackett + FlareSolverr | `127.0.0.1:9117`, `:8191` | закрыты |
| TMDB-прокси и `tmdb.js` | `127.0.0.1:8888` | закрыт, доступен через витрину |
| Бот | `127.0.0.1:8091` | закрыт, доступен как `/santorr-bot/` |

Размер кэша и лимиты заданы в `scripts/apply-torrserver-settings.sh` и `docker-compose.yml` —
значения рассчитаны на сервер с 20+ ГБ памяти, подгоните под свой.

<a id="security"></a>

## 🔒 Как закрыт TorrServer

У TorrServer `/stream/` без пароля: кто знает адрес и хеш раздачи, тот смотрит за ваш счёт, а такие
серверы постоянно сканируют. Здесь:

- витрина отвечает только на `:8880` с нужным Host, остальным — 404; внутренние порты слушают `127.0.0.1`;
- к TorrServer nginx пускает только IP, с которых доверенное устройство за последние 7 дней опрашивало
  бота из плагина (`auth_request` → бот `/ts-allow`);
- токен плагина лежит в открытом `tmdb.js`, поэтому одного его мало: новое устройство бот пускает только
  после кнопки «пустить» в Telegram; список и отзыв — `/devices`;
- чужая Lampa с вписанным руками адресом получает 403;
- снаружи `/settings` только на чтение, `/shutdown` закрыт;
- лежит бот — TorrServer снаружи тоже недоступен, это осознанно.

Отдельные адреса можно закрыть совсем: `DENY_IPS` в `.env`.

## 🌍 Если сервер недоступен из вашей сети

У части провайдеров адрес зарубежного сервера не открывается вовсе, а через VPN — сразу. Для таких
устройств есть прокси на втором сервере: `contrib/nginx-santorr-proxy.conf`, порт 8880.

1. На прокси: подставить в конфиг адреса, положить в `sites-available`, включить, открыть порт 8880.
2. На основном сервере: `SANTORR_PROXY_IP=<адрес прокси>` в `.env` и `./scripts/render-public-nginx.sh` —
   nginx начнёт брать настоящий адрес клиента из `X-Real-IP`, но только от прокси. Без этого бот видел бы
   адрес прокси вместо адреса устройства.
3. В Lampa на устройстве: плагин `http://<адрес прокси>:8880/tmdb.js`.

Остальные устройства ходят напрямую. Видео через прокси идёт транзитом, пиры BitTorrent видят только
основной сервер.

<a id="faq"></a>

## ❓ Вопросы

<details>
<summary><b>Нужен ли VPN или Tailscale на телевизоре?</b></summary>

Нет. Всё идёт через `:8880` на белом адресе сервера, доступ решает бот.
</details>

<details>
<summary><b>На этом сервере уже живёт другой сайт</b></summary>

Витрина занимает только `:8880` и не трогает 80/443. Если имя витрины по DNS попадает на сервер, где 443
уже занят другим сайтом, задайте `HTTPS_REDIRECT_HOST=<имя того сайта>` — `https://<имя витрины>` уйдёт
на него редиректом с его же сертификатом Let's Encrypt.
</details>

<details>
<summary><b>Можно ли без Telegram-бота?</b></summary>

Нет: именно бот пускает устройства к TorrServer. Без него nginx отвечает 500 — так задумано.
</details>

<details>
<summary><b>Телевизор Samsung (Tizen) получает 403</b></summary>

Конфиг nginx режет Tizen по User-Agent — так чужой телевизор смотрел через сервер.
Если у вас свой Tizen, уберите эту строку из `map` в `contrib/nginx-santorr.conf`.
</details>

<details>
<summary><b>Как сравнить с арендованным TorrServer?</b></summary>

`scripts/bench-vs-rented.py` и `scripts/bench-watchlist.py` замеряют поиск, метаданные и поток на обоих
серверах с вашего устройства:

```bash
SANTORR_BASE=http://<сервер>:8880 RENTED_BASE=http://<арендованный сервер>:8880 python3 scripts/bench-vs-rented.py
```

`scripts/bench-search.py` замеряет индексаторы Jackett, запускать на сервере.
</details>

## 📚 Ссылки

- [Lampa](https://github.com/yumata/lampa) · [TorrServer](https://github.com/YouROK/TorrServer) ·
  [Jackett](https://github.com/Jackett/Jackett) · [FlareSolverr](https://github.com/FlareSolverr/FlareSolverr)
- [Документация TMDB API](https://developer.themoviedb.org/docs)
- Нашли ошибку или есть идея? [Откройте issue](https://github.com/rossoman/santorr-lampa-media-server/issues)

<a id="donate"></a>

## 💖 Поддержать проект

<div align="center">

**San Torr заменил вам арендованный сервер? Небольшой донат поможет проекту жить.** 🙏

<table>
  <tr>
    <th>₿ Bitcoin</th>
    <th>Ξ Ethereum и EVM</th>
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
> Проверьте сеть перед отправкой: **TRC-20 — только на адрес `T…`**, EVM-токены — только на `0x…`.

⭐ Нет возможности задонатить? **Поставьте звезду** — так San Torr проще найти другим.

## 📄 Лицензия

[MIT](LICENSE)
