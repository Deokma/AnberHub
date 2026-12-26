"""Bounded official-package downloader. It never extracts or executes ZIPs."""
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import queue
import re
import stat
import tempfile
import threading
import time
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request

from PySide6.QtCore import QObject, Signal, Slot, Property, QStandardPaths, QUrl
from link import transport

PM = re.compile(r"https://github\.com/PortsMaster/PortMaster-(?:New|Releases)/releases/download/[A-Za-z0-9._-]+/([A-Za-z0-9._+-]+\.zip)")
OWN = re.compile(r"https://deokma\.github\.io/AnberHub/download/ports/([A-Za-z0-9._+-]+\.zip)")
MAX_SIZE = 8 * 1024**3


@dataclass(frozen=True)
class Package:
    id: str
    name: str
    url: str
    size: int
    checksum: str


def package_from(entry):
    source, url, name = (entry.get(k, "") for k in ("source", "url", "package"))
    size, checksum = entry.get("size"), entry.get("checksum", "")
    match = (PM if source == "PortMaster" else OWN if source == "Deokma" else None)
    if not match or not isinstance(url, str) or not (m := match.fullmatch(url)) or m[1] != name:
        return None
    if type(size) is not int or not 0 < size <= MAX_SIZE or not isinstance(checksum, str):
        return None
    if not re.fullmatch(r"[a-fA-F0-9]{32}" if source=="PortMaster" else r"[a-fA-F0-9]{64}", checksum):
        return None
    if source=="Deokma" and name not in ("everlastingsummer.zip", "tinybunny.zip", "sonicdx-muos-r12-ui-cache-preview.zip"):
        return None
    return Package(entry["id"], name, url, size, checksum.lower())


