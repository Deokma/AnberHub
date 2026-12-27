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

from PySide6.QtCore import QObject, Signal, Slot, Property, QStandardPaths, QUrl, QTimer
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
    cacheProgressChanged = Signal()
    _cacheProgress = Signal(int,int)
    removed = Signal(str)
    operationFailed = Signal(str)
    installChanged = Signal()
    installFinished = Signal("QVariantList")
    hubInstallFinished = Signal(str, str)
    hubRemovalChanged = Signal()
    hubRemoved = Signal(str, str)
    gameRemovalChanged = Signal()
    batchRemovalChanged = Signal()
    deviceJobsChanged = Signal()
    updateChecksChanged = Signal()
    updatesFinished = Signal("QVariantMap")
    updatesApplied = Signal("QVariantMap")
    _updatesAppliedDone = Signal(object)
    _updatesDone = Signal(object)
    batchFinished = Signal("QVariantMap")
    _batchCheckDone = Signal(object)
    _batchDone = Signal(object)
    _batchCheckProgress = Signal(int,int)
    _deviceJobUpdate = Signal(str,str,int,str,str)
    gameRemoved = Signal(str, str, str)
    fingerprintRequested = Signal(str, str)
    _scanDone = Signal(object)
    _cached = Signal(str)
    _removed = Signal(str)
    _operationDone = Signal(object)
    _stageProgress = Signal(str, int)
    _stageDone = Signal(object)
    _hubDone = Signal(object)
    _hubCheckDone = Signal(object)
    _hubRemovalDone = Signal(object)
    _gameCheckDone = Signal(object)
    _gameRemovalDone = Signal(object)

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
        self._cache_progress={"done":0,"total":0}
        self._cacheProgress.connect(self._receive_cache_progress)
        self._mutating = False
        self._installing = False
        self._install_message = ""
        self._install_percent = 0
        self._hub_removal_state = "idle"
        self._game_removal = {}
        self._batch_removal = {}
        self._batch_plan = None
        self._batch_cancel = threading.Event()
        self._device_jobs = []
        self._device_job_generation=0
        self._device_job_tokens={}
        self._device_job_sequence=0
        self._completed_device_history=[]
        self._update_checks={}
        self._update_serial=""
        self._updatesDone.connect(self._receive_updates)
        self._updatesAppliedDone.connect(self._receive_applied_updates)
        self._batchCheckDone.connect(self._receive_batch_check)
        self._batchDone.connect(self._receive_batch_done)
        self._batchCheckProgress.connect(self._receive_batch_progress)
        self._deviceJobUpdate.connect(self._receive_device_job)
        self._hub_removal_reason = ""
        self._hub_removal_serial = ""
        self._trust_event = None
        self._trust_result = False
        self._install_cancel = threading.Event()
        self._scanDone.connect(self._receive_scan)
        self._cached.connect(self._remember_cached)
        self._removed.connect(self._forget_cached)
        self._operationDone.connect(self._receive_operation)
        self._stageProgress.connect(self._receive_stage_progress)
        self._stageDone.connect(self._receive_stage_done)
        self._hubDone.connect(self._receive_hub_done)
        self._hubCheckDone.connect(self._receive_hub_check)
        self._hubRemovalDone.connect(self._receive_hub_removal)
        self._gameCheckDone.connect(self._receive_game_check)
        self._gameRemovalDone.connect(self._receive_game_removal)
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

    @Property("QVariantMap",notify=cacheProgressChanged)
    def cacheProgress(self):
        return self._cache_progress

    @Slot(int,int)
    def _receive_cache_progress(self,done,total):
        if self._cache_state!="checking":return
        self._cache_progress={"done":done,"total":total}
        self.cacheProgressChanged.emit()

    @Property(bool, notify=cacheChanged)
    def cacheBusy(self):
        return self._mutating

    @Property(bool, notify=installChanged)
    def installing(self):
        return self._installing

    @Property("QVariantMap",notify=updateChecksChanged)
    def updateChecks(self):return self._update_checks

    @Property(str,notify=updateChecksChanged)
    def updateSerial(self):return self._update_serial

    @Slot()
    def clearUpdateChecks(self):
        if self._update_checks:
            self._update_checks={}
            self._update_serial=""
            self.updateChecksChanged.emit()

    @staticmethod
    def _update_message(state):
        return {"current":"Версия актуальна","update_available":"Есть новая версия",
                "different_unverified":"Другая версия — не подтверждено обновление","different_edition":"Другая редакция",
                "not_listed":"Нет в официальном каталоге","catalog_unavailable":"Нет доступа к каталогу",
                "incompatible":"Совместимость не подтверждена","unknown":"Версия не подтверждена",
                "not_applicable":"Проверка версии недоступна"}.get(state,"Версия не подтверждена")

    @Slot(str,"QVariantList")
    def checkUpdatesUSB(self,serial,records):
        rows=[{k:row.get(k) for k in ("id","title","location","recordType","catalogId","package")} for row in records if isinstance(row,dict) and row.get("recordType")=="port"]
        if (self.preview or self._installing or self._mutating or not serial or not 1<=len(rows)<=128
                or self._batch_removal.get("state")=="checking" or self._game_removal.get("state")=="checking"
                or self._hub_removal_state=="checking" or len({row.get("id") for row in rows})!=len(rows)):return
        self._installing=True
        self._install_cancel.clear()
        if self._update_serial!=serial:self._update_checks={}
        self._update_serial=serial
        self._install_message="Проверка официальных версий"
        self._install_percent=0
        self._start_device_jobs([{"id":row["id"],"title":row["title"],"operation":"update_check","state":"queued","percent":0,"message":"","backup":""} for row in rows])
        self.installChanged.emit()
        self.jobs.put(("update_check",(serial,rows)))

    def _check_updates(self,serial,rows):
        try:
            from link_v2.port_updates import check_updates_usb
            self._deviceJobUpdate.emit(rows[0]["id"],"running",0,"Проверка официального каталога","")
            def progress(done,total,phase):
                self._deviceJobUpdate.emit(rows[done-1]["id"],"verified",100,"Проверено","")
                if done<len(rows):self._deviceJobUpdate.emit(rows[done]["id"],"running",0,"Проверка версии","")
                self._stageProgress.emit("Проверка версий · "+str(done)+"/"+str(total),round(done*100/total) if total else 0)
            checks=check_updates_usb(serial,rows,cancel=self._install_cancel.is_set,progress=progress)
            for check in checks:
                state="error" if check.state=="catalog_unavailable" else "blocked" if check.state in ("unknown","different_edition","incompatible","not_applicable","different_unverified","not_listed") else "complete"
                self._deviceJobUpdate.emit(check.record_id,state,100,self._update_message(check.state),"")
            roles=[]
            for check in checks:
                row=check.as_row()
                if check.update_available:
                    old=self.packages.get("pm:"+check.package.casefold())
                    old_entry=self.raw_entries.get(old.id,{}) if old else {}
                    new=package_from(check.latest_entry or {})
                    has_old=bool(old and old.checksum==check.installed_md5 and old.id in self._cache_ids and ordinary_file(cache_path(self.folder,old)))
                    eligible=bool(has_old and new and new.checksum==check.latest_md5 and
                                  str(old_entry.get("kind","")).casefold()=="ready to run" and
                                  str((check.latest_entry or {}).get("kind","")).casefold()=="ready to run")
                    row["updateInstallEligible"]=eligible
                    row["updateReason"]="Подтверждена новая версия; перед заменой будет проверено полное содержимое." if eligible else "Для безопасной замены нужен исходный проверенный ZIP и самостоятельный порт."
                roles.append(row)
            self._updatesDone.emit((serial,roles,""))
        except Exception as exc:self._updatesDone.emit((serial,[],str(exc)[:350]))

    @Slot(object)
    def _receive_updates(self,result):
        serial,rows,error=result
        self._installing=False
        self._install_message=""
        self._install_percent=0
        self.installChanged.emit()
        if error:
            self._set_device_jobs([dict(row,state="cancelled",message=error) if row["state"] in ("queued","running","verified") else row for row in self._device_jobs])
            self.operationFailed.emit(error)
            return
        if serial==self._update_serial:
            self._update_checks=dict(self._update_checks,**{row["id"]:row for row in rows})
            self.updateChecksChanged.emit()
        self.updatesFinished.emit({"current":sum(row["updateState"]=="current" for row in rows),
               "available":sum(bool(row["updateAvailable"]) for row in rows),
               "unknown":sum(row["updateState"] not in ("current","update_available") for row in rows),"total":len(rows)})

    @Slot(str,"QVariantList")
    def applyUpdatesUSB(self,serial,records):
        if (self.preview or self._installing or self._mutating or serial!=self._update_serial or not 1<=len(records)<=128
                or self._batch_removal.get("state")=="checking" or self._game_removal.get("state")=="checking"
                or self._hub_removal_state=="checking"):
            return
        rows=[]
        for record in records:
            if not isinstance(record,dict) or record.get("recordType")!="port":return
            check=self._update_checks.get(record.get("id"),{})
            old=self.packages.get(record.get("catalogId"))
            latest=package_from(check.get("updateEntry") or {})
            if (not check.get("updateAvailable") or not check.get("updateInstallEligible") or not old or not latest
                    or old.checksum!=check.get("installedChecksum") or latest.checksum!=check.get("latestChecksum")
                    or old.id!=latest.id or not ordinary_file(cache_path(self.folder,old))):
                self.operationFailed.emit("Выбранная версия или исходный ZIP больше не подтверждены.")
                return
            rows.append((dict(record),old,latest))
        if len({r[0].get("id") for r in rows})!=len(rows):return
        self._install_cancel.clear()
        self._installing=True
        self._install_message="Подготовка обновлений"
        self._install_percent=0
        self._start_device_jobs([{"id":r[0]["id"],"title":r[0]["title"],"operation":"update","state":"queued","percent":0,"message":"","backup":""} for r in rows])
        self.installChanged.emit()
        self.jobs.put(("apply_updates",(serial,rows)))

    def _apply_updates(self,serial,rows):
        from link_v2.verified_port_update import update_verified_usb
        completed=0;errors=0;cancelled=0;stopped=False
        for index,(record,old,latest) in enumerate(rows):
            ident=record["id"]
            if stopped or self._install_cancel.is_set():
                self._deviceJobUpdate.emit(ident,"cancelled",0,"Очередь остановлена","")
                cancelled+=1
                continue
            self._deviceJobUpdate.emit(ident,"running",0,"Проверка исходного ZIP","")
            try:
                old_path=cache_path(self.folder,old)
                if not verified(old_path,old,self._install_cancel.is_set):raise ValueError("Исходный ZIP изменён или отсутствует")
                def downloading(percent):
                    unit=round(percent*.4)
                    self._deviceJobUpdate.emit(ident,"running",unit,"Загрузка новой версии","")
                    self._stageProgress.emit(record["title"]+" · загрузка",round((index+unit/100)*100/len(rows)))
                new_path=download(latest,self.folder,self._install_cancel.is_set,downloading)
                last=40
                def progress(done,total,phase):
                    nonlocal last
                    n=100 if phase=="updated" else 80 if phase=="verified_update" else min(60,40+round(20*done/(total or 1)))
                    last=max(last,n)
                    self._deviceJobUpdate.emit(ident,"running",last,"Проверка файлов и безопасная замена","")
                    self._stageProgress.emit(record["title"]+" · обновление",round((index+last/100)*100/len(rows)))
                result=update_verified_usb(serial,record,old_path,new_path,cancel=self._install_cancel.is_set,progress=progress)
                self._deviceJobUpdate.emit(ident,"complete",100,"Обновлено",result.backup)
                completed+=1
            except InterruptedError:
                self._deviceJobUpdate.emit(ident,"cancelled",0,"Обновление отменено","")
                cancelled+=1;stopped=True
            except Exception as exc:
                self._deviceJobUpdate.emit(ident,"error",0,str(exc)[:400],"")
                errors+=1;stopped=True
        self._updatesAppliedDone.emit({"completed":completed,"errors":errors,"cancelled":cancelled})

    @Slot(object)
    def _receive_applied_updates(self,result):
        self._installing=False
        self._install_message=""
        self._install_percent=0
        self.clearUpdateChecks()
        self.installChanged.emit()
        self.updatesApplied.emit(result)

    @Property("QVariantList",notify=deviceJobsChanged)
    def deviceJobs(self):
        return self._device_jobs

    def _start_device_jobs(self,rows):
        self._device_job_generation+=1
        self._device_job_tokens={}
        self._set_device_jobs(rows)

    def _remove_completed_device_job(self,ident,generation,token):
        if generation!=self._device_job_generation or self._device_job_tokens.get(ident)!=token:return
        rows=[row for row in self._device_jobs if not (row["id"]==ident and row["state"] in ("complete","staged"))]
        self._device_job_tokens.pop(ident,None)
        self._set_device_jobs(rows)

    def _set_device_jobs(self,rows):
        self._device_jobs=list(rows)
        self.deviceJobsChanged.emit()

    @Slot(str,str,int,str,str)
    def _receive_device_job(self,ident,state,percent,message,backup):
        rows=[dict(row) for row in self._device_jobs]
        for row in rows:
            if row["id"]==ident:
                row.update(state=state,percent=max(0,min(100,percent)),message=message,backup=backup)
                break
        else:return
        self._set_device_jobs(rows)
        if state in ("complete","staged"):
            self._device_job_sequence+=1
            token=self._device_job_sequence;generation=self._device_job_generation
            self._device_job_tokens[ident]=token
            # Keep completed recovery references in bounded session history;
            # automatic cleanup affects the visual task list only.
            self._completed_device_history=(self._completed_device_history+[dict(row)])[-256:]
            QTimer.singleShot(5000, self, lambda:self._remove_completed_device_job(ident,generation,token))
        else:
            self._device_job_tokens.pop(ident,None)

    @Property("QVariantMap",notify=batchRemovalChanged)
    def batchRemoval(self):return self._batch_removal

    @staticmethod
    def _batch_row(item):
        return {"id":item.recordId,"title":item.title,"eligible":item.eligible,"state":item.state,
                "reason":item.reason,"paths":list(item.paths),"backup":item.backup,
                "gamelistState":item.gamelistState,"gamelistReason":item.gamelistReason}

    @Slot(str,"QVariantList")
    def checkBatchRemoval(self,serial,records):
        if (self.preview or self._installing or self._mutating or not serial or not 1<=len(records)<=128
                or self._batch_removal.get("state")=="checking" or self._game_removal.get("state")=="checking"
                or self._hub_removal_state=="checking"):
            return
        try:records=[dict(row) for row in records]
        except (TypeError,ValueError):return
        self._batch_plan=None
        self._batch_cancel.clear()
        self._batch_removal={"state":"checking","serial":serial,"done":0,"total":len(records),"items":[]}
        self.batchRemovalChanged.emit()
        self.jobs.put(("batch_check",(serial,records)))

    @Slot()
    def cancelBatchCheck(self):
        if self._batch_removal.get("state")=="checking":self._batch_cancel.set()
        elif self._batch_removal.get("state") in ("ready","blocked"):
            self._batch_plan=None
            self._batch_removal={"state":"cancelled","eligibleCount":0,"items":[]}
            self.batchRemovalChanged.emit()

    @Slot(int,int)
    def _receive_batch_progress(self,done,total):
        if self._batch_removal.get("state")=="checking":
            self._batch_removal=dict(self._batch_removal,done=done,total=total)
            self.batchRemovalChanged.emit()

    def _check_batch(self,serial,records):
        try:
            from link_v2.device_batch import plan_device_batch
            plan=plan_device_batch(serial,records,cancel=self._batch_cancel.is_set,
                 progress=lambda done,total,phase:self._batchCheckProgress.emit(done,total))
            self._batchCheckDone.emit((plan,""))
        except Exception as exc:self._batchCheckDone.emit((None,str(exc)[:350]))

    @Slot(object)
    def _receive_batch_check(self,result):
        plan,error=result
        if self._batch_cancel.is_set():
            self._batch_plan=None
            self._batch_removal={"state":"cancelled","serial":plan.serial if plan else self._batch_removal.get("serial",""),
                                 "items":[],"eligibleCount":0,"reason":"Проверка отменена"}
            self.batchRemovalChanged.emit()
            return
        self._batch_plan=plan
        if plan is None:
            self._batch_removal={"state":"blocked","items":[],"reason":error}
        else:
            self._batch_removal={"state":"ready" if plan.eligibleCount else "blocked","serial":plan.serial,
                  "items":[self._batch_row(row) for row in plan.items],"eligibleCount":plan.eligibleCount,
                  "blockedCount":plan.blockedCount,"total":len(plan.items),"done":len(plan.items)}
        self.batchRemovalChanged.emit()

    @Slot(str,"QVariantList")
    def removeBatchUSB(self,serial,ids):
        plan=self._batch_plan
        if (self.preview or self._installing or self._mutating or plan is None or
            self._batch_removal.get("state")!="ready" or serial!=plan.serial or
            list(ids)!=[x.recordId for x in plan.items if x.eligible]):return
        self._install_cancel.clear()
        self._installing=True
        self._install_message="Удаление выбранных игр"
        self._install_percent=0
        self._batch_removal=dict(self._batch_removal,state="running")
        self.batchRemovalChanged.emit()
        self._start_device_jobs([{"id":x.recordId,"title":x.title,"operation":"remove","state":x.state,
                               "percent":0,"message":x.reason,"backup":""} for x in plan.items])
        self.installChanged.emit()
        self.jobs.put(("batch_remove",plan))
        self._batch_plan=None

    def _remove_batch(self,plan):
        try:
            from link_v2.device_batch import run_device_batch
            def state(row):
                self._deviceJobUpdate.emit(row.recordId,row.state,100 if row.state=="complete" else 0,row.reason or row.gamelistReason,row.backup)
            def progress(done,total,phase):
                self._stageProgress.emit("Удаление игр · "+str(done)+"/"+str(total),round(done*100/total) if total else 0)
            result=run_device_batch(plan,cancel=self._install_cancel.is_set,on_state=state,progress=progress)
            self._batchDone.emit((result,""))
        except Exception as exc:self._batchDone.emit((None,str(exc)[:350]))

    @Slot(object)
    def _receive_batch_done(self,result):
        batch,error=result
        self._installing=False
        self._install_message=""
        self._install_percent=0
        self._batch_removal={}
        self.batchRemovalChanged.emit()
        self.installChanged.emit()
        if error:
            self._set_device_jobs([dict(row,state="cancelled",message=error) if row["state"] in ("queued","running") else row for row in self._device_jobs])
            self.operationFailed.emit(error)
        else:
            self.batchFinished.emit({"completed":batch.completedCount,"errors":batch.errorCount,
                 "cancelled":batch.cancelledCount,"blocked":batch.blockedCount,
                 "items":[self._batch_row(x) for x in batch.items]})

    @Property(str, notify=installChanged)
    def installMessage(self):
        return self._install_message

    @Property(int, notify=installChanged)
    def installPercent(self):
        return self._install_percent

    @Property(str, notify=hubRemovalChanged)
    def hubRemovalState(self):
        return self._hub_removal_state

    @Property(str, notify=hubRemovalChanged)
    def hubRemovalReason(self):
        return self._hub_removal_reason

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

    @Slot()
    def refreshCache(self):
        if self.preview or self._mutating or self._installing or self._cache_state=="checking":
            return
        self._cache_state="checking"
        self._receive_cache_progress(0,0)
        self.cacheChanged.emit()
        self.jobs.put(("scan",None))

    def scan_cache(self):
        found=[]
        if self.folder.is_dir() and not self.folder.is_symlink():
            candidates=[(game_id,pkg) for game_id,pkg in self.packages.items()
                        if ordinary_file(cache_path(self.folder,pkg))]
            total=len(candidates)
            self._cacheProgress.emit(0,total)
            for i,(game_id,pkg) in enumerate(candidates,1):
                try:
                    path=cache_path(self.folder,pkg)
                    if verified(path,pkg,lambda:False):
                        found.append(game_id)
                except OSError:
                    pass
                self._cacheProgress.emit(i,total)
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

    def _begin_install(self,ids,operation="stage"):
        if self.preview or self._installing or self._mutating or self._hub_removal_state=="checking" or self._batch_removal.get("state")=="checking" or not ids:return False
        if any(x not in self._cache_ids for x in ids):return False
        self._installing=True
        self._install_message="Подготовка выбранных пакетов"
        self._start_device_jobs([{"id":x,"title":self.raw_entries.get(x,{}).get("title",x),"operation":operation,"state":"queued","percent":0,"message":"","backup":""} for x in ids])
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

    @Slot("QVariantList", str)
    def stageUSB(self, ids, serial):
        valid=self._valid_install_ids(ids)
        if len(valid)!=len(set(ids)):
            self.operationFailed.emit("Only verified supported PortMaster packages can be staged")
            return
        if self._begin_install(valid):
            self.jobs.put(("install",(valid,"adb",serial)))

    @Slot("QVariantList",str)
    def installUSB(self, ids, serial):
        valid=self._valid_install_ids(ids)
        if len(valid)!=len(set(ids)):
            self.operationFailed.emit("Выбраны непроверенные или неподдерживаемые пакеты.")
            return
        if self._begin_install(valid,"install"):
            self.jobs.put(("install",(valid,"adb_direct",serial)))

    @Slot(str)
    def installHubUSB(self, serial):
        if self.preview or self._installing or self._mutating or self._hub_removal_state=="checking" or not serial:
            return
        self._installing=True
        self._install_message="Проверка локального релиза AnberHub"
        self._install_percent=0
        self._install_cancel.clear()
        self.installChanged.emit()
        self.jobs.put(("hub",serial))

    def install_hub(self,serial):
        try:
            from link_v2.usb_installs import install_anberhub_usb
            def progress(done,total,phase):
                self._stageProgress.emit("AnberHub · "+phase,round(min(1,max(0,done/total))*100) if total else 0)
            result=install_anberhub_usb(serial,cancel=self._install_cancel.is_set,progress=progress)
            self._hubDone.emit((result.version,result.destination,""))
        except Exception as exc:
            self._hubDone.emit(("","",str(exc)[:350]))

    @Slot(object)
    def _receive_hub_done(self,result):
        version,destination,error=result
        self._installing=False
        self._install_message=""
        self._install_percent=0
        self.installChanged.emit()
        if error:self.operationFailed.emit(error)
        else:self.hubInstallFinished.emit(version,destination)

    @Slot(str)
    def checkHubRemoval(self,serial):
        if self.preview or self._installing or self._mutating or self._hub_removal_state=="checking" or not serial:
            return
        self._hub_removal_state="checking"
        self._hub_removal_reason=""
        self._hub_removal_serial=serial
        self.hubRemovalChanged.emit()
        self.jobs.put(("hub_check",serial))

    def check_hub_removal(self,serial):
        try:
            from link_v2.hub_remove import inspect_hub_removal
            plan=inspect_hub_removal(serial)
            self._hubCheckDone.emit((serial,bool(plan.eligible),str(plan.reason)[:350]))
        except Exception as exc:
            self._hubCheckDone.emit((serial,False,str(exc)[:350]))

    @Slot(object)
    def _receive_hub_check(self,result):
        serial,eligible,reason=result
        if serial!=self._hub_removal_serial:
            return
        self._hub_removal_state="eligible" if eligible else "blocked"
        self._hub_removal_reason=reason
        self.hubRemovalChanged.emit()

    @Slot(str)
    def removeHubUSB(self,serial):
        if (self.preview or self._installing or self._mutating or self._hub_removal_state!="eligible"
                or self._hub_removal_serial!=serial or self._batch_removal.get("state")=="checking"):
            return
        self._installing=True
        self._install_message="Проверка файлов AnberHub перед удалением"
        self._install_percent=0
        self._install_cancel.clear()
        self.installChanged.emit()
        self.jobs.put(("hub_remove",serial))

    def remove_hub(self,serial):
        try:
            from link_v2.hub_remove import remove_hub_usb
            def progress(done,total,phase):
                self._stageProgress.emit("AnberHub · "+phase,round(min(1,max(0,done/total))*100) if total else 0)
            result=remove_hub_usb(serial,cancel=self._install_cancel.is_set,progress=progress)
            self._hubRemovalDone.emit((result.version,result.backup,""))
        except Exception as exc:
            self._hubRemovalDone.emit(("","",str(exc)[:350]))

    @Slot(object)
    def _receive_hub_removal(self,result):
        version,backup,error=result
        self._installing=False
        self._install_message=""
        self._install_percent=0
        self._hub_removal_state="idle"
        self._hub_removal_reason=""
        self._hub_removal_serial=""
        self.hubRemovalChanged.emit()
        self.installChanged.emit()
        if error:self.operationFailed.emit(error)
        else:self.hubRemoved.emit(version,backup)

    @Property("QVariantMap", notify=gameRemovalChanged)
    def gameRemoval(self):
        return self._game_removal

    @Slot(str, "QVariantMap")
    def checkGameRemoval(self, serial, record):
        if self.preview or self._installing or self._mutating or self._game_removal.get("state") == "checking" or self._batch_removal.get("state")=="checking":
            return
        self._game_removal = {"state":"checking", "serial":serial, "record":dict(record)}
        self.gameRemovalChanged.emit()
        self.jobs.put(("game_check",(serial,dict(record))))

    def _check_game(self, serial, record):
        from link_v2.device_remove import inspect_device_removal
        plan = inspect_device_removal(serial, record)
        self._gameCheckDone.emit((serial,record,plan))

    @Slot(object)
    def _receive_game_check(self, result):
        serial,record,plan = result
        self._game_removal={"state":"eligible" if plan.eligible else "blocked",
                            "serial":serial,"record":record,"reason":plan.reason,
                            "paths":list(plan.paths)}
        self.gameRemovalChanged.emit()

    @Slot(str, str)
    def removeGameUSB(self, serial, record_id):
        plan=self._game_removal
        record=plan.get("record",{})
        if (self.preview or self._installing or self._mutating or plan.get("state")!="eligible"
                or plan.get("serial")!=serial or record.get("id")!=record_id or self._batch_removal.get("state")=="checking"):
            return
        self._installing=True
        self._install_message="Проверка и перенос в резервную папку"
        self._install_percent=0
        self._install_cancel.clear()
        self.installChanged.emit()
        self.jobs.put(("game_remove",(serial,dict(record))))

    def _remove_game(self, serial, record):
        try:
            from link_v2.device_remove import remove_device_game
            result=remove_device_game(serial,record,cancel=self._install_cancel.is_set,
                 progress=lambda done,total,phase:self._stageProgress.emit(phase,round(100*done/total)))
            self._gameRemovalDone.emit((result,""))
        except Exception as exc:
            self._gameRemovalDone.emit((None,str(exc)[:500]))

    @Slot(object)
    def _receive_game_removal(self, result):
        removed,error=result
        self._installing=False
        self._install_message=""
        self._install_percent=0
        self._game_removal={}
        self.gameRemovalChanged.emit()
        self.installChanged.emit()
        if error:self.operationFailed.emit(error)
        else:self.gameRemoved.emit(removed.record_id,removed.title,removed.backup)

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
        current_id=None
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
                current_id=game_id
                self._deviceJobUpdate.emit(game_id,"running",0,"Проверка пакета","")
                pkg=self.packages[game_id]
                raw=self.raw_entries[game_id]
                path=cache_path(self.folder,pkg)
                self._stageProgress.emit(pkg.name,round(i*100/len(ids)))
                def progress(done,total,phase):
                    unit=0 if not total else min(1,max(0,done/total))
                    self._deviceJobUpdate.emit(game_id,"running",round(unit*100),"Передача и проверка","")
                    self._stageProgress.emit(pkg.name+" · "+{"verify_source":"проверка ZIP","copy":"передача","verify_readback":"проверка копии","staged":"передано","already_present":"уже на устройстве"}.get(phase,phase),round((i+unit)*100/len(ids)))
                if kind=="sd":
                    staged=stage_sd(raw,path,target,cancel=cancel,progress=progress)
                elif kind=="adb_direct":
                    from link_v2.direct_port_install import direct_install_usb
                    def direct_progress(done,total,phase):
                        labels={"verify_source":"Проверка ZIP","prepared":"Проверка зависимостей",
                                "copy":"Пакет передан, проверка копии","publish":"Распаковка и проверка на консоли",
                                "installed":"Установлено"}
                        if phase=="verify_source":
                            unit=min(.25,max(0,done/(total or 1)*.75))
                        else:unit=min(1,max(0,done/(total or 1)))
                        self._deviceJobUpdate.emit(game_id,"running",round(unit*100),labels.get(phase,phase),"")
                        self._stageProgress.emit(pkg.name+" · "+labels.get(phase,phase),round((i+unit)*100/len(ids)))
                    installed=direct_install_usb(raw,path,target,cancel=cancel,progress=direct_progress,consume_queued=True)
                    result.append({"id":game_id,"destination":installed.destination,"status":"installed","alreadyPresent":False})
                    self._deviceJobUpdate.emit(game_id,"complete",100,"Установлено","")
                    current_id=None
                    continue
                elif kind=="adb":
                    from link_v2.usb_installs import stage_usb
                    staged=stage_usb(raw,path,target,cancel=cancel,progress=progress)
                else:
                    staged=stage_sftp(raw,path,client,storage,cancel=cancel,progress=progress)
                result.append({"id":game_id,"destination":staged.destination,"status":"staged","alreadyPresent":staged.already_present})
                self._deviceJobUpdate.emit(game_id,"staged",100,"ZIP передан в PortMaster","")
                current_id=None
            self._stageDone.emit((result,""))
        except Exception as exc:
            message=str(exc)[:350]
            if kind=="adb_direct":
                message="Прямая установка не завершена. "+message
            completed={row["id"] for row in result}
            pending=[x for x in ids if x not in completed]
            for ident in pending:
                state="cancelled" if isinstance(exc,InterruptedError) or (current_id is not None and ident!=current_id) else "error"
                self._deviceJobUpdate.emit(ident,state,0,message if ident==current_id or state=="error" else "Операция остановлена","")
            self._stageDone.emit((result,message))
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
                elif op=="hub":
                    self.install_hub(payload)
                elif op=="hub_check":
                    self.check_hub_removal(payload)
                elif op=="hub_remove":
                    self.remove_hub(payload)
                elif op=="update_check":
                    self._check_updates(*payload)
                elif op=="apply_updates":
                    self._apply_updates(*payload)
                elif op=="batch_check":
                    self._check_batch(*payload)
                elif op=="batch_remove":
                    self._remove_batch(payload)
                elif op=="game_check":
                    self._check_game(*payload)
                elif op=="game_remove":
                    self._remove_game(*payload)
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
