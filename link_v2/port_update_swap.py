"""Trusted, bounded direct update swap helper (runs only in Link-owned stage)."""
import hashlib,json,os,re,stat,subprocess,sys,tempfile,zipfile
from pathlib import Path

MAX_FILES=2048;MAX_TOTAL=512*1024**2

def _di(p):
    s=p.lstat()
    if not stat.S_ISDIR(s.st_mode) or getattr(s,'st_file_attributes',0)&0x400:raise ValueError('Unsafe directory')
    return f'{s.st_dev}:{s.st_ino}'

def _plain(p):
    for node in (*reversed(p.parents),p):_di(node)
    return _di(p)

def _sha(p):
    with os.fdopen(os.open(p,os.O_RDONLY|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_BINARY',0)),'rb') as f:
        a=os.fstat(f.fileno())
        if not stat.S_ISREG(a.st_mode):raise ValueError('Unsafe file')
        digest=hashlib.file_digest(f,'sha256').hexdigest();b=os.fstat(f.fileno())
    if (a.st_dev,a.st_ino,a.st_size,a.st_mtime_ns)!=(b.st_dev,b.st_ino,b.st_size,b.st_mtime_ns):raise ValueError('File changed during verification')
    return a,digest

def _absent(p):
    return not any(x.name.casefold()==p.name.casefold() for x in p.parent.iterdir())

def _shape(snap):return {p:list(values[:3]) for p,values in snap.items()}

def _snapshot(base,name,device):
    root=base/name;out={};total=0
    def visit(p):
        nonlocal total
        s=p.lstat()
        if s.st_dev!=device or getattr(s,'st_file_attributes',0)&0x400:raise ValueError('Mounted or linked package path')
        rel=p.relative_to(base).as_posix()
        if len(out)>MAX_FILES*2:raise ValueError('Package inventory exceeds bounds')
        if stat.S_ISDIR(s.st_mode):
            out[rel]=('d',0,'',s.st_dev,s.st_ino)
            before=sorted(p.iterdir(),key=lambda x:x.name)
            seen=set()
            for x in before:
                if x.name.casefold() in seen:raise ValueError('Case-ambiguous package paths')
                seen.add(x.name.casefold());visit(x)
            if _di(p)!=f'{s.st_dev}:{s.st_ino}' or sorted(p.iterdir(),key=lambda x:x.name)!=before:raise ValueError('Directory changed during verification')
        elif stat.S_ISREG(s.st_mode):
            total+=s.st_size
            if total>MAX_TOTAL:raise ValueError('Package inventory exceeds size limit')
            a,digest=_sha(p)
            if (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns)!=(a.st_dev,a.st_ino,a.st_size,a.st_mtime_ns):raise ValueError('File identity changed')
            out[rel]=('f',s.st_size,digest,s.st_dev,s.st_ino,s.st_mtime_ns)
        else:raise ValueError('Special package path')
    visit(root);return out

def _all(base,launcher,folder,device):return {**_snapshot(base,launcher,device),**_snapshot(base,folder,device)}

def _move(src,dst):
    if not _absent(dst):raise FileExistsError(str(dst))
    subprocess.run(['/bin/mv','--no-copy','-nT','--',str(src),str(dst)],check=True)
    if not _absent(src) or _absent(dst):raise RuntimeError('No-replace move not verified')

def _mounts(path):
    if os.name=='nt':return
    prefix=str(path)
    for line in Path('/proc/self/mountinfo').read_text().splitlines():
        m=line.split()[4];m=re.sub(r'\\([0-7]{3})',lambda x:chr(int(x[1],8)),m)
        if m==prefix or m.startswith(prefix+'/'):raise ValueError('Mounted package cannot be updated')

def _running(path,launcher):
    if os.name=='nt':return
    prefix=str(path)+'/';launch=str(launcher)
    for proc in Path('/proc').iterdir():
        if not proc.name.isdecimal():continue
        for key in ('cwd','exe'):
            try:value=os.readlink(proc/key)
            except OSError:continue
            if value==str(path) or value.startswith(prefix) or value==launch:raise ValueError('Package is in use')
        try:raw=(proc/'cmdline').read_bytes()[:8192]
        except OSError:continue
        for item in raw.split(b'\x00'):
            if item==launch.encode() or item==str(path).encode() or item.startswith(prefix.encode()):raise ValueError('Package launch process still active')

def swap(ports,userdata,stage,ports_id,stage_id,launcher,folder,archive_sha,manifest_sha):
    ports=Path(ports);userdata=Path(userdata);stage=Path(stage)
    if (ports!=userdata/'roms/ports' or stage.parent!=ports or not stage.name.startswith('.anberhub-usb-') or not launcher.endswith('.sh') or '/' in launcher or '\\' in launcher or not re.fullmatch(r'[a-z0-9][a-z0-9._+-]{0,100}',folder)):
        raise ValueError('Invalid update destination')
    device=ports.lstat().st_dev
    def guard():
        if _plain(ports)!=ports_id or _plain(stage)!=stage_id or userdata.lstat().st_dev!=device:raise ValueError('Update storage changed')
    guard();_mounts(ports/folder);_running(ports/folder,ports/launcher)
    manifest=stage/'manifest.json';archive=stage/'payload.part'
    if manifest.lstat().st_size>4*1024**2 or _sha(manifest)[1]!=manifest_sha or _sha(archive)[1]!=archive_sha:raise ValueError('Verified update input changed')
    expected=json.loads(manifest.read_bytes());old_expected=expected['old'];new_expected=expected['new']
    if not isinstance(old_expected,dict) or not isinstance(new_expected,dict) or len(old_expected)>MAX_FILES*2 or len(new_expected)>MAX_FILES*2:raise ValueError('Invalid update manifest')
    old=_all(ports,launcher,folder,device)
    if _shape(old)!=old_expected:raise ValueError('Installed files differ from original verified package; saves or custom files may exist')
    created=[];dirs=[];backup=None;new=None;committed=False;rollback_complete=False
    try:
        with zipfile.ZipFile(archive) as z:
            infos=z.infolist()
            if len(infos)>MAX_FILES or sum(i.file_size for i in infos)>MAX_TOTAL:raise ValueError('Archive bounds exceeded')
            seen=set()
            for i in infos:
                bits=i.filename.split('/')
                if any(not x or x in ('.','..') or '\\' in x for x in bits) or (bits[0]!=folder and bits!=[launcher]) or i.filename.casefold() in seen or stat.S_IFMT(i.external_attr>>16)!=stat.S_IFREG:raise ValueError('Unsafe archive member')
                seen.add(i.filename.casefold());p=stage.joinpath(*bits);parent=stage
                for bit in bits[:-1]:
                    parent/=bit
                    if parent not in dirs:parent.mkdir();dirs.append(parent)
                    _di(parent)
                with z.open(i) as src,p.open('xb') as f:
                    created.append(p)
                    while True:
                        b=src.read(1024*1024)
                        if not b:break
                        f.write(b)
                    f.flush();os.fsync(f.fileno())
                os.chmod(p,stat.S_IMODE(i.external_attr>>16)&0o755)
        new=_all(stage,launcher,folder,device)
        if _shape(new)!=new_expected:raise ValueError('New extracted files do not match verified package')
        guard();_mounts(ports/folder);_running(ports/folder,ports/launcher)
        if _all(ports,launcher,folder,device)!=old:raise ValueError('Installed files changed during preparation')
        backup=Path(tempfile.mkdtemp(prefix='.anberhub-port-update-',dir=userdata))
        bid=_di(backup)
        def guard_backup():
            guard()
            if _plain(backup)!=bid:raise ValueError('Backup path changed')
        def part(data,n):return {p:v for p,v in data.items() if p==n or p.startswith(n+'/')}
        try:
            # Hide old launcher first, then move its private folder as a unit.
            for n in (launcher,folder):
                guard_backup()
                if _snapshot(ports,n,device)!=part(old,n):raise ValueError('Old package changed before move')
                _move(ports/n,backup/n)
            if _all(backup,launcher,folder,device)!=old:raise ValueError('Backup verification failed')
            for n in (folder,launcher):
                guard_backup()
                if _snapshot(stage,n,device)!=part(new,n):raise ValueError('New package changed before publication')
                _move(stage/n,ports/n)
            if _all(ports,launcher,folder,device)!=new or _all(backup,launcher,folder,device)!=old:raise ValueError('Post-swap verification failed')
            committed=True;return {'status':'updated','backup':str(backup),'files':sum(v[0]=='f' for v in new.values())}
        except Exception as exc:
            # Reconcile exact identities rather than assuming a failed command
            # had no effect. Unknown or changed data are NEVER overwritten.
            try:
                guard_backup()
                for n in (launcher,folder):
                    dest=ports/n
                    if not _absent(dest) and _snapshot(ports,n,device)==part(new,n):
                        if not _absent(stage/n):raise ValueError('Rollback destination occupied')
                        _move(dest,stage/n)
                for n in (folder,launcher):
                    if not _absent(backup/n):
                        if _snapshot(backup,n,device)!=part(old,n) or not _absent(ports/n):raise ValueError('Backup rollback not safe')
                        _move(backup/n,ports/n)
                if _all(ports,launcher,folder,device)!=old:raise ValueError('Restored package is not exact')
                rollback_complete=True
                backup.rmdir()
            except Exception as rollback:
                raise RuntimeError(f'Update needs inspection; retained backup {backup}: {rollback}') from exc
            raise RuntimeError('Update failed; original exact package restored') from exc
    finally:
        # Only known new files under hidden unique stage; no recursive removal.
        guard()
        if backup is None or committed or rollback_complete:
            for p in reversed(created):
                if p.exists() and not p.is_symlink() and stat.S_ISREG(p.lstat().st_mode):p.unlink()
            for p in reversed(dirs):
                if p.exists() and not p.is_symlink():p.rmdir()

if __name__=='__main__':
    if len(sys.argv)!=8:raise SystemExit('Expected exact update stage and identities')
    try: result=swap('/userdata/roms/ports','/userdata',*sys.argv[1:])
    except Exception as exc: result={'status':'failed','reason':str(exc)[:700]}
    print(json.dumps(result))
