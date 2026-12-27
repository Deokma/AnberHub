"""Inspect a visible ROM environment and stage a user-selected single ROM.

No store access, archive extraction, emulator/BIOS retrieval, execution or
firmware/config edits. This uses the bundled device systems registry plus a
conservative raw-cartridge whitelist. Presence of an emulator/core file is
not an ABI check, working launch configuration, or playability guarantee.
"""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import posixpath
import stat
import tempfile
import uuid

from link import store_discovery, transport
from link_v2.install_stage import _rename_noreplace, _same_dir, _local_dest, _remote_dest

_REGISTRY = Path(__file__).resolve().parents[1] / "device" / "systems.json"
_BLOCK = transport.BLOCK
_TEMP_PREFIX = ".anberhub-rom-"

# Only single-file cartridge/raw formats. FDS, disc/descriptor images, archives,
# BIOS, multi-file systems, and platforms absent from the bundled registry are
# intentionally not supported by this workflow.
_RAW = {
    "nes": (".nes",".unf",".unif"),
    "snes": (".sfc",".smc",".fig",".swc"),
    "gb": (".gb",),
    "gbc": (".gbc",),
    "gba": (".gba",),
    "megadrive": (".md",".gen",".smd",".bin"),
    "mastersystem": (".sms",),
    "gamegear": (".gg",),
    "sega32x": (".32x",".bin",".md"),
    "n64": (".n64",".z64",".v64"),
    "nds": (".nds",),
    "pcengine": (".pce",".sgx"),
    "ngpc": (".ngp",".ngc"),
    "wonderswan": (".ws",".wsc"),
    "vb": (".vb",".vboy"),
}
_ALIASES = {
    "nes":"nes","famicom":"nes","nintendo-nes":"nes",
    "snes":"snes","sfc":"snes","super-nintendo":"snes","superfamicom":"snes",
    "gb":"gb","game-boy":"gb",
    "gbc":"gbc","game-boy-color":"gbc",
    "gba":"gba","game-boy-advance":"gba",
    "megadrive":"megadrive","mega-drive":"megadrive","genesis":"megadrive","sega-genesis":"megadrive",
    "mastersystem":"mastersystem","master-system":"mastersystem","sega-master-system":"mastersystem",
    "gamegear":"gamegear","game-gear":"gamegear","sega-game-gear":"gamegear",
    "32x":"sega32x","sega-32x":"sega32x","sega32x":"sega32x",
    "n64":"n64","nintendo-64":"n64",
    "nds":"nds","nintendods":"nds","nintendo-ds":"nds",
    "pcengine":"pcengine","pc-engine":"pcengine","turbografx":"pcengine","turbografx-16":"pcengine","tg16":"pcengine",
    "ngp":"ngpc","ngpc":"ngpc","neo-geo-pocket-color":"ngpc","snk-neo-geo-pocket-color":"ngpc",
    "wonderswan":"wonderswan","wonderswan-color":"wonderswan","ws":"wonderswan","wsc":"wonderswan",
    "vb":"vb","virtualboy":"vb","virtual-boy":"vb","nintendo-virtual-boy":"vb",
}
# Existing directory labels also exposed by src/rom_artwork.hpp. Used only
# to recognize an existing directory, never as an invented default destination.
_MUOS_EXISTING = {
    "nes":"Nintendo NES - Famicom","snes":"Nintendo SNES - SFC",
    "gb":"Nintendo Game Boy","gbc":"Nintendo Game Boy Color","gba":"Nintendo Game Boy Advance",
    "megadrive":"Sega Mega Drive - Genesis","sega32x":"Sega 32X",
    "mastersystem":"Sega Master System","gamegear":"Sega Game Gear",
    "n64":"Nintendo N64","nds":"Nintendo DS","pcengine":"NEC PC Engine",
    "ngpc":"SNK Neo Geo Pocket - Color","wonderswan":"Bandai WonderSwan Color","vb":"Nintendo Virtual Boy",
}
# Recognize optional/common names only; these lists do not assert which BIOS is
# required by a particular core build/game or that its contents are authentic.
_BIOS = {
    "gb":("gb_bios.bin",),
    "gbc":("gbc_bios.bin",),
    "gba":("gba_bios.bin",),
    "megadrive":("bios_MD.bin",),
    "sega32x":("32X_G_BIOS.BIN","32X_M_BIOS.BIN","32X_S_BIOS.BIN"),
    "nds":("bios7.bin","bios9.bin","firmware.bin"),
}


