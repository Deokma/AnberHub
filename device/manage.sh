#!/bin/sh
# Official PortMaster package queueing and Deokma preview downloads only.
set -eu
action="$1"; shift
case "$action" in
refresh)
  catalog="$1"
  curl --fail --location --silent --show-error --proto '=https' --proto-redir '=https' --max-time 60 --max-filesize 12582912 -o "$catalog.next" 'https://deokma.github.io/AnberHub/catalog.tsv'
  ;;
sonic-update)
  dest="$1"
  # This command accepts no arbitrary URL or executable from catalogue metadata.
  case "$(basename -- "$dest")" in sonicdx|sonicdx-r10-test) ;; *) exit 2;; esac
  [ -d "$dest" ] && [ ! -L "$dest" ] || exit 2
  bin="$dest/sonic-dx.aarch64"
  prev="$dest/sonic-dx.aarch64.before-r12"
  [ -f "$bin" ] && [ ! -L "$bin" ] || exit 2
  expected=12120100785a9715d9d5481fbc6cba84d171df988b693ba36e5c47a9eab83e56
  old=$(sha256sum "$bin" | cut -d' ' -f1)
  [ "$old" != "$expected" ] || exit 0
  case "$old" in
    444cf9482b4cc51976b16ed92fe7a835269e0a9b0cc6251bf3f7f96f7fc132cd|c3ecf8eb684d17643c88c486644c07b5a72eca629878a052e88b97495589dcbc|798e7d18e3d6985b133fcef2e7416c261be11d4a1ba747143bd7ec464987e55e|b81e37c9f54252b05b644a12b1d6d21a984428c75ca9988168288398c14c9ebf) ;;
    *) exit 6;;
  esac
  [ ! -L "$prev" ] || exit 3
  if [ -e "$prev" ]; then
    [ -f "$prev" ] && [ "$(sha256sum "$prev" | cut -d' ' -f1)" = "$old" ] || exit 3
  fi
  available=$(df -Pk "$dest" | awk 'END {print $4}')
  [ "$available" -gt 32768 ] || exit 4
  tmp=$(mktemp "$dest/.anberhub-sonic.XXXXXX") || exit 7
  backup=""
  cleanup(){ rm -f -- "$tmp"; [ -z "$backup" ] || rm -f -- "$backup"; }
  trap cleanup EXIT
  trap 'exit 130' HUP INT TERM
  curl --fail --location --silent --show-error --proto '=https' --proto-redir '=https' --connect-timeout 15 --max-time 180 --max-filesize 5514944 -o "$tmp" 'https://deokma.github.io/AnberHub/download/ports/sonic-dx-r12-ui-cache.aarch64' || exit 10
  [ "$(wc -c < "$tmp" | tr -d ' ')" = 5514944 ] || exit 5
  [ "$(sha256sum "$tmp" | cut -d' ' -f1)" = "$expected" ] || exit 5
  chmod 755 "$tmp" || exit 7
  [ "$(sha256sum "$bin" | cut -d' ' -f1)" = "$old" ] || exit 3
  if [ ! -e "$prev" ]; then
    backup=$(mktemp "$dest/.anberhub-backup.XXXXXX") || exit 7
    cp -- "$bin" "$backup" || exit 7
    [ "$(sha256sum "$backup" | cut -d' ' -f1)" = "$old" ] || exit 5
    chmod 755 "$backup" || exit 7
    mv -n -- "$backup" "$prev" || exit 7
    [ ! -e "$backup" ] || exit 3
  fi
  [ "$(sha256sum "$prev" | cut -d' ' -f1)" = "$old" ] || exit 5
  # The existing executable is replaced atomically only after backup is verified.
  mv -f -- "$tmp" "$bin" || exit 7
  ;;
queue|own)
  dest="$1"; name="$2"; url="$3"; size="$4"; hash="$5"
  case "$name" in ''|*[!A-Za-z0-9._+-]*|.*|*/*) exit 2;; *.zip) ;; *) exit 2;; esac
  case "$size" in ''|*[!0-9]*) exit 2;; esac
  case "$hash" in ''|*[!0-9a-f]*) exit 2;; esac
  if [ "$action" = queue ]; then
    case "$url" in https://github.com/PortsMaster/PortMaster-New/releases/download/*/"$name"|https://github.com/PortsMaster/PortMaster-Releases/releases/download/*/"$name") ;; *) exit 2;; esac
    [ "$size" -gt 0 ] && [ "$size" -le 4294967296 ] && [ "$(printf '%s' "$hash" | wc -c)" -eq 32 ] || exit 2
    [ -d "$dest" ] || exit 2
  else
    case "$name:$url" in
      everlastingsummer.zip:https://deokma.github.io/AnberHub/download/ports/everlastingsummer.zip) ;;
      sonicdx-muos-r11-author-preview.zip:https://github.com/Deokma/SonicDXRecomp/releases/download/r11-preview/sonicdx-muos-r11-author-preview.zip) ;;
      sonicdx-muos-r12-ui-cache-preview.zip:https://deokma.github.io/AnberHub/download/ports/sonicdx-muos-r12-ui-cache-preview.zip) [ "$size" = 2411578 ] && [ "$hash" = d5e19f7d8a5851a871d21bc0791faaab4e8eeb67197fa84a75bc2ffcaf15fad1 ] || exit 2;;
      *) exit 2;;
    esac
    [ "$size" -gt 0 ] && [ "$size" -le 104857600 ] && [ "$(printf '%s' "$hash" | wc -c)" -eq 64 ] || exit 2
    mkdir -p -- "$dest" || exit 7
  fi
  if [ -e "$dest/$name" ]; then
    # Repeated use must not look like a network failure. Keep unequal files untouched.
    [ -f "$dest/$name" ] && [ ! -L "$dest/$name" ] || exit 3
    if [ "$action" = own ]; then
      [ "$(wc -c < "$dest/$name" | tr -d ' ')" = "$size" ] &&
      [ "$(sha256sum "$dest/$name" | cut -d' ' -f1)" = "$hash" ] || exit 3
      exit 0
    fi
    exit 3
  fi
  available=$(df -Pk "$dest" | awk 'END {print $4}')
  [ "$available" -gt $(( size / 1024 + 16384 )) ] || exit 4
  tmp=$(mktemp "$dest/.anberhub.XXXXXX") || exit 7
  trap 'rm -f -- "$tmp"' EXIT
  trap 'exit 130' HUP INT TERM
  curl --fail --location --silent --show-error --proto '=https' --proto-redir '=https' --connect-timeout 15 --max-time 1800 --max-filesize "$size" -o "$tmp" "$url" || exit 10
  [ "$(wc -c < "$tmp" | tr -d ' ')" = "$size" ] || exit 5
  if [ "$action" = queue ]; then actual=$(md5sum "$tmp" | cut -d' ' -f1); else actual=$(sha256sum "$tmp" | cut -d' ' -f1); fi
  [ "$actual" = "$hash" ] || exit 5
  [ ! -e "$dest/$name" ] || exit 3
  mv -n -- "$tmp" "$dest/$name" || exit 7
  [ ! -e "$tmp" ] || exit 3
  ;;
*) exit 2;;
esac