class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        dest = urlsplit(newurl)
        if (dest.scheme != "https" or dest.username or dest.password or dest.port not in (None, 443) or
                dest.hostname not in {"github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com", "github-releases.githubusercontent.com"}):
            raise ValueError("Unexpected package redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_package(pkg):
    return build_opener(SafeRedirect()).open(Request(pkg.url, headers={"User-Agent": "AnberHub-Link/2", "Accept-Encoding": "identity"}), timeout=20)


def digest_for(pkg):
    return hashlib.md5(usedforsecurity=False) if len(pkg.checksum)==32 else hashlib.sha256()


def cache_path(folder, pkg):
    return Path(folder) / (pkg.checksum + "-" + pkg.name)


def ordinary_file(path):
    try:
        info=Path(path).lstat()
        return stat.S_ISREG(info.st_mode) and not (getattr(info,"st_file_attributes",0)&0x400)
    except OSError:
        return False


def verified(path, pkg, cancelled):
    if not ordinary_file(path) or path.stat().st_size != pkg.size:
        return False
    h = digest_for(pkg)
    with path.open("rb") as f:
        if f.read(4) not in (b"PK\x03\x04", b"PK\x05\x06"):
            return False
        f.seek(0)
        while block := f.read(256*1024):
            if cancelled():
                raise InterruptedError("Cancelled")
            h.update(block)
    return h.hexdigest() == pkg.checksum


def download(pkg, folder, cancel=lambda:False, progress=lambda _:None, opener=open_package):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    target = cache_path(folder, pkg)
    if cancel():
        raise InterruptedError("Cancelled")
    if verified(target, pkg, cancel):
        progress(100)
        return target
    fd, temp = tempfile.mkstemp(prefix=".link-", suffix=".part", dir=folder)
    partial = Path(temp)
    try:
        h = digest_for(pkg)
        count = 0
        last = 0.0
        with os.fdopen(fd, "wb") as out, opener(pkg) as response:
            while block := response.read(256*1024):
                if cancel():
                    raise InterruptedError("Cancelled")
                count += len(block)
                if count > pkg.size:
                    raise ValueError("Package exceeds catalog size")
                h.update(block)
                out.write(block)
                if time.monotonic() - last >= .15:
                    progress(min(99, count * 100 // pkg.size))
                    last = time.monotonic()
            out.flush()
            os.fsync(out.fileno())
        if cancel():
            raise InterruptedError("Cancelled")
        if count != pkg.size or h.hexdigest() != pkg.checksum:
            raise ValueError("Package size or checksum does not match the catalog")
        with partial.open("rb") as f:
            if f.read(4) not in (b"PK\x03\x04", b"PK\x05\x06"):
                raise ValueError("Not a ZIP package")
        os.replace(partial, target)
        progress(100)
        return target
    finally:
        partial.unlink(missing_ok=True)


class PackageQueue(QObject):
    progress = Signal(str, str, int)
    failed = Signal(str, str)
    cacheChanged = Signal()
    removed = Signal(str)
    operationFailed = Signal(str)
    installChanged = Signal()
    installFinished = Signal("QVariantList")
    fingerprintRequested = Signal(str, str)
    _scanDone = Signal(object)
    _cached = Signal(str)
    _removed = Signal(str)
    _operationDone = Signal(object)
    _stageProgress = Signal(str, int)
    _stageDone = Signal(object)

    def __init__(self, entries, preview=False, folder=None):
        super().__init__()
        self.preview = preview
        self.raw_entries = {e["id"]: e for e in entries}
        self.packages = {e["id"]: p for e in entries if (p := package_from(e))}
        self.folder = Path(folder) if folder is not None else Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)) / "packages"
        self.jobs = queue.Queue()
        self.pending = {}
        self.lock = threading.Lock()
        self._cache_ids = []
        self._cache_state = "complete" if preview else "checking"
        self._mutating = False
        self._installing = False
        self._install_message = ""
        self._install_percent = 0
        self._trust_event = None
        self._trust_result = False
        self._install_cancel = threading.Event()
        self._scanDone.connect(self._receive_scan)
        self._cached.connect(self._remember_cached)
        self._removed.connect(self._forget_cached)
        self._operationDone.connect(self._receive_operation)
        self._stageProgress.connect(self._receive_stage_progress)
        self._stageDone.connect(self._receive_stage_done)
        if not preview:
            self.jobs.put(("scan",None))
            threading.Thread(target=self.worker, daemon=True).start()

    @Property(str, constant=True)
    def downloadFolder(self):
        return str(self.folder)

    @Property("QVariantList", notify=cacheChanged)
    def cachedIds(self):
        return self._cache_ids

    @Property(str, notify=cacheChanged)
    def cacheState(self):
        return self._cache_state

    @Property(bool, notify=cacheChanged)
    def cacheBusy(self):
        return self._mutating

    @Property(bool, notify=installChanged)
    def installing(self):
        return self._installing

    @Property(str, notify=installChanged)
    def installMessage(self):
        return self._install_message

    @Property(int, notify=installChanged)
    def installPercent(self):
        return self._install_percent

    @Slot(str, result=bool)
    def enqueue(self, game_id):
        if self.preview:
            return True
        pkg = self.packages.get(game_id)
        if not pkg or self._cache_state=="checking" or game_id in self._cache_ids:
            return False
        with self.lock:
            if game_id in self.pending:
                return False
            event = threading.Event()
            self.pending[game_id] = event
        self.jobs.put(("download",(pkg, event)))
        return True

    @Slot(str)
    def cancel(self, game_id):
        with self.lock:
            event = self.pending.get(game_id)
        if event:
            event.set()

    def scan_cache(self):
        found=[]
        if self.folder.is_dir() and not self.folder.is_symlink():
            for game_id,pkg in self.packages.items():
                try:
                    path=cache_path(self.folder,pkg)
                    if verified(path,pkg,lambda:False):
                        found.append(game_id)
                except OSError:
                    continue
        self._scanDone.emit(found)

    @Slot(object)
    def _receive_scan(self, result):
        self._cache_ids=sorted(set(result))
        self._cache_state="complete"
        self.cacheChanged.emit()

    @Slot(str)
    def _remember_cached(self, game_id):
        if game_id not in self._cache_ids:
            self._cache_ids=sorted(self._cache_ids+[game_id])
            self.cacheChanged.emit()

    @Slot(str)
    def _forget_cached(self, game_id):
        if game_id in self._cache_ids:
            self._cache_ids=[x for x in self._cache_ids if x!=game_id]
            self.cacheChanged.emit()
        self.removed.emit(game_id)

    @Slot("QVariantList")
    def removeCached(self, ids):
        ids=list(dict.fromkeys(x for x in ids if isinstance(x,str) and x in self._cache_ids))
        if self.preview or not ids or self._mutating or self._installing:
            return
        self._mutating=True
        self.cacheChanged.emit()
        self.jobs.put(("remove",ids))

    def remove_cache(self,ids):
        errors=[]
        for game_id in ids:
            pkg=self.packages.get(game_id)
            if not pkg:continue
            path=cache_path(self.folder,pkg)
            try:
                if self.folder.is_symlink() or not ordinary_file(path):
                    if path.exists() or path.is_symlink():
                        raise ValueError("Not a regular Link package")
                else:
                    # Do not delete something that was replaced after cache indexing.
                    if not verified(path,pkg,lambda:False):
                        raise ValueError("Cached package changed; refusing deletion")
                    path.unlink()
                self._removed.emit(game_id)
            except (OSError,ValueError) as exc:
                errors.append(f"{pkg.name}: {exc}")
        self._operationDone.emit(errors)

    @Slot(object)
    def _receive_operation(self,errors):
        self._mutating=False
        self.cacheChanged.emit()
        if errors:self.operationFailed.emit("; ".join(errors)[:700])

    def _valid_install_ids(self,ids):
        from link_v2.install_stage import installable
        return list(dict.fromkeys(x for x in ids if isinstance(x,str) and x in self._cache_ids and installable(self.raw_entries.get(x,{}))))

    def _begin_install(self,ids):
        if self.preview or self._installing or self._mutating or not ids:return False
        if any(x not in self._cache_ids for x in ids):return False
        self._installing=True
        self._install_message="Preparing selected packages"
        self._install_percent=0
        self._install_cancel.clear()
        self.installChanged.emit()
        return True

    @Slot("QVariantList", QUrl)
    def stageSD(self, ids, url):
        if not url.isLocalFile():return
        valid=self._valid_install_ids(ids)
        if len(valid)!=len(set(ids)):
            self.operationFailed.emit("Only verified supported PortMaster packages can be installed")
            return
        if self._begin_install(valid):
            self.jobs.put(("install",(valid,"sd",url.toLocalFile())))

    @Slot("QVariantList",str,int,str,str)
    def stageWiFi(self, ids, host, port, password, storage):
        valid=self._valid_install_ids(ids)
        if len(valid)!=len(set(ids)):
            self.operationFailed.emit("Only verified supported PortMaster packages can be installed")
            return
        if self._begin_install(valid):
            self.jobs.put(("install",(valid,"wifi",(host,port,password,storage))))

    @Slot(bool)
    def approveFingerprint(self, approved):
        if self._trust_event is not None:
            self._trust_result=approved
            self._trust_event.set()

    @Slot()
    def cancelInstall(self):
        if self._installing:
            self._install_cancel.set()
            if self._trust_event is not None:self._trust_event.set()

    def stage_packages(self, ids, kind, target):
        result=[]
        connection=client=None
        cancel=self._install_cancel.is_set
        try:
            from link_v2.install_stage import stage_sd, stage_sftp
            if kind=="wifi":
                host,port,password,storage=target
                def approve(addr,fp):
                    self._trust_event=threading.Event()
                    self._trust_result=False
                    self.fingerprintRequested.emit(addr,fp)
                    approved=self._trust_event.wait(90) and self._trust_result and not cancel()
                    self._trust_event=None
                    return approved
                connection,client=transport.connect(host.strip(),port,password,approve)
            for i,game_id in enumerate(ids):
                if cancel():raise InterruptedError("Cancelled")
                pkg=self.packages[game_id]
                raw=self.raw_entries[game_id]
                path=cache_path(self.folder,pkg)
                self._stageProgress.emit(pkg.name,round(i*100/len(ids)))
                def progress(done,total,phase):
                    unit=0 if not total else min(1,max(0,done/total))
                    self._stageProgress.emit(pkg.name+" · "+{"verify_source":"проверка ZIP","copy":"передача","verify_readback":"проверка копии","staged":"передано","already_present":"уже на устройстве"}.get(phase,phase),round((i+unit)*100/len(ids)))
                if kind=="sd":
                    staged=stage_sd(raw,path,target,cancel=cancel,progress=progress)
                else:
                    staged=stage_sftp(raw,path,client,storage,cancel=cancel,progress=progress)
                result.append({"id":game_id,"destination":staged.destination,"alreadyPresent":staged.already_present})
            self._stageDone.emit((result,""))
        except Exception as exc:
            self._stageDone.emit((result,str(exc)[:350]))
        finally:
            if client:client.close()
            if connection:connection.close()

    @Slot(str,int)
    def _receive_stage_progress(self,message,percent):
        self._install_message=message
        self._install_percent=percent
        self.installChanged.emit()

    @Slot(object)
    def _receive_stage_done(self,result):
        staged,error=result
        self._installing=False
        self._install_message=""
        self._install_percent=0
        self.installChanged.emit()
        if staged:self.installFinished.emit(staged)
        if error:self.operationFailed.emit(error)

    def worker(self):
        while True:
            op,payload=self.jobs.get()
            try:
                if op=="scan":
                    try:self.scan_cache()
                    except Exception:self._scanDone.emit([])
                elif op=="remove":
                    self.remove_cache(payload)
                elif op=="install":
                    self.stage_packages(*payload)
                elif op=="download":
                    pkg,event=payload
                    try:
                        if event.is_set():continue
                        self.progress.emit(pkg.id,"downloading",0)
                        download(pkg,self.folder,event.is_set,
                             lambda percent: None if event.is_set() else self.progress.emit(pkg.id,"downloading",min(99,percent)))
                        if not event.is_set():
                            self._cached.emit(pkg.id)
                            self.progress.emit(pkg.id,"complete",100)
                    except Exception as exc:
                        if not event.is_set():self.failed.emit(pkg.id,str(exc)[:300])
                    finally:
                        with self.lock:
                            if self.pending.get(pkg.id) is event:self.pending.pop(pkg.id,None)
            finally:
                self.jobs.task_done()