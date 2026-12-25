#!/usr/bin/env python3
"""Exercise native loader against a local fixture; never hits upstream."""
import os,subprocess,tempfile
from pathlib import Path
root=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix="anberhub-artwork-") as tmp:
    tmp=Path(tmp);bin=tmp/"bin";bin.mkdir()
    curl=bin/"curl"
    curl.write_text("""#!/bin/sh
set -eu
family=auto
rom=0
while [ "$#" -gt 0 ]; do
  case "$1" in -4) family=ipv4;; -o) out="$2";shift;; https://*) [ "$1" = 'https://oldbits.net/media/covers/alienhominid_lb.webp' ] || [ "$1" = 'https://raw.githubusercontent.com/libretro-thumbnails/Nintendo_-_Nintendo_Entertainment_System/master/Named_Boxarts/Metroid%20%28USA%29.png' ] || exit 4; case "$1" in *libretro-thumbnails*) rom=1;; esac;; esac
  shift
done
if [ "$rom" = 1 ]; then
  printf '%s\n' "$family" >> "$ROM_ART_LOG"
  [ "$family" != ipv4 ] || exit 6
fi
cp "$FIXTURE" "$out"
""")
    curl.chmod(0o755)
    bad=tmp/"broken.cover";bad.write_bytes(b"not a valid image"*3)
    fixture=root/"docs/covers/everlastingsummer.webp"
    env=dict(os.environ,PATH=str(bin)+":"+os.environ["PATH"],FIXTURE=str(fixture),ROM_ART_LOG=str(tmp/"families.log"))
    subprocess.run([str(root/"build/host/anberhub_artwork_test"),str(fixture),str(root/"docs/preview.png"),str(bad)],env=env,check=True)
    assert (tmp/"families.log").read_text().splitlines() == ["ipv4", "auto"]
