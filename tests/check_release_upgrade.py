#!/usr/bin/env python3
"""Check an actual published preview upgrade with a local curl stand-in."""
import hashlib,io,os,subprocess,tempfile,zipfile,sys
from pathlib import Path
repo=Path(__file__).resolve().parents[1]
old_ref=sys.argv[1] if len(sys.argv)>1 else "HEAD"
release=Path(sys.argv[2]) if len(sys.argv)>2 else repo/"docs/download"
previous=subprocess.check_output(["git","-C",str(repo),"show",old_ref+":docs/download/AnberHub-muOS-preview.zip"])
with tempfile.TemporaryDirectory(prefix="anberhub-release-") as tmp:
    root=Path(tmp)
    with zipfile.ZipFile(io.BytesIO(previous)) as z:z.extractall(root)
    app=root/"anberhub";old=(app/"current").read_text().strip()
    old_binary=(app/"versions"/old/"anberhub").read_bytes()
    version,hashval,size=(release/"release.tsv").read_text().splitlines()[1].split("\t")
    assert version!=old
    raw=(release/f"anberhub-{version}.tar.gz").read_bytes()
    assert len(raw)==int(size) and hashlib.sha256(raw).hexdigest()==hashval
    (app/"artwork-cache").mkdir();keep=app/"artwork-cache"/"keep";keep.write_bytes(b"untouched")
    bin=root/"bin";bin.mkdir();fake=bin/"curl"
    fake.write_text("""#!/bin/sh
set -eu
while [ "$#" -gt 0 ]; do case "$1" in -o) out="$2";shift;; https://*) url="$1";; esac;shift;done
cp "$FIXTURES/$(basename "$url")" "$out"
""");fake.chmod(0o755)
    env=dict(os.environ,PATH=str(bin)+":"+os.environ["PATH"],FIXTURES=str(release.resolve()))
    def manage(v, *args):
        return subprocess.check_output(["sh",app/"versions"/v/"manage.sh",args[0],app,*args[1:]],
                                       text=True,env=env,timeout=30)
    # Since v2 a bare invocation must never install. Follow the actual UI handshake.
    subprocess.run(["sh",app/"update.sh"],check=True,env=env,timeout=10)
    assert (app/"current").read_text().strip()==old
    offer=manage(old,"update-check-manual").splitlines()
    assert offer==["ANBERHUB-UPDATE\t1","\t".join((old,version,hashval,size))],offer
    manage(old,"update-apply",version,hashval,size)
    assert (app/"current").read_text().strip()==version
    assert (app/"versions"/version/"anberhub").read_bytes()==(repo/"build/arm64/anberhub").read_bytes()
    assert (app/"versions"/old/"anberhub").read_bytes()==old_binary
    assert keep.read_bytes()==b"untouched"
    assert b"libwebp" in (app/"versions"/version/"manage.sh").read_bytes()
    assert not manage(version,"update-check")
    assert (app/"update.sh").read_bytes()==(repo/"device/update.sh").read_bytes().replace(b"\r\n",b"\n")
    subprocess.run(["sh",str(app/"update.sh"),"--rollback"],check=True,env=env)
    assert (app/"current").read_text().strip()==old
    assert (app/"auto-update.disabled").exists()
    assert not manage(old,"update-check")
    assert keep.read_bytes()==b"untouched"
    print(f"Actual {old} -> {version} upgrade and rollback, existing cache retained: PASS")
