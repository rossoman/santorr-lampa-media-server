#!/usr/bin/env bash
# Installs the JacRed refresh schedule.
# Root — /etc/cron.d/santorr-jacred. Otherwise — the user's crontab.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
MARKER="santorr refresh-jacred"
LINE="0 * * * * ${HERE}/refresh-jacred.sh >/dev/null 2>&1"

if [[ "$(id -u)" -eq 0 ]]; then
    cp "$ROOT/contrib/cron.d-santorr-jacred" /etc/cron.d/santorr-jacred
    chmod 644 /etc/cron.d/santorr-jacred
    echo "installed /etc/cron.d/santorr-jacred"
    for user in ${SUDO_USER:-} root; do
        if id "$user" &>/dev/null; then
            tmp="$(mktemp)"
            crontab -u "$user" -l 2>/dev/null | grep -v "refresh-jacred.sh" | grep -v "$MARKER" >"$tmp" || true
            if [[ -s "$tmp" ]]; then
                crontab -u "$user" "$tmp"
            else
                crontab -u "$user" -r 2>/dev/null || true
            fi
            rm -f "$tmp"
        fi
    done
    exit 0
fi

tmp="$(mktemp)"
crontab -l 2>/dev/null | grep -v "refresh-jacred.sh" | grep -v "$MARKER" >"$tmp" || true
if [[ -s "$tmp" ]] && [[ -n "$(tail -c1 "$tmp" || true)" ]]; then
    printf '\n' >>"$tmp"
fi
printf '%s\n' "# $MARKER" "$LINE" >>"$tmp"
crontab "$tmp"
rm -f "$tmp"
echo "user crontab: $LINE"
