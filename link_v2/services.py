"""Reusable, read-only adapters for the new desktop Link."""
from pathlib import Path
import hashlib
import posixpath
import re
import stat
import sys
import threading
import time
from collections import OrderedDict
from urllib.error import HTTPError

from PySide6.QtCore import QObject, Property, Signal, Slot, QUrl, QStandardPaths
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkDiskCache
from PySide6.QtQml import QQmlNetworkAccessManagerFactory

from link import store_discovery, transport
from link.recipes import RECIPES
from link_v2.romsfun import get_platforms, get_games
from link_v2.connectivity import Connectivity
from link_v2 import rom_inventory, sftp_device, installed_metadata

COVER = re.compile(r"https://raw\.githubusercontent\.com/PortsMaster/PortMaster-(?:New|Releases)/refs/heads/main/ports/[A-Za-z0-9._+-]+/[A-Za-z0-9._+-]+\.(?:png|jpe?g|webp)", re.I)
MAX_ENTRIES = 4096
MAX_RECORDS = 1024
INTERNAL = {"anberhub", "portmaster", "oldbitshub", "gptokeyb", "control"}


def cover_url(entry):
    url = entry.get("cover", "")
    if entry.get("source") == "PortMaster" and isinstance(url, str) and COVER.fullmatch(url):
        return url
    # OldBits publishes its real covers at this exact path; the catalog exposes
    # the matching game slug, even for upcoming games. Do not use page redirects.
    if entry.get("source") == "OldBits":
        game_id = entry.get("id", "")
        if isinstance(game_id, str) and (match := re.fullmatch(r"ob:([a-z0-9][a-z0-9_-]{0,100})", game_id)):
            slug = match[1]
            if entry.get("info") == "https://oldbits.net/games/" + slug:
                return "https://oldbits.net/media/covers/" + slug + "_lb.webp"
    return ""


class ArtworkNetworkFactory(QQmlNetworkAccessManagerFactory):
    """Native Qt HTTP cache, bounded and separate from user game files."""
    def create(self, parent):
        manager = QNetworkAccessManager(parent)
        cache = QNetworkDiskCache(manager)
        directory = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation)) / "port-covers"
        cache.setCacheDirectory(str(directory))
        cache.setMaximumCacheSize(128 * 1024 * 1024)
        manager.setCache(cache)
        return manager


def key(text):
    return "".join(c for c in text.casefold() if c.isascii() and c.isalnum())


def shell_launcher(name, header):
    if (not name.lower().endswith(".sh") or name.startswith(".") or
            len(name.encode("utf-8")) > 255 or any(ord(c) < 32 or ord(c) == 127 or c in "/\\:" for c in name) or
            key(name[:-3]) in INTERNAL):
        return False
    first = header.splitlines()[0] if header else b""
    return bool(re.fullmatch(rb"#!\s*(?:(?:/bin|/usr/bin)/(?:sh|bash|ash)|(?:/bin|/usr/bin)/env\s+(?:sh|bash|ash))(?:\s+[^\r\n]*)?", first))


def catalog_index(entries):
    index = {}
    for entry in entries:
        for token in {key(entry["title"]), key(Path(entry["package"]).stem)} - {""}:
            index.setdefault(token, set()).add(entry["id"])
        package=entry.get("package","")
        if (entry.get("source")=="PortMaster" and isinstance(package,str) and
                re.fullmatch(r"[A-Za-z0-9._+-]{1,120}\.zip",package) and
                entry.get("id")=="pm:"+package.casefold()):
            index.setdefault("@pm:"+package.casefold(),set()).add(entry["id"])
    by_id = {entry["id"]: entry for entry in entries}
    return {k: by_id[next(iter(v))] for k, v in index.items() if len(v) == 1}


