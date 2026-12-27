"""Direct Link installation of a narrow, verified native PortMaster package subset.

No PortMaster GUI/CLI invocation, no launcher/post-install execution, no firmware
changes. Existing runtime helpers remain required by launchers that reference them.
"""
from dataclasses import dataclass
import hashlib,json,os,re,stat,struct,tempfile,zipfile
from pathlib import Path
from link import transport
from link_v2.install_stage import package_for_install
from link_v2.usb_installs import USB,PORTS,AUTO,PM,ROOT,_Temporary,_snapshot,_members,_safe_relative,_q
from link_v2.installed_metadata import marker,is_owned

_CANCEL=lambda:False
_PROGRESS=lambda *a:None
_MAX_FILES=2048
_MAX_UNPACKED=512*1024**2
_SHARED={'anberhub','portmaster','oldbitshub','autoinstall','tools','bios','saves','save','config','configs','images','videos','gptokeyb','control','shared','runtimes'}

@dataclass(frozen=True)
class DirectPlan:
    package:str
    launcher:str
    folder:str
    digest:str
    count:int
    expanded:int
    needs_pm_runtime:bool
    system_libraries:tuple=()
    interpreters:tuple=()

@dataclass(frozen=True)
class DirectResult:
    destination:str
    package:str
    folder:str
    files:int
    size:int
    digest:str
    status:str='installed'


def _official(entry,root):
    pkg=package_for_install(entry)
    rows=json.loads((Path(root)/'docs/catalog.json').read_text(encoding='utf-8'))['entries']
    exact=[r for r in rows if r.get('id')==pkg.id and r.get('source')=='PortMaster']
    if len(exact)!=1 or any(exact[0].get(k)!=entry.get(k) for k in ('package','url','size','checksum','compatible','kind')):
        raise ValueError('Package must match bundled official verified catalog; refresh catalog')
    if str(entry.get('kind','')).casefold()!='ready to run':raise ValueError('Requires original game files or unsupported setup')
    if not re.fullmatch(r'[a-z0-9][a-z0-9._+-]{0,100}\.zip',pkg.name) or pkg.name[:-4].casefold() in _SHARED:
        raise ValueError('Not a private canonical PortMaster package')
    return pkg


def _elf_arm64(b):
    return len(b)>=64 and b[:6]==b'\x7fELF\x02\x01' and struct.unpack_from('<H',b,18)[0]==183 and struct.unpack_from('<H',b,16)[0] in (2,3)


def _elf_requirements(src,head):
    """Read bounded ELF program/dynamic tables, never run the binary or ldd."""
    off=struct.unpack_from('<Q',head,32)[0]; entsize,phnum=struct.unpack_from('<HH',head,54)
    if phnum>128 or (phnum and entsize!=56):raise ValueError('Unsupported ELF program table')
    src.seek(off); ph=src.read(56*phnum)
    if len(ph)!=56*phnum:raise ValueError('Truncated ELF program table')
    loads=[]; dynamic=None; interp=None
    for i in range(phnum):
        kind,flags,p_off,vaddr,paddr,fsz,msz,align=struct.unpack_from('<IIQQQQQQ',ph,i*56)
        if kind==1:loads.append((vaddr,fsz,p_off))
        elif kind==2:dynamic=(p_off,fsz)
        elif kind==3:
            if not 1<=fsz<=256:raise ValueError('Invalid ELF interpreter')
            src.seek(p_off);raw=src.read(fsz)
            if len(raw)!=fsz or not raw.endswith(b'\x00'):raise ValueError('Invalid ELF interpreter')
            interp=raw[:-1].decode('ascii','strict')
            if interp not in ('/lib/ld-linux-aarch64.so.1','/lib64/ld-linux-aarch64.so.1'):raise ValueError('Unsupported ELF interpreter')
    if not dynamic:return (),interp
    p_off,fsz=dynamic
    if fsz>1024*1024 or fsz%16:raise ValueError('Invalid ELF dynamic table')
    src.seek(p_off);raw=src.read(fsz)
    if len(raw)!=fsz:raise ValueError('Truncated ELF dynamic table')
    tags=[]
    for i in range(0,len(raw),16):
        tag,val=struct.unpack_from('<QQ',raw,i)
        if tag==0:break
        tags.append((tag,val))
    needed=[v for t,v in tags if t==1]
    if not needed:return (),interp
    strings=[v for t,v in tags if t==5]; sizes=[v for t,v in tags if t==10]
    if len(strings)!=1 or len(sizes)!=1 or sizes[0]>1024*1024:raise ValueError('Invalid ELF dynamic strings')
    va=strings[0];sz=sizes[0];matches=[p+(va-v) for v,n,p in loads if v<=va and va+sz<=v+n]
    if len(matches)!=1:raise ValueError('ELF dynamic strings location unknown')
    src.seek(matches[0]);table=src.read(sz)
    if len(table)!=sz:raise ValueError('Truncated ELF strings')
    result=[]
    for n in needed:
        end=table.find(b'\x00',n)
        if end<0:raise ValueError('Invalid ELF needed string')
        name=table[n:end].decode('ascii','strict')
        if not re.fullmatch(r'[A-Za-z0-9._+-]{1,160}',name):raise ValueError('Unsafe ELF library name')
        result.append(name)
    return tuple(result),interp


