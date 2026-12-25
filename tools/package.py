#!/usr/bin/env python3
"""Package our own verified ARM binary and catalog only."""
import argparse, base64, gzip, hashlib, io, tarfile, zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
VERSION="0.2.14"
def add_zip(z,path,content,executable=False):
    i=zipfile.ZipInfo(path,(2026,1,1,0,0,0));i.create_system=3;i.external_attr=(0o100755 if executable else 0o100644)<<16
    i.compress_type=zipfile.ZIP_DEFLATED;z.writestr(i,content)
def build_manager():
    """Return the exact self-contained manager used by a release."""
    manager=(ROOT/"device/manage.sh").read_bytes().replace(b"\r\n",b"\n")
    # Embed the pure-Python on-device backend in manage.sh, preserving the existing
    # three-member updater format. No game files or downloaded store clients are bundled.
    buffer=io.BytesIO()
    with zipfile.ZipFile(buffer,"w",compression=zipfile.ZIP_DEFLATED) as store:
        # Keep the existing three-entry outer update archive; importable modules and
        # the default system registry are embedded in its manage.sh Python payload.
        store.writestr("__main__.py","import sys\nfrom store_install import main\nraise SystemExit(main(sys.argv[1:]))\n")
        for module in ("store_install.py","providers.py","archive_reader.py","source_bridge.py",
                       "systems.py","systems.json","rom_install.py","rom_sources.py","rom_launch.py"):
            store.writestr(module,(ROOT/"device"/module).read_bytes())
        for module in ("recipes.py","link_core.py","store_discovery.py","transport.py"):
            store.writestr(module,(ROOT/"link"/module).read_bytes())
    encoded=base64.b64encode(buffer.getvalue()).decode("ascii")
    marker=b'  exec python3 "$(dirname -- "$0")/store_install.py" "$@" # EMBED_STORE_BACKEND'
    assert manager.count(marker)==1
    bootstrap=("  exec python3 - \"$@\" <<'ANBERHUB_OWNED_STORE'\n"
        "import base64, pathlib, runpy, sys, tempfile\n"
        "with tempfile.TemporaryDirectory(prefix='anberhub-store-code-') as d:\n"
        "    p=pathlib.Path(d)/'store.pyz'; p.write_bytes(base64.b64decode('"+encoded+"'))\n"
        "    sys.argv[0]=str(p); sys.path.insert(0,str(p)); runpy.run_path(str(p),run_name='__main__')\n"
        "ANBERHUB_OWNED_STORE").encode("ascii")
    manager=manager.replace(marker,bootstrap)
    # The update archive retains three members: embed the new root updater
    # in the verified manager so known legacy installs can migrate in-place.
    updater=(ROOT/"device/update.sh").read_bytes().replace(b"\r\n",b"\n")
    hm=b"""  wanted=$(sha256sum "$(dirname -- "$0")/update.sh" | cut -d' ' -f1) # EMBED_UPDATER_HASH"""
    bm=b'    cat "$(dirname -- "$0")/update.sh" > "$tmp" # EMBED_UPDATER_BODY'
    assert manager.count(hm)==manager.count(bm)==1 and b'ANBERHUB_UPDATER_V2' not in updater
    manager=manager.replace(hm,b'  wanted='+hashlib.sha256(updater).hexdigest().encode("ascii"))
    manager=manager.replace(bm,b"    cat > \"$tmp\" <<'ANBERHUB_UPDATER_V2'\n"+updater+b"ANBERHUB_UPDATER_V2")

    notices=(ROOT/"THIRD_PARTY_NOTICES.txt").read_bytes().replace(b"\r\n",b"\n")
    return manager+b"\n# Embedded font attribution:\n"+b"\n".join(b"# "+line for line in notices.splitlines())+b"\n"

def write_update_archive(release,files):
    """Serialize the three existing update members; caller verifies the binary."""
    if set(files)!={"anberhub","catalog.tsv","manage.sh"}:raise ValueError("Invalid update archive members")
    with release.open("wb") as stream:
        with gzip.GzipFile(filename="",fileobj=stream,mode="wb",mtime=0) as compressed:
            with tarfile.open(fileobj=compressed,mode="w") as tar:
                for name,content in sorted(files.items()):
                    i=tarfile.TarInfo(name);i.size=len(content);i.mode=0o755 if name!="catalog.tsv" else 0o644;i.mtime=0;tar.addfile(i,io.BytesIO(content))

def main():
    parser=argparse.ArgumentParser();parser.add_argument("--out",type=Path,default=ROOT/"docs/download");args=parser.parse_args()
    binary=(ROOT/"build/arm64/anberhub").read_bytes()
    if binary[:4]!=b"\x7fELF" or int.from_bytes(binary[18:20],"little")!=183: raise ValueError("Expected AArch64 ELF")
    files={"anberhub":binary,"manage.sh":build_manager(),"catalog.tsv":(ROOT/"docs/catalog.tsv").read_bytes().replace(b"\r\n",b"\n")}
    notices=(ROOT/"THIRD_PARTY_NOTICES.txt").read_bytes().replace(b"\r\n",b"\n")
    out=args.out;out.mkdir(parents=True,exist_ok=True)
    release=out/f"anberhub-{VERSION}.tar.gz"
    write_update_archive(release,files)
    raw=release.read_bytes()
    (out/"release.tsv").write_text(f"ANBERHUB-RELEASE\t1\n{VERSION}\t{hashlib.sha256(raw).hexdigest()}\t{len(raw)}\n",encoding="ascii",newline="\n")
    with zipfile.ZipFile(out/"AnberHub-muOS-preview.zip","w") as z:
        add_zip(z,"AnberHub.sh",(ROOT/"device/AnberHub.sh").read_bytes().replace(b"\r\n",b"\n"),True)
        add_zip(z,"anberhub/update.sh",(ROOT/"device/update.sh").read_bytes().replace(b"\r\n",b"\n"),True)
        add_zip(z,"anberhub/current",(VERSION+"\n").encode())
        add_zip(z,"anberhub/THIRD_PARTY_NOTICES.txt",notices)
        base=f"anberhub/versions/{VERSION}/"
        for name,content in files.items():add_zip(z,base+name,content,name!="catalog.tsv")
        add_zip(z,base+".anberhub-owned",(VERSION+"\n").encode())
    print("Packaged", VERSION, release.stat().st_size, "bytes")
if __name__=="__main__":main()