@dataclass(frozen=True)
class RomSpec:
    id: str
    name: str
    extensions: tuple
    max_size: int
    folder_candidates: tuple
    core: str
    emulator_hint: str
    bios_names: tuple


@dataclass(frozen=True)
class RomEnvironment:
    system_id: str
    system_name: str
    firmware: str
    rom_root: str
    rom_directory: str
    directory_exists: bool
    core_name: str
    core_state: str
    core_path: str
    emulator_state: str
    emulator_path: str
    bios_state: str
    bios_paths: tuple
    core_dirs: tuple
    bios_dirs: tuple


@dataclass(frozen=True)
class RomStageResult:
    destination: str
    already_present: bool
    sha256: str
    environment: RomEnvironment


def _load_specs():
    rows=json.loads(_REGISTRY.read_text(encoding="utf-8"))["systems"]
    result={}
    for row in rows:
        sid=row["id"]
        if sid not in _RAW:
            continue
        launch=row.get("launch",{})
        if launch.get("emulator")!="retroarch":
            continue
        extensions=tuple(x for x in _RAW[sid] if x in row["extensions"] and x not in row["archive_extensions"])
        candidates=tuple(transport._component(x) for x in row["folder_candidates"])
        if not extensions or not candidates:
            continue
        result[sid]=RomSpec(sid,row["name"],extensions,
            int(row["max_size_mb"])*1024**2,candidates,
            transport._component(launch["core"]),row["emulator_hint"],_BIOS.get(sid,()))
    # Desktop-only raw cartridge profiles; do not alter the console app's
    # systems.json. KNULLI exposes distinct ROM folders and Genesis Plus GX.
    for sid,name in (("mastersystem","Sega Master System"),("gamegear","Sega Game Gear")):
        result[sid]=RomSpec(sid,name,_RAW[sid],8*1024**2,(sid,),
            "genesis_plus_gx_libretro.so","Genesis Plus GX",())
    return result


_SPECS=_load_specs()


def plan(platform_slug):
    """Map the listing or canonical metadata slug to a bundled supported system."""
    if not isinstance(platform_slug,str):
        return None
    return _SPECS.get(_ALIASES.get(platform_slug.strip().casefold()))


def _trusted(spec):
    if isinstance(spec,str):
        spec=plan(spec)
    if not isinstance(spec,RomSpec) or _SPECS.get(spec.id)!=spec:
        raise ValueError("Unsupported system or non-registry ROM environment")
    return spec


def _target_candidates(spec):
    return (*spec.folder_candidates, _MUOS_EXISTING[spec.id])


def _find_target(root,spec,directory):
    found=[]
    for name in _target_candidates(spec):
        actual=directory(root,name)
        if actual is not None and actual not in found:
            found.append(actual)
    if len(found)>1:
        raise ValueError("More than one existing ROM folder matches this system; select an unambiguous storage")
    return (found[0],True) if found else (None,False)


def _sd_child(parent,name):
    matches=[p for p in parent.iterdir() if transport._key(p.name)==transport._key(name)]
    if len(matches)>1:
        raise ValueError("Ambiguous SD path: "+str(parent / name))
    if not matches:
        return None
    if not store_discovery._plain(matches[0],True):
        raise ValueError("Unsafe SD directory: "+str(matches[0]))
    return matches[0]


def _sd_locate(spec,selected):
    selected=Path(selected)
    if not store_discovery._plain(selected,True):
        raise ValueError("Select a real local SD volume or its ROMS folder")
    if transport._key(selected.name)=="roms":
        rom_root=selected
        volume=None  # explicit trust boundary is this ROMS folder, not its parent
    else:
        volume=selected
        rom_root=_sd_child(volume,"ROMS")
        if rom_root is None:
            raise ValueError("No existing ROMS folder on selected SD; select the volume or its ROMS folder")
    target,exists=_find_target(rom_root,spec,_sd_child)
    return volume,rom_root,target or rom_root/spec.folder_candidates[0],exists


def _remote_locate(spec,client,storage):
    if storage not in transport.STORAGE:
        raise ValueError("Invalid storage selection")
    volume=transport._directory(client,"/",storage)
    if volume is None:
        raise ValueError("Storage not mounted: "+storage)
    rom_root=transport._directory(client,volume,"ROMS")
    if rom_root is None:
        raise ValueError("No existing ROMS folder on selected storage")
    target,exists=_find_target(rom_root,spec,lambda parent,name:transport._directory(client,parent,name))
    return volume,rom_root,target or posixpath.join(rom_root,spec.folder_candidates[0]),exists