def _prepare(entry,source,work,root,cancel,progress):
    pkg=_official(entry,root); orig=work/'package.zip'; output=work/'direct.zip'
    digest=_snapshot(source,pkg,orig,cancel,progress)
    folder=pkg.name[:-4]
    with zipfile.ZipFile(orig) as z:
        members=_members(z); files=[(p,i) for p,i in members if not i.is_dir()]
        if not files or len(files)>_MAX_FILES or sum(i.file_size for p,i in files)>_MAX_UNPACKED:
            raise ValueError('Package exceeds direct installation bounds')
        tops={p.split('/')[0] for p,i in files}
        launchers=[p for p in tops if p.endswith('.sh')]
        if len(launchers)!=1 or tops!={folder,launchers[0]}:raise ValueError('Not one launcher and private package folder')
        launcher=launchers[0]
        if launcher.startswith('.') or any(x in launcher for x in '[]') or len(launcher.encode())>160:raise ValueError('Unsafe launcher name')
        bypath=dict(files); mp=folder+'/port.json'
        if mp not in bypath or bypath[mp].file_size>64*1024 or bypath[launcher].file_size>64*1024:raise ValueError('Required package manifest or launcher missing')
        meta=json.loads(z.read(bypath[mp]));attr=meta.get('attr',{})
        if (meta.get('version') not in (2,3,4) or meta.get('name')!=pkg.name or not isinstance(meta.get('items'),list)
                or len(meta['items'])!=2 or set(x.rstrip('/') for x in meta['items'])!={launcher,folder}
                or meta.get('items_opt') not in (None,[]) or 'files' in meta or 'status' in meta
                or attr.get('rtr') is not True or attr.get('runtime') not in (None,[]) or attr.get('reqs') not in ([],None)
                or attr.get('exp') not in (False,None) or attr.get('arch')!=['aarch64']
                or attr.get('min_glibc') not in ('',None)):
            raise ValueError('Runtime, architecture, metadata or ownership requires PortMaster setup')
        script=z.read(bypath[launcher]);script=script.replace(b'\r\n',b'\n')
        if b'\x00' in script or b'PORTMASTER:' in script or script.split(b'\n',1)[0] not in (b'#!/bin/bash',b'#!/bin/sh'):
            raise ValueError('Unsupported launcher format')
        script.decode('utf-8','strict')
        needs_pm=bool(re.search(rb'(?i)portmaster|gptokeyb|control\.txt',script))
        # Never execute setup or post-install scripts. Reject packages that
        # explicitly ship them or other nested shell launchers (ES recursive scan).
        for p,i in files:
            if p==launcher:continue
            n=Path(p).name.casefold()
            if n.endswith(('.sh','.bat','.cmd','.ps1','.appimage','.squashfs','.zip','.7z')) or any(x in n for x in ('postinstall','post_install','install-hook','preinstall')):
                raise ValueError('Package contains additional launch/setup/archive files')
        first,rest=script.split(b'\n',1); script=first+b'\n# PORTMASTER: '+pkg.name.encode()+b', '+launcher.encode()+b'\n'+rest
        meta['version']=4;meta['items']=sorted([launcher,folder+'/'],key=str.casefold);meta['attr']['rtr']=False
        meta['status']={'source':'file','md5':pkg.checksum,'status':'Installed'}
        meta['files']={'port.json':mp,launcher:launcher,folder+'/':folder+'/'}
        metadata=json.dumps(meta,indent=4,ensure_ascii=True).encode()
        if marker(script,launcher)!=pkg.name or not is_owned(metadata,pkg.name,launcher,folder):raise ValueError('Invalid generated ownership manifest')
        executable_count=0;expanded=0; required=set(); interpreters=set(); bundled=set()
        with zipfile.ZipFile(output,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=3) as out:
            for path,i in files:
                transport._check(cancel)
                info=zipfile.ZipInfo(path); info.compress_type=zipfile.ZIP_DEFLATED
                if path==launcher or path==mp:
                    blob=script if path==launcher else metadata;mode=0o755 if path==launcher else 0o644
                    info.external_attr=(stat.S_IFREG|mode)<<16;out.writestr(info,blob);expanded+=len(blob);continue
                with z.open(i) as src:
                    head=src.read(64)
                    if head.startswith(b'\x7fELF') and not _elf_arm64(head):raise ValueError('Unsupported native architecture')
                    if _elf_arm64(head):
                        executable_count+=1
                        libs,interp=_elf_requirements(src,head);required.update(libs)
                        if interp:interpreters.add(interp)
                        if path.startswith(folder+'/libs/') and len(path.split('/'))==3 and b'libs' in script:bundled.add(Path(path).name)
                        src.seek(len(head))
                    # Native code gets executable permissions; all non-native data stays non-executable.
                    mode=0o755 if _elf_arm64(head) else 0o644
                    info.external_attr=(stat.S_IFREG|mode)<<16
                    with out.open(info,'w') as dst:
                        dst.write(head);expanded+=len(head)
                        while True:
                            transport._check(cancel); block=src.read(1024*1024)
                            if not block:break
                            dst.write(block);expanded+=len(block)
            if not executable_count:raise ValueError('No verified ARM64 native binary')
    return DirectPlan(pkg.name,launcher,folder,digest,len(files),expanded,needs_pm,tuple(sorted(required-bundled)),tuple(sorted(interpreters))),output


