#!/bin/sh
# AnberHub updater protocol v2: no update without explicit version approval.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
BASE='https://deokma.github.io/AnberHub/download'
action="${1:-}"
# Legacy launchers invoke this with no arguments. Never install silently.
[ -n "$action" ] || exit 0
shift
valid_version(){
  case "$1" in *[!0-9.]*) return 1;; esac
  printf '%s\n' "$1" | grep -Eq '^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$'
}
[ -f "$ROOT/current" ] && [ ! -L "$ROOT/current" ] && [ -d "$ROOT/versions" ] && [ ! -L "$ROOT/versions" ] || exit 2
current=$(cat "$ROOT/current"); valid_version "$current" || exit 2
manifest="" archive="" plain_tar="" stage="" lock="" pointer=""
next_current="" next_previous="" saved_previous=""
cleanup(){
  set +e
  for tmp in "$next_current" "$next_previous" "$saved_previous"; do
    [ -z "$tmp" ] || rm -f -- "$tmp"
  done
  [ -z "$manifest" ] || rm -f -- "$manifest"
  [ -z "$archive" ] || rm -f -- "$archive"
  [ -z "$plain_tar" ] || rm -f -- "$plain_tar"
  [ -z "$pointer" ] || rm -f -- "$pointer"
  if [ -n "$stage" ] && [ -d "$stage" ] && [ ! -L "$stage" ]; then
    rm -f -- "$stage/anberhub" "$stage/manage.sh" "$stage/catalog.tsv" "$stage/.anberhub-owned"
    rmdir "$stage" 2>/dev/null || true
  fi
  [ -z "$lock" ] || rmdir "$lock" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' HUP INT TERM
lock_update(){
  mkdir "$ROOT/.update.lock" 2>/dev/null || exit 3
  lock="$ROOT/.update.lock"
  # Re-read after locking; do not overwrite a concurrent version change.
  [ "$(cat "$ROOT/current")" = "$current" ] || exit 3
}
switch_version(){
  # Reserve all space before changing either pointer, even on a nearly full SD.
  [ -f "$ROOT/current" ] && [ ! -L "$ROOT/current" ] && [ "$(cat "$ROOT/current")" = "$current" ] || exit 3
  [ ! -L "$ROOT/previous" ] || exit 3
  if [ -e "$ROOT/previous" ]; then
    [ -f "$ROOT/previous" ] && valid_version "$(cat "$ROOT/previous")" || exit 3
    saved_previous=$(mktemp "$ROOT/.pointer.XXXXXX")
    cat "$ROOT/previous" > "$saved_previous"
  fi
  next_current=$(mktemp "$ROOT/.pointer.XXXXXX")
  next_previous=$(mktemp "$ROOT/.pointer.XXXXXX")
  printf '%s\n' "$1" > "$next_current"
  printf '%s\n' "$current" > "$next_previous"
  trap '' HUP INT TERM
  mv -f -- "$next_previous" "$ROOT/previous"
  next_previous=""
  if ! mv -f -- "$next_current" "$ROOT/current"; then
    if [ -n "$saved_previous" ]; then
      mv -f -- "$saved_previous" "$ROOT/previous"
      saved_previous=""
    else
      rm -f -- "$ROOT/previous"
    fi
    exit 3
  fi
  next_current=""
}
if [ "$action" = --rollback ]; then
  [ "$#" -eq 0 ] || exit 2
  lock_update
  [ -f "$ROOT/previous" ] && [ ! -L "$ROOT/previous" ] || exit 3
  prev=$(cat "$ROOT/previous")
  valid_version "$prev" && [ "$prev" != "$current" ] || exit 3
  prior="$ROOT/versions/$prev"
  [ -d "$prior" ] && [ ! -L "$prior" ] || exit 3
  for file in .anberhub-owned anberhub manage.sh catalog.tsv; do
    [ -f "$prior/$file" ] && [ ! -L "$prior/$file" ] && [ -s "$prior/$file" ] || exit 3
  done
  [ "$(cat "$prior/.anberhub-owned")" = "$prev" ] || exit 3
  [ ! -L "$ROOT/auto-update.disabled" ] || exit 3
  [ ! -e "$ROOT/auto-update.disabled" ] || [ -f "$ROOT/auto-update.disabled" ] || exit 3
  # Restore an exact prior confirmation updater when its old manager requires
  # it. Never restore the pre-confirmation updater: its no-arg invocation
  # would silently install. Only the known prompt versions are accepted.
  previous_manager="$ROOT/versions/$prev/manage.sh"
  if [ -f "$previous_manager" ] && [ ! -L "$previous_manager" ]; then
    needs=$(sed -n 's/^  wanted=\([0-9a-f]*\)$/\1/p' "$previous_manager" | head -n 1)
    restore=""
    case "$needs" in
      968edda6907ff6fe45acfbde172ba40e7d32de98d33ec759a6e928c2573f76cf) restore="$ROOT/update.sh.before-network";;
      5f0f09b89057d017f6093de7a92904d5e07c4f8ae850d1136cb6401a8e3cfae3) restore="$ROOT/update.sh.before-network-hotfix";;
      f7eada3a5858951d85b860965a7343ef3d23fa38c9f635dd023e373d8c2f2028) restore="$ROOT/update.sh.before-tar-release";;
      2f948ba2382473eccb59ec55985e7d6b650c3742c2e6cd7b22939336a5bfe69d) restore="$ROOT/update.sh.before-tar-hotfix";;
      9714c255d54097313c118125142df3341dc9592ef9fbf01046b7ec2d94e3aec6) restore="$ROOT/update.sh.before-030";;
    esac
    if [ -n "$restore" ] && [ "$(sha256sum "$ROOT/update.sh" | cut -d' ' -f1)" != "$needs" ]; then
      [ -f "$restore" ] && [ ! -L "$restore" ] && [ "$(sha256sum "$restore" | cut -d' ' -f1)" = "$needs" ] || exit 3
      pointer=$(mktemp "$ROOT/.rollback-updater.XXXXXX")
      cat "$restore" > "$pointer"; chmod 755 "$pointer"
    fi
  fi
  switch_version "$prev"
  if [ -n "$pointer" ]; then
    mv -f -- "$pointer" "$ROOT/update.sh"; pointer=""
  fi
  : >> "$ROOT/auto-update.disabled"
  printf 'Rolled back to %s; automatic update offers disabled\n' "$prev"
  exit 0
