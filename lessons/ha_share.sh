#!/bin/sh
# ha_share.sh SECRETS OUT OWNER - run as root before the lesson engine starts (lessons.service, ExecStartPre=+).
# The secrets file is root's alone (0600). The lesson engine reads the house for the smart home page, so it gets
# Home Assistant's address and token, and nothing else from that file: not the bot's token, not the broker's.
# Kept by the installer (HA_URL, HA_TOKEN, when the tokens are kept for updates) or by the device's own
# screen (HA_DEVICE_URL, HA_DEVICE_TOKEN). With neither, the file is empty and the page shows no house.
SECRETS="$1"; OUT="$2"; OWNER="$3"
umask 077
# The new file is made beside the service's folder, not in it: that folder is the service user's, and root wrote,
# emptied and gave away whatever a link by the name ha.env.tmp pointed at. The folder above it (/run) is root's and
# on the same file system, so the move at the end is still one step
tmp="$(mktemp "$(dirname "$(dirname "$OUT")")/.ha-share.XXXXXX")" || exit 0
if [ -r "$SECRETS" ]; then
    grep -E "^HA_(DEVICE_)?(URL|TOKEN)='[^']*'\$" "$SECRETS" > "$tmp" 2>/dev/null || true
fi
chown -h "$OWNER" "$tmp" 2>/dev/null || true
mv -fT "$tmp" "$OUT" || rm -f "$tmp"        # -T: a folder or a link to one in its place is never moved into
exit 0
