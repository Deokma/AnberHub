"""KNULLI ROM environment repair: prepare only a missing registered folder."""
from dataclasses import dataclass
import base64,hashlib,re,struct,xml.etree.ElementTree as ET
from link import transport
from link_v2.adb_device import ROM_ROOT,CORES,SYSTEM_FOLDERS,CORE_ALIASES
from link_v2.rom_environment import _trusted
from link_v2.installed_metadata import read_adb
from link_v2.usb_installs import USB,VERSION,_q

REGISTRY='/usr/share/emulationstation/es_systems.cfg'
RETROARCH='/usr/bin/retroarch'
MAX_XML=512*1024
_CUSTOM='/userdata/system/configs/emulationstation'

@dataclass(frozen=True)
class FolderPreparation:
    system_id:str
    path:str
    state:str
    reason:str
    can_prepare:bool=False
    core_path:str=''
    alternate_cores:tuple=()
    root_id:str=''
    registry_sha:str=''
    registry_identity:str=''
    core_identity:str=''
    emulator_identity:str=''

    def as_row(self):
        return {'folderPreparationState':self.state,'folderPreparationReason':self.reason,
                'canPrepareFolder':self.can_prepare,'registeredCorePath':self.core_path,
                'alternateCores':list(self.alternate_cores)}

@dataclass(frozen=True)
class FolderPreparationResult:
    path:str
    created:bool
    state:str='folder_ready'


def _registered(raw,spec,path):
    if not raw or len(raw)>MAX_XML or re.search(rb'<!\s*(?:DOCTYPE|ENTITY)',raw,re.I):raise ValueError('Unsafe firmware system registry')
    tree=ET.fromstring(raw); name=SYSTEM_FOLDERS.get(spec.id,spec.id)
    if tree.tag!='systemList':raise ValueError('Unexpected firmware system registry')
    rows=[s for s in tree.findall('system') if s.findtext('name')==name]
    if len(rows)!=1 or rows[0].findtext('path')!=path:raise ValueError('ROM folder is not uniquely registered by KNULLI')
    row=rows[0]; ext=set((row.findtext('extension') or '').split())
    if not ext.intersection(spec.extensions):raise ValueError('Registered system has no compatible ROM extension')
    cores=[]
    for em in row.findall('./emulators/emulator'):
        if em.get('name')!='libretro':continue
        for core in em.findall('./cores/core'):
            name=core.text or ''
            if re.fullmatch(r'[A-Za-z0-9._+-]{1,100}',name):cores.append((name+'_libretro.so',core.get('default')=='true'))
    if not cores or len({n for n,_ in cores})!=len(cores):raise ValueError('No unambiguous registered libretro core')
    return tuple(n for n,default in sorted(cores,key=lambda x:not x[1]))


def _native(dev,path):
    # Header only; never load the emulator, shared object, or game.
    if not dev.exists(path,'f'):return False
    try:raw=base64.b64decode(b''.join(dev.shell('head -c 64 -- '+_q(path)+' | base64').split()),validate=True)
    except (ValueError,RuntimeError):return False
    return len(raw)>=64 and raw[:6]==b'\x7fELF\x02\x01' and struct.unpack_from('<H',raw,18)[0]==183 and struct.unpack_from('<H',raw,16)[0] in (2,3)