def inspect_direct_install(entry,source,*,root=ROOT):
    with tempfile.TemporaryDirectory(prefix='link-direct-inspect-') as d:
        return _prepare(entry,source,Path(d),root,_CANCEL,_PROGRESS)[0]

# Trusted code only; archive itself is never executed. It is locally rebuilt
# from verified original members and SHA-256 checked again on the device.
_REMOTE=r'''import hashlib,json,os,stat,subprocess,sys,zipfile
from pathlib import Path
root=Path('/userdata/roms/ports'); tmp=Path(sys.argv[1]); rid,sid,launcher,folder,digest,count=sys.argv[2:]; count=int(count)
def di(p):
 s=p.lstat()
 if not stat.S_ISDIR(s.st_mode):raise ValueError('unsafe directory')
 return f'{s.st_dev}:{s.st_ino}'
def guard():
 for p in (*reversed(root.parents),root):di(p)
 if di(root)!=rid or tmp.parent!=root or not tmp.name.startswith('.anberhub-usb-') or di(tmp)!=sid:raise ValueError('staging changed')
def absent(n):
 if any(p.name.casefold()==n.casefold() for p in root.iterdir()):raise FileExistsError(n)
def sha(p):
 with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
guard();absent(launcher);absent(folder); pack=tmp/'payload.part'
if not stat.S_ISREG(pack.lstat().st_mode) or sha(pack)!=digest:raise ValueError('archive mismatch')
created=[];dirs=[];inventory=[];published=False
try:
 with zipfile.ZipFile(pack) as z:
  infos=z.infolist()
  if len(infos)!=count or count>2048 or sum(i.file_size for i in infos)>512*1024**2:raise ValueError('archive bound')
  names=set()
  for i in infos:
   bits=i.filename.split('/')
   if any(not x or x in ('.','..') or '\\' in x for x in bits) or (bits[0]!=folder and bits!=[launcher]) or i.filename.casefold() in names or stat.S_IFMT(i.external_attr>>16)!=stat.S_IFREG:raise ValueError('unsafe member')
   names.add(i.filename.casefold()); p=tmp.joinpath(*bits)
   parent=tmp
   for bit in bits[:-1]:
    parent=parent/bit
    if parent not in dirs:parent.mkdir();dirs.append(parent)
    di(parent)
   h=hashlib.sha256();size=0
   with z.open(i) as src,p.open('xb') as f:
    created.append(p)
    while True:
     b=src.read(1024*1024)
     if not b:break
     f.write(b);h.update(b);size+=len(b)
    f.flush();os.fsync(f.fileno())
   if size!=i.file_size or sha(p)!=h.hexdigest():raise ValueError('file readback')
   os.chmod(p,stat.S_IMODE(i.external_attr>>16)&0o755);inventory.append((i.filename,h.hexdigest()))
 guard();absent(launcher);absent(folder)
 for n in (folder,launcher):
  src=tmp/n; dst=root/n;absent(n)
  subprocess.run(['/bin/mv','--no-copy','-nT','--',str(src),str(dst)],check=True)
  if src.exists() or src.is_symlink() or not dst.exists() or dst.is_symlink():raise RuntimeError('publish failed')
  published=True
 for name,h in inventory:
  p=root/name
  if not stat.S_ISREG(p.lstat().st_mode) or sha(p)!=h:raise RuntimeError('installed readback failed')
 print(json.dumps({'status':'installed','files':len(inventory)}))
finally:
 # Only paths created under this unique hidden stage are cleaned. Published
 # game folder is not touched if launcher publication fails; inspect recovery.
 guard()
 for p in reversed(created):
  if p.exists() and not p.is_symlink() and stat.S_ISREG(p.lstat().st_mode):p.unlink()
 for p in reversed(dirs):
  if p.exists() and not p.is_symlink():p.rmdir()
'''


