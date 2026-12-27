"""Reversible removal of exact local KNULLI game inventory records.

The physical game files are never deleted or copied. PortMaster launcher and
its verified private directory are renamed into a unique backup outside ROMs;
a supported single-file ROM is renamed alone. Exact stale gamelist entries
are cleaned only after unchanged original XML and game recovery verification.
"""
from dataclasses import dataclass
import base64,hashlib,json,posixpath,re,threading,uuid,zlib
from pathlib import Path
from link import transport
from link_v2.usb_installs import USB,ROOT,PORTS,_q
from link_v2.installed_metadata import marker,is_owned,read_adb,MAX_MANIFEST
from link_v2.rom_inventory import system_for_folder,safe_rom_name,record_rom
from link_v2.hub_remove import _file_checks

ROM_ROOT='/userdata/roms'
BACKUP_PARENT='/userdata'
_CANCEL=lambda:False
_PROGRESS=lambda done,total,phase:None
_LOCK=threading.RLock()

@dataclass(frozen=True)
class DeviceRemovalPlan:
    eligible:bool
    reason:str
    serial:str
    title:str
    paths:tuple
    record_id:str
    kind:str

@dataclass(frozen=True)
class DeviceRemovalResult:
    serial:str
    title:str
    backup:str
    paths:tuple
    record_id:str
    kind:str
    gamelistState:str="deferred"
    gamelistReason:str=""

@dataclass(frozen=True)
class _Snapshot:
    plan:DeviceRemovalPlan
    dirs:tuple
    files:tuple  # metadata-only identity for ROMs, verified small manifest/launcher SHA for ports
    folder:str=''


def _component(name):
    transport._component(name)
    if name.startswith('.') or any(x in name for x in '[]'):
        raise ValueError('Unsafe or ambiguous game filename')
    return name


def _alias(usb,path,listing):
    name=posixpath.basename(path)
    if [x for x in listing if x.casefold()==name.casefold()]!=[name]:
        raise ValueError('Game path absent or case-ambiguous; refresh library')


def _same_fs(usb,identity):
    if identity.split(':')[0]!=usb.roots[BACKUP_PARENT].split(':')[0]:
        raise ValueError('Game and recovery folder are not on the same filesystem')


def _meta_file(usb,path,content):
    size=len(content); digest=hashlib.sha256(content).hexdigest(); identity=usb.file_identity(path)
    _same_fs(usb,identity)
    usb.readback(path,size,digest)
    if usb.file_identity(path)!=identity:raise ValueError('Game metadata changed during verification')
    return path,size,digest,identity


def _identity_check(path,identity):
    q=_q(path)
    return f'test -f {q} && test ! -L {q} && test "$(stat -c \'%d:%i:%s:%Y\' -- {q})" = {_q(identity)}'


def _mount_check(folder):
    # folder comes only from exact canonical ASCII PortMaster package stem.
    return "mounts=$(awk -v p="+_q(folder)+" '$5==p || index($5,p\"/\")==1 {print $5}' /proc/self/mountinfo) && test -z \"$mounts\""


def _official_id(package):
    # Exact official catalog package, not arbitrary title or source URL.
    entries=json.loads((ROOT/'docs/catalog.json').read_text(encoding='utf-8'))['entries']
    expected='pm:'+package.casefold()
    return any(e.get('id')==expected and e.get('source')=='PortMaster' and e.get('package')==package for e in entries)



def _official_checksum(package):
    """Unique bundled official package with a known MD5, not a local override."""
    entries=json.loads((ROOT/'docs/catalog.json').read_text(encoding='utf-8'))['entries']
    exact=[e for e in entries if e.get('id')=='pm:'+package.casefold() and e.get('source')=='PortMaster' and e.get('package')==package]
    if len(exact)!=1:return None
    digest=exact[0].get('checksum')
    return digest.casefold() if isinstance(digest,str) and re.fullmatch(r'[0-9a-fA-F]{32}',digest) else None