fi
case "$action" in
  --check) [ "$#" -eq 0 ] || exit 2; [ ! -e "$ROOT/auto-update.disabled" ] || exit 0;;
  --check-manual) [ "$#" -eq 0 ] || exit 2;;
  --apply) [ "$#" -eq 3 ] || exit 2; expected_version=$1; expected_hash=$2; expected_size=$3; lock_update;;
  *) exit 2;;
esac
# Prefer IPv4 on handheld networks with broken AAAA resolution.
# Retry normally only for address/connection timeouts; keep TLS verification.
fetch_https(){
  if curl -4 "$@"; then return 0; else rc=$?; fi
  case "$rc" in 6|7|28) curl "$@";; *) return "$rc";; esac
}
for tool in curl sha256sum gzip tar grep awk cmp; do command -v "$tool" >/dev/null || exit 2; done
manifest=$(mktemp "$ROOT/.manifest.XXXXXX")
fetch_https --fail --location --silent --show-error --proto '=https' --proto-redir '=https' --connect-timeout 4 --max-time 8 --max-filesize 4096 -o "$manifest" "$BASE/release.tsv"
[ "$(wc -c < "$manifest" | tr -d ' ')" -le 4096 ] || exit 2
[ "$(sed -n '1p' "$manifest")" = "$(printf 'ANBERHUB-RELEASE\t1')" ] || exit 2
awk -F '\t' 'NR==2 && NF==3 {ok=1} END{exit !(NR==2&&ok)}' "$manifest" || exit 2
IFS="$(printf '\t')" read -r version hash size <<END
$(sed -n '2p' "$manifest")
END
valid_version "$version" || exit 2
[ "${#hash}" -eq 64 ] || exit 2
case "$hash" in *[!0-9a-f]*) exit 2;; esac
case "$size" in ''|*[!0-9]*) exit 2;; esac
[ "${#size}" -le 8 ] && [ "$size" -gt 0 ] && [ "$size" -le 20971520 ] || exit 2
newer=$(awk -v v="$version" -v c="$current" 'BEGIN{split(v,a,".");split(c,b,".");for(i=1;i<=3;i++){if(a[i]+0>b[i]+0){print 1;exit}if(a[i]+0<b[i]+0){print 0;exit}}print 0}')
if [ "$action" != --apply ]; then
  [ "$newer" = 1 ] || exit 0
  printf 'ANBERHUB-UPDATE\t1\n%s\t%s\t%s\t%s\n' "$current" "$version" "$hash" "$size"
  exit 0
