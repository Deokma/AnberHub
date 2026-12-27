"""Narrow cleanup of the controlled, already removed 2048 test launcher.

This standalone script is sent inline to the verified KNULLI Python 3 shell.
It edits exactly one stale XML element and never serializes the whole document.
"""
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import xml.etree.ElementTree as ET

MAX_XML=2*1024*1024
PORTS="/userdata/roms/ports"
TEST_PATH="./2048.sh"
RECORD=re.compile(rb"(?m)^[ \t]*<game>[ \t]*\r?\n"
                  rb"[ \t]*<path>\./2048\.sh</path>[ \t]*\r?\n"
                  rb"[ \t]*<name>2048</name>[ \t]*\r?\n"
                  rb"[ \t]*<image>\./2048/screenshot\.jpg</image>[ \t]*\r?\n"
                  rb"[ \t]*</game>[ \t]*(?:\r?\n)?")


def _ident(info):
    return f"{info.st_dev}:{info.st_ino}:{info.st_size}:{int(info.st_mtime)}"


def _dir_ident(info):
    return f"{info.st_dev}:{info.st_ino}"


def _plain_directory(path):
    for p in (*reversed(path.parents),path):
        info=p.lstat()
        if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode) or getattr(info,"st_file_attributes",0)&0x400:
            raise ValueError("Unsafe gamelist directory")
    return path.lstat()


def _absent_exact(ports):
    for p in (ports/"2048.sh",ports/"2048",ports/"autoinstall"/"2048.zip"):
        try:
            p.lstat()
        except FileNotFoundError:
            continue
        raise ValueError("Controlled test archive or game still exists; no gamelist change")


def _read(path):
    pre=path.lstat()
    if not stat.S_ISREG(pre.st_mode) or getattr(pre,"st_file_attributes",0)&0x400 or pre.st_size>MAX_XML:
        raise ValueError("Unsafe or oversized gamelist")
    flags=os.O_RDONLY|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_BINARY",0)
    fd=os.open(path,flags)
    with os.fdopen(fd,"rb") as stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or (info.st_dev,info.st_ino)!=(pre.st_dev,pre.st_ino):
            raise ValueError("Gamelist identity changed")
        raw=stream.read(MAX_XML+1)
        after=os.fstat(stream.fileno())
    if (len(raw)>MAX_XML or len(raw)!=info.st_size or info.st_mtime_ns!=after.st_mtime_ns or info.st_size!=after.st_size):
        raise ValueError("Gamelist changed during read")
    return info,raw


def _tree(raw):
    if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper() or b"\x00" in raw:
        raise ValueError("Unsupported XML declaration")
    raw.decode("utf-8","strict")
    root=ET.fromstring(raw)
    if root.tag!="gameList":
        raise ValueError("Unexpected gamelist XML root")
    return root


def _signature(node):
    # Compare XML content of remaining records, ignoring only outer tail
    # indentation that belongs to the exactly removed byte range.
    return (node.tag,tuple(sorted(node.attrib.items())),node.text,
            tuple((_signature(child),child.tail) for child in node))


def remove_exact_2048_record(ports,expected_dir,expected_identity,expected_sha):
    ports=Path(ports).absolute()
    if _dir_ident(_plain_directory(ports))!=expected_dir:
        raise ValueError("Ports directory changed")
    _absent_exact(ports)
    path=ports/"gamelist.xml"
    try:
        info,raw=_read(path)
    except FileNotFoundError:
        return {"removed":False,"reason":"gamelist_absent"}
    before_sha=hashlib.sha256(raw).hexdigest()
    if _ident(info)!=expected_identity or before_sha!=expected_sha:
        raise ValueError("Gamelist changed since inspection; nothing written")
    root=_tree(raw)
    targets=[g for g in root if g.tag=="game" and g.findtext("path")==TEST_PATH]
    if not targets:
        return {"removed":False,"reason":"record_absent","sha256":before_sha}
    if len(targets)!=1:
        raise ValueError("Duplicate 2048 gamelist entries; nothing changed")
    target=targets[0]
    if target.attrib or [(x.tag,x.text) for x in target]!=[
            ("path",TEST_PATH),("name","2048"),("image","./2048/screenshot.jpg")] or any(x.attrib or len(x) for x in target):
        raise ValueError("2048 gamelist metadata is not the exact controlled test record")
    matches=list(RECORD.finditer(raw))
    if len(matches)!=1:
        raise ValueError("Could not isolate exact test bytes; no XML rewrite")
    m=matches[0]
    replacement=raw[:m.start()]+raw[m.end():]
    new_root=_tree(replacement)
    remaining=[_signature(g) for g in root if g is not target]
    if [_signature(g) for g in new_root]!=remaining:
        raise ValueError("Other gamelist records would change")
    after_sha=hashlib.sha256(replacement).hexdigest()
    fd,temp=tempfile.mkstemp(prefix=".anberhub-gamelist-",suffix=".part",dir=ports)
    try:
        with os.fdopen(fd,"wb") as stream:
            if hasattr(os,"fchmod"):
                os.fchmod(stream.fileno(),stat.S_IMODE(info.st_mode))
            else:
                os.chmod(temp,stat.S_IMODE(info.st_mode))
            if hasattr(os,"fchown"):
                own=os.fstat(stream.fileno())
                if (own.st_uid,own.st_gid)!=(info.st_uid,info.st_gid):
                    os.fchown(stream.fileno(),info.st_uid,info.st_gid)
            stream.write(replacement)
            stream.flush()
            os.fsync(stream.fileno())
        # Last possible check before the atomic same-directory replacement;
        # never overwrite a gamelist being concurrently changed by ES.
        if _dir_ident(_plain_directory(ports))!=expected_dir:
            raise ValueError("Ports directory changed before publication")
        _absent_exact(ports)
        current,again=_read(path)
        if (_ident(current)!=expected_identity or current.st_mtime_ns!=info.st_mtime_ns
                or again!=raw or hashlib.sha256(again).hexdigest()!=expected_sha):
            raise ValueError("Gamelist changed before publication")
        os.replace(temp,path)
        temp=None
        _,verified=_read(path)
        if verified!=replacement or hashlib.sha256(verified).hexdigest()!=after_sha:
            raise RuntimeError("Gamelist replacement readback failed; inspect before retry")
        if os.name!="nt":
            dfd=os.open(ports,os.O_RDONLY|getattr(os,"O_DIRECTORY",0))
            try:
                try:
                    os.fsync(dfd)
                except OSError as exc:
                    if exc.errno not in (errno.EINVAL,errno.ENOTSUP):
                        raise
            finally:
                os.close(dfd)
        return {"removed":True,"removed_bytes":len(raw)-len(replacement),
                "other_records":len(remaining),"sha256":after_sha,
                "original_sha256":before_sha}
    finally:
        if temp is not None:
            try:
                os.unlink(temp)
            except FileNotFoundError:
                pass


if __name__=="__main__":
    if len(sys.argv)!=4:
        raise SystemExit("Expected directory identity, gamelist identity and SHA-256")
    print(json.dumps(remove_exact_2048_record(PORTS,*sys.argv[1:])))