def _snapshot(usb,record,cancel=_CANCEL):
    transport._check(cancel)
    if not isinstance(record,dict):raise ValueError('Select a current installed library record')
    path=record.get('location'); rid=record.get('id'); kind=record.get('recordType')
    if not isinstance(path,str) or not path.startswith(ROM_ROOT+'/') or any(c in path for c in ('\\','\x00')):
        raise ValueError('Record is not an exact KNULLI game path')
    parts=path[len(ROM_ROOT)+1:].split('/')
    if len(parts)!=2:raise ValueError('Nested game paths not supported')
    folder,name=map(_component,parts)
    parent=ROM_ROOT+'/'+folder
    dirs=((parent,usb.identity(parent)),)
    _same_fs(usb,dirs[0][1]);_alias(usb,parent,usb.dev.directories(ROM_ROOT))
    if kind=='rom':
        system=system_for_folder(folder)
        if system is None or not safe_rom_name(name,system) or record.get('systemId')!=system.id:
            raise ValueError('Unsupported ROM system/file')
        # Single raw cartridge/disc image only; compound playlists, cues and
        # multidisc descriptors are not safe standalone removal targets.
        if name.casefold().endswith(('.m3u','.m3u8','.cue','.gdi','.ccd','.toc','.mds','.bin','.img','.zip','.7z')):
            raise ValueError('Multi-file or archive ROM removal requires manual review')
        actual=usb.dev.file_metadata(parent,system.extensions)
        _alias(usb,path,[n for n,_ in actual]); size=dict(actual)[name]
        expected=record_rom(system,name,path,size)
        if not expected or rid!=expected['id'] or record.get('fileName')!=name or record.get('sizeBytes')!=size:
            raise ValueError('ROM record changed; refresh library')
        identity=usb.file_identity(path);_same_fs(usb,identity)
        if int(identity.split(':')[2])!=size:raise ValueError('ROM size changed')
        plan=DeviceRemovalPlan(True,'',usb.serial,expected['title'],(path,),rid,'rom')
        return _Snapshot(plan,dirs,((path,size,'',identity),))
    if kind!='port' or folder!='ports' or not name.endswith('.sh'):
        raise ValueError('Only exact installed PortMaster packages or supported ROMs are removable')
    if rid!='installed:'+hashlib.sha256(path.encode()).hexdigest()[:24]:raise ValueError('Installed port ID mismatch')
    _alias(usb,path,usb.dev.names(PORTS,'*.sh'))
    launcher=read_adb(usb.dev,path,MAX_MANIFEST)
    package=marker(launcher or b'',name)
    if not package or record.get('catalogId')!='pm:'+package.casefold() or record.get('package')!=package or not _official_id(package):
        raise ValueError('Exact official PortMaster package not verified')
    stem=_component(package[:-4]);private=PORTS+'/'+stem
    if stem.casefold() in {'anberhub','portmaster','oldbitshub','autoinstall','tools','bios','saves','save','config','configs','images','videos','gptokeyb','control','shared','runtimes'}:
        raise ValueError('Shared/system directory; no removal')
    _alias(usb,private,usb.dev.directories(PORTS))
    identity=usb.identity(private);_same_fs(usb,identity);dirs+=(private,identity),
    usb.shell(usb.guard(dirs)+' && '+_mount_check(private))
    manifest_path=private+'/port.json';manifest=read_adb(usb.dev,manifest_path,MAX_MANIFEST)
    if not manifest or not is_owned(manifest,package,name,stem):raise ValueError('PortMaster package ownership ambiguous')
    metadata=json.loads(manifest)
    if (metadata.get('files')!={'port.json':stem+'/port.json',name:name,stem+'/':stem+'/'} or
        metadata.get('status',{}).get('status')!='Installed'):
        raise ValueError('PortMaster installation manifest ownership not verified')
    status=metadata['status'];source=status.get('source')
    if source=='file':
        expected=_official_checksum(package);actual=status.get('md5')
        if not expected or not isinstance(actual,str) or not re.fullmatch(r'[0-9a-fA-F]{32}',actual) or actual.casefold()!=expected:
            raise ValueError('Offline PortMaster package checksum does not match official catalog')
    elif source!='PortMaster':
        raise ValueError('Unverified PortMaster installation source')
    # Multiple launchers claiming a common package are not safe to move.
    launchers=usb.dev.names(PORTS,'*.sh')
    if len(launchers)>256:raise ValueError('Too many launchers to verify unique port ownership')
    for other in launchers:
        transport._check(cancel)
        if other==name:continue
        other_path=PORTS+'/'+other
        head=usb.dev.shell('head -c 192 '+_q(other_path)) if usb.dev.exists(other_path) else b''
        if marker(head,other)==package:raise ValueError('Another launcher shares this PortMaster package')
    files=(_meta_file(usb,path,launcher),_meta_file(usb,manifest_path,manifest))
    plan=DeviceRemovalPlan(True,'',usb.serial,name[:-3],(path,private),rid,'port')
    return _Snapshot(plan,dirs,files,private)


