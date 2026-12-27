"""Read-only inventory of known ROM folders, file names and byte counts.

Never opens ROM contents, follows symbolic links, searches recursively,
or claims that local game files originate from a particular store.
"""
from dataclasses import dataclass
from pathlib import Path
import hashlib
import json
import os
import posixpath
import stat

from link import transport, store_discovery

_REGISTRY=Path(__file__).resolve().parents[1]/"device"/"systems.json"
MAX_ROM_FILES=16384
MAX_SYSTEM_FILES=4096
MAX_ROOT_ENTRIES=16384

# Recognize KNULLI aliases and explicit muOS labels from bundled artwork
# metadata in addition to the registry's standard ROM folder candidates.
_EXTRA={
    "nes":("Nintendo NES - Famicom",),
    "snes":("Nintendo SNES - SFC",),
    "gb":("Nintendo Game Boy",),
    "gbc":("Nintendo Game Boy Color",),
    "gba":("Nintendo Game Boy Advance",),
    "megadrive":("Sega Mega Drive - Genesis",),
    "segacd":("Sega Mega CD - Sega CD",),
    "sega32x":("Sega 32X",),
    "psx":("Sony PlayStation",),
    "nds":("Nintendo DS",),
    "psp":("Sony PlayStation Portable",),
    "n64":("Nintendo N64",),
    "dreamcast":("Sega Dreamcast",),
    "pcengine":("NEC PC Engine",),
    "ngpc":("SNK Neo Geo Pocket - Color",),
    "wonderswan":("wswan","wswanc","Bandai WonderSwan Color"),
    "vb":("Nintendo Virtual Boy",),
}


@dataclass(frozen=True)
class InventorySystem:
    id:str
    name:str
    folders:tuple
    extensions:tuple


def _registry():
    rows=json.loads(_REGISTRY.read_text(encoding="utf-8"))["systems"]
    result={}
    for row in rows:
        sid=row["id"]
        # Device's own list_roms uses registered extensions minus archive
        # containers. Arcade sets are explicitly registered as ROM files.
        extensions=tuple(x for x in row["extensions"] if x not in row["archive_extensions"])
        if not extensions:
            continue
        folders=tuple(dict.fromkeys((*row["folder_candidates"],*_EXTRA.get(sid,()))))
        result[sid]=InventorySystem(sid,row["name"],folders,extensions)
    # Desktop profiles, not aliases to Mega Drive; raw formats only.
    for sid,name,extension in (("mastersystem","Sega Master System",".sms"),
                               ("gamegear","Sega Game Gear",".gg")):
        result[sid]=InventorySystem(sid,name,(sid,name),(extension,))
    return result


SYSTEMS=_registry()
_folder_index={}
for system in SYSTEMS.values():
    for alias in system.folders:
        _folder_index.setdefault(transport._key(alias),set()).add(system.id)
FOLDERS={name:SYSTEMS[next(iter(ids))] for name,ids in _folder_index.items() if len(ids)==1}


def system_for_folder(name):
    if not isinstance(name,str):
        return None
    return FOLDERS.get(transport._key(name))


def safe_rom_name(name,system):
    try:
        transport._component(name)
    except (ValueError,TypeError,UnicodeError):
        return False
    if name.startswith(".") or len(name.encode("utf-8"))>240:
        return False
    folded=name.casefold()
    return any(folded.endswith(ext) and len(name)>len(ext) for ext in system.extensions)


def _title(name,system):
    folded=name.casefold()
    ext=next((x for x in sorted(system.extensions,key=len,reverse=True) if folded.endswith(x)),None)
    return name[:-len(ext)] if ext else name


def _size_text(size):
    return f"{size / (1024*1024):.1f} MB" if size>=1024*1024 else f"{size / 1024:.1f} KB" if size>=1024 else f"{size} B"


def record_rom(system,name,location,size):
    if not safe_rom_name(name,system) or type(size) is not int or size<=0:
        return None
    location=str(location)
    display_size=_size_text(size)
    return {
        "id":"rom:"+hashlib.sha256((system.id+"\0"+location).encode("utf-8")).hexdigest()[:24],
        "recordType":"rom","romFile":True,"isRom":True,"systemId":system.id,"platform":system.name,
        "title":_title(name,system),"fileName":name,"source":"Local ROM","kind":"ROM",
        "status":"ROM file found","sizeBytes":size,"size":display_size,"demoSize":display_size,
        "location":location,"catalogId":"","updateAvailable":False,"downloadable":False,
        "ready":False,"bridge":False,"package":"","compat":"Not verified","required":"",
        "art":"","color":"#375b67","info":"",
    }


def _append(result,record):
    if record is not None:
        result.append(record)
        if len(result)>MAX_ROM_FILES:
            raise ValueError("ROM inventory exceeds file limit")


def _sorted(result):
    return sorted(result,key=lambda r:(r["title"].casefold(),r["location"]))


def sd_inventory(rom_root):
    from link_v2.installed_metadata import sd_rom_art
    budget=16
    root=Path(rom_root)
    if not store_discovery._plain(root,True):
        raise ValueError("Invalid local ROM folder")
    result=[]
    for i,folder in enumerate(root.iterdir()):
        if i>=MAX_ROOT_ENTRIES:
            raise ValueError("ROM root exceeds directory limit")
        system=system_for_folder(folder.name)
        if system is None or not store_discovery._plain(folder,True):
            continue
        first=len(result)
        for n,path in enumerate(folder.iterdir()):
            if n>=MAX_SYSTEM_FILES:
                raise ValueError("ROM system exceeds file limit")
            if not safe_rom_name(path.name,system) or not store_discovery._plain(path,False):
                continue
            info=path.lstat()
            if stat.S_ISREG(info.st_mode):
                _append(result,record_rom(system,path.name,str(path),info.st_size))
        budget-=sd_rom_art(folder,result[first:],budget)
    return _sorted(result)


def _listing(client,root,limit):
    rows=[]
    for i,row in enumerate(client.listdir_iter(root,read_aheads=1)):
        if i>=limit:
            raise ValueError("ROM directory exceeds inventory limit")
        rows.append(row)
    return rows


def remote_inventory(client,rom_root):
    from link_v2.installed_metadata import sftp_rom_art
    budget=16
    result=[]
    for folder in _listing(client,rom_root,MAX_ROOT_ENTRIES):
        system=system_for_folder(folder.filename)
        if system is None or not stat.S_ISDIR(folder.st_mode):
            continue
        path=posixpath.join(rom_root,folder.filename)
        if not stat.S_ISDIR(client.lstat(path).st_mode):
            continue
        first=len(result)
        for row in _listing(client,path,MAX_SYSTEM_FILES):
            if not stat.S_ISREG(row.st_mode) or not safe_rom_name(row.filename,system):
                continue
            location=posixpath.join(path,row.filename)
            actual=client.lstat(location)
            if stat.S_ISREG(actual.st_mode):
                _append(result,record_rom(system,row.filename,location,actual.st_size))
        budget-=sftp_rom_art(client,path,result[first:],budget)
    return _sorted(result)


def adb_inventory(dev,rom_root,folders=None,progress=lambda *_:None):
    from link_v2.installed_metadata import adb_rom_art
    budget=16
    result=[]
    for folder in dev.directories(rom_root) if folders is None else folders:
        system=system_for_folder(folder)
        if system is None:
            continue
        directory=rom_root+"/"+folder
        first=len(result)
        for name,size in dev.file_metadata(directory,system.extensions):
            _append(result,record_rom(system,name,directory+"/"+name,size))
        budget-=adb_rom_art(dev,directory,result[first:],budget)
        progress(folder)
    return _sorted(result)