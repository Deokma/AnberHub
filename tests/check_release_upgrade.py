#!/usr/bin/env python3
"""Check an actual published preview upgrade with a local curl stand-in."""
import hashlib,io,os,subprocess,tempfile,zipfile,sys
from pathlib import Path
repo=Path(__file__).resolve().parents[1]
old_ref=sys.argv[1] if len(sys.argv)>1 else "HEAD"
previous=subprocess.check_output(["git","-C",str(repo),"show",old_ref+":docs/download/AnberHub-muOS-preview.zip"])
with tempfile.TemporaryDirectory(prefix="anberhub-release-") as tmp:
    root=Path(tmp)
    with zipfile.ZipFile(io.BytesIO(previous)) as z:z.extractall(root)
    app=root/"anberhub";old=(app/"current").read_text().strip()
    old_binary=(app/"versions"/old/"anberhub").read_bytes()
    version,hashval,size=(repo/"docs/download/release.tsv").read_text().splitlines()[1].split("\t")
    assert version!=old
    raw=(repo/"docs/download"/f"anberhub-{version}.tar.gz").read_bytes()
    assert len(raw)==int(size) and hashlib.sha256(raw).hexdigest()==hashval
    (app/"artwork-cache").mkdir();keep=app/"artwork-cache"/"keep";keep.write_bytes(b"untouched")
    bin=root/"bin";bin.mkdir();fake=bin/"curl"
    fake.write_text("""#!/bin/sh
set -eu
while [ "$#" -gt 0 ]; do case "$1" in -o) out="$2";shift;; https://*) url="$1";; esac;shift;done
cp "$FIXTURES/$(basename "$url")" "$out"
""");fake.chmod(0o755)
    env=dict(os.environ,PATH=str(bin)+":"+os.environ["PATH"],FIXTURES=str(repo/"docs/download"))
    subprocess.run(["sh",str(app/"update.sh")],check=True,env=env)
    assert (app/"current").read_text().strip()==version
    assert (app/"versions"/version/"anberhub").read_bytes()==(repo/"build/arm64/anberhub").read_bytes()
    assert (app/"versions"/old/"anberhub").read_bytes()==old_binary
    assert keep.read_bytes()==b"untouched"
    assert b"libwebp" in (app/"versions"/version/"manage.sh").read_bytes()
    subprocess.run(["sh",str(app/"update.sh"),"--rollback"],check=True,env=env)
    assert (app/"current").read_text().strip()==old
    assert (app/"auto-update.disabled").exists()
    assert keep.read_bytes()==b"untouched"
    print(f"Actual {old} -> {version} upgrade and rollback, existing cache retained: PASS")
