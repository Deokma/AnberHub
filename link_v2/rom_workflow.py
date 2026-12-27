"""Desktop controller for firmware-aware transfer of a user-selected ROM."""
from dataclasses import asdict
from pathlib import Path
import threading
from PySide6.QtCore import QObject, Property, QUrl, Signal, Slot, QSettings

from link import store_discovery, transport
from link_v2.rom_collection import find, validate, Match


class RomWorkflow(QObject):
    changed=Signal()
    fingerprintRequested=Signal(str,str)
    _inspected=Signal(object)
    _matched=Signal(object)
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
        self._settings=QSettings()
        self._collection_folder="" if preview else self._settings.value("romCollectionFolder","",type=str)
        self._collection_recursive=False if preview else self._settings.value("romCollectionFolderRecursive",False,type=bool)
        self._collection_state="unconfigured" if not self._collection_folder else "idle"
        self._file_auto=False
        self._busy=False
        self._mode=""
        self._message=""
        self._percent=0
        self._destination=""
        self._cancel=threading.Event()
        self._trust_event=None
        self._trust_result=False
        self._inspected.connect(self._receive_inspected)
        self._matched.connect(self._receive_match)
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

    @Property(str,notify=changed)
    def collectionFolder(self):return self._collection_folder

    @Property(QUrl,notify=changed)
    def collectionFolderUrl(self):return QUrl.fromLocalFile(self._collection_folder) if self._collection_folder else QUrl()

    @Property(str,notify=changed)
    def collectionState(self):return self._collection_state

    @Property(str,notify=changed)
    def collectionMessage(self):
        return {
            "idle":"Выберите игру для поиска в коллекции.",
            "unconfigured":"Выберите папку с вашей коллекцией ROM один раз.",
            "searching":"Поиск ROM в локальной коллекции…",
            "found":"Найден один подходящий ROM в вашей коллекции.",
            "not-found":"В коллекции нет точного совпадения. Выберите локальный ROM.",
            "ambiguous":"Найдено несколько подходящих ROM. Выберите нужный вариант вручную.",
            "invalid":"Найденный ROM не прошёл проверку формата. Выберите другой файл.",
            "unsupported":"Для этого формата автоматическое сопоставление недоступно. Выберите файл.",
            "error":"Не удалось полностью проверить папку. Выберите другую папку или ROM.",
            "cancelled":"Поиск отменён.",
            "manual":"Выбран локальный ROM.",
        }.get(self._collection_state,"")

    @Property(bool,notify=changed)
    def sourceReady(self):return self._file is not None

    @Slot(QUrl)
    def setCollectionFolder(self,url):
        if self._busy or not url.isLocalFile():return
        path=Path(url.toLocalFile())
        if not store_discovery._plain(path,True):
            self._file=None;self._file_size=0;self._file_auto=False
            self._collection_state="error"; self.changed.emit(); return
        self._collection_folder=str(path)
        self._collection_recursive=True
        if not self.preview:
            self._settings.setValue("romCollectionFolder",self._collection_folder)
            self._settings.setValue("romCollectionFolderRecursive",True)
            self._settings.sync()
        self.rescanCollection()

    @Slot()
    def clearCollectionFolder(self):
        if self._busy:return
        self._collection_folder="";self._collection_recursive=False;self._collection_state="unconfigured"
        if not self.preview:
            self._settings.remove("romCollectionFolder")
            self._settings.remove("romCollectionFolderRecursive")
            self._settings.remove("romLastFolder")
            self._settings.sync()
        if self._file_auto:self._file=None;self._file_size=0;self._file_auto=False
        self.changed.emit()

    @Slot()
    def rescanCollection(self):
        if self._busy:return
        self._file=None;self._file_size=0;self._file_auto=False
        self._destination=""
        if not self._collection_folder or not self._spec:
            self._collection_state="idle" if self._collection_folder else "unconfigured"
            self.changed.emit();return
        self._collection_state="searching"
        self._thread("collection",self._scan_collection_only)

    def _scan_collection_only(self):
        self._matched.emit(self._find_collection())
        self._finished.emit(None)

    def _find_collection(self):
        return find(self._collection_folder,self._spec,self._game_title,cancel=self._cancel.is_set,recursive=self._collection_recursive)

    @Slot(object)
    def _receive_match(self,result):
        self._collection_state=result.state
        self._file=result.path;self._file_size=result.size
        self._file_auto=result.path is not None
        self.changed.emit()

    @Slot("QVariantMap",result=bool)
    def supportsGame(self,game):
        from link_v2.rom_environment import plan
        ident=str(game.get("id","")).split(":")
        return bool(game.get("source")=="RomsFun" and len(ident)==3 and ident[0]=="rf" and plan(ident[1]))

    @Slot("QVariantMap","QVariantMap")
    def prepare(self,game,target):
        if self._busy:return
        from link_v2.rom_environment import plan
        self._game_title=str(game.get("title",""))[:220]
        ident=str(game.get("id","")).split(":")
        self._spec=plan(ident[1]) if game.get("source")=="RomsFun" and len(ident)==3 and ident[0]=="rf" else None
        if self._spec and not self.preview:
            recent=self._settings.value("romLastFolder/"+self._spec.id,"",type=str)
            if recent and store_discovery._plain(Path(recent),True):
                self._collection_folder=recent;self._collection_recursive=False
            else:
                self._collection_folder=self._settings.value("romCollectionFolder","",type=str)
                self._collection_recursive=self._settings.value("romCollectionFolderRecursive",False,type=bool)
        self._target=dict(target) if target.get("kind") in {"sd","wifi","adb","knulli_wifi"} else {}
        self._environment={};self._file=None;self._file_size=0;self._file_auto=False
        self._collection_state="idle" if self._collection_folder else "unconfigured"
        self._message="";self._destination="";self._percent=0;self._mode=""
        self.changed.emit()
        if not self._spec:return
        inspect=not self.preview and self._target.get("kind") in {"sd","adb"}
        scan=bool(self._collection_folder)
        if not scan and not inspect:return
        if scan:self._collection_state="searching"
        def read():
            if scan:self._matched.emit(self._find_collection())
            if not self._cancel.is_set() and inspect:
                if self._target.get("kind")=="sd":
                    from link_v2.rom_environment import inspect_sd
                    self._inspected.emit(asdict(inspect_sd(self._spec,QUrl(self._target["path"]).toLocalFile())))
                else:
                    from link_v2.adb_device import inspect_rom
                    self._inspected.emit(self._inspect_usb_environment())
            self._finished.emit(None)
        self._thread("inspect" if inspect else "collection",read)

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
            size=validate(self._spec,path)
            self._file=path;self._file_size=size;self._file_auto=False
            self._collection_state="manual";self._message="";self._destination=""
            # The user selected this folder's file explicitly. Remember only
            # its parent, not unrelated subdirectories, for future matching.
            parent=path.parent
            if store_discovery._plain(parent,True):
                self._collection_folder=str(parent);self._collection_recursive=False
                if not self.preview:
                    self._settings.setValue("romCollectionFolder",str(parent))
                    self._settings.setValue("romCollectionFolderRecursive",False)
                    self._settings.setValue("romLastFolder/"+self._spec.id,str(parent))
                    self._settings.sync()
        except (OSError,ValueError) as exc:
            self._message=str(exc)
            self._file=None;self._file_size=0;self._file_auto=False
            self._collection_state="invalid"
        self.changed.emit()

    @Slot()
    def transferSD(self):
        if self.preview or self._busy or not self._file or not self._spec or self._target.get("kind")!="sd":return
        def transfer():
            validate(self._spec,self._file,require_strict=self._file_auto)
            from link_v2.rom_environment import inspect_sd,stage_sd
            selected=QUrl(self._target["path"]).toLocalFile()
            self._inspected.emit(asdict(inspect_sd(self._spec,selected)))
            result=stage_sd(self._spec,self._file,selected,cancel=self._cancel.is_set,progress=self._report_progress)
            self._finished.emit(result)
        self._thread("transfer",transfer)

    def _inspect_usb_environment(self):
        from link_v2.adb_device import inspect_rom
        env=asdict(inspect_rom(self._spec,self._target["serial"]))
        if (not env.get("directory_exists") or env.get("core_state")!="present" or env.get("emulator_state")!="present"):
            try:
                from link_v2.rom_repair import inspect_knulli_folder_preparation
                repair=inspect_knulli_folder_preparation(self._spec,self._target["serial"])
                env.update(repair.as_row())
            except Exception:
                env.update(folderPreparationState="unavailable",canPrepareFolder=False,folderPreparationReason="Безопасное восстановление окружения не подтверждено.")
        return env

    @Property(bool,notify=changed)
    def canPrepareRomFolder(self):
        return bool(self._target.get("kind")=="adb" and self._environment.get("canPrepareFolder")
                    and not self._environment.get("directory_exists") and self._spec)

    @Slot(str)
    def recheckUSB(self,serial):
        if self.preview or self._busy or self._target.get("kind")!="adb" or serial!=self._target.get("serial") or not self._spec:return
        def read():
            self._inspected.emit(self._inspect_usb_environment())
            self._finished.emit(None)
        self._thread("inspect",read)

    @Slot(str)
    def prepareFolderUSB(self,serial):
        if self.preview or self._busy or serial!=self._target.get("serial") or not self.canPrepareRomFolder:return
        def prepare_folder():
            from link_v2.rom_repair import prepare_knulli_rom_folder
            transport._check(self._cancel.is_set)
            prepare_knulli_rom_folder(self._spec,serial,confirmed=True)
            env=self._inspect_usb_environment()
            self._inspected.emit(env)
            if not (env.get("directory_exists") and env.get("firmware")=="knulli" and env.get("core_state")=="present" and env.get("emulator_state")=="present"):
                raise RuntimeError("Не удалось подтвердить готовность окружения после подготовки.")
            self._finished.emit(None)
        self._thread("prepare_folder",prepare_folder)

    @Property(bool,notify=changed)
    def usbEnvironmentReady(self):
        return (self._target.get("kind") == "adb" and self._environment.get("directory_exists")
                and self._environment.get("firmware") == "knulli"
                and self._environment.get("core_state") == "present"
                and self._environment.get("emulator_state") == "present")

    @Slot()
    def transferUSB(self):
        if self.preview or self._busy or not self._file or not self._spec or not self.usbEnvironmentReady:
            return
        def transfer():
            validate(self._spec,self._file,require_strict=self._file_auto)
            from link_v2.rom_usb import stage_usb
            result = stage_usb(self._spec, self._file, self._target["serial"],
                               cancel=self._cancel.is_set, progress=self._report_progress)
            self._finished.emit(result)
        self._thread("transfer", transfer)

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
                validate(self._spec,self._file,require_strict=self._file_auto)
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
        mode=self._mode
        self._busy=False;self._mode=""
        if result is not None:
            self._environment=asdict(result.environment)
            self._destination=result.destination
            self._message="ROM уже находится на устройстве" if result.already_present else "ROM передан и проверен"
            self._percent=100
        elif mode=="inspect":self._message="Проверка доступного окружения завершена"
        elif mode=="prepare_folder":self._message="Каталог ROM подготовлен"
        self.changed.emit()

    @Slot(str)
    def _receive_error(self,message):
        self._busy=False;self._mode="";self._message=message
        self.changed.emit()
