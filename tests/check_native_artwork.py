#!/usr/bin/env python3
"""Exercise native loader against a local fixture; never hits upstream."""
import os,subprocess,sys,tempfile
from pathlib import Path
root=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix="anberhub-artwork-") as tmp:
    tmp=Path(tmp);bin=tmp/"bin";bin.mkdir()
    curl=bin/"curl"
    curl.write_text("""#!/bin/sh
set -eu
family=auto
source=unknown
while [ "$#" -gt 0 ]; do
  case "$1" in
    -4) family=ipv4;;
    -o) out="$2";shift;;
    'https://oldbits.net/media/covers/alienhominid_lb.webp') source=oldbits;;
    'https://raw.githubusercontent.com/PortsMaster/PortMaster-New/refs/heads/main/ports/sprout/cover.png') source=portmaster;;
    'https://raw.githubusercontent.com/libretro-thumbnails/Nintendo_-_Nintendo_Entertainment_System/master/Named_Boxarts/Metroid%20%28USA%29.png') source=rom;;
    https://*) exit 4;;
  esac
  shift
done
[ "$source" != unknown ] || exit 4
printf '%s %s\n' "$source" "$family" >> "$ROM_ART_LOG"
if [ "$source" != oldbits ] && [ "$family" = ipv4 ]; then exit 6; fi
cp "$FIXTURE" "$out"
""")
    curl.chmod(0o755)
    bad=tmp/"broken.cover";bad.write_bytes(b"not a valid image"*3)
    fixture=root/"docs/covers/everlastingsummer.webp"
    env=dict(os.environ,PATH=str(bin)+":"+os.environ["PATH"],FIXTURE=str(fixture),ROM_ART_LOG=str(tmp/"families.log"))
    subprocess.run([sys.argv[1] if len(sys.argv)>1 else str(root/"build/host/anberhub_artwork_test"),str(fixture),str(root/"docs/preview.png"),str(bad)],env=env,check=True,timeout=45)
    assert (tmp/"families.log").read_text().splitlines() == ["oldbits ipv4", "portmaster ipv4", "portmaster auto", "rom ipv4", "rom auto"]
