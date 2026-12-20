#!/usr/bin/env bash
# Remove the public front and close WAN :8880.
set -euo pipefail

if [[ "$(id -u)" -ne 0 ]]; then
    echo "root required" >&2
    exit 1
fi

rm -f /etc/nginx/sites-enabled/santorr.conf /etc/nginx/sites-available/santorr.conf
nginx -t
systemctl reload nginx
echo "WAN :8880 closed"