def _plan(spec,usb):
    spec=_trusted(spec);dev=usb.dev;folder=SYSTEM_FOLDERS.get(spec.id,spec.id);path=ROM_ROOT+'/'+folder
    def result(state,reason,**kw):return FolderPreparation(spec.id,path,state,reason,**kw)
    if dev.version!=VERSION:return result('unsupported_firmware','Folder preparation is verified only for KNULLI Gladiator II')
    if not dev.exists(ROM_ROOT,'d'):return result('storage_unavailable','ROM storage not accessible')
    # A custom registry may override the firmware's standard destination/core.
    if dev.exists(_CUSTOM,'d') and dev.names(_CUSTOM,'es_systems*.cfg'):
        return result('custom_registry','Custom EmulationStation system registry present; manual verification required')
    if dev.exists('/usr/share/emulationstation/es_systems_'+folder+'.cfg','f'):
        return result('additional_registry','Additional firmware system registry needs separate verification')
    raw=read_adb(dev,REGISTRY,MAX_XML)
    try:registered=_registered(raw,spec,path)
    except (ValueError,ET.ParseError):return result('not_registered','System/folder is not confirmed by the firmware registry')
    native=tuple(CORES+'/'+n for n in registered if _native(dev,CORES+'/'+n))
    if not dev.exists(RETROARCH,'x') or not _native(dev,RETROARCH):return result('missing_emulator','RetroArch is absent or not a verified ARM64 executable',alternate_cores=native)
    aliases=tuple(dict.fromkeys((CORE_ALIASES.get(spec.id,spec.core),spec.core)))
    core=next((CORES+'/'+n for n in aliases if CORES+'/'+n in native),'')
    if not core:
        if native:return result('alternate_core_available','Another registered firmware core is present; select/verify it instead of downloading a core',alternate_cores=native)
        return result('missing_core','No verified registered ARM64 core; KNULLI uses bundled firmware cores',alternate_cores=native)
    if usb.alias_exists(path):
        if dev.exists(path,'d') and [x for x in dev.directories(ROM_ROOT) if x.casefold()==folder.casefold()]==[folder]:return result('folder_ready','Registered ROM folder and native core already present',core_path=core,alternate_cores=native)
        return result('path_conflict','Expected ROM folder path occupied or case-ambiguous',core_path=core,alternate_cores=native)
    root_id=usb.identity(ROM_ROOT);reg_id=usb.file_identity(REGISTRY);digest=hashlib.sha256(raw).hexdigest()
    usb.readback(REGISTRY,len(raw),digest)
    return result('missing_registered_folder','Only registered ROM folder is missing; safe creation on userdata is available',can_prepare=True,
                  core_path=core,alternate_cores=native,root_id=root_id,registry_sha=digest,registry_identity=reg_id,
                  core_identity=usb.file_identity(core),emulator_identity=usb.file_identity(RETROARCH))


def inspect_knulli_folder_preparation(spec,serial,*,device_factory=USB):
    return _plan(spec,device_factory(serial))


def prepare_knulli_rom_folder(spec,serial,*,confirmed=False,device_factory=USB):
    """Explicit consent required; reverify registry/root/core before mkdir."""
    if confirmed is not True:raise ValueError('Specific consent to prepare the ROM directory is required')
    spec=_trusted(spec);usb=device_factory(serial);state=_plan(spec,usb)
    if state.state=='folder_ready':return FolderPreparationResult(state.path,False)
    if not state.can_prepare:raise ValueError(state.reason)
    name=transport._component(state.path.rsplit('/',1)[1]);q=_q(state.path)
    def filecheck(p,i):return f'test -f {_q(p)} && test ! -L {_q(p)} && test "$(stat -c \'%d:%i:%s:%Y\' -- {_q(p)})" = {_q(i)}'
    command=(usb.guard(((ROM_ROOT,state.root_id),))+' && '+filecheck(REGISTRY,state.registry_identity)
        +' && test "$(sha256sum -- '+_q(REGISTRY)+" | cut -d' ' -f1)"+'" = '+_q(state.registry_sha)
        +' && '+filecheck(state.core_path,state.core_identity)+' && '+filecheck(RETROARCH,state.emulator_identity)
        +' && test ! -e '+_q('/usr/share/emulationstation/es_systems_'+name+'.cfg')
        +' && (test ! -d '+_q(_CUSTOM)+' || (test ! -L '+_q(_CUSTOM)+' && test -z "$(find '+_q(_CUSTOM)+' -maxdepth 1 -name '+_q('es_systems*.cfg')+' -print -quit)"))'
        +' && test -z "$(find '+_q(ROM_ROOT)+' -mindepth 1 -maxdepth 1 -iname '+_q(name)+' -print -quit)"'
        +' && mkdir -- '+q)
    if hasattr(usb,'prepare_folder_fixture'):usb.prepare_folder_fixture(state,command)
    else:usb.shell(command)
    after=_plan(spec,usb)
    if after.state!='folder_ready' or after.core_path!=state.core_path or not usb.exists(state.path,'d'):
        raise RuntimeError('Folder creation readback not verified; inspect before retry')
    return FolderPreparationResult(state.path,True)
