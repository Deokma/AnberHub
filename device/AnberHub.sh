#!/bin/sh
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
APP="$HERE/anberhub"
AUTOINSTALL=""
for d in /mnt/mmc/ports/autoinstall /mnt/sdcard/ports/autoinstall /userdata/roms/ports/autoinstall; do
  if [ -d "$d" ] && [ ! -L "$d" ]; then AUTOINSTALL="$d"; break; fi
done
[ -f "$APP/current" ] && [ ! -L "$APP/current" ] || exit 2
VERSION=$(cat "$APP/current")
case "$VERSION" in ''|*[!0-9.]*) exit 2;; esac
printf '%s\n' "$VERSION" | grep -Eq '^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$' || exit 2
RELEASE="$APP/versions/$VERSION"
[ ! -L "$RELEASE" ] && [ ! -L "$APP/catalog.tsv" ] || exit 2
for file in anberhub manage.sh catalog.tsv; do
  [ -f "$RELEASE/$file" ] && [ ! -L "$RELEASE/$file" ] && [ -s "$RELEASE/$file" ] || exit 2
done
# A full card or interrupted first launch must not leave a truncated live catalogue.
if [ ! -e "$APP/catalog.tsv" ]; then
  tmp=$(mktemp "$APP/.first-catalog.XXXXXX")
  trap 'rm -f -- "$tmp"' EXIT
  trap 'exit 130' HUP INT TERM
  cp "$RELEASE/catalog.tsv" "$tmp"
  mv -n -- "$tmp" "$APP/catalog.tsv"
  [ ! -e "$tmp" ] || exit 3
  trap - EXIT HUP INT TERM
fi
[ -f "$APP/catalog.tsv" ] || exit 2
cd "$APP"
exec "$RELEASE/anberhub" --catalog "$APP/catalog.tsv" --manager "$RELEASE/manage.sh" --autoinstall "$AUTOINSTALL"