def _optional_directory(directory,root,*names):
    """An inaccessible system-side path contributes no evidence; never follow links."""
    if root is None:
        return None
    try:
        for name in names:
            root=directory(root,name)
            if root is None:
                return None
        return root
    except (OSError,ValueError,EOFError):
        return None


def _file_sd(root,name):
    if root is None:
        return ""
    try:
        matches=[p for p in root.iterdir() if transport._key(p.name)==transport._key(name)]
        if len(matches)!=1:
            return ""
        with transport._source(matches[0]) as stream:
            if not stream.read(1):
                return ""
        return str(matches[0])
    except (OSError,ValueError):
        return ""


def _file_remote(client,root,name):
    if root is None:
        return ""
    try:
        actual=transport._lookup(client,root,name)
        if actual is None:
            return ""
        path=posixpath.join(root,actual)
        info=client.lstat(path)
        if not stat.S_ISREG(info.st_mode) or info.st_size<=0:
            return ""
        with client.open(path,"rb") as stream:
            if not stream.read(1):
                return ""
        return path
    except (OSError,ValueError,EOFError):
        return ""


def _unique(items):
    return tuple(dict.fromkeys(x for x in items if x is not None))


def _environment(spec,firmware,volume,root,target,exists,directory,file):
    # These are the visible counterparts of the fixed device/rom_launch.py
    # search paths. System partition paths (/opt/muos, /usr/lib, ...) are not
    # reachable through this selected storage and are not probed.
    muos_core=_optional_directory(directory,volume,"MUOS","core")
    rom_cores=_optional_directory(directory,root,"Cores")
    rom_bios=_optional_directory(directory,root,"BIOS")
    volume_bios=_optional_directory(directory,volume,"BIOS")
    core_dirs=_unique((muos_core,rom_cores,rom_bios))
    bios_dirs=_unique((rom_bios,volume_bios))
    core_path=next((path for folder in core_dirs if (path:=file(folder,spec.core))),"")
    core_state="present" if core_path else "not_found_on_visible_storage" if core_dirs else "unknown"
    retroarch_port=_optional_directory(directory,root,"Ports","retroarch")
    emulator_path=file(retroarch_port,"retroarch")
    emulator_state="present" if emulator_path else "unknown"
    bios_paths=[]
    count=0
    for name in spec.bios_names:
        paths=_unique(file(folder,name) for folder in bios_dirs)
        paths=tuple(x for x in paths if x)
        if paths:
            count+=1
            bios_paths.extend(paths)
    if not spec.bios_names:
        bios_state="not_checked"
    elif count==len(spec.bios_names):
        bios_state="files_present"
    elif count:
        bios_state="some_files_present"
    elif bios_dirs:
        bios_state="not_found_on_visible_storage"
    else:
        bios_state="unknown"
    return RomEnvironment(spec.id,spec.name,firmware,str(root),str(target),exists,
        spec.core,core_state,core_path,emulator_state,emulator_path,bios_state,
        tuple(bios_paths),tuple(map(str,core_dirs)),tuple(map(str,bios_dirs)))


def inspect_sd(spec,selected):
    spec=_trusted(spec)
    volume,root,target,exists=_sd_locate(spec,selected)
    firmware="muos_layout" if _optional_directory(_sd_child,volume,"MUOS") else "unknown"
    return _environment(spec,firmware,volume,root,target,exists,_sd_child,_file_sd)


def inspect_sftp(spec,client,storage):
    spec=_trusted(spec)
    volume,root,target,exists=_remote_locate(spec,client,storage)
    return _environment(spec,"muos_alias",volume,root,target,exists,
        lambda parent,name:transport._directory(client,parent,name),
        lambda parent,name:_file_remote(client,parent,name))


def _validate_source(spec,source_path):
    path=Path(source_path)
    if not store_discovery._plain(path,False):
        raise ValueError("Select a real local ROM file, not a network path or link")
    name=transport._component(path.name)
    if name.startswith(".") or len(name.encode("utf-8"))>240 or path.suffix.casefold() not in spec.extensions:
        raise ValueError("Unsupported single ROM filename or extension for "+spec.name)
    return path,name


def _check_header(header):
    clean=header.lstrip().lower()
    if (header.startswith((b"PK\x03\x04",b"PK\x05\x06",b"PK\x07\x08",b"7z\xbc\xaf\x27\x1c",b"Rar!\x1a\x07",b"\x7fELF",b"MZ",b"#!"))
            or clean.startswith((b"<!doctype html",b"<html",b"<head"))):
        raise ValueError("The chosen file looks like an archive, executable or web page, not a raw ROM")


