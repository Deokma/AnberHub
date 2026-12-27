"""Lazy public device/port metadata, independent of package downloads."""
import json
import re
import threading
import time
from html.parser import HTMLParser
from urllib.request import build_opener, Request
from PySide6.QtCore import QObject, Property, Signal, Slot, QSettings, QCoreApplication

from link_v2.romsfun import GAME, NoRedirect, source_availability, PAGE_SIZE
PM_URL="https://raw.githubusercontent.com/PortsMaster/PortMaster-Info/main/ports.json"
OLD=re.compile(r"https://oldbits\.net/games/([a-z0-9][a-z0-9_-]{0,100})")
PM_ID=re.compile(r"pm:([a-z0-9._+-]{1,120}\.zip)")
FIELDS={"Release Date":"Дата выхода","Publisher":"Издатель","Developer":"Разработчик","Genre":"Жанр","Language":"Язык","Region":"Регион","Players":"Игроки"}


def clean(value, maxlen=2000):
    return " ".join(value.split())[:maxlen] if isinstance(value,str) else ""


def get(url,limit,html_only=False):
    with build_opener(NoRedirect()).open(Request(url,headers={"User-Agent":"AnberHub-Link/2"}),timeout=15) as response:
        if html_only and (response.headers.get_content_type()!='text/html' or response.headers.get('Content-Disposition')):
            raise ValueError('Expected HTML metadata, not attachment')
        data=response.read(limit+1)
        if len(data)>limit:raise ValueError("Metadata limit exceeded")
        return data


