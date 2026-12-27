"""Verified fresh-install USB staging for the tested KNULLI Gladiator II.

For PortMaster, publish only a verified official ZIP to the existing autoinstall
directory. The archive is never extracted by Link. For the project's own
released AnberHub package, only the documented exact release members are
installed. No firmware changes, overwrite, arbitrary paths or launcher execution.

The restricted 2048 integration test calls the locally installed official
HarbourMaster CLI only after explicit caller approval. A process-local receipt
binds removal to the same new port and an unchanged post-install file inventory.
"""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import shlex
import stat
import subprocess
import tempfile
import threading
import time
import uuid
import zipfile

from link import transport
from link_v2.adb_device import ADB
from link_v2.install_stage import package_for_install, _hash_stream

PORTS="/userdata/roms/ports"
AUTO=PORTS+"/autoinstall"
PM="/userdata/system/.local/share/PortMaster"
CLI=PM+"/harbourmaster"
ROOT=Path(__file__).resolve().parents[1]
VERSION="gladiator-ii"
MAX_MEMBERS=4096
MAX_EXPANDED=8*1024**3
_TEMP_PREFIX=".anberhub-usb-"
_PROGRESS=lambda done,total,phase:None
_CANCEL=lambda:False
_RECEIPTS={}
_INSTALLED={}
_LOCK=threading.RLock()


@dataclass(frozen=True)
class USBStageResult:
    destination: str
    already_present: bool
    serial: str
    size: int
    sha256: str
    receipt: str=""
    name: str=""
    top_levels: tuple=()
    file_identity: str=""


@dataclass(frozen=True)
class AnberHubInstallResult:
    destination: str
    version: str
    files: tuple
    menu_status: str="not_checked"


@dataclass(frozen=True)
class TestInstallResult:
    name: str
    serial: str
    receipt: str
    inventory: tuple


def _safe_relative(name):
    if not isinstance(name,str) or not name or name.startswith("/") or "\\" in name:
        raise ValueError("Unsafe ZIP member")
    bits=name.rstrip("/").split("/")
    if any(not x or x in (".","..") for x in bits) or len(bits)>32:
        raise ValueError("Unsafe ZIP path")
    for x in bits:
        transport._component(x)
        if x.casefold().startswith(_TEMP_PREFIX):
            raise ValueError("Unsafe USB temporary namespace")
    return "/".join(bits)


def _members(z):
    infos=z.infolist()
    if not infos or len(infos)>MAX_MEMBERS:
        raise ValueError("ZIP inventory limit")
    names={}
    spellings={}
    total=0
    for i in infos:
        dest=_safe_relative(i.filename)
        key=transport._key(dest)
        for part in (dest,*[str(x) for x in PurePosixPath(dest).parents if str(x)!="."]):
            normalized=transport._key(part)
            if normalized in spellings and spellings[normalized]!=part:
                raise ValueError("ZIP case-ambiguous path")
            spellings[normalized]=part
        mode=stat.S_IFMT(i.external_attr>>16)
        if key in names or i.flag_bits&1 or mode not in (0,stat.S_IFREG,stat.S_IFDIR):
            raise ValueError("Encrypted, linked or duplicate ZIP member")
        if (mode==stat.S_IFDIR)!=i.is_dir() and mode:
            raise ValueError("Conflicting ZIP member type")
        names[key]=(dest,i)
        total+=i.file_size
        if total>MAX_EXPANDED:
            raise ValueError("ZIP expansion limit")
    for key,(dest,i) in names.items():
        ancestors=PurePosixPath(dest).parents
        for parent in ancestors:
            if str(parent)!=".":
                p=names.get(transport._key(str(parent)))
                if p and not p[1].is_dir():
                    raise ValueError("ZIP file used as directory")
    return tuple(names.values())


def _stage_archive(path):
    with zipfile.ZipFile(path) as z:
        members=_members(z)
        tops=tuple(dict.fromkeys(dest.split("/",1)[0] for dest,i in members))
        if not any(t.lower().endswith(".sh") for t in tops):
            raise ValueError("No top-level PortMaster launcher")
        # No writes to shared directories or other installers through this path.
        if any(t.casefold() in {"autoinstall","portmaster","anberhub","anberhub.sh"} for t in tops):
            raise ValueError("Shared/system port destination not supported")
        return tops


def _q(value):
    return shlex.quote(str(value))


