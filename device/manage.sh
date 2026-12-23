#!/bin/sh
# Only official package queueing and public metadata. No ROM scraping.
set -eu
action="$1"; shift
case "$action" in
refresh)
  catalog="$1"
  curl --fail --location --silent --show-error --proto '=https' --proto-redir '=https' --max-time 60 --max-filesize 12582912 -o "$catalog.next" 'https://deokma.github.io/AnberHub/catalog.tsv'
  ;;
queue)
  dest="$1"; name="$2"; url="$3"; size="$4"; hash="$5"
  [ -d "$dest" ] || exit 2
  case "$name" in ''|*[!A-Za-z0-9._+-]*|.*|*/*) exit 2;; *.zip) ;; *) exit 2;; esac
  case "$url" in https://github.com/PortsMaster/PortMaster-New/releases/download/*/"$name"|https://github.com/PortsMaster/PortMaster-Releases/releases/download/*/"$name") ;; *) exit 2;; esac
  case "$size" in ''|*[!0-9]*) exit 2;; esac
  case "$hash" in ''|*[!0-9a-f]*) exit 2;; esac
  [ "$size" -gt 0 ] && [ "$size" -le 4294967296 ] && [ "${#hash}" -eq 32 ] || exit 2
  [ ! -e "$dest/$name" ] || exit 3
  available=$(df -Pk "$dest" | awk 'END {print $4}')
  [ "$available" -gt $(( size / 1024 + 16384 )) ] || exit 4
  tmp=$(mktemp "$dest/.anberhub.XXXXXX")
  trap 'rm -f -- "$tmp"' EXIT HUP INT TERM
  curl --fail --location --silent --show-error --proto '=https' --proto-redir '=https' --connect-timeout 15 --max-time 1800 --max-filesize "$size" -o "$tmp" "$url"
  [ "$(wc -c < "$tmp" | tr -d ' ')" = "$size" ] || exit 5
  [ "$(md5sum "$tmp" | cut -d' ' -f1)" = "$hash" ] || exit 5
  [ ! -e "$dest/$name" ] || exit 3
  mv -n -- "$tmp" "$dest/$name"
  [ ! -e "$tmp" ] || exit 3
  ;;
*) exit 2;;
esac