def record(name, location, index, header=b""):
    title = name[:-3]
    # PortMaster declares the exact package in the launcher's metadata. Prefer
    # a validated official marker over ambiguous normalized title/filename
    # matches (e.g. Stardew Valley mainline vs Compatibility).
    markers=re.findall(rb"(?m)^[ \t]*#[ \t]*PORTMASTER:[ \t]*([A-Za-z0-9._+-]{1,120}\.zip)(?:[ \t]*,|[ \t]*\r?$)",header)
    declared={m.decode("ascii").casefold() for m in markers}
    matched=(index.get("@pm:"+next(iter(declared))) if len(declared)==1 else None) if declared else index.get(key(title))
    result = dict(matched) if matched else {
        "title": title, "source": "Local", "art": "", "color": "#375b67",
        "bridge": False, "package": "", "kind": "Installed launcher", "size": "-",
        "status": "", "compat": "", "info": "", "required": "", "ready": False,
    }
    result["catalogId"] = result.get("id", "")
    result["id"] = "installed:" + hashlib.sha256(location.encode("utf-8")).hexdigest()[:24]
    result.pop("sizeBytes",None)
    result.update(size="-", demoSize="-", installedSizeKnown=False, updateAvailable=False, location=location, recordType="port", status="Launcher found", ready=False, downloadable=False)
    return result


def sd_inventory(selected, entries):
    root = Path(selected)
    if not store_discovery._plain(root, True):
        raise ValueError("Select a real local folder or SD-card mount")
    roots = []
    roms = None
    if root.name.casefold() == "ports":
        roots.append(root)
    else:
        def child(base, name):
            matches = [p for p in base.iterdir() if p.name.casefold() == name]
            if len(matches) > 1:
                raise ValueError("Ambiguous storage directory")
            return matches[0] if matches and store_discovery._plain(matches[0], True) else None
        direct = child(root, "ports")
        roms = root if root.name.casefold()=="roms" else child(root, "roms")
        nested = child(roms, "ports") if roms else None
        roots = list(dict.fromkeys(p for p in (direct,nested) if p is not None))
    if not roots and roms is None:
        raise ValueError("No Ports or ROMS directory found")
    index = catalog_index(entries)
    result = []
    for ports in roots:
        for i, path in enumerate(ports.iterdir()):
            if i >= MAX_ENTRIES:
                raise ValueError("Port directory exceeds inventory limit")
            if not path.name.lower().endswith(".sh") or not store_discovery._plain(path, False):
                continue
            with path.open("rb") as stream:
                header = stream.read(192)
            if shell_launcher(path.name, header):
                row=record(path.name,str(path),index,header=header)
                installed_metadata.sd_port(row,ports,path.name,header,artwork=len(result)<16)
                result.append(row)
            if len(result) > MAX_RECORDS:
                raise ValueError("Too many installed launchers")
    if roms is not None:
        result.extend(rom_inventory.sd_inventory(roms))
    return sorted(result, key=lambda x: x["title"].casefold())


def _remote_ports(client,roots,entries):
    index=catalog_index(entries)
    result=[]
    for ports in dict.fromkeys(roots):
        listing=[]
        for i,entry in enumerate(client.listdir_iter(ports,read_aheads=1)):
            if i>=MAX_ENTRIES:
                raise ValueError("Port directory exceeds inventory limit")
            listing.append(entry)
        for entry in listing:
            name=entry.filename
            if (not stat.S_ISREG(entry.st_mode) or not name.lower().endswith(".sh") or
                    name.startswith(".") or any(c in name for c in "/\\:") or name in (".","..")):
                continue
            path=posixpath.join(ports,name)
            if not stat.S_ISREG(client.lstat(path).st_mode):
                continue
            with client.open(path,"rb") as stream:
                header=stream.read(192)
            if shell_launcher(name,header):
                row=record(name,path,index,header=header)
                installed_metadata.sftp_port(client,row,ports,name,header,artwork=len(result)<16)
                result.append(row)
            if len(result)>MAX_RECORDS:
                raise ValueError("Too many installed launchers")
    return result


def remote_inventory(client, storage, entries):
    if storage not in transport.STORAGE:
        raise ValueError("Invalid storage selection")
    root=transport._directory(client,"/",storage)
    if root is None:
        raise ValueError("Selected storage is not mounted")
    roms=transport._directory(client,root,"ROMS")
    roots=[transport._directory(client,base,"Ports") for base in (root,roms) if base]
    roots=[p for p in roots if p]
    if not roots and roms is None:
        raise ValueError("No Ports or ROMS directory on this storage")
    result=_remote_ports(client,roots,entries)
    if roms is not None:
        result.extend(rom_inventory.remote_inventory(client,roms))
    return sorted(result,key=lambda x:x["title"].casefold())


def knulli_inventory(client,entries):
    """Fixed KNULLI userdata ROM root; never inspect unrelated system data."""
    roms=sftp_device.knulli_rom_root(client)
    ports=transport._directory(client,roms,"ports")
    result=_remote_ports(client,[ports] if ports else [],entries)
    result.extend(rom_inventory.remote_inventory(client,roms))
    return sorted(result,key=lambda x:x["title"].casefold())

def bridge_scan(discover=store_discovery.discover):
    result = {}
    for recipe in RECIPES.values():
        if sys.platform == "darwin" and discover is store_discovery.discover:
            home = Path.home()
            found = discover(recipe, steam_roots=[home / "Library/Application Support/Steam"],
                             gog_roots=[home / "GOG Games", Path("/Applications")])
        else:
            found = discover(recipe)
        result[recipe.catalog_id] = [{"store": store, "path": str(path)} for store, path in found]
    return result