fi
# Re-fetch and compare the exact manifest offered to the player. A changed
# release needs another confirmation; an outdated version cannot be applied.
[ "$newer" = 1 ] && [ "$version" = "$expected_version" ] && [ "$hash" = "$expected_hash" ] && [ "$size" = "$expected_size" ] || exit 6
target="$ROOT/versions/$version"
reuse=0
if [ -e "$target" ] || [ -L "$target" ]; then
  [ -d "$target" ] && [ ! -L "$target" ] && [ -f "$target/.anberhub-owned" ] && [ ! -L "$target/.anberhub-owned" ] && [ "$(cat "$target/.anberhub-owned")" = "$version" ] || exit 3
  reuse=1
fi
[ ! -L "$ROOT/previous" ] || exit 3
archive=$(mktemp "$ROOT/.release.XXXXXX")
fetch_https --fail --location --silent --show-error --proto '=https' --proto-redir '=https' --connect-timeout 5 --max-time 90 --max-filesize "$size" -o "$archive" "$BASE/anberhub-$version.tar.gz"
[ "$(wc -c < "$archive" | tr -d ' ')" = "$size" ] || exit 5
[ "$(sha256sum "$archive" | cut -d' ' -f1)" = "$hash" ] || exit 5
# Some handheld BusyBox builds omit compressed-tar support (-z).
# The compressed bytes were already verified. Bound decompression on disk.
plain_tar=$(mktemp "$ROOT/.archive-tar.XXXXXX")
(ulimit -f 65536; gzip -dc "$archive" > "$plain_tar") || exit 5
[ "$(wc -c < "$plain_tar" | tr -d ' ')" -le 67108864 ] || exit 5
[ "$(tar -tf "$plain_tar" | LC_ALL=C sort)" = "$(printf 'anberhub\ncatalog.tsv\nmanage.sh')" ] || exit 5
stage=$(mktemp -d "$ROOT/versions/.stage.XXXXXX")
for file in anberhub manage.sh catalog.tsv; do tar -xOf "$plain_tar" "$file" > "$stage/$file"; [ -s "$stage/$file" ] || exit 5; done
[ "$(sed -n '1p' "$stage/catalog.tsv")" = "$(printf 'ANBERHUB\t1')" ] || exit 5
chmod 755 "$stage/anberhub" "$stage/manage.sh"
printf '%s\n' "$version" > "$stage/.anberhub-owned"
# Never interrupt the atomic pointer transition after a complete archive is verified.
trap '' HUP INT TERM
[ "$(cat "$ROOT/current")" = "$current" ] || exit 3
if [ "$reuse" = 1 ]; then
  [ -d "$target" ] && [ ! -L "$target" ] || exit 3
  for file in anberhub manage.sh catalog.tsv .anberhub-owned; do
    [ -f "$target/$file" ] && [ ! -L "$target/$file" ] && cmp -s "$stage/$file" "$target/$file" || exit 3
  done
else
  [ ! -e "$target" ] && [ ! -L "$target" ] || exit 3
  mv "$stage" "$target"; stage=""
fi
switch_version "$version"
if [ -f "$ROOT/auto-update.disabled" ] && [ ! -L "$ROOT/auto-update.disabled" ]; then rm -f -- "$ROOT/auto-update.disabled" || true; fi
for path in "$ROOT"/versions/*; do
  [ -d "$path" ] && [ ! -L "$path" ] || continue
  v=$(basename "$path"); valid_version "$v" || continue
  [ "$v" != "$version" ] && [ "$v" != "$current" ] || continue
  [ -f "$path/.anberhub-owned" ] && [ ! -L "$path/.anberhub-owned" ] && [ "$(cat "$path/.anberhub-owned")" = "$v" ] || continue
  rm -f -- "$path/anberhub" "$path/manage.sh" "$path/catalog.tsv" "$path/.anberhub-owned" || true
  rmdir "$path" 2>/dev/null || true
done
printf 'Updated AnberHub to %s\n' "$version"