class USB:
    """Fixed-path adapter. All mutations require validated directory identities."""
    def __init__(self,serial):
        self.dev=ADB(serial=serial)
        self.serial=self.dev.serial
        if self.dev.version!=VERSION or self.dev.shell("uname -m").strip()!=b"aarch64":
            raise ValueError("USB writing is only tested on KNULLI Gladiator II ARM64")
        self.roots={}
        for path in ("/userdata","/userdata/roms",PORTS,AUTO):
            self.roots[path]=self.identity(path)
        if self.roots[PORTS].split(":")[0]!=self.roots[AUTO].split(":")[0]:
            raise ValueError("Autoinstall must be on the selected Ports filesystem")
        # This version of GNU mv supports atomic non-replacement; a copy fallback
        # (which could expose a partial ZIP) must not be used.
        helptext=self.dev.shell("mv --help")
        if b"--no-copy" not in helptext or b"--no-clobber" not in helptext:
            raise ValueError("Safe USB publication unavailable")

    def _invoke(self,args,cancel=_CANCEL,timeout=120):
        transport._check(cancel)
        process=subprocess.Popen([self.dev.path,*args],stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                                 creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        start=time.monotonic()
        try:
            while True:
                transport._check(cancel)
                if time.monotonic()-start>timeout:
                    raise TimeoutError("USB operation timed out; inspect device before retry")
                try:
                    out,err=process.communicate(timeout=.20)
                    break
                except subprocess.TimeoutExpired:
                    continue
        except BaseException:
            process.kill()
            process.communicate()
            raise
        if process.returncode:
            raise RuntimeError("ADB operation failed: "+err.decode("utf-8","replace")[:200])
        if len(out)>1024*1024 or len(err)>1024*1024:
            raise RuntimeError("USB response exceeds limit")
        return out

    def shell(self,command,cancel=_CANCEL,timeout=120):
        # Legacy PTY transport may not preserve remote exit code.
        marker="__LINK_USB_"+uuid.uuid4().hex+"_"
        script=command+"; rc=$?; printf '\\n%s%d\\n' "+_q(marker)+' "$rc"'
        data=self._invoke(("-s",self.serial,"shell",script),cancel,timeout)
        match=re.search(rb"\r*\n"+marker.encode()+rb"(\d+)\r*\n$",data)
        if not match or int(match.group(1)):
            raise RuntimeError("USB command did not complete successfully; no overwrite attempted")
        return data[:match.start()]

    def identity(self,path):
        q=_q(path)
        raw=self.dev.shell(f"test -d {q} && test ! -L {q} && stat -c '%d:%i' -- {q}").strip().decode("ascii","strict")
        if not re.fullmatch(r"[0-9]+:[0-9]+",raw):
            raise ValueError("Directory identity unavailable")
        return raw

    def guard(self,extra=()):
        checks=[]
        for path,identity in (*self.roots.items(),*extra):
            q=_q(path)
            checks.append(f"test -d {q} && test ! -L {q} && test \"$(stat -c '%d:%i' -- {q})\" = {_q(identity)}")
        return " && ".join(checks)

    def exists(self,path,kind=None):
        q=_q(path)
        if kind=="f":
            expr=f"test -f {q} && test ! -L {q}"
        elif kind=="d":
            expr=f"test -d {q} && test ! -L {q}"
        else:
            expr=f"test -e {q} || test -L {q}"
        return self.shell(f"if {expr}; then printf yes; fi")==b"yes"

    def alias_exists(self,path):
        parent,name=posixpath.split(path)
        # Exact safe component (no wildcard metacharacters), case-insensitive
        # conflict detection also on ext4.
        transport._component(name)
        return bool(self.shell(f"find {_q(parent)} -mindepth 1 -maxdepth 1 -iname {_q(name)} -print0"))

    def mkdir(self,path,extra=()):
        self.shell(self.guard(extra)+" && mkdir -- "+_q(path))
        return self.identity(path)

    def push(self,source,path,cancel,extra=()):
        self.shell(self.guard(extra)+f" && test ! -e {_q(path)} && test ! -L {_q(path)}",cancel)
        timeout=max(120,min(3600,int(Path(source).stat().st_size/500000)+90))
        self._invoke(("-s",self.serial,"push","-Z",str(source),path),cancel,timeout)

    def readback(self,path,size,sha=None,cancel=_CANCEL,extra=()):
        q=_q(path)
        command=(self.guard(extra)+f" && test -f {q} && test ! -L {q}"
                 +f" && test \"$(stat -c %s -- {q})\" = {size}"
                 +f" && sha256sum -- {q}")
        raw=self.shell(command,cancel,max(60,min(1800,int(size/500000)+60)))
        m=re.match(rb"^([0-9a-f]{64}) ",raw)
        if not m:
            raise ValueError("USB file hash unavailable")
        actual=m.group(1).decode("ascii")
        if sha is not None and actual!=sha:
            raise ValueError("USB readback SHA-256 mismatch")
        return actual

    def chmod(self,path,mode,extra=()):
        self.shell(self.guard(extra)+f" && test -f {_q(path)} && test ! -L {_q(path)} && chmod {mode:o} -- {_q(path)}")

    def publish(self,source,destination,extra=()):
        s,d=_q(source),_q(destination)
        if self.alias_exists(destination):
            raise FileExistsError("Destination already exists; nothing overwritten: "+destination)
        self.shell(self.guard(extra)+f" && test ! -e {d} && test ! -L {d}"
                   +f" && test ! -L {s} && mv --no-copy -nT -- {s} {d}"
                   +f" && test ! -e {s} && test ! -L {s}")

    def unlink_temp(self,path,extra=()):
        q=_q(path)
        self.shell(self.guard(extra)+f" && if test -f {q} && test ! -L {q}; then rm -- {q}; fi")

    def rmdir_temp(self,path,extra=()):
        q=_q(path)
        self.shell(self.guard(extra)+f" && if test -d {q} && test ! -L {q}; then rmdir -- {q}; fi")

    def file_identity(self,path):
        q=_q(path)
        raw=self.shell(self.guard()+f" && test -f {q} && test ! -L {q} && stat -c '%d:%i:%s:%Y' -- {q}").strip().decode("ascii")
        if not re.fullmatch(r"[0-9]+:[0-9]+:[0-9]+:-?[0-9]+",raw):
            raise ValueError("Invalid USB file identity")
        return raw

    def pm(self,action,arg=""):
        # The exact locally installed official CLI, not an arbitrary discovered
        # executable. Offline, no log, preexisting dependency tree only.
        allowed={"2048.zip","sdlsopwith.zip","nonny.zip"}
        if (action=="ports" and not arg) or (action=="install" and arg in {AUTO+"/"+n for n in allowed}) or (action=="uninstall" and arg in allowed):
            pass
        else:
            raise ValueError("Only the controlled verified PortMaster tests are supported")
        extras=[]
        for path in ("/userdata/system","/userdata/system/.local","/userdata/system/.local/share",PM,PM+"/pylibs",PM+"/exlibs"):
            extras.append((path,self.identity(path)))
        q=_q(CLI)
        cmd=(self.guard(extras)+f" && test -f {q} && test ! -L {q}"
             +f" && test ! -e {_q(PM+'/pylibs.zip')} && cd {_q(PM)}"
             +" && HOME=/userdata/system XDG_DATA_HOME=/userdata/system/.local/share"
             +" python3 "+q+" --offline --no-colour --no-log "+action)
        if arg:
            cmd+=" "+_q(arg)
        # Do not cancel or interrupt the official installer while it may be
        # modifying its own records. A transport failure is reported as unknown.
        return self.shell(cmd,timeout=1800).decode("utf-8","replace")

    def snapshot_test(self,tops):
        if set(tops)!={"2048.sh","2048"}:
            raise ValueError("Not the controlled 2048 test")
        launcher=PORTS+"/2048.sh"
        folder=PORTS+"/2048"
        if not self.exists(launcher,"f") or not self.exists(folder,"d"):
            raise ValueError("Installed test port files missing")
        identity=self.identity(folder)
        extra=((folder,identity),)
        q=_q(folder)
        bad=self.shell(self.guard(extra)+f" && find {q} ! -type f ! -type d -print0")
        if bad:
            raise ValueError("Unexpected linked or special file in test port")
        # Full inventory, never traverse outside the exact new test folder.
        raw=self.shell(self.guard(extra)+f" && find {q} -type f -print0")
        paths=[launcher]
        for x in raw.split(b"\0"):
            if not x:
                continue
            path=x.decode("utf-8","strict")
            if not path.startswith(folder+"/"):
                raise ValueError("Unexpected test file")
            _safe_relative(path[len(PORTS)+1:])
            paths.append(path)
        if len(paths)>64:
            raise ValueError("Test installation inventory exceeds expected size")
        result=[]
        total=0
        for path in sorted(paths):
            identity=self.file_identity(path)
            size=int(identity.split(":")[2])
            total+=size
            if size>32*1024**2 or total>64*1024**2:
                raise ValueError("Unexpectedly large test installation")
            result.append((path,identity,self.readback(path,size)))
        return tuple(result)

    def hide_anberhub_menu(self,allow_owned_pending=False):
        p=PORTS+"/gamelist.xml"
        if not self.exists(p):return {"hidden":False,"reason":"gamelist_absent"}
        identity=self.file_identity(p)
        size=int(identity.split(":")[2])
        if size>2*1024**2:raise ValueError("Gamelist too large")
        digest=self.readback(p,size)
        import base64,zlib
        source=Path(__file__).with_name("anberhub_menu.py").read_text(encoding="utf-8-sig")
        encoded=base64.b64encode(zlib.compress(source.encode(),9)).decode("ascii")
        script='import zlib,base64;exec(zlib.decompress(base64.b64decode("'+encoded+'")))'
        command="python3 -c "+_q(script)+" "+" ".join(_q(v) for v in (self.roots[PORTS],identity,digest))
        if allow_owned_pending:command+=" owned"
        if len(command.encode())>3800:raise ValueError("Menu command too large for legacy ADB")
        return json.loads(self.shell(command).decode("utf-8","strict").strip())

    def cleanup_test_gamelist(self):
        # The user-approved controlled test only, never arbitrary XML records.
        p=PORTS+"/gamelist.xml"
        for target in (PORTS+"/2048.sh",PORTS+"/2048",AUTO+"/2048.zip"):
            if self.alias_exists(target):
                raise ValueError("Controlled test game/archive still present")
        if not self.exists(p):
            return {"removed":False,"reason":"gamelist_absent"}
        identity=self.file_identity(p)
        size=int(identity.split(":")[2])
        if size>2*1024**2:
            raise ValueError("Gamelist too large for controlled cleanup")
        digest=self.readback(p,size)
        # Old adbd accepts only a small command payload. Compress this exact
        # locally trusted script inline; no extra file is sent to the device.
        # The script itself verifies plain ancestors and the original Ports inode
        # both before reading and immediately before the atomic replacement.
        import base64,zlib
        source=Path(__file__).with_name("gamelist_cleanup.py").read_text(encoding="utf-8")
        encoded=base64.b64encode(zlib.compress(source.encode(),9)).decode("ascii")
        script='import zlib,base64;exec(zlib.decompress(base64.b64decode("'+encoded+'")))'
        command="python3 -c "+_q(script)+" "+" ".join(_q(v) for v in (self.roots[PORTS],identity,digest))
        if len(command.encode())>3800:
            raise ValueError("Cleanup command too large for legacy ADB")
        output=self.shell(command)
        return json.loads(output.decode("utf-8","strict").strip())

    def remove_verified(self,path,size,sha,identity):
        q=_q(path)
        # Narrow, newly staged exact ZIP only. Verify digest immediately
        # before unlink; there is never a recursive or guessed game deletion.
        self.shell(self.guard()+f" && test -f {q} && test ! -L {q}"
                   +f" && test \"$(stat -c %s -- {q})\" = {size}"
                   +f" && test \"$(stat -c '%d:%i:%s:%Y' -- {q})\" = {_q(identity)}"
                   +f" && test \"$(sha256sum -- {q} | cut -d' ' -f1)\" = {_q(sha)}"
                   +f" && rm -- {q}")


class _Temporary:
    def __init__(self,usb):
        self.usb=usb
        self.path=PORTS+"/"+_TEMP_PREFIX+uuid.uuid4().hex
        self.identity=usb.mkdir(self.path)
        self.dirs={self.path:self.identity}
        self.files=[]

    def _ancestors(self,path):
        return tuple((d,i) for d,i in self.dirs.items() if path==d or path.startswith(d+"/"))

    def ensure(self,relative):
        path=self.path
        for component in _safe_relative(relative).split("/"):
            path+="/"+component
            if path not in self.dirs:
                self.dirs[path]=self.usb.mkdir(path,self._ancestors(posixpath.dirname(path)))
        return path

    def put(self,src,name,cancel):
        rel=_safe_relative(name)
        parent=posixpath.dirname(rel)
        if parent:
            self.ensure(parent)
        path=self.path+"/"+rel
        self.files.append(path)
        self.usb.push(src,path,cancel,self._ancestors(posixpath.dirname(path)))
        return path

    def cleanup(self):
        # Only known, exact temporary paths. Unexpected files are preserved
        # and a nonempty directory is not recursively removed.
        for path in reversed(self.files):
            if self.usb.exists(path):
                self.usb.unlink_temp(path,self._ancestors(posixpath.dirname(path)))
        for path in sorted(self.dirs,key=lambda x:x.count("/"),reverse=True):
            if self.usb.exists(path):
                self.usb.rmdir_temp(path,self._ancestors(path))


def _snapshot(source,pkg,path,cancel,progress):
    with transport._source(source) as stream, path.open("xb") as out:
        return _hash_stream(stream,pkg,cancel,progress,"verify_source",0,out=out)


def stage_usb(entry,source,serial,cancel=_CANCEL,progress=_PROGRESS,*,device_factory=USB):
    """Prepare a fresh PortMaster autoinstall ZIP; does not execute PortMaster."""
    pkg=package_for_install(entry)
    with tempfile.TemporaryDirectory(prefix="link-usb-") as folder:
        local=Path(folder)/"payload.zip"
        sha=_snapshot(source,pkg,local,cancel,progress)
        tops=_stage_archive(local)
        usb=device_factory(serial)
        destination=AUTO+"/"+pkg.name
        if usb.alias_exists(destination):
            usb.readback(destination,pkg.size,sha,cancel)
            progress(3*pkg.size,3*pkg.size,"already_present")
            return USBStageResult(destination,True,usb.serial,pkg.size,sha,name=pkg.name,top_levels=tops)
        if any(usb.alias_exists(PORTS+"/"+top) for top in tops):
            raise FileExistsError("Existing game or launcher; fresh USB staging refused")
        transport._check(cancel)
        stage=_Temporary(usb)
        try:
            temporary=stage.put(local,"payload.part",cancel)
            progress(2*pkg.size,3*pkg.size,"copy")
            usb.readback(temporary,pkg.size,sha,cancel,stage._ancestors(temporary))
            progress(3*pkg.size,3*pkg.size,"verify_readback")
            transport._check(cancel)
            if any(usb.alias_exists(PORTS+"/"+top) for top in tops):
                raise FileExistsError("Port destination changed during transfer")
            usb.publish(temporary,destination,stage._ancestors(temporary))
            # Publication is complete and no replacement took place.
            usb.readback(destination,pkg.size,sha)
            receipt=uuid.uuid4().hex
            result=USBStageResult(destination,False,usb.serial,pkg.size,sha,receipt,pkg.name,tops,usb.file_identity(destination))
            with _LOCK:
                _RECEIPTS[receipt]=result
            progress(3*pkg.size,3*pkg.size,"staged")
            return result
        finally:
            stage.cleanup()


def remove_staged_usb(result,serial,*,device_factory=USB):
    """Undo only a still-identical archive staged by this running process."""
    if not isinstance(result,USBStageResult) or result.already_present or result.serial!=serial:
        raise ValueError("No owned USB staging receipt")
    with _LOCK:
        if _RECEIPTS.get(result.receipt)!=result:
            raise ValueError("No owned USB staging receipt")
        if result.destination!=AUTO+"/"+result.name:
            raise ValueError("Invalid owned archive path")
        usb=device_factory(serial)
        if not usb.exists(result.destination,"f"):
            raise FileNotFoundError("Staged archive no longer present; it may already be installed")
        usb.remove_verified(result.destination,result.size,result.sha256,result.file_identity)
        if usb.exists(result.destination):
            raise RuntimeError("Verified archive was not removed")
        _RECEIPTS.pop(result.receipt,None)


def _release_version(root):
    root=Path(root)
    with transport._source(root/"docs/download/release.tsv") as f:
        text=f.read(4096).decode("ascii")
    lines=text.splitlines()
    if len(lines)!=2 or lines[0]!="ANBERHUB-RELEASE\t1":
        raise ValueError("Unrecognized local release manifest")
    fields=lines[1].split("\t")
    if len(fields)!=3 or not re.fullmatch(r"\d{1,3}\.\d{1,3}\.\d{1,3}",fields[0]) or not re.fullmatch(r"[0-9a-f]{64}",fields[1]) or not fields[2].isdecimal():
        raise ValueError("Invalid local release manifest")
    return fields[0]


def verify_anberhub_release(root=ROOT):
    """Return exact trusted local release files/version; do not contact network."""
    root=Path(root)
    version=_release_version(root)
    name=f"AnberHub-{version}-ARM64.zip"
    archive=root/"docs/downloads"/name
    with transport._source(root/"docs/downloads/SHA256SUMS") as stream:
        hashes=stream.read(16384).decode("ascii")
    matches=[m.group(1) for line in hashes.splitlines()
             if (m:=re.fullmatch(r"([0-9a-f]{64})  "+re.escape(name),line))]
    if len(matches)!=1:
        raise ValueError("Missing or ambiguous release hash")
    # Local released package is small and bounded; the full raw ZIP hash
    # precedes reading any archive member.
    with transport._source(archive) as stream:
        raw=stream.read(64*1024**2+1)
    if len(raw)>64*1024**2 or hashlib.sha256(raw).hexdigest()!=matches[0]:
        raise ValueError("Local release SHA-256 mismatch")
    import io
    expected={"AnberHub.sh","anberhub/update.sh","anberhub/current",
              "anberhub/THIRD_PARTY_NOTICES.txt"}
    base="anberhub/versions/"+version+"/"
    expected.update(base+x for x in ("anberhub","manage.sh","catalog.tsv",".anberhub-owned"))
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        members=_members(z)
        if set(dest for dest,i in members)!=expected or any(i.is_dir() or i.file_size>64*1024**2 for dest,i in members):
            raise ValueError("Unexpected local release contents")
        data={dest:z.read(i) for dest,i in members}
    binary=data[base+"anberhub"]
    if len(binary)<64 or binary[:6]!=b"\x7fELF\x02\x01" or int.from_bytes(binary[18:20],"little")!=183:
        raise ValueError("Release executable is not ARM64 ELF")
    if data["anberhub/current"]!=(version+"\n").encode() or data[base+".anberhub-owned"]!=(version+"\n").encode():
        raise ValueError("Release version pointer mismatch")
    return version,data


def install_anberhub_usb(serial,root=ROOT,cancel=_CANCEL,progress=_PROGRESS,*,device_factory=USB):
    """Fresh installation from the user's verified local release, launcher last.

    Existing AnberHub files are never replaced. A failed second publication
    retains the already-verified app directory for manual recovery.
    """
    version,data=verify_anberhub_release(root)
    total=sum(map(len,data.values()))
    usb=device_factory(serial)
    for name in ("anberhub","AnberHub.sh"):
        if usb.alias_exists(PORTS+"/"+name):
            raise FileExistsError("AnberHub already exists; use the supported update workflow")
    transport._check(cancel)
    stage=_Temporary(usb)
    completed=0
    with tempfile.TemporaryDirectory(prefix="link-anberhub-") as folder:
        try:
            for i,(name,content) in enumerate(sorted(data.items())):
                transport._check(cancel)
                local=Path(folder)/str(i)
                local.write_bytes(content)
                target=stage.put(local,name,cancel)
                usb.readback(target,len(content),hashlib.sha256(content).hexdigest(),cancel,stage._ancestors(target))
                mode=0o755 if name.endswith(".sh") or name.endswith("/anberhub") else 0o644
                usb.chmod(target,mode,stage._ancestors(target))
                completed+=len(content)
                progress(completed,total,"verify_readback")
            transport._check(cancel)
            # Check both top-level paths before first publication.
            if any(usb.alias_exists(PORTS+"/"+name) for name in ("anberhub","AnberHub.sh")):
                raise FileExistsError("AnberHub destination changed during transfer")
            # No cancellation between these two renames: launcher must never
            # become visible before its verified sibling application tree.
            app=stage.path+"/anberhub"
            usb.publish(app,PORTS+"/anberhub",stage._ancestors(app))
            launcher=stage.path+"/AnberHub.sh"
            try:
                usb.publish(launcher,PORTS+"/AnberHub.sh",stage._ancestors(launcher))
            except Exception as exc:
                raise RuntimeError("Verified AnberHub directory published, but launcher publication failed; existing files untouched. Inspect before retry.") from exc
            for name,content in data.items():
                usb.readback(PORTS+"/"+name,len(content),hashlib.sha256(content).hexdigest())
            status="not_checked"
            if hasattr(usb,"hide_anberhub_menu") and version=="0.3.1":
                try: status=usb.hide_anberhub_menu().get("reason","not_checked")
                except (ValueError,RuntimeError,OSError) as exc: status="not_hidden: "+str(exc)
            return AnberHubInstallResult(PORTS+"/AnberHub.sh",version,tuple(sorted(data)),status)
        finally:
            stage.cleanup()

def _pm_groups(text):
    groups={"installed":set(),"unknown":set(),"broken":set()}
    group=None
    # Old ADB PTY emits CR-CR-LF. splitlines() alone would create
    # a spurious blank after every heading/item and reset the group.
    text=re.sub(r"\r+\n","\n",text)
    text=re.sub(r"\x1b\[[0-9;]*m","",text)
    for line in text.splitlines():
        stripped=line.strip()
        lower=stripped.casefold()
        if lower in ("installed ports:","unknown ports:","broken ports:"):
            group=lower.split()[0]
        elif group and stripped.startswith("- "):
            groups[group].add(stripped[2:].strip().casefold())
        elif not stripped:
            group=None
    return groups


def install_test_usb(result,serial,*,device_factory=USB):
    """Explicit, controlled 2048 installation through the official local CLI.

    Caller must obtain separate permission to run the physical installation.
    It cannot be used for arbitrary preexisting ports or different archives.
    """
    with _LOCK:
        if (not isinstance(result,USBStageResult) or _RECEIPTS.get(result.receipt)!=result
                or result.already_present or result.serial!=serial or result.name!="2048.zip"
                or result.destination!=AUTO+"/2048.zip" or set(result.top_levels)!={"2048","2048.sh"}):
            raise ValueError("No matching fresh 2048 staging receipt")
        usb=device_factory(serial)
        if any(usb.alias_exists(PORTS+"/"+name) for name in result.top_levels):
            raise FileExistsError("2048 now exists; installation refused")
        if usb.file_identity(result.destination)!=result.file_identity:
            raise ValueError("Staged archive identity changed")
        usb.readback(result.destination,result.size,result.sha256)
        groups=_pm_groups(usb.pm("ports"))
        if any("2048.zip" in names or "2048.sh" in names for names in groups.values()):
            raise FileExistsError("PortMaster already knows this port; installation refused")
        usb.pm("install",result.destination)
        groups=_pm_groups(usb.pm("ports"))
        if "2048.zip" not in groups["installed"] or "2048.zip" in groups["broken"]:
            raise RuntimeError("PortMaster installation not verified; no further writes")
        files=usb.snapshot_test(result.top_levels)
        if usb.exists(result.destination,"f"):
            usb.remove_verified(result.destination,result.size,result.sha256,result.file_identity)
        elif usb.exists(result.destination):
            raise ValueError("Unexpected staged archive path")
        _RECEIPTS.pop(result.receipt,None)
        receipt=uuid.uuid4().hex
        installed=TestInstallResult(result.name,serial,receipt,files)
        _INSTALLED[receipt]=installed
        return installed


def uninstall_test_usb(installed,serial,*,device_factory=USB):
    """Explicit uninstall of only the new, unchanged 2048 test port.

    If any file was added, removed, replaced or changed, refuse to uninstall:
    this preserves new saves/configuration and unrelated user files.
    """
    with _LOCK:
        if (not isinstance(installed,TestInstallResult) or installed.serial!=serial
                or installed.name!="2048.zip" or _INSTALLED.get(installed.receipt)!=installed):
            raise ValueError("No owned installed-test receipt")
        usb=device_factory(serial)
        if usb.snapshot_test(("2048.sh","2048"))!=installed.inventory:
            raise ValueError("Test port files changed; uninstall refused")
        groups=_pm_groups(usb.pm("ports"))
        if "2048.zip" not in groups["installed"]:
            raise ValueError("PortMaster no longer recognizes installed test port")
        usb.pm("uninstall","2048.zip")
        groups=_pm_groups(usb.pm("ports"))
        if ("2048.zip" in groups["installed"] or usb.alias_exists(PORTS+"/2048.sh")
                or usb.alias_exists(PORTS+"/2048")):
            raise RuntimeError("PortMaster did not verify full test-port removal; no manual recursive deletion attempted")
        # Only after official uninstall verified the exact owned files absent.
        if hasattr(usb,"cleanup_test_gamelist"):
            usb.cleanup_test_gamelist()
        _INSTALLED.pop(installed.receipt,None)

def recover_installed_test_usb(prior_stage,entry,source,serial,*,device_factory=USB):
    """Recover a specifically confirmed interrupted fresh 2048 integration test.

    NOT a generic delete API, and not wired to the UI. The caller must possess
    the exact prior fresh stage receipt from this test and have externally
    confirmed fresh destination preflight and installation history. Independently
    verify unchanged archive identity/hash, all installed bytes and PortMaster
    registration. A save, extra file, changed launcher or metadata is a blocker.
    """
    if (not isinstance(prior_stage,USBStageResult) or prior_stage.already_present
            or prior_stage.serial!=serial or prior_stage.name!="2048.zip"
            or prior_stage.destination!=AUTO+"/2048.zip" or set(prior_stage.top_levels)!={"2048","2048.sh"}
            or not re.fullmatch(r"[a-f0-9]{32}",prior_stage.receipt)
            or not re.fullmatch(r"[0-9]+:[0-9]+:[0-9]+:-?[0-9]+",prior_stage.file_identity)):
        raise ValueError("Invalid interrupted-test stage receipt")
    pkg=package_for_install(entry)
    if pkg.id!="pm:2048.zip" or pkg.size!=prior_stage.size:
        raise ValueError("Recovered test package identity differs")
    with tempfile.TemporaryDirectory(prefix="link-usb-recover-") as directory:
        path=Path(directory)/"verified.zip"
        digest=_snapshot(source,pkg,path,_CANCEL,_PROGRESS)
        if digest!=prior_stage.sha256 or set(_stage_archive(path))!={"2048","2048.sh"}:
            raise ValueError("Recovered test archive SHA differs")
        with zipfile.ZipFile(path) as z:
            members=_members(z)
            if set(dest for dest,i in members)!={"2048.sh","2048/2048.md","2048/2048_libretro.so.aarch64",
                    "2048/2048_libretro.so.armhf","2048/gameinfo.xml","2048/port.json","2048/screenshot.jpg"}:
                raise ValueError("Not the controlled 2048 package layout")
            data={dest:z.read(i) for dest,i in members}
    # These are the exact and independently observed official PortMaster
    # transformations for the interrupted install; no arbitrary matching.
    first,rest=data["2048.sh"].split(b"\n",1)
    if first!=b"#!/bin/bash" or b"PORTMASTER:" in first+rest[:192]:
        raise ValueError("Unexpected original test launcher")
    data["2048.sh"]=first+b"\n# PORTMASTER: 2048.zip, 2048.sh\n"+rest
    meta=json.loads(data["2048/port.json"])
    if meta.get("version")!=2 or meta.get("name")!="2048.zip" or set(meta.get("items",()))!={"2048.sh","2048/"} or meta["attr"].get("rtr") is not True:
        raise ValueError("Unexpected original test metadata")
    meta["version"]=4
    meta["attr"]["rtr"]=False
    meta["status"]={"source":"file","md5":pkg.checksum,"status":"Installed"}
    meta["files"]={"port.json":"2048/port.json","2048.sh":"2048.sh","2048/":"2048/"}
    data["2048/port.json"]=json.dumps(meta,indent=4).encode()
    expected={PORTS+"/"+name:(len(content),hashlib.sha256(content).hexdigest()) for name,content in data.items()}
    usb=device_factory(serial)
    if usb.file_identity(prior_stage.destination)!=prior_stage.file_identity:
        raise ValueError("Previously staged archive identity changed")
    usb.readback(prior_stage.destination,prior_stage.size,prior_stage.sha256)
    inventory=usb.snapshot_test(prior_stage.top_levels)
    actual={name:(int(identity.split(":")[2]),digest) for name,identity,digest in inventory}
    if actual!=expected:
        raise ValueError("Interrupted test installed bytes differ or additional files exist; no cleanup")
    groups=_pm_groups(usb.pm("ports"))
    if "2048.zip" not in groups["installed"] or "2048.zip" in groups["broken"]:
        raise ValueError("Interrupted test is not verified by PortMaster")
    with _LOCK:
        receipt=uuid.uuid4().hex
        installed=TestInstallResult("2048.zip",serial,receipt,inventory)
        _INSTALLED[receipt]=installed
        _RECEIPTS[prior_stage.receipt]=prior_stage
    return installed

def cleanup_removed_test_gamelist_usb(serial,*,confirmed_removed_test=False,device_factory=USB):
    """External recovery for the explicitly confirmed, already removed 2048 test."""
    if confirmed_removed_test is not True:
        raise ValueError("Explicit confirmed removal of the controlled test required")
    usb=device_factory(serial)
    return usb.cleanup_test_gamelist()
