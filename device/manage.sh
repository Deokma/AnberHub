#!/bin/sh
# Official PortMaster package installation and Deokma preview downloads.
set -eu
action="$1"; shift
# Use only the already-installed official HarbourMaster, never unpack a port ourselves.
# Status 11 means safely queued, 12 means installer failed and the verified ZIP is kept.
phase=""
phase_set(){
  [ -n "$phase" ] || return 0
  [ ! -L "$phase" ] && [ ! -d "$phase" ] || return 2
  phase_tmp=$(mktemp "$(dirname -- "$phase")/.anberhub-phase.XXXXXX") || return 7
  if printf '%s\n' "$1" > "$phase_tmp" && mv -f -- "$phase_tmp" "$phase"; then return 0; fi
  rm -f -- "$phase_tmp"
  return 7
}
# Publish *only* the generated temporary basename. The UI can stat that file
# inside the confirmed destination without following arbitrary paths or links.
progress=""
progress_publish(){
  [ -n "$phase" ] || return 0
  pdir=$(dirname -- "$phase")
  target="$pdir/.anberhub-download-progress"
  [ ! -L "$target" ] && [ ! -d "$target" ] || return 0
  marker=$(mktemp "$pdir/.anberhub-progress.XXXXXX") || return 0
  if printf 'ANBERHUB-DOWNLOAD\t1\n%s\n' "$(basename -- "$1")" > "$marker" &&
     mv -f -- "$marker" "$target"; then progress="$target"; else rm -f -- "$marker"; fi
  return 0
}
progress_cleanup(){ [ -z "$progress" ] || rm -f -- "$progress"; }

install_verified_port(){
  archive="$1"
  pm=""
  for candidate in /mnt/mmc/MUOS/PortMaster /mnt/sdcard/MUOS/PortMaster /opt/system/Tools/PortMaster /opt/tools/PortMaster; do
    if [ -f "$candidate/harbourmaster" ] && [ ! -L "$candidate/harbourmaster" ]; then pm="$candidate"; break; fi
  done
  [ -n "$pm" ] || { phase_set queued; return 11; }
  # From this point cancellation could interrupt PortMaster while it writes files.
  # Ignore cancellation signals until the official installer has returned.
  trap '' HUP INT TERM
  phase_set installing
  if (cd "$pm"; export PATH="/opt/python/bin:$pm/muos:$PATH"; export LD_LIBRARY_PATH="/opt/python/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"; python3 "$pm/harbourmaster" --no-check --no-colour install "$archive") > "$phase.log" 2>&1; then
    # Verify the exact package in HarbourMaster's own installed (not unknown/broken) list.
    listing=$(cd "$pm"; export PATH="/opt/python/bin:$pm/muos:$PATH"; export LD_LIBRARY_PATH="/opt/python/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"; python3 "$pm/harbourmaster" --offline --no-colour ports 2>> "$phase.log") || { phase_set unverified; return 12; }
    printf '\n%s\n' "$listing" >> "$phase.log"
    printf '%s\n' "$listing" | awk -v wanted="$name" 'tolower($0)=="installed ports:" {ok=1;next} tolower($0)~/^(unknown|broken) ports:/ {ok=0;next} ok && tolower($0)=="- "tolower(wanted) {found=1} END{exit !found}' || { phase_set unverified; return 12; }
    if [ -e "$archive" ]; then
      [ -f "$archive" ] && [ ! -L "$archive" ] && [ "$(wc -c < "$archive" | tr -d ' ')" = "$size" ] && [ "$(md5sum "$archive" | cut -d' ' -f1)" = "$hash" ] || { phase_set conflict; return 3; }
      rm -f -- "$archive" || { phase_set cleanup; return 13; }
    fi
    phase_set installed
    return 0
  fi
  phase_set installer_failed
  return 12
}
case "$action" in
update-check|update-check-manual|update-apply)
  root="$1"; shift
  [ -d "$root" ] && [ ! -L "$root" ] && [ -f "$root/current" ] && [ ! -L "$root/current" ] || exit 2
  updater="$root/update.sh"
  [ -f "$updater" ] && [ ! -L "$updater" ] || exit 3
  wanted=$(sha256sum "$(dirname -- "$0")/update.sh" | cut -d' ' -f1) # EMBED_UPDATER_HASH
  current_hash=$(sha256sum "$updater" | cut -d' ' -f1)
  if [ "$current_hash" != "$wanted" ]; then
    # Migrate only the known old shipped updater, not a customized user script.
    case "$current_hash" in
      a6df1b5e7a6a0d4de31ba3226d9a0def7b1e052052ae7908549ac481f751155a) backup="$root/update.sh.before-prompt";;
      968edda6907ff6fe45acfbde172ba40e7d32de98d33ec759a6e928c2573f76cf) backup="$root/update.sh.before-network";;
      5f0f09b89057d017f6093de7a92904d5e07c4f8ae850d1136cb6401a8e3cfae3) backup="$root/update.sh.before-network-hotfix";;
      f7eada3a5858951d85b860965a7343ef3d23fa38c9f635dd023e373d8c2f2028) backup="$root/update.sh.before-tar-release";;
      2f948ba2382473eccb59ec55985e7d6b650c3742c2e6cd7b22939336a5bfe69d) backup="$root/update.sh.before-tar-hotfix";;
      9714c255d54097313c118125142df3341dc9592ef9fbf01046b7ec2d94e3aec6) backup="$root/update.sh.before-030";;
      *) exit 3;;
    esac
    tmp=$(mktemp "$root/.updater-v2.XXXXXX")
    trap 'rm -f -- "$tmp"' EXIT
    cat "$(dirname -- "$0")/update.sh" > "$tmp" # EMBED_UPDATER_BODY
    [ "$(sha256sum "$tmp" | cut -d' ' -f1)" = "$wanted" ] || exit 5
    [ ! -L "$updater" ] && [ "$(sha256sum "$updater" | cut -d' ' -f1)" = "$current_hash" ] || exit 3
    [ ! -L "$backup" ] || exit 3
    if [ ! -e "$backup" ]; then cp -n -- "$updater" "$backup" || exit 7; fi
    [ -f "$backup" ] && [ "$(sha256sum "$backup" | cut -d' ' -f1)" = "$current_hash" ] || exit 3
    chmod 755 "$tmp"
    mv -f -- "$tmp" "$updater"
    trap - EXIT
  fi
  exec /bin/sh "$updater" "--${action#update-}" "$@"
  ;;
