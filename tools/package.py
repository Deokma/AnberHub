#!/usr/bin/env python3
"""Package our own verified ARM binary and catalog only."""
import gzip, hashlib, io, tarfile, zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
VERSION="0.1.7"
def add_zip(z,path,content,executable=False):
    i=zipfile.ZipInfo(path,(2026,1,1,0,0,0));i.create_system=3;i.external_attr=(0o100755 if executable else 0o100644)<<16
    i.compress_type=zipfile.ZIP_DEFLATED;z.writestr(i,content)
def main():
    binary=(ROOT/"build/arm64/anberhub").read_bytes()
    if binary[:4]!=b"\x7fELF" or int.from_bytes(binary[18:20],"little")!=183: raise ValueError("Expected AArch64 ELF")
    files={"anberhub":binary,"manage.sh":(ROOT/"device/manage.sh").read_bytes().replace(b"\r\n",b"\n"),"catalog.tsv":(ROOT/"docs/catalog.tsv").read_bytes().replace(b"\r\n",b"\n")}
    notices=(ROOT/"THIRD_PARTY_NOTICES.txt").read_bytes().replace(b"\r\n",b"\n")
    files["manage.sh"]+=b"\n# Embedded font attribution:\n"+b"\n".join(b"# "+line for line in notices.splitlines())+b"\n"
    out=ROOT/"docs/download";out.mkdir(parents=True,exist_ok=True)
    release=out/f"anberhub-{VERSION}.tar.gz"
    with release.open("wb") as stream:
        with gzip.GzipFile(filename="",fileobj=stream,mode="wb",mtime=0) as compressed:
            with tarfile.open(fileobj=compressed,mode="w") as tar:
                for name,content in sorted(files.items()):
                    i=tarfile.TarInfo(name);i.size=len(content);i.mode=0o755 if name!="catalog.tsv" else 0o644;i.mtime=0;tar.addfile(i,io.BytesIO(content))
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