def _hash_stream(stream,size,cancel,progress,phase,offset,expected=None,out=None):
    digest=hashlib.sha256()
    count=0
    header=bytearray()
    while True:
        transport._check(cancel)
        block=stream.read(min(_BLOCK,size-count+1))
        if not block:
            break
        count+=len(block)
        if count>size:
            raise ValueError("ROM changed size during staging")
        if len(header)<256:
            header.extend(block[:256-len(header)])
            if len(header)>=8:
                _check_header(bytes(header))
        digest.update(block)
        if out is not None:
            written=out.write(block)
            if isinstance(written,int) and written!=len(block):
                raise OSError("Short write while staging ROM")
        progress(offset+count,3*size,phase)
    transport._check(cancel)
    _check_header(bytes(header))
    sha=digest.hexdigest()
    if count!=size or (expected is not None and sha!=expected):
        raise ValueError("ROM size or readback SHA-256 does not match the selected file")
    return sha


def _size(spec,stream):
    size=os.fstat(stream.fileno()).st_size
    if not 0<size<=spec.max_size:
        raise ValueError("ROM file size exceeds registered system limit")
    return size


def _local_existing(path,size,sha,cancel,progress):
    if path is None:
        return False
    try:
        with transport._source(path) as stream:
            _hash_stream(stream,size,cancel,progress,"verify_readback",2*size,sha)
    except InterruptedError:
        raise
    except (OSError,ValueError) as err:
        raise FileExistsError("Existing ROM differs or is unsafe; nothing overwritten: "+str(path)) from err
    return True


def _remote_existing(client,path,size,sha,cancel,progress):
    if path is None:
        return False
    info=client.lstat(path)
    if not stat.S_ISREG(info.st_mode) or info.st_size!=size:
        raise FileExistsError("Existing ROM differs or is unsafe; nothing overwritten: "+path)
    try:
        with client.open(path,"rb") as stream:
            _hash_stream(stream,size,cancel,progress,"verify_readback",2*size,sha)
    except ValueError as err:
        raise FileExistsError("Existing ROM differs; nothing overwritten: "+path) from err
    return True


def stage_sd(spec,source_path,selected,cancel=lambda:False,progress=lambda *_:None):
    """Stage selected single ROM; progress(done,total,phase), total=3*ROM bytes."""
    spec=_trusted(spec)
    path,name=_validate_source(spec,source_path)
    transport._check(cancel)
    _,root,target,exists=_sd_locate(spec,selected)
    root_info=root.lstat()
    root_identity=(root_info.st_dev,root_info.st_ino)
    temp=None
    temp_identity=None
    target_identity=None
    try:
        with transport._source(path) as source:
            size=_size(spec,source)
            sha=_hash_stream(source,size,cancel,progress,"verify_source",0)
            _,actual_root,actual_target,exists=_sd_locate(spec,selected)
            if actual_root!=root or actual_target!=target or not _same_dir(root,root_identity):
                raise ValueError("ROM folder changed")
            transport._check(cancel)
            if not exists:
                # Create one registry-default system directory only, under
                # an already existing ROM root chosen by the user.
                try:
                    target.mkdir()
                except FileExistsError:
                    pass
            _,actual_root,actual_target,exists=_sd_locate(spec,selected)
            if actual_root!=root or actual_target!=target or not exists or not _same_dir(root,root_identity):
                raise ValueError("ROM folder changed")
            info=target.lstat()
            target_identity=(info.st_dev,info.st_ino)
            environment=inspect_sd(spec,selected)
            if (environment.rom_directory!=str(target) or not environment.directory_exists or not _same_dir(target,target_identity)):
                raise ValueError("ROM folder changed")
            existing=_local_dest(target,name)
            if _local_existing(existing,size,sha,cancel,progress):
                progress(3*size,3*size,"already_present")
                return RomStageResult(str(existing),True,sha,environment)
            transport._check(cancel)
            fd,temp_name=tempfile.mkstemp(prefix=_TEMP_PREFIX,suffix=".part",dir=target)
            temp=Path(temp_name)
            created=os.fstat(fd)
            temp_identity=(created.st_dev,created.st_ino)
            with os.fdopen(fd,"wb") as out:
                source.seek(0)
                _hash_stream(source,size,cancel,progress,"copy",size,sha,out)
                out.flush()
                os.fsync(out.fileno())
        with transport._source(temp) as readback:
            before=os.fstat(readback.fileno())
            _hash_stream(readback,size,cancel,progress,"verify_readback",2*size,sha)
            verified=os.fstat(readback.fileno())
            if (before.st_size,before.st_mtime_ns)!=(verified.st_size,verified.st_mtime_ns):
                raise ValueError("Temporary ROM changed during readback")
        _,actual_root,actual_target,exists=_sd_locate(spec,selected)
        if (actual_root!=root or actual_target!=target or not exists or
                not _same_dir(root,root_identity) or not _same_dir(target,target_identity)):
            raise ValueError("ROM folder changed before publish")
        info=temp.lstat()
        if (not stat.S_ISREG(info.st_mode) or (info.st_dev,info.st_ino)!=temp_identity or
                info.st_size!=size or info.st_mtime_ns!=verified.st_mtime_ns):
            raise ValueError("Temporary ROM changed before publish")
        existing=_local_dest(target,name)
        if _local_existing(existing,size,sha,cancel,lambda *_:None):
            progress(3*size,3*size,"already_present")
            return RomStageResult(str(existing),True,sha,environment)
        transport._check(cancel)
        destination=target/name
        _rename_noreplace(temp,destination)
        progress(3*size,3*size,"staged")
        return RomStageResult(str(destination),False,sha,environment)
    finally:
        if temp is not None and target_identity is not None and _same_dir(target,target_identity):
            try:
                info=temp.lstat()
                if (info.st_dev,info.st_ino)==temp_identity:
                    temp.unlink()
            except OSError:
                pass  # card removal can leave only this unique .part