store)
  export PATH="/opt/python/bin:$PATH"
  export LD_LIBRARY_PATH="/opt/python/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
  exec python3 "$(dirname -- "$0")/store_install.py" "$@" # EMBED_STORE_BACKEND
  ;;
refresh)
  catalog="$1"
  [ ! -L "$catalog.next" ] && [ ! -d "$catalog.next" ] || exit 3
  tmp=$(mktemp "$(dirname -- "$catalog")/.anberhub-catalog.XXXXXX") || exit 7
  trap 'rm -f -- "$tmp"' EXIT
  trap 'exit 130' HUP INT TERM
  curl --fail --location --silent --show-error --proto '=https' --proto-redir '=https' --connect-timeout 15 --max-time 60 --max-filesize 12582912 -o "$tmp" 'https://deokma.github.io/AnberHub/catalog.tsv' || exit 10
  [ -s "$tmp" ] && [ "$(wc -c < "$tmp" | tr -d ' ')" -le 12582912 ] || exit 5
  mv -f -- "$tmp" "$catalog.next" || exit 7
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
queue|install|own)
  dest="$1"; name="$2"; url="$3"; size="$4"; hash="$5"
  if [ "$action" = install ] || { [ "$action" = own ] && [ -n "${6:-}" ]; }; then
    phase="${6:-}"
    [ -n "$phase" ] && [ "$(basename -- "$phase")" = .anberhub-install-state ] && [ -d "$(dirname -- "$phase")" ] && [ ! -L "$phase" ] && [ ! -L "$phase.log" ] || exit 2
    phase_set downloading
  fi
  case "$name" in ''|*[!A-Za-z0-9._+-]*|.*|*/*) exit 2;; *.zip) ;; *) exit 2;; esac
  case "$size" in ''|*[!0-9]*) exit 2;; esac
  case "$hash" in ''|*[!0-9a-f]*) exit 2;; esac
  if [ "$action" != own ]; then
    case "$url" in https://github.com/PortsMaster/PortMaster-New/releases/download/*/"$name"|https://github.com/PortsMaster/PortMaster-Releases/releases/download/*/"$name") ;; *) exit 2;; esac
    [ "$size" -gt 0 ] && [ "$size" -le 4294967296 ] && [ "$(printf '%s' "$hash" | wc -c)" -eq 32 ] || exit 2
    [ -d "$dest" ] || exit 2
  else
    case "$name:$url" in
      everlastingsummer.zip:https://deokma.github.io/AnberHub/download/ports/everlastingsummer.zip) ;;
      tinybunny.zip:https://deokma.github.io/AnberHub/download/ports/tinybunny.zip) [ "$size" = 38516 ] && [ "$hash" = 5353f4c4462c52e4ae107d1195912393442da34c5f6970485ebf0827999f96c4 ] || exit 2;;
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
      phase_set downloaded
      exit 0
    fi
    if [ "$action" = install ] && [ "$(wc -c < "$dest/$name" | tr -d ' ')" = "$size" ] && [ "$(md5sum "$dest/$name" | cut -d' ' -f1)" = "$hash" ]; then
      install_verified_port "$dest/$name"; exit $?
    fi
    exit 3
  fi
  available=$(df -Pk "$dest" | awk 'END {print $4}')
  [ "$available" -gt $(( size / 1024 + 16384 )) ] || exit 4
  tmp=$(mktemp "$dest/.anberhub.XXXXXX") || exit 7
  trap 'rm -f -- "$tmp"; progress_cleanup' EXIT
  trap 'exit 130' HUP INT TERM
  progress_publish "$tmp"
  curl --fail --location --silent --show-error --proto '=https' --proto-redir '=https' --connect-timeout 15 --max-time 1800 --max-filesize "$size" -o "$tmp" "$url" || exit 10
  phase_set checking
  [ "$(wc -c < "$tmp" | tr -d ' ')" = "$size" ] || exit 5
  if [ "$action" != own ]; then actual=$(md5sum "$tmp" | cut -d' ' -f1); else actual=$(sha256sum "$tmp" | cut -d' ' -f1); fi
  [ "$actual" = "$hash" ] || exit 5
  [ ! -e "$dest/$name" ] || exit 3
  mv -n -- "$tmp" "$dest/$name" || exit 7
  [ ! -e "$tmp" ] || exit 3
  if [ "$action" = install ]; then install_verified_port "$dest/$name"; else phase_set downloaded; fi
  ;;
*) exit 2;;
esac