def inspect_device_removal(serial,record,*,device_factory=USB):
    try:return _snapshot(device_factory(serial),record).plan
    except Exception as exc:
        row=record if isinstance(record,dict) else {}
        return DeviceRemovalPlan(False,str(exc)[:300],serial,str(row.get('title','')),(),str(row.get('id','')),str(row.get('recordType','')))



def _capture_gamelist(usb,state):
    """Only capture metadata before the game moves; no writes."""
    parent=posixpath.dirname(state.plan.paths[0]);path=parent+'/gamelist.xml'
    try:
        if not usb.exists(path):return {'state':'gamelist_absent'}
        identity=usb.file_identity(path);size=int(identity.split(':')[2])
        if not 0<size<=2*1024*1024:raise ValueError('Unsafe gamelist size')
        digest=usb.readback(path,size)
        if usb.file_identity(path)!=identity:raise ValueError('Gamelist changed during inspection')
        return {'xmlId':identity,'sha':digest,'parentId':dict(state.dirs)[parent]}
    except Exception as exc:return {'state':'deferred','reason':str(exc)[:240]}


def _cleanup_gamelist(usb,state,capture,backup,idbackup):
    if 'state' in capture:
        if capture['state']=='gamelist_absent':
            try:
                if usb.exists(posixpath.dirname(state.plan.paths[0])+'/gamelist.xml'):return {'state':'deferred','reason':'Gamelist appeared after inspection'}
            except Exception as exc:return {'state':'deferred','reason':str(exc)[:240]}
        return capture
    try:
        source=state.plan.paths[0];parent=posixpath.dirname(source)
        moved=[[posixpath.basename(source),state.files[0][3],False]]
        pending=''
        if state.folder:
            moved.append([posixpath.basename(state.folder),dict(state.dirs)[state.folder],True])
            pending=posixpath.basename(state.folder)+'.zip'
        payload={**capture,'system':posixpath.basename(parent),'name':posixpath.basename(source),'backup':posixpath.basename(backup),'backupId':idbackup[1],'moved':moved,'pending':pending}
        script=Path(__file__).with_name('gamelist_remove_entry.py').read_bytes()
        encoded=base64.b64encode(zlib.compress(script,9)).decode('ascii')
        loader='import zlib,base64;exec(zlib.decompress(base64.b64decode("'+encoded+'")))'
        command='python3 -c '+_q(loader)+' '+_q(json.dumps(payload,ensure_ascii=True,separators=(',',':')))
        if len(command.encode())>3800:raise ValueError('Gamelist cleanup command exceeds legacy ADB limit')
        output=usb.shell(command,timeout=60)
        result=json.loads(output.decode('utf-8','strict').strip())
        if result.get('state') not in ('removed','record_absent'):raise ValueError('Unverified gamelist cleanup status')
        return result
    except Exception as exc:return {'state':'deferred','reason':str(exc)[:240]}


