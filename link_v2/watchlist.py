"""Local, account-free saved port list. No automatic external tracking."""
import json
from PySide6.QtCore import QObject, Property, QSettings, Signal, Slot
from link_v2.romsfun import GAME, COVER

MAX_TRACKED=2000


class Watchlist(QObject):
    changed=Signal()

    def __init__(self, entries, settings=None):
        super().__init__()
        self._catalog={e["id"]:dict(e) for e in entries}
        self._settings=settings if settings is not None else QSettings()
        self._rows=[]
        try:
            saved=json.loads(self._settings.value("watchlist/items","[]",type=str))
            if isinstance(saved,list):
                seen=set()
                for item in saved[:MAX_TRACKED]:
                    row=self._canonical(item)
                    if row and row["id"] not in seen:
                        self._rows.append(row);seen.add(row["id"])
        except (ValueError,TypeError):
            pass

    def _canonical(self,item):
        if not isinstance(item,dict):return None
        ident=item.get("id","")
        if not isinstance(ident,str):return None
        if ident in self._catalog:return dict(self._catalog[ident])
        if item.get("source")=="RomsFun":
            url=item.get("info","");match=GAME.fullmatch(url) if isinstance(url,str) else None
            if not match or ident!=f"rf:{match[1]}:{match[2]}":return None
            title=item.get("title","");kind=item.get("kind","");art=item.get("art","")
            if not isinstance(title,str) or not title.strip():return None
            genres=item.get("genres",[])
            genres=[g.strip()[:100] for g in genres[:16] if isinstance(g,str) and g.strip()] if isinstance(genres,list) else []
            rom_type=item.get("romType","")
            return dict(id=ident,title=title.strip()[:220],source="RomsFun",
                        canonicalPlatform=match[1],genres=genres,romType=rom_type.strip()[:100] if isinstance(rom_type,str) else "",
                        kind=kind[:100] if isinstance(kind,str) else "",
                        info=url,art=art if isinstance(art,str) and COVER.fullmatch(art) else "",
                        status="Metadata only",compat="Not verified",size="-",package="",
                        required="",downloadable=False,canStage=False,ready=False,bridge=False,color="#375b67")
        # A previously saved static catalog entry may vanish from the next
        # snapshot. Preserve its identity/title without pretending a package exists.
        source=item.get("source","");title=item.get("title","")
        if source in {"PortMaster","OldBits","Deokma"} and ident.startswith(("pm:","ob:","deokma:")) and isinstance(title,str) and title.strip():
            return dict(id=ident,title=title.strip()[:220],source=source,kind="",info="",art="",
                        status="Not in current catalog",compat="Not verified",size="-",package="",
                        required="",downloadable=False,canStage=False,ready=False,bridge=False,color="#375b67")
        return None

    @Property("QVariantList",notify=changed)
    def ids(self):return [e["id"] for e in self._rows]

    @Property("QVariantList",notify=changed)
    def entries(self):return self._rows

    @Slot("QVariantMap")
    def toggle(self,game):
        ident=game.get("id")
        if ident in self.ids:
            self._rows=[e for e in self._rows if e["id"]!=ident]
        else:
            row=self._canonical(game)
            if row is None:return
            self._rows=([row]+self._rows)[:MAX_TRACKED]
        self._settings.setValue("watchlist/items",json.dumps(self._rows,ensure_ascii=False))
        self._settings.sync()
        self.changed.emit()