class PageMeta(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.description="";self.genres=[];self.rows={}
        self.cell=None;self.row=[];self.genre=None;self.skip=0

    def handle_starttag(self,tag,attrs):
        at=dict(attrs)
        if tag in {"script","style","svg"}:self.skip+=1
        if tag=="meta" and at.get("name")=="description":
            self.description=clean(at.get("content",""))
        elif tag=="tr": self.row=[]
        elif tag in {"td","th"}:self.cell=[]
        elif tag=="a" and "?genres[]=" in (at.get("href") or ""):self.genre=[]

    def handle_data(self,data):
        if not self.skip:
            if self.cell is not None:self.cell.append(data)
            if self.genre is not None:self.genre.append(data)

    def handle_endtag(self,tag):
        if tag in {"script","style","svg"}:self.skip=max(0,self.skip-1)
        elif tag in {"td","th"} and self.cell is not None:
            self.row.append(clean(" ".join(self.cell),250));self.cell=None
        elif tag=="tr" and len(self.row)==2 and self.row[0] in FIELDS:
            self.rows[FIELDS[self.row[0]]]=self.row[1]
        elif tag=="a" and self.genre is not None:
            value=clean(" ".join(self.genre),100)
            if value and value not in self.genres:self.genres.append(value)
            self.genre=None


def pm_metadata(document,game_id):
    m=PM_ID.fullmatch(game_id)
    if not m:return {}
    entry=document.get("ports",{}).get(m[1],{})
    attr=entry.get("attr",{})
    def joined(key):
        v=attr.get(key)
        return ", ".join(clean(x,100) for x in v[:24] if isinstance(x,str)) if isinstance(v,list) else clean(v,300)
    return dict(description=clean(attr.get("desc")),instructions=clean(attr.get("inst"),3000),
                fields={k:v for k,v in {
                    "Жанр":joined("genres"),"Авторы порта":joined("porter"),"Среда выполнения":joined("runtime"),
                    "Версия":clean(entry.get("version"),100),"Требования":joined("reqs")
                }.items() if v})


def page_metadata(html,source,game_url='',availability_loader=None):
    p=PageMeta();p.feed(html)
    if p.genres:p.rows["Жанр"]=", ".join(p.genres[:16])
    # RomsFun SEO text is not a game synopsis; display verified fields, not the
    # site's generic download advertisement as a fabricated description.
    result={"description":p.description if source=="OldBits" else "", "instructions":"", "fields":p.rows}
    if source=="RomsFun":
        args={} if availability_loader is None else {"loader":availability_loader}
        result["sourceAvailability"],result["sourceAvailabilityReason"]=source_availability(html,game_url,**args)
    return result


_AVAILABILITY_PAUSE=1.2
_AVAILABILITY_AUTO_PAUSE=1.8
_AVAILABILITY_TTL=900
_AVAILABILITY_UNKNOWN_TTL=120
_AVAILABILITY_BACKOFF=120


class Details(QObject):
    changed=Signal()
    _done=Signal(object)
    availabilityChanged=Signal()
    availabilityPageChanged=Signal()
    _availabilityPageEvent=Signal(object)

    def __init__(self,preview=False):
        super().__init__()
        self.preview=preview;self._id="";self._state="idle";self._data={}
        self._cache={};self._availability={};self._pm=None;self._lock=threading.Lock()
        self._done.connect(self._receive)
        self._availabilityPageEvent.connect(self._receive_page_event)
        self._page_state="idle";self._page_done=0;self._page_total=0;self._page_message=""
        self._page_cancel=threading.Event()
        self._rf_lock=threading.Lock()
        self._availability_checked={}
        self._availability_wall={}
        self._rf_metadata={}
        self._page_key=()
        self._page_pending=[]
        self._pending_page=None
        self._page_suspended=()
        self._cooldown_until=0.0
        self._last_auto_probe=float('-inf')
        # Only public, confirmed statuses are persisted locally. Unit tests and
        # previews never read/write the real application's settings.
        self._availability_store=QSettings() if not preview and QCoreApplication.organizationName()=="AnberHub" else None
        if self._availability_store is not None:
            try:
                saved=json.loads(self._availability_store.value("romsfunAvailabilityCache","{}",type=str))
                now=time.time();mono=time.monotonic()
                for ident,item in list(saved.items())[-2048:]:
                    if not re.fullmatch(r"rf:[a-z0-9][a-z0-9_-]{0,100}:[a-z0-9][a-z0-9_-]{0,100}",ident):continue
                    value,stamp=item;age=now-float(stamp)
                    if value in ("available","unavailable") and 0<=age<_AVAILABILITY_TTL:
                        self._availability[ident]=value;self._availability_wall[ident]=stamp
                        self._availability_checked[ident]=mono-age
            except (TypeError,ValueError,AttributeError):pass

    @Property(str,notify=changed)
    def state(self):return self._state

    @Property("QVariantMap",notify=changed)
    def data(self):return self._data

    @Property("QVariantMap",notify=availabilityChanged)
    def availabilityById(self):return dict(self._availability)

    @Property("QStringList",notify=availabilityChanged)
    def availabilityInspectedIds(self):return list(self._availability_checked)

    @Property(str,notify=availabilityPageChanged)
    def availabilityPageState(self):return self._page_state

    @Property(int,notify=availabilityPageChanged)
    def availabilityPageDone(self):return self._page_done

    @Property(int,notify=availabilityPageChanged)
    def availabilityPageTotal(self):return self._page_total

    @Property(str,notify=availabilityPageChanged)
    def availabilityPageMessage(self):return self._page_message

    @Property("QStringList",notify=availabilityPageChanged)
    def availabilityPendingIds(self):return list(self._page_pending)

    @staticmethod
    def _page_rows(entries):
        rows=[];seen=set()
        for row in entries:
            if not isinstance(row,dict) or row.get("source")!="RomsFun":continue
            url=row.get("info","");ident=row.get("id","")
            match=GAME.fullmatch(url) if isinstance(url,str) else None
            if not match or ident!=f"rf:{match[1]}:{match[2]}" or ident in seen:continue
            seen.add(ident);rows.append((ident,url))
            if len(rows)>=PAGE_SIZE:break
        return rows

    def _is_fresh(self,ident):
        stamp=self._availability_checked.get(ident)
        ttl=_AVAILABILITY_TTL if ident in self._availability else _AVAILABILITY_UNKNOWN_TTL
        return stamp is not None and 0<=time.monotonic()-stamp<ttl

    @Slot("QVariantList")
    def ensureAvailabilityPage(self,entries):
        """Automatic current-page checks. Never walk other/next pages."""
        if self.preview:return
        rows=self._page_rows(entries)
        if not rows:return
        key=tuple(ident for ident,_ in rows)
        if key==self._page_suspended:return
        self._page_suspended=()
        if self._page_state in ("running","cancelling"):
            if key!=self._page_key:
                self._pending_page=rows
                self._stop_page()
            elif self._page_state=="cancelling":
                # The user navigated away and returned before the in-flight
                # metadata request ended. Resume only missing entries.
                self._pending_page=rows
            return
        self._start_page(rows,automatic=True)

    @Slot("QVariantList")
    def checkAvailabilityPage(self,entries):
        """Explicit recheck still honors a source backoff."""
        if self._page_state in ("running","cancelling"):return
        self._page_suspended=()
        self._start_page(self._page_rows(entries),automatic=False)

    def _start_page(self,rows,automatic):
        self._page_key=tuple(ident for ident,_ in rows)
        remaining=[(ident,url) for ident,url in rows if not automatic or not self._is_fresh(ident)]
        cached=len(rows)-len(remaining)
        self._page_done=cached;self._page_total=len(rows);self._page_pending=[]
        self._page_cancel.clear()
        if self.preview or not rows:
            self._page_state="stopped"
            self._page_message="Нет карточек для проверки." if not rows else "Запросы к источнику отключены в режиме предварительного просмотра."
            self.availabilityPageChanged.emit();return
        if not remaining:
            self._page_state="complete";self._page_message="Статусы страницы получены из кэша."
            self.availabilityPageChanged.emit();return
        if time.monotonic()<self._cooldown_until:
            self._page_state="stopped";self._page_message="Источник временно недоступен. Повторите проверку позже."
            self.availabilityPageChanged.emit();return
        self._page_pending=[ident for ident,_ in remaining]
        self._page_state="running";self._page_message="Проверяем доступность у источника."
        self.availabilityPageChanged.emit()
        pause=_AVAILABILITY_AUTO_PAUSE if automatic else _AVAILABILITY_PAUSE
        def work():
            for index,(ident,url) in enumerate(remaining):
                if self._page_cancel.is_set():
                    self._availabilityPageEvent.emit(("cancelled",));return
                # A page switch cannot bypass pacing of automatic metadata requests.
                if automatic:
                    delay=max(0,pause-(time.monotonic()-self._last_auto_probe))
                    if delay and self._page_cancel.wait(delay):
                        self._availabilityPageEvent.emit(("cancelled",));return
                try:
                    with self._rf_lock:
                        if self._page_cancel.is_set():
                            self._availabilityPageEvent.emit(("cancelled",));return
                        html=get(url,2*1024*1024,html_only=True).decode("utf-8","replace")
                        data=page_metadata(html,"RomsFun",url)
                        value=data.get("sourceAvailability","unknown")
                        reason=data.get("sourceAvailabilityReason","missing_verified_link")
                        if reason!="metadata_error":
                            if len(self._rf_metadata)>=256:self._rf_metadata.pop(next(iter(self._rf_metadata)))
                            self._rf_metadata[ident]=(time.monotonic(),data)
                except Exception:
                    value,reason="unknown","metadata_error"
                if automatic:self._last_auto_probe=time.monotonic()
                self._availabilityPageEvent.emit(("result",ident,value,cached+index+1))
                if reason=="metadata_error":
                    self._availabilityPageEvent.emit(("stopped",));return
                if self._page_cancel.is_set():
                    self._availabilityPageEvent.emit(("cancelled",));return
                if index+1<len(remaining) and self._page_cancel.wait(pause):
                    self._availabilityPageEvent.emit(("cancelled",));return
            self._availabilityPageEvent.emit(("complete",))
        threading.Thread(target=work,daemon=True).start()

    def _stop_page(self):
        if self._page_state=="running":
            self._page_cancel.set();self._page_state="cancelling"
            self._page_message="Остановка после текущего запроса."
            self.availabilityPageChanged.emit()

    @Slot()
    def leaveAvailabilityPage(self):
        self._pending_page=None
        self._stop_page()

    @Slot()
    def cancelAvailabilityPage(self):
        self._pending_page=None
        self._page_suspended=self._page_key
        self._stop_page()

    @Slot(object)
    def _receive_page_event(self,event):
        mode=event[0]
        if mode=="result":
            _,ident,value,done=event
            self._record_availability(ident,value);self._page_done=done
            self._page_pending=[x for x in self._page_pending if x!=ident]
        else:
            self._page_state=mode
            self._page_pending=[]
            if mode=="stopped":self._cooldown_until=time.monotonic()+_AVAILABILITY_BACKOFF
            self._page_message={
                "complete":"Статусы текущей страницы проверены.",
                "stopped":"Источник не ответил или ограничил запросы. Остальные статусы не проверены.",
                "cancelled":"Проверка отменена.",
            }.get(mode,"")
        self.availabilityPageChanged.emit()
        if mode!="result" and self._pending_page is not None:
            pending=self._pending_page;self._pending_page=None
            self.ensureAvailabilityPage([{"id":ident,"source":"RomsFun","info":url} for ident,url in pending])

    def _record_availability(self,ident,value):
        value=value if value in ("available","unavailable") else "unknown"
        previous=self._availability.get(ident,"unknown")
        first_check=ident not in self._availability_checked
        self._availability_checked[ident]=time.monotonic()
        if len(self._availability_checked)>4096:self._availability_checked.pop(next(iter(self._availability_checked)))
        if value=="unknown":
            self._availability.pop(ident,None);self._availability_wall.pop(ident,None)
        else:
            if len(self._availability)>=2048 and ident not in self._availability:
                removed=next(iter(self._availability));self._availability.pop(removed,None);self._availability_wall.pop(removed,None)
            self._availability[ident]=value;self._availability_wall[ident]=time.time()
        if self._availability_store is not None:
            snapshot={key:[status,self._availability_wall[key]] for key,status in self._availability.items() if key in self._availability_wall}
            self._availability_store.setValue("romsfunAvailabilityCache",json.dumps(snapshot,separators=(",",":")))
        if value!=previous or first_check:self.availabilityChanged.emit()

    @Slot("QVariantMap")
    def load(self, entry):
        ident=entry.get("id","");source=entry.get("source","");url=entry.get("info","")
        if not ident or self.preview:return
        if ident==self._id and (self._state=="busy" or (self._state=="complete" and source!="RomsFun")):return
        self._id=ident;self._data={}
        if source=="RomsFun":
            cached=self._rf_metadata.get(ident)
            if cached and time.monotonic()-cached[0]<_AVAILABILITY_TTL:
                self._data=cached[1];self._state="complete";self.changed.emit();return
            if time.monotonic()<self._cooldown_until:
                self._data={"sourceAvailability":self._availability.get(ident,"unknown"),"sourceAvailabilityReason":"metadata_error"}
                self._state="unavailable";self.changed.emit();return
        if ident in self._cache:
            self._data=self._cache[ident];self._state="complete";self.changed.emit();return
        if source not in ("PortMaster","OldBits","RomsFun"):
            self._state="idle";self.changed.emit();return
        self._state="busy";self.changed.emit()
        def work():
            try:
                if source=="PortMaster" and PM_ID.fullmatch(ident):
                    with self._lock:
                        if self._pm is None:self._pm=json.loads(get(PM_URL,12*1024*1024))
                        data=pm_metadata(self._pm,ident)
                elif isinstance(url,str) and source=="OldBits" and (m:=OLD.fullmatch(url)) and ident=="ob:"+m[1]:
                    data=page_metadata(get(url,2*1024*1024).decode("utf-8","replace"), source)
                elif isinstance(url,str) and source=="RomsFun" and (m:=GAME.fullmatch(url)) and ident==f"rf:{m[1]}:{m[2]}":
                    with self._rf_lock:
                        cached=self._rf_metadata.get(ident)
                        if cached and time.monotonic()-cached[0]<_AVAILABILITY_TTL:
                            data=cached[1]
                        else:
                            data=page_metadata(get(url,2*1024*1024,html_only=True).decode("utf-8","replace"),source,url)
                            if data.get("sourceAvailabilityReason")!="metadata_error":
                                if len(self._rf_metadata)>=256:self._rf_metadata.pop(next(iter(self._rf_metadata)))
                                self._rf_metadata[ident]=(time.monotonic(),data)
                else:data={}
                self._done.emit((ident,"complete",data))
            except Exception:
                self._done.emit((ident,"unavailable",{"sourceAvailability":"unknown","sourceAvailabilityReason":"metadata_error"} if source=="RomsFun" else {}))
        threading.Thread(target=work,daemon=True).start()

    @Slot(object)
    def _receive(self,result):
        ident,state,data=result
        if ident.startswith("rf:"):
            self._record_availability(ident,data.get("sourceAvailability","unknown"))
            if data.get("sourceAvailabilityReason")=="metadata_error":self._cooldown_until=time.monotonic()+_AVAILABILITY_BACKOFF
        if state=="complete" and not ident.startswith("rf:"):
            if len(self._cache)>=256:self._cache.pop(next(iter(self._cache)))
            self._cache[ident]=data
        if ident==self._id:
            self._state=state;self._data=data;self.changed.emit()