def _preflight(usb,plan,allow_queued=False):
    for name in (plan.launcher,plan.folder):
        if usb.alias_exists(PORTS+'/'+name):raise FileExistsError('Existing game or launcher; direct install is fresh-only')
    if not allow_queued and usb.alias_exists(AUTO+'/'+plan.package):
        raise FileExistsError('Package is already queued for PortMaster; resolve the existing queued archive before direct install')
    if plan.system_libraries:
        cache=usb.shell('/sbin/ldconfig -p').decode('utf-8','replace')
        native=set(re.findall(r'(?m)^\s*([^\s]+) \(libc6,AArch64\) => /[^\r\n]+',cache))
        missing=set(plan.system_libraries)-native
        if missing:raise ValueError('Missing native system libraries: '+', '.join(sorted(missing)))
    for interp in plan.interpreters:
        if not usb.exists(interp,'f'):raise ValueError('Missing AArch64 dynamic linker')
    if plan.needs_pm_runtime:
        # Runtime helper presence, never execute a device launcher or source arbitrary shell code.
        for file in ('control.txt','mod_knulli.txt','gptokeyb'):
            if not usb.exists(PM+'/'+file,'f'):raise ValueError('PortMaster runtime helper missing; this launcher needs it')


def direct_install_usb(entry,source,serial,cancel=_CANCEL,progress=_PROGRESS,*,root=ROOT,device_factory=USB,consume_queued=False):
    with tempfile.TemporaryDirectory(prefix='link-direct-install-') as d:
        plan,rebuilt=_prepare(entry,source,Path(d),root,cancel,progress)
        progress(1,4,'prepared')
        usb=device_factory(serial);_preflight(usb,plan,consume_queued);transport._check(cancel)
        stage=_Temporary(usb); held=None; queued=AUTO+'/'+plan.package; queued_id=None; committed=False
        try:
            with rebuilt.open('rb') as f:sha=hashlib.file_digest(f,'sha256').hexdigest()
            dest=stage.put(rebuilt,'payload.part',cancel)
            progress(2,4,'copy')
            usb.readback(dest,rebuilt.stat().st_size,sha,cancel,stage._ancestors(dest))
            if consume_queued and usb.alias_exists(queued):
                # Explicit user-selected queued archive only. Verify same original package
                # and move it out of the automatic scanner before publication.
                queued_id=usb.file_identity(queued);queued_size=int(queued_id.split(':')[2]);usb.readback(queued,queued_size,plan.digest,cancel)
                if queued_size!=package_for_install(entry).size or usb.file_identity(queued)!=queued_id:raise ValueError('Queued archive changed')
                hold_path=stage.path+'/queued.original';usb.publish(queued,hold_path,stage._ancestors(stage.path));held=hold_path
                if usb.file_identity(held)!=queued_id:raise ValueError('Held queued archive identity changed')
                usb.readback(held,queued_size,plan.digest,cancel,stage._ancestors(held))
            _preflight(usb,plan);transport._check(cancel)
            progress(3,4,'publish')
            # No cancellation during final publication; remote operation may be committing.
            if hasattr(usb,'direct_extract_fixture'):
                info=usb.direct_extract_fixture(stage,plan,sha)
            else:
                import base64,zlib
                enc=base64.b64encode(zlib.compress(_REMOTE.encode(),9)).decode()
                script='import zlib,base64;exec(zlib.decompress(base64.b64decode("'+enc+'")))'
                args=(stage.path,usb.roots[PORTS],stage.identity,plan.launcher,plan.folder,sha,plan.count)
                cmd='python3 -c '+_q(script)+' '+' '.join(_q(v) for v in args)
                if len(cmd.encode())>3800:raise ValueError('Direct install command too large')
                info=json.loads(usb.shell(cmd,timeout=1800).decode('utf-8','strict'))
            if info!={'status':'installed','files':plan.count} or not usb.exists(PORTS+'/'+plan.launcher,'f') or not usb.exists(PORTS+'/'+plan.folder,'d'):
                raise RuntimeError('Direct installation not confirmed; inspect before retry')
            committed=True
            if held is not None:
                usb.remove_verified(held,queued_size,plan.digest,queued_id);held=None
            progress(plan.expanded,plan.expanded,'installed')
            return DirectResult(PORTS+'/'+plan.launcher,plan.package,PORTS+'/'+plan.folder,plan.count,plan.expanded,plan.digest)
        finally:
            if held is not None:
                # Restore only if nothing was published and original queue path
                # remains vacant. An unknown/partial commit preserves the exact
                # queued ZIP under the hidden recovery stage; never overwrite.
                try:
                    if not committed and not usb.alias_exists(PORTS+'/'+plan.launcher) and not usb.alias_exists(PORTS+'/'+plan.folder) and not usb.alias_exists(queued) and usb.file_identity(held)==queued_id:
                        usb.readback(held,queued_size,plan.digest,extra=stage._ancestors(held));usb.publish(held,queued,stage._ancestors(held));held=None
                except Exception:pass
            if held is None:stage.cleanup()
            else:
                for path in stage.files:
                    if usb.exists(path):usb.unlink_temp(path,stage._ancestors(path))
                raise RuntimeError('Direct install needs inspection; verified queued archive retained in '+held)
