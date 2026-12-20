#!/usr/bin/env bash
# Download the FileDB snapshot if it is not there yet.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DIR="$ROOT/data/jacred"
DATA="$DIR/data"
ARCHIVE="$DIR/db.archive"
URL="${JACRED_DB_URL:-https://sync.jacred.stream/latest.tar.zst.zip}"

mkdir -p "$DATA"

if [[ -f "$DATA/masterDb.bz" || -d "$DATA/fdb" ]]; then
    echo "JacRed FileDB is already in place"
    exit 0
fi

while pgrep -f 'sync.jacred.stream/latest' >/dev/null 2>&1; do
    echo "waiting for the FileDB download already in progress"
    sleep 5
done

if [[ ! -s "$ARCHIVE" ]]; then
    echo "downloading FileDB $URL"
    curl -L --retry 3 -A "Mozilla/5.0" -o "$ARCHIVE" "$URL"
fi

echo "unpacking FileDB"
if file -b "$ARCHIVE" | grep -qi 'zip archive'; then
    tmp="$DIR/db-unpack"
    rm -rf "$tmp"
    mkdir -p "$tmp"
    unzip -oq "$ARCHIVE" -d "$tmp"
    tar_zst="$(find "$tmp" -maxdepth 2 -name '*.tar.zst' -print -quit || true)"
    if [[ -z "${tar_zst}" ]]; then
        echo "no tar.zst in the zip" >&2
        exit 1
    fi
    zstd -d "$tar_zst" -c | tar -xf - -C "$DATA"
    rm -rf "$tmp"
else
    zstd -d "$ARCHIVE" -c | tar -xf - -C "$DATA"
fi

# the archive sometimes puts Data/ inside
if [[ ! -f "$DATA/masterDb.bz" && -f "$DATA/Data/masterDb.bz" ]]; then
    mv "$DATA/Data"/* "$DATA/"
    rmdir "$DATA/Data" 2>/dev/null || true
fi

rm -f "$ARCHIVE"
chown -R "${PUID:-1000}:${PGID:-1000}" "$DIR"
echo "FileDB is ready"