def _move_command(usb,state,idbackup):
    """One compact guarded transaction; legacy ADB has a small shell limit.

    Shared functions eliminate repeated stat/hash/directory guards without
    weakening checks. Source and recovery paths remain shell-quoted literals.
    """
    backup=idbackup[0];source=state.plan.paths[0];dest=backup+'/'+posixpath.basename(source)
    code=('D(){ test -d "$1" && test ! -L "$1" && test "$(stat -c %d:%i -- "$1")" = "$2"; }; '
          'F(){ test -f "$1" && test ! -L "$1" && test "$(stat -c \'%d:%i:%s:%Y\' -- "$1")" = "$2"; }; '
          'A(){ test ! -e "$1" && test ! -L "$1"; }; '
          'M(){ A "$2" && mv --no-copy -nT -- "$1" "$2" && A "$1"; }; ')
    if any(row[2] for row in state.files):
        code+='H(){ F "$1" "$2" && test "$(sha256sum -- "$1" | cut -d\' \' -f1)" = "$3"; }; '
    dirs=dict((*usb.roots.items(),*state.dirs,idbackup))
    def dcheck(path,identity):return 'D '+_q(path)+' '+_q(identity)
    def fcheck(path,identity,digest):return ('H ' if digest else 'F ')+_q(path)+' '+_q(identity)+(' '+_q(digest) if digest else '')
    code+='R(){ '+' && '.join(dcheck(path,identity) for path,identity in dirs.items())+'; }; '
    code+='R && '+' && '.join(fcheck(path,identity,digest) for path,_,digest,identity in state.files)
    if state.folder:
        folder=state.folder;fdest=backup+'/'+posixpath.basename(folder)
        code+=' && '+_mount_check(folder)+' && A '+_q(fdest)
    code+=' && M '+_q(source)+' '+_q(dest)
    if state.folder:
        _,_,digest,identity=state.files[0]
        code+=' && (M '+_q(folder)+' '+_q(fdest)+' || (R && '+fcheck(dest,identity,digest)+' && M '+_q(dest)+' '+_q(source)+'; false))'
    # Leave room for USB.shell's status trailer and actual legacy ADB framing.
    if len(code.encode('utf-8'))>3500:raise ValueError('Game removal transaction exceeds legacy ADB limit; nothing moved')
    return code

def remove_device_game(serial,record,cancel=_CANCEL,progress=_PROGRESS,*,device_factory=USB):
    """After explicit confirmation only. No cancellation during publication."""
    with _LOCK:
        usb=device_factory(serial);state=_snapshot(usb,record,cancel);plan=state.plan
        capture=_capture_gamelist(usb,state)
        transport._check(cancel);progress(1,3,'verified');transport._check(cancel)
        backup=BACKUP_PARENT+'/.anberhub-game-removed-'+uuid.uuid4().hex
        idbackup=(backup,usb.mkdir(backup));_same_fs(usb,idbackup[1])
        try:
            source=plan.paths[0]
            fdest=backup+'/'+posixpath.basename(state.folder) if state.folder else ''
            move=_move_command(usb,state,idbackup)
            usb.shell(move,timeout=120)
            progress(2,3,'moved')
            for original in plan.paths:
                if usb.exists(original):raise RuntimeError('Original game path still exists')
            if state.folder and usb.identity(fdest)!=dict(state.dirs)[state.folder]:raise RuntimeError('Recovered port directory identity changed')
            for path,size,digest,identity in state.files:
                moved=backup+'/'+path[len(posixpath.dirname(source))+1:]
                if usb.file_identity(moved)!=identity:raise RuntimeError('Recovery file identity changed')
                if digest:usb.readback(moved,size,digest,extra=(idbackup,))
            cleanup=_cleanup_gamelist(usb,state,capture,backup,idbackup)
            progress(3,3,'removed')
            return DeviceRemovalResult(usb.serial,plan.title,backup,plan.paths,plan.record_id,plan.kind,cleanup.get('state','deferred'),cleanup.get('reason',''))
        except BaseException as exc:
            raise RuntimeError(f'Removal not fully verified; check original files and retained recovery folder {backup}. {exc}') from exc
