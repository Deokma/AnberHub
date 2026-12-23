#!/bin/sh
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
APP="$HERE/anberhub"
AUTOINSTALL=""
for d in /mnt/mmc/ports/autoinstall /mnt/sdcard/ports/autoinstall; do
  if [ -d "$d" ]; then AUTOINSTALL="$d"; break; fi
done
if [ -x "$APP/update.sh" ]; then "$APP/update.sh" || true; fi
VERSION=$(cat "$APP/current")
printf '%s\n' "$VERSION" | grep -Eq '^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$' || exit 2
RELEASE="$APP/versions/$VERSION"
[ -f "$RELEASE/anberhub" ] || exit 2
if [ ! -f "$APP/catalog.tsv" ]; then cp "$RELEASE/catalog.tsv" "$APP/catalog.tsv"; fi
cd "$APP"
exec "$RELEASE/anberhub" --catalog "$APP/catalog.tsv" --manager "$RELEASE/manage.sh" --autoinstall "$AUTOINSTALL"