def stage_sftp(spec,source_path,client,storage,cancel=lambda:False,progress=lambda *_:None):
    """Stage through caller-owned authenticated SFTP; no shell or session changes."""
    spec=_trusted(spec)
    path,name=_validate_source(spec,source_path)
    transport._check(cancel)
    _,root,target,exists=_remote_locate(spec,client,storage)
    temp=posixpath.join(target,_TEMP_PREFIX+uuid.uuid4().hex+".part")
    created=False
    def unchanged(require_target=True):
        _,actual_root,actual_target,actual_exists=_remote_locate(spec,client,storage)
        if actual_root!=root or actual_target!=target or (require_target and not actual_exists):
            raise ValueError("ROM folder changed")
        return actual_exists
    try:
        with transport._source(path) as source:
            size=_size(spec,source)
            sha=_hash_stream(source,size,cancel,progress,"verify_source",0)
            exists=unchanged(False)
            transport._check(cancel)
            if not exists:
                try:
                    client.mkdir(target)
                except OSError:
                    # Only accept a concurrent creation if the target is
                    # now unambiguously the exact verified safe directory.
                    if not unchanged(False):
                        raise
            unchanged()
            environment=inspect_sftp(spec,client,storage)
            if environment.rom_directory!=target or not environment.directory_exists:
                raise ValueError("ROM folder changed")
            existing=_remote_dest(client,target,name)
            if _remote_existing(client,existing,size,sha,cancel,progress):
                progress(3*size,3*size,"already_present")
                return RomStageResult(existing,True,sha,environment)
            transport._check(cancel)
            with client.open(temp,"wxb") as out:
                created=True
                source.seek(0)
                _hash_stream(source,size,cancel,progress,"copy",size,sha,out)
        info=client.lstat(temp)
        if not stat.S_ISREG(info.st_mode) or info.st_size!=size:
            raise ValueError("Temporary ROM changed type/size")
        written_mtime=info.st_mtime
        with client.open(temp,"rb") as readback:
            _hash_stream(readback,size,cancel,progress,"verify_readback",2*size,sha)
        unchanged()
        existing=_remote_dest(client,target,name)
        if _remote_existing(client,existing,size,sha,cancel,lambda *_:None):
            progress(3*size,3*size,"already_present")
            return RomStageResult(existing,True,sha,environment)
        info=client.lstat(temp)
        if not stat.S_ISREG(info.st_mode) or info.st_size!=size or info.st_mtime!=written_mtime:
            raise ValueError("Temporary ROM changed before publish")
        transport._check(cancel)
        destination=posixpath.join(target,name)
        client.rename(temp,destination)  # standard non-overwriting SFTP rename
        created=False
        progress(3*size,3*size,"staged")
        return RomStageResult(destination,False,sha,environment)
    finally:
        if created:
            try:
                unchanged()
                client.remove(temp)
            except (OSError,ValueError,EOFError):
                pass  # disconnect can leave only this unique .part
