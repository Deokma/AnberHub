"""Lazy public device/port metadata, independent of package downloads."""
import json
import re
import threading
from html.parser import HTMLParser
from urllib.request import build_opener, Request
from PySide6.QtCore import QObject, Property, Signal, Slot

from link_v2.romsfun import GAME, NoRedirect
PM_URL="https://raw.githubusercontent.com/PortsMaster/PortMaster-Info/main/ports.json"
OLD=re.compile(r"https://oldbits\.net/games/([a-z0-9][a-z0-9_-]{0,100})")
PM_ID=re.compile(r"pm:([a-z0-9._+-]{1,120}\.zip)")
FIELDS={"Release Date":"Дата выхода","Publisher":"Издатель","Developer":"Разработчик","Genre":"Жанр","Language":"Язык","Region":"Регион","Players":"Игроки"}


def clean(value, maxlen=2000):
    return " ".join(value.split())[:maxlen] if isinstance(value,str) else ""


def get(url,limit):
    with build_opener(NoRedirect()).open(Request(url,headers={"User-Agent":"AnberHub-Link/2"}),timeout=15) as response:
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


def page_metadata(html,source):
    p=PageMeta();p.feed(html)
    if p.genres:p.rows["Жанр"]=", ".join(p.genres[:16])
    # RomsFun SEO text is not a game synopsis; display verified fields, not the
    # site's generic download advertisement as a fabricated description.
    return {"description":p.description if source=="OldBits" else "", "instructions":"", "fields":p.rows}


class Details(QObject):
    changed=Signal()
    _done=Signal(object)

    def __init__(self,preview=False):
        super().__init__()
        self.preview=preview;self._id="";self._state="idle";self._data={}
        self._cache={};self._pm=None;self._lock=threading.Lock()
        self._done.connect(self._receive)

    @Property(str,notify=changed)
    def state(self):return self._state

    @Property("QVariantMap",notify=changed)
    def data(self):return self._data

    @Slot("QVariantMap")
    def load(self, entry):
        ident=entry.get("id","");source=entry.get("source","");url=entry.get("info","")
        if not ident or self.preview:return
        if ident==self._id and self._state in ("busy","complete"):return
        self._id=ident;self._data={}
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
                    data=page_metadata(get(url,2*1024*1024).decode("utf-8","replace"),source)
                else:data={}
                self._done.emit((ident,"complete",data))
            except Exception:
                self._done.emit((ident,"unavailable",{}))
        threading.Thread(target=work,daemon=True).start()

    @Slot(object)
    def _receive(self,result):
        ident,state,data=result
        if state=="complete":
            if len(self._cache)>=256:self._cache.pop(next(iter(self._cache)))
            self._cache[ident]=data
        if ident==self._id:
            self._state=state;self._data=data;self.changed.emit()