#!/bin/sh
# AnberHub updater: only versioned files owned by AnberHub.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
BASE='https://deokma.github.io/AnberHub/download'
valid_version(){ printf '%s\n' "$1" | grep -Eq '^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$'; }
current=$(cat "$ROOT/current")
valid_version "$current" || exit 2
if [ "$#" -gt 0 ] && [ "$1" = --rollback ]; then
  prev=$(cat "$ROOT/previous")
  valid_version "$prev" && [ -f "$ROOT/versions/$prev/.anberhub-owned" ] || exit 3
  printf '%s\n' "$current" > "$ROOT/previous.next"; mv "$ROOT/previous.next" "$ROOT/previous"
  printf '%s\n' "$prev" > "$ROOT/current.next"; mv "$ROOT/current.next" "$ROOT/current"
  : > "$ROOT/auto-update.disabled"
  printf 'Rolled back to %s; auto-update disabled\n' "$prev"
  exit 0
fi
[ ! -e "$ROOT/auto-update.disabled" ] || exit 0
for tool in curl sha256sum tar grep awk; do command -v "$tool" >/dev/null || exit 2; done
manifest=$(mktemp "$ROOT/.manifest.XXXXXX")
archive=""
stage=""
cleanup(){
  rm -f -- "$manifest"
  [ -z "$archive" ] || rm -f -- "$archive"
  if [ -n "$stage" ] && [ -d "$stage" ] && [ ! -L "$stage" ]; then
    rm -f -- "$stage/anberhub" "$stage/manage.sh" "$stage/catalog.tsv" "$stage/.anberhub-owned"
    rmdir "$stage" 2>/dev/null || true
  fi
}
trap cleanup EXIT
trap 'exit 130' HUP INT TERM
curl --fail --location --silent --show-error --proto '=https' --proto-redir '=https' --connect-timeout 4 --max-time 8 --max-filesize 4096 -o "$manifest" "$BASE/release.tsv"
[ "$(sed -n '1p' "$manifest")" = "$(printf 'ANBERHUB-RELEASE\t1')" ] || exit 2
IFS="$(printf '\t')" read -r version hash size <<EOF
$(sed -n '2p' "$manifest")
EOF
valid_version "$version" || exit 2
[ "$(printf '%s' "$hash" | wc -c)" -eq 64 ] || exit 2
case "$hash" in *[!0-9a-f]*) exit 2;; esac
case "$size" in ''|*[!0-9]*) exit 2;; esac
[ "$size" -gt 0 ] && [ "$size" -le 20971520 ] || exit 2
[ "$version" != "$current" ] || exit 0
newer=$(awk -v v="$version" -v c="$current" 'BEGIN{split(v,a,".");split(c,b,".");for(i=1;i<=3;i++){if(a[i]+0>b[i]+0){print 1;exit}if(a[i]+0<b[i]+0){print 0;exit}}print 0}')
[ "$newer" = 1 ] || exit 0
[ ! -e "$ROOT/versions/$version" ] || exit 3
archive=$(mktemp "$ROOT/.release.XXXXXX")
curl --fail --location --silent --show-error --proto '=https' --proto-redir '=https' --connect-timeout 5 --max-time 90 --max-filesize "$size" -o "$archive" "$BASE/anberhub-$version.tar.gz"
[ "$(wc -c < "$archive" | tr -d ' ')" = "$size" ] || exit 5
[ "$(sha256sum "$archive" | cut -d' ' -f1)" = "$hash" ] || exit 5
[ "$(tar -tzf "$archive" | LC_ALL=C sort)" = "$(printf 'anberhub\ncatalog.tsv\nmanage.sh')" ] || exit 5
stage=$(mktemp -d "$ROOT/versions/.stage.XXXXXX")
for file in anberhub manage.sh catalog.tsv; do tar -xOzf "$archive" "$file" > "$stage/$file"; [ -s "$stage/$file" ] || exit 5; done
[ "$(sed -n '1p' "$stage/catalog.tsv")" = "$(printf 'ANBERHUB\t1')" ] || exit 5
chmod 755 "$stage/anberhub" "$stage/manage.sh"
printf '%s\n' "$version" > "$stage/.anberhub-owned"
mv "$stage" "$ROOT/versions/$version"
stage=""
printf '%s\n' "$current" > "$ROOT/previous.next"; mv "$ROOT/previous.next" "$ROOT/previous"
printf '%s\n' "$version" > "$ROOT/current.next"; mv "$ROOT/current.next" "$ROOT/current"
for path in "$ROOT"/versions/*; do
  [ -d "$path" ] && [ ! -L "$path" ] || continue
  v=$(basename "$path")
  valid_version "$v" || continue
  [ "$v" != "$version" ] && [ "$v" != "$current" ] || continue
  [ -f "$path/.anberhub-owned" ] && [ "$(cat "$path/.anberhub-owned")" = "$v" ] || continue
  rm -f -- "$path/anberhub" "$path/manage.sh" "$path/catalog.tsv" "$path/.anberhub-owned"
  rmdir "$path" 2>/dev/null || true
done
printf 'Updated AnberHub to %s\n' "$version"
