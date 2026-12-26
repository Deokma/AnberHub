"""Desktop controller for firmware-aware transfer of a user-selected ROM."""
from dataclasses import asdict
from pathlib import Path
import threading
from PySide6.QtCore import QObject, Property, QUrl, Signal, Slot

from link import store_discovery, transport


class RomWorkflow(QObject):
    changed=Signal()
    fingerprintRequested=Signal(str,str)
    _inspected=Signal(object)
    _progress=Signal(int,str)
    _finished=Signal(object)
    _error=Signal(str)

    def __init__(self,parent=None,preview=False):
        super().__init__(parent)
        self.preview=preview
        self._spec=None
        self._game_title=""
        self._target={}
        self._environment={}
        self._file=None
        self._file_size=0
        self._busy=False
        self._mode=""
        self._message=""
        self._percent=0
        self._destination=""
        self._cancel=threading.Event()
        self._trust_event=None
        self._trust_result=False
        self._inspected.connect(self._receive_inspected)
        self._progress.connect(self._receive_progress)
        self._finished.connect(self._receive_finished)
        self._error.connect(self._receive_error)

    @Property("QVariantMap",notify=changed)
    def spec(self):
        if self._spec is None:return {}
        x=asdict(self._spec)
        for key in ("extensions","folder_candidates","bios_names"):
            if key in x:x[key]=list(x[key])
        return x

    @Property("QVariantMap",notify=changed)
    def environment(self):return self._environment

    @Property(str,notify=changed)
    def gameTitle(self):return self._game_title

    @Property(str,notify=changed)
    def filename(self):return self._file.name if self._file else ""

    @Property(str,notify=changed)
    def fileSize(self):return f"{self._file_size/1048576:.1f} MB" if self._file else ""

    @Property("QVariantMap",notify=changed)
    def target(self):return self._target

    @Property(bool,notify=changed)
    def busy(self):return self._busy

    @Property(str,notify=changed)
    def mode(self):return self._mode

    @Property(str,notify=changed)
    def message(self):return self._message

    @Property(int,notify=changed)
    def percent(self):return self._percent

    @Property(str,notify=changed)
    def destination(self):return self._destination

    @Property("QStringList",notify=changed)
    def fileFilters(self):
        return ["ROM ("+" ".join("*"+x for x in self._spec.extensions)+")"] if self._spec else []

    @Slot("QVariantMap","QVariantMap")
    def prepare(self,game,target):
        if self._busy:return
        from link_v2.rom_environment import plan
        self._game_title=str(game.get("title",""))[:220]
        ident=str(game.get("id","")).split(":")
        self._spec=plan(ident[1]) if game.get("source")=="RomsFun" and len(ident)==3 and ident[0]=="rf" else None
        self._target=dict(target) if target.get("kind") in {"sd","wifi"} else {}
        self._environment={};self._file=None;self._file_size=0
        self._message="";self._destination="";self._percent=0;self._mode=""
        self.changed.emit()
        if self._spec and self._target.get("kind")=="sd" and not self.preview:
            self._inspect_sd()

    def _thread(self, mode, action):
        self._busy=True;self._mode=mode;self._message="";self._percent=0;self._cancel.clear()
        self.changed.emit()
        def work():
            try:action()
            except Exception as exc:self._error.emit(str(exc)[:350])
        threading.Thread(target=work,daemon=True).start()

    def _inspect_sd(self):
        def read():
            from link_v2.rom_environment import inspect_sd
            env=inspect_sd(self._spec,QUrl(self._target["path"]).toLocalFile())
            self._inspected.emit(asdict(env))
            self._finished.emit(None)
        self._thread("inspect",read)

    @Slot(QUrl)
    def selectFile(self,url):
        if self._busy or not self._spec or not url.isLocalFile():return
        path=Path(url.toLocalFile())
        try:
            if not store_discovery._plain(path,False) or path.suffix.casefold() not in self._spec.extensions:
                raise ValueError("File format does not match the selected ROM system")
            size=path.stat().st_size
            if not 0<size<=self._spec.max_size:
                raise ValueError("ROM size is outside the system limits")
            self._file=path;self._file_size=size;self._message="";self._destination=""
        except (OSError,ValueError) as exc:
            self._message=str(exc)
            self._file=None;self._file_size=0
        self.changed.emit()

    @Slot()
    def transferSD(self):
        if self.preview or self._busy or not self._file or not self._spec or self._target.get("kind")!="sd":return
        def transfer():
            from link_v2.rom_environment import inspect_sd,stage_sd
            selected=QUrl(self._target["path"]).toLocalFile()
            self._inspected.emit(asdict(inspect_sd(self._spec,selected)))
            result=stage_sd(self._spec,self._file,selected,cancel=self._cancel.is_set,progress=self._report_progress)
            self._finished.emit(result)
        self._thread("transfer",transfer)

    @Slot(str,bool)
    def wifi(self,password,inspect_only):
        if self.preview or self._busy or not self._spec or self._target.get("kind")!="wifi" or (not inspect_only and not self._file):return
        host,port,storage=self._target["host"],self._target["port"],self._target["storage"]
        def read_or_transfer():
            from link_v2.rom_environment import inspect_sftp,stage_sftp
            def approve(addr,fp):
                self._trust_event=threading.Event();self._trust_result=False
                self.fingerprintRequested.emit(addr,fp)
                approved=self._trust_event.wait(90) and self._trust_result and not self._cancel.is_set()
                self._trust_event=None
                return approved
            t,client=transport.connect(host,port,password,approve)
            try:
                env=inspect_sftp(self._spec,client,storage)
                self._inspected.emit(asdict(env))
                if inspect_only:self._finished.emit(None);return
                result=stage_sftp(self._spec,self._file,client,storage,cancel=self._cancel.is_set,progress=self._report_progress)
                self._finished.emit(result)
            finally:client.close();t.close()
        self._thread("inspect" if inspect_only else "transfer",read_or_transfer)

    def _report_progress(self,done,total,phase):
        label={"verify_source":"Проверка файла","copy":"Передача","verify_readback":"Проверка копии","staged":"Передано","already_present":"Уже на устройстве"}.get(phase,phase)
        self._progress.emit(round(done*100/total) if total else 0,label)

    @Slot(bool)
    def approveFingerprint(self,approved):
        if self._trust_event is not None:
            self._trust_result=approved;self._trust_event.set()

    @Slot()
    def cancel(self):
        if self._busy:
            self._cancel.set()
            if self._trust_event is not None:self._trust_event.set()

    @Slot(object)
    def _receive_inspected(self,env):
        self._environment=env
        self.changed.emit()

    @Slot(int,str)
    def _receive_progress(self,percent,message):
        self._percent=percent;self._message=message
        self.changed.emit()

    @Slot(object)
    def _receive_finished(self,result):
        self._busy=False;self._mode=""
        if result is not None:
            self._environment=asdict(result.environment)
            self._destination=result.destination
            self._message="ROM уже находится на устройстве" if result.already_present else "ROM передан и проверен"
            self._percent=100
        else:self._message="Проверка доступного окружения завершена"
        self.changed.emit()

    @Slot(str)
    def _receive_error(self,message):
        self._busy=False;self._mode="";self._message=message
        self.changed.emit()