class Services(QObject):
    bridgeChanged = Signal()
    romsfunChanged = Signal()
    romsfunContentChanged = Signal()
    romsfunPlatformsChanged = Signal()
    _romsfunDone = Signal(object)
    libraryChanged = Signal()
    deviceChanged = Signal()
    deviceProgressChanged = Signal()
    _deviceProgress = Signal(str,int,int)
    fingerprintRequested = Signal(str, str)
    error = Signal(str)
    _bridgeDone = Signal(object)
    _libraryDone = Signal(object)
    _failed = Signal(str, str)

    def __init__(self, entries, preview=False):
        super().__init__()
        self.entries = entries
        self._preview = preview
        self._connectivity = Connectivity(preview, self)
        self._romsfun_state = "idle"
        self._romsfun_code = ""
        self._romsfun_platforms = []
        self._romsfun_games = []
        self._romsfun_selected = ""
        self._romsfun_page = 1
        self._romsfun_has_next = False
        self._romsfun_total = None
        self._romsfun_start = None
        self._romsfun_end = None
        self._romsfun_has_committed_page = False
        self._romsfun_pending_selected = ""
        self._romsfun_pending_page = 0
        # Bounded, session-local page cache. Fresh visits are instantaneous;
        # expired pages stay visible until a successful revalidation.
        self._romsfun_cache = OrderedDict()
        self._romsfunDone.connect(self._receive_romsfun)
        self._bridge = {}
        self._bridge_owned = None
        self._bridge_state = "idle"
        self._library = []
        self._device_state = "offline"
        self._device_refreshing = False
        self._device_progress={"label":"","done":0,"total":0}
        self._deviceProgress.connect(self._receive_device_progress)
        self._device_label = ""
        self._device_target = {}
        self._trust_event = None
        self._trust_result = False
        self._bridgeDone.connect(self._receive_bridge)
        self._libraryDone.connect(self._receive_library)
        self._failed.connect(self._receive_failure)

    @Property(QObject, constant=True)
    def connectivity(self):
        return self._connectivity

    @Property(str, notify=romsfunChanged)
    def romsfunState(self):
        return self._romsfun_state

    @Property(str, notify=romsfunChanged)
    def romsfunCode(self):
        return self._romsfun_code

    @Property("QVariantList", notify=romsfunPlatformsChanged)
    def romsfunPlatforms(self):
        return self._romsfun_platforms

    @Property("QVariantList", notify=romsfunContentChanged)
    def romsfunGames(self):
        return self._romsfun_games

    @Property("QVariantList",notify=romsfunContentChanged)
    def romsfunObservedGames(self):
        rows={}
        for _,content in self._romsfun_cache.values():
            for game in content[0]:
                if game.get("id"):rows[game["id"]]=game
        for game in self._romsfun_games:
            if game.get("id"):rows[game["id"]]=game
        return list(rows.values())

    @Property(str, notify=romsfunContentChanged)
    def romsfunSelected(self):
        return self._romsfun_selected

    @Property(int, notify=romsfunContentChanged)
    def romsfunPage(self):
        return self._romsfun_page

    @Property(bool, notify=romsfunContentChanged)
    def romsfunHasNext(self):
        return self._romsfun_has_next

    @Property(int, notify=romsfunContentChanged)
    def romsfunTotal(self):
        return self._romsfun_total if self._romsfun_total is not None else -1

    @Property(int, notify=romsfunContentChanged)
    def romsfunStart(self):
        return self._romsfun_start if self._romsfun_start is not None else -1

    @Property(int, notify=romsfunContentChanged)
    def romsfunEnd(self):
        return self._romsfun_end if self._romsfun_end is not None else -1

    @Property(bool, notify=romsfunContentChanged)
    def romsfunHasCommittedPage(self):
        return self._romsfun_has_committed_page

    @Property(str, notify=romsfunChanged)
    def romsfunPendingSelected(self):
        return self._romsfun_pending_selected

    @Property(int, notify=romsfunChanged)
    def romsfunPendingPage(self):
        return self._romsfun_pending_page

    def _commit_romsfun(self, slug, page, content):
        """Assign all page fields before emitting any notification."""
        games, has_next, total, start, end = content
        previous = (self._romsfun_selected, self._romsfun_page,
                    self._romsfun_games, self._romsfun_has_next,
                    self._romsfun_total, self._romsfun_start, self._romsfun_end)
        new = (slug, page, games, has_next, total, start, end)
        changed = not self._romsfun_has_committed_page or previous != new
        if changed:
            (self._romsfun_selected, self._romsfun_page, self._romsfun_games,
             self._romsfun_has_next, self._romsfun_total, self._romsfun_start,
             self._romsfun_end) = new
            self._romsfun_has_committed_page=True
        return changed

    def _notify_romsfun(self, content_changed=False, platforms_changed=False):
        # Do not notify game-page properties when only status changes. QVariant
        # list bindings in QML otherwise recreate the Repeater's card delegates.
        if platforms_changed:
            self.romsfunPlatformsChanged.emit()
        if content_changed:
            self.romsfunContentChanged.emit()
        self.romsfunChanged.emit()

    def _load_romsfun(self, slug="", page=1, force=False):
        if self._preview or self._romsfun_state=="busy":
            return
        self._romsfun_pending_selected=slug
        self._romsfun_pending_page=page
        self._romsfun_code=""
        key=(slug,page)
        cached=self._romsfun_cache.get(key)
        content_changed=False
        if cached is not None:
            timestamp,content=cached
            self._romsfun_cache.move_to_end(key)
            content_changed=self._commit_romsfun(slug,page,content)
            if self._connectivity.offline or (not force and time.monotonic()-timestamp<300):
                # Fresh cache navigation requires no source check. Offline
                # navigation also retains an already known, correctly labeled page.
                self._romsfun_state="complete"
                self._romsfun_pending_selected=""
                self._romsfun_pending_page=0
                self._notify_romsfun(content_changed)
                return
        if self._connectivity.offline:
            # Leave any previously committed page visible and queue the desired
            # target for checkRomsfun() after connectivity is restored.
            self._romsfun_state="unavailable"
            self._romsfun_code="No network connection"
            self._notify_romsfun(content_changed)
            return
        self._romsfun_state="busy"
        self._notify_romsfun(content_changed)
        known=list(self._romsfun_platforms)
        def work():
            platforms=known
            chosen_slug=slug
            try:
                platforms=known or get_platforms()
                chosen=next((x for x in platforms if x["slug"]==slug), None)
                if chosen is None:
                    chosen=next((x for x in platforms if x["slug"]=="game-boy-advance"), platforms[0])
                chosen_slug=chosen["slug"]
                games, has_next,total,start,end=get_games(chosen_slug,chosen["title"],page,include_counts=True)
                self._romsfunDone.emit(("complete","",platforms,chosen_slug,page,games,has_next,total,start,end))
            except HTTPError as exc:
                self._romsfunDone.emit(("blocked",str(exc.code),platforms,chosen_slug,page,[],False,None,None,None))
            except Exception as exc:
                self._romsfunDone.emit(("unavailable",str(exc)[:180],platforms,chosen_slug,page,[],False,None,None,None))
        threading.Thread(target=work,daemon=True).start()

    @Slot()
    def checkRomsfun(self):
        if self._romsfun_pending_page:
            self._load_romsfun(self._romsfun_pending_selected,self._romsfun_pending_page,force=True)
        else:
            self._load_romsfun(self._romsfun_selected,self._romsfun_page,force=True)

    @Slot(str,int)
    def loadRomsfun(self,slug,page):
        if any(x["slug"]==slug for x in self._romsfun_platforms) and 1<=page<=9999:
            self._load_romsfun(slug,page)

    @Slot(object)
    def _receive_romsfun(self, result):
        (state,code,platforms,selected,page,games,has_next,total,start,end)=result
        platforms_changed=bool(platforms) and self._romsfun_platforms!=platforms
        if platforms_changed:
            self._romsfun_platforms=platforms
        content_changed=False
        if state=="complete":
            content=(games,has_next,total,start,end)
            key=(selected,page)
            self._romsfun_cache[key]=(time.monotonic(),content)
            self._romsfun_cache.move_to_end(key)
            if len(self._romsfun_cache)>24:
                self._romsfun_cache.popitem(last=False)
            content_changed=self._commit_romsfun(selected,page,content)
            self._romsfun_pending_selected=""
            self._romsfun_pending_page=0
        else:
            # A failed request never changes committed cards, count, platform,
            # or page number. Retry the failed requested target, not the
            # unrelated visible page. This also preserves genuine empty pages.
            self._romsfun_pending_selected=selected
            self._romsfun_pending_page=page
        self._romsfun_state=state
        self._romsfun_code=code
        self._notify_romsfun(content_changed,platforms_changed)

    @Property(bool, constant=True)
    def preview(self):
        return self._preview

    @Property(str, notify=bridgeChanged)
    def bridgeState(self):
        return self._bridge_state

    @Property("QVariantMap", notify=bridgeChanged)
    def bridgeMatches(self):
        return self._bridge

    @Property("QVariantList", notify=libraryChanged)
    def library(self):
        return self._library

    @Property(str, notify=deviceChanged)
    def deviceState(self):
        return self._device_state

    @Property(str, notify=deviceChanged)
    def deviceLabel(self):
        return self._device_label

    @Property("QVariantMap", notify=deviceChanged)
    def deviceTarget(self):
        return self._device_target

    @Property("QVariantMap",notify=deviceProgressChanged)
    def deviceProgress(self):
        return self._device_progress

    @Slot(str,int,int)
    def _receive_device_progress(self,label,done,total):
        if self._device_state!="busy":return
        self._device_progress={"label":label,"done":max(0,done),"total":max(0,total)}
        self.deviceProgressChanged.emit()

    def _thread(self, category, fn, signal):
        def work():
            try:
                signal.emit(fn())
            except Exception as exc:
                self._failed.emit(category, str(exc)[:300])
        threading.Thread(target=work, daemon=True).start()

    def _begin_bridge(self):
        if self._bridge_state == "busy":
            return False
        self._bridge_state = "busy"
        self.bridgeChanged.emit()
        return True

    @Slot()
    def scanBridge(self):
        if self._preview or not self._begin_bridge():
            return
        from link_v2.steam_bridge import scan
        self._thread("bridge", lambda: (scan(self.entries, owned_games=self._bridge_owned), self._bridge_owned), self._bridgeDone)

    @Slot(result=str)
    def localSteamId(self):
        if self._preview:return ""
        from link_v2.steam_bridge import local_steam_id
        return local_steam_id()

    @Slot(str,result=bool)
    def validPublicSteamProfile(self,value):
        from link_v2.steam_bridge import public_profile
        return public_profile(value) is not None

    @Slot(str,bool)
    def scanPublicBridge(self, profile, consent):
        if self._preview or not consent or not self._begin_bridge():return
        from link_v2.steam_bridge import fetch_public_games,scan
        def read():
            listed=fetch_public_games(profile,consent)
            return scan(self.entries,owned_games=listed),listed
        self._thread("bridge",read,self._bridgeDone)

    @Slot(str, str, bool)
    def scanOwnedBridge(self, steam_id, api_key, consent):
        if self._preview or not consent or not self._begin_bridge():
            return
        from link_v2.steam_bridge import fetch_owned_games, scan
        def read():
            owned = fetch_owned_games(steam_id.strip(), api_key.strip(), consent)
            return scan(self.entries, owned_games=owned), owned
        self._thread("bridge", read, self._bridgeDone)

    @Slot()
    def clearBridgeAccount(self):
        if self._bridge_state == "busy":
            return
        self._bridge_owned = None
        self.scanBridge()

    @Slot(object)
    def _receive_bridge(self, result):
        if isinstance(result, tuple):
            self._bridge, self._bridge_owned = result
        else:
            self._bridge = result
        self._bridge_state = "complete"
        self.bridgeChanged.emit()

    def _begin_device(self, refresh=False):
        if self._device_state == "busy":
            return False
        self._device_refreshing=bool(refresh)
        self._device_state = "busy"
        self._receive_device_progress("Обновление библиотеки" if refresh else "Подключение устройства",0,0)
        if not refresh:
            self._device_label = ""
            self._device_target = {}
            self._library = []
            self.libraryChanged.emit()
        self.deviceChanged.emit()
        return True

    @Slot()
    def refreshDevice(self):
        target=dict(self._device_target)
        kind=target.get("kind")
        if self._preview or kind not in {"adb","sd"} or not self._begin_device(refresh=True):
            return
        if kind=="adb":
            from link_v2.adb_device import scan
            self._thread("device",lambda:scan(self.entries,serial=target["serial"],progress=self._deviceProgress.emit),self._libraryDone)
        else:
            url=QUrl(target["path"])
            if not url.isLocalFile():
                self._receive_failure("device","Invalid SD storage")
                return
            root=url.toLocalFile()
            self._thread("device",lambda:(sd_inventory(root,self.entries),"SD: "+root,target),self._libraryDone)

    @Slot(str)
    def refreshNetwork(self,password):
        target=dict(self._device_target)
        if target.get("kind") not in {"wifi","knulli_wifi"} or not password or self._preview:
            return
        self._scan_wifi_profile(target["host"],int(target["port"]),password,
            target.get("firmware","muos"),target.get("username","muos"),target["storage"],refresh=True)

    @Slot()
    def scanUSB(self):
        if self._preview or not self._begin_device():
            return
        from link_v2.adb_device import scan
        self._thread("device", lambda: scan(self.entries,progress=self._deviceProgress.emit), self._libraryDone)

    @Slot(QUrl)
    def scanSD(self, url):
        if not url.isLocalFile() or not self._begin_device():
            return
        root = url.toLocalFile(); locator = url.toString()
        self._thread("device", lambda: (sd_inventory(root, self.entries), "SD: " + root, {"kind":"sd","path":locator}), self._libraryDone)

    @Slot(str, int, str, str)
    def scanWiFi(self, host, port, password, storage):
        self.scanNetwork(host,port,password,"muos",storage)

    @Slot(str, int, str, str, str)
    def scanNetwork(self,host,port,password,firmware,storage):
        username="root" if firmware=="knulli" else "muos"
        self.scanWiFiProfile(host,port,password,firmware,username,storage)

    @Slot(str, int, str, str, str, str)
    def scanWiFiProfile(self,host,port,password,firmware,username,storage):
        self._scan_wifi_profile(host,port,password,firmware,username,storage)

    def _scan_wifi_profile(self,host,port,password,firmware,username,storage,refresh=False):
        if not self._begin_device(refresh=refresh):
            return
        def read():
            if firmware not in ("muos","knulli"):
                raise ValueError("Unsupported network firmware")
            if firmware=="muos" and storage not in transport.STORAGE:
                raise ValueError("Invalid muOS storage selection")
            if firmware=="knulli" and storage.casefold().strip("/")!="userdata":
                raise ValueError("KNULLI uses the userdata ROM storage")
            def approve(addr, fp):
                self._trust_event=threading.Event()
                self._trust_result=False
                self.fingerprintRequested.emit(addr,fp)
                approved=self._trust_event.wait(90) and self._trust_result
                self._trust_event=None
                return approved
            self._deviceProgress.emit("Подключение по Wi-Fi",0,0)
            connection,client=sftp_device.connect(host.strip(),port,password,approve,firmware,username)
            try:
                self._deviceProgress.emit("Чтение игр и метаданных",0,0)
                if firmware=="knulli":
                    version=sftp_device.knulli_identity(client)
                    result=knulli_inventory(client,self.entries)
                    target={"kind":"knulli_wifi","host":host.strip(),"port":port,"storage":"userdata",
                            "firmware":"knulli","username":username,"version":version,"readOnly":True}
                    return result,"KNULLI "+version+" / "+host.strip(),target
                return remote_inventory(client,storage,self.entries),host.strip()+" / "+storage,{"kind":"wifi","host":host.strip(),"port":port,"storage":storage,"firmware":"muos","username":"muos"}
            finally:
                client.close()
                connection.close()
        self._thread("device",read,self._libraryDone)
    @Slot(bool)
    def approveFingerprint(self, approved):
        if self._trust_event is not None:
            self._trust_result = approved
            self._trust_event.set()

    @Slot(object)
    def _receive_library(self, result):
        rows, self._device_label = result[:2]
        changed=rows!=self._library
        if changed:
            self._library=rows
        self._device_target = result[2] if len(result)>2 else {}
        self._device_state = "scanned"
        self._device_refreshing = False
        if changed:
            self.libraryChanged.emit()
        self.deviceChanged.emit()

    @Slot(str, str)
    def _receive_failure(self, category, message):
        if category == "bridge":
            self._bridge_state = "error"
            self.bridgeChanged.emit()
        else:
            if self._device_refreshing and self._device_target:
                self._device_state = "stale"
            else:
                self._device_state = "offline"
                self._device_label = ""
                self._device_target = {}
            self._device_refreshing=False
            self.deviceChanged.emit()
        self.error.emit(message)

    @Slot()
    def disconnectDevice(self):
        if self._device_state == "busy":
            return
        self._device_state = "offline"
        self._device_refreshing = False
        self._device_label = ""
        self._device_target = {}
        self._library = []
        self.libraryChanged.emit()
        self.deviceChanged.emit()
