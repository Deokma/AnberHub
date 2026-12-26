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
    by_id = {entry["id"]: entry for entry in entries}
    return {k: by_id[next(iter(v))] for k, v in index.items() if len(v) == 1}


def record(name, location, index):
    title = name[:-3]
    matched = index.get(key(title))
    result = dict(matched) if matched else {
        "title": title, "source": "Local", "art": "", "color": "#375b67",
        "bridge": False, "package": "", "kind": "Installed launcher", "size": "-",
        "status": "", "compat": "", "info": "", "required": "", "ready": False,
    }
    result["catalogId"] = result.get("id", "")
    result["id"] = "installed:" + hashlib.sha256(location.encode("utf-8")).hexdigest()[:24]
    result.update(demoSize="-", updateAvailable=False, location=location)
    return result


def sd_inventory(selected, entries):
    root = Path(selected)
    if not store_discovery._plain(root, True):
        raise ValueError("Select a real local folder or SD-card mount")
    roots = []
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
        roots = [p for p in (direct, nested) if p is not None]
    if not roots:
        if root.name.casefold()=="roms" or ('roms' in locals() and roms is not None):
            return []  # ROM-only storage is valid even without PortMaster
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
                result.append(record(path.name, str(path), index))
            if len(result) > MAX_RECORDS:
                raise ValueError("Too many installed launchers")
    return sorted(result, key=lambda x: x["title"].casefold())


def remote_inventory(client, storage, entries):
    if storage not in transport.STORAGE:
        raise ValueError("Invalid storage selection")
    root = transport._directory(client, "/", storage)
    if root is None:
        raise ValueError("Selected storage is not mounted")
    roms = transport._directory(client, root, "ROMS")
    roots = [transport._directory(client, base, "Ports") for base in (root, roms) if base]
    roots = [p for p in roots if p]
    if not roots:
        if roms:return []
        raise ValueError("No Ports or ROMS directory on this storage")
    index = catalog_index(entries)
    result = []
    for ports in roots:
        # Finish the directory stream before issuing another SFTP request.
        listing = []
        for i, entry in enumerate(client.listdir_iter(ports, read_aheads=1)):
            if i >= MAX_ENTRIES:
                raise ValueError("Port directory exceeds inventory limit")
            listing.append(entry)
        for entry in listing:
            name = entry.filename
            if (not stat.S_ISREG(entry.st_mode) or not name.lower().endswith(".sh") or
                    name.startswith(".") or any(c in name for c in "/\\:") or name in (".", "..")):
                continue
            path = posixpath.join(ports, name)
            if not stat.S_ISREG(client.lstat(path).st_mode):
                continue
            with client.open(path, "rb") as stream:
                header = stream.read(192)
            if shell_launcher(name, header):
                result.append(record(name, path, index))
            if len(result) > MAX_RECORDS:
                raise ValueError("Too many installed launchers")
    return sorted(result, key=lambda x: x["title"].casefold())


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
        self._bridge_state = "idle"
        self._library = []
        self._device_state = "offline"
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

    def _thread(self, category, fn, signal):
        def work():
            try:
                signal.emit(fn())
            except Exception as exc:
                self._failed.emit(category, str(exc)[:300])
        threading.Thread(target=work, daemon=True).start()

    @Slot()
    def scanBridge(self):
        if self._bridge_state == "busy":
            return
        self._bridge_state = "busy"
        self._bridge = {}
        self.bridgeChanged.emit()
        self._thread("bridge", bridge_scan, self._bridgeDone)

    @Slot(object)
    def _receive_bridge(self, result):
        self._bridge = result
        self._bridge_state = "complete"
        self.bridgeChanged.emit()

    def _begin_device(self):
        if self._device_state == "busy":
            return False
        self._device_state = "busy"
        self._device_label = ""
        self._device_target = {}
        self._library = []
        self.deviceChanged.emit()
        self.libraryChanged.emit()
        return True

    @Slot(QUrl)
    def scanSD(self, url):
        if not url.isLocalFile() or not self._begin_device():
            return
        root = url.toLocalFile(); locator = url.toString()
        self._thread("device", lambda: (sd_inventory(root, self.entries), "SD: " + root, {"kind":"sd","path":locator}), self._libraryDone)

    @Slot(str, int, str, str)
    def scanWiFi(self, host, port, password, storage):
        if not self._begin_device():
            return
        def read():
            def approve(addr, fp):
                self._trust_event = threading.Event()
                self._trust_result = False
                self.fingerprintRequested.emit(addr, fp)
                approved = self._trust_event.wait(90) and self._trust_result
                self._trust_event = None
                return approved
            connection, client = transport.connect(host.strip(), port, password, approve)
            try:
                return remote_inventory(client, storage, self.entries), host.strip() + " / " + storage, {"kind":"wifi","host":host.strip(),"port":port,"storage":storage}
            finally:
                client.close()
                connection.close()
        self._thread("device", read, self._libraryDone)

    @Slot(bool)
    def approveFingerprint(self, approved):
        if self._trust_event is not None:
            self._trust_result = approved
            self._trust_event.set()

    @Slot(object)
    def _receive_library(self, result):
        self._library, self._device_label = result[:2]
        self._device_target = result[2] if len(result)>2 else {}
        self._device_state = "scanned"
        self.libraryChanged.emit()
        self.deviceChanged.emit()

    @Slot(str, str)
    def _receive_failure(self, category, message):
        if category == "bridge":
            self._bridge_state = "error"
            self.bridgeChanged.emit()
        else:
            self._device_state = "offline"
            self._device_label = ""
            self._device_target = {}
            self.deviceChanged.emit()
        self.error.emit(message)

    @Slot()
    def disconnectDevice(self):
        if self._device_state == "busy":
            return
        self._device_state = "offline"
        self._device_label = ""
        self._device_target = {}
        self._library = []
        self.libraryChanged.emit()
        self.deviceChanged.emit()