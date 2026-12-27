"""Pure local marketplace facets over supplied metadata; no network access."""
from collections import defaultdict

_SOURCE = {"PortMaster", "OldBits", "RomsFun"}
_GROUPS = (
    ("status","Статус"),
    ("platform","Платформа"),
    ("genre","Жанр"),
    ("romType","Тип ROM"),
)
_PM_STATUS={"ready to run":"Готово к запуску", "game files required":"Нужны файлы игры"}
_OB_STATUS={"available":"Вышел","coming soon":"Скоро","early access":"Ранний доступ","in development":"В разработке"}
_RF_STATUS={"available":"Доступен у источника","unavailable":"Недоступен у источника","unknown":"Не проверено"}


def _key(group,source,value):
    return group+"|"+source+"|"+value.strip().casefold()


def _facet(group,source,value,label=None):
    if not isinstance(value,str) or not value.strip() or "|" in value or len(value)>120:
        return None
    return group,dict(key=_key(group,source,value),label=label or value,source=source)


def _availability(entry,availability):
    state=availability.get(entry.get("id"),"unknown")
    return state if state in _RF_STATUS else "unknown"


def facets(entry,availability):
    """Return only explicit provider-specific options known for this row."""
    source=entry.get("source")
    if source not in _SOURCE:return []
    values=[]
    def add(group,value,label=None):
        f=_facet(group,source,value,label)
        if f:values.append(f)
    if source=="PortMaster":
        kind=str(entry.get("kind") or "").casefold()
        if kind in _PM_STATUS:add("status",kind,_PM_STATUS[kind])
    elif source=="OldBits":
        status=str(entry.get("status") or "").casefold()
        if status in _OB_STATUS:add("status",status,_OB_STATUS[status])
        add("platform",entry.get("kind"))
    else:
        status=_availability(entry,availability)
        add("status",status,_RF_STATUS[status])
        # Only the actual public platform identifier/label and list metadata.
        add("platform",entry.get("canonicalPlatform") or entry.get("kind"),entry.get("kind"))
        genres=entry.get("genres")
        if isinstance(genres,(tuple,list)):
            for genre in genres[:16]:add("genre",genre)
        add("romType",entry.get("romType"))
    return values


def groups(source,entries,availability):
    if source=="By Developer":return []
    combined=source not in _SOURCE
    options=defaultdict(dict)
    for entry in entries:
        if not combined and entry.get("source")!=source:continue
        for group,option in facets(entry,availability):
            options[group][option["key"]]=option
    # All availability states can be selected before any details visit, but
    # unknown remains the only state for uninspected ROMs.
    if combined or source=="RomsFun":
        for state,label in _RF_STATUS.items():
            group,option=_facet("status","RomsFun",state,label)
            options[group][option["key"]]=option
    result=[]
    for group,label in _GROUPS:
        if group not in options:continue
        vals=list(options[group].values())
        vals.sort(key=lambda x:(x["source"],x["label"].casefold()))
        result.append(dict(key=group,label=label,options=vals))
    return result


def filtered(entries,selected_keys,availability):
    """OR within a facet group, AND between groups. No unrelated providers."""
    active=defaultdict(set)
    for key in selected_keys:
        if isinstance(key,str) and key:
            active[key.split("|",1)[0]].add(key)
    if not active:return list(entries)
    result=[]
    for entry in entries:
        if entry.get("source") not in _SOURCE:continue
        actual=defaultdict(set)
        for group,option in facets(entry,availability):
            actual[group].add(option["key"])
        if all(actual[group]&keys for group,keys in active.items()):
            result.append(entry)
    return result
