"""Receipt-bound offline installation of two reviewed native PortMaster test ZIPs.

No arbitrary path or launcher execution. Stage uses Link's existing verified
transport. Exact archive contents are verified again after official installation.
"""
from dataclasses import dataclass
import hashlib,io,json,uuid,zipfile
from pathlib import Path
from link_v2.usb_installs import (USB,PORTS,AUTO,USBStageResult,_LOCK,_RECEIPTS,
    _members,_pm_groups,_q,stage_usb,remove_staged_usb)

# Only these two independently reviewed open-source, no-audio-asset releases.
SPECS={
 'sdlsopwith.zip':('SDL Sopwith.sh','sdlsopwith',60442,'521a753b4fc7bb0795c962f8f9ed7817','fb42334912013e2cb8ec1ffedc0cc2fe603c019320cad713967b44d2667aa245'),
 'nonny.zip':('Nonny.sh','nonny',2503531,'bde0ed0de44dc6b52bb38224cbcd666d','7f5c13eb459e534243e16aaf31933e839f9bc90abc79e6e64a5bfa920cb481c6'),
}
_RECEIPTS_INSTALLED={}

@dataclass(frozen=True)
class BatchPortReceipt:
    name:str
    serial:str
    receipt:str
    inventory:tuple


def expected_manifest(name,source):
    launch,folder,size,md5,sha=SPECS[name]
    path=Path(source)
    with path.open('rb') as f:raw=f.read(size+1)
    if len(raw)!=size or hashlib.sha256(raw).hexdigest()!=sha:
        raise ValueError('Reviewed release SHA-256 differs')
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        data={dest:z.read(i) for dest,i in _members(z) if not i.is_dir()}
    if set(x.split('/')[0] for x in data)!={launch,folder} or len(data)>300:
        raise ValueError('Unexpected reviewed archive inventory')
    first,rest=data[launch].split(b'\n',1)
    if first.rstrip(b'\r')!=b'#!/bin/bash' or b'PORTMASTER:' in rest[:192]:raise ValueError('Unexpected launcher')
    # HarbourMaster inserts the first-line ownership header; source CRLF may be normalized.
    normalized=data[launch].replace(b'\r\n',b'\n')
    a,b=normalized.split(b'\n',1)
    variants=[first+b'\n# PORTMASTER: '+name.encode()+b', '+launch.encode()+b'\n'+rest,
              a+b'\n# PORTMASTER: '+name.encode()+b', '+launch.encode()+b'\n'+b]
    # Official utility serializes splitlines with a final newline.
    variants += [v.rstrip(b'\n')+b'\n' for v in variants]
    meta_path=folder+'/port.json'; meta=json.loads(data[meta_path])
    if (meta.get('version')!=2 or meta.get('name')!=name or set(meta.get('items',()))!={launch,folder+'/'}
            or meta.get('attr',{}).get('rtr') is not True or meta['attr'].get('runtime') not in ([],None)):
        raise ValueError('Unexpected reviewed package metadata')
    meta['version']=4;meta['attr']['rtr']=False
    # Installed HarbourMaster normalizes items into case-insensitive sorted order.
    meta['items']=sorted(meta['items'],key=str.casefold)
    meta['status']={'source':'file','md5':md5,'status':'Installed'}
    meta['files']={'port.json':meta_path,launch:launch,folder+'/':folder+'/'}
    manifest={PORTS+'/'+p:{(len(v),hashlib.sha256(v).hexdigest())} for p,v in data.items()}
    manifest[PORTS+'/'+launch]={(len(v),hashlib.sha256(v).hexdigest()) for v in variants}
    # JSON key ordering in HarbourMaster may follow the input item's order,
    # validate exact decoded metadata separately rather than accepting arbitrary bytes.
    return manifest,meta

# Device-side bounded read-only snapshot. lstat before/open/after each file,
# no symlink traversal, only exact reviewed launcher and folder. JSON metadata
# captured separately for semantic comparison and ownership receipt includes its hash.
_SNAPSHOT='''import os,sys,stat,hashlib,json
from pathlib import Path
root=Path('/userdata/roms/ports'); launcher=sys.argv[1]; folder=sys.argv[2]; expect=sys.argv[3]
def di(p):
 s=p.lstat()
 if not stat.S_ISDIR(s.st_mode):raise ValueError('unsafe directory')
 return f'{s.st_dev}:{s.st_ino}'
for p in (*reversed(root.parents),root):di(p)
if di(root)!=expect:raise ValueError('changed ports root')
base=root/folder; bid=di(base); files=[root/launcher]; dirs=[]; total=0
for d,ds,fs in os.walk(base,followlinks=False):
 d=Path(d);dirs.append((str(d),di(d),'-dir-'))
 for n in ds:di(d/n)
 for n in fs:files.append(d/n)
 if len(files)>300 or len(dirs)>300:raise ValueError('too many files')
result=[];metadata=None
for p in sorted(files):
 s=p.lstat()
 if not stat.S_ISREG(s.st_mode) or s.st_size>32*1024**2:raise ValueError('unsafe file')
 total+=s.st_size
 if total>64*1024**2:raise ValueError('inventory too large')
 fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
 with os.fdopen(fd,'rb') as f:
  a=os.fstat(f.fileno()); data=f.read(s.st_size+1);b=os.fstat(f.fileno())
 if (s.st_dev,s.st_ino,s.st_mtime_ns,s.st_size)!=(a.st_dev,a.st_ino,a.st_mtime_ns,a.st_size) or (a.st_mtime_ns,a.st_size)!=(b.st_mtime_ns,b.st_size) or len(data)!=s.st_size:raise ValueError('file changed')
 identity=f'{s.st_dev}:{s.st_ino}:{s.st_size}:{s.st_mtime_ns}'
 result.append((str(p),identity,hashlib.sha256(data).hexdigest()))
 if p==base/'port.json':metadata=json.loads(data)
if di(root)!=expect or di(base)!=bid:raise ValueError('directory changed')
again=[];again_dirs=[]
for d,ds,fs in os.walk(base,followlinks=False):
 d=Path(d);again_dirs.append((str(d),di(d),'-dir-'))
 for n in ds:di(d/n)
 for n in fs:again.append(str(d/n))
if sorted(again)!=sorted(str(p) for p in files if p!=root/launcher) or sorted(again_dirs)!=sorted(dirs):raise ValueError('inventory changed')
print(json.dumps([result+sorted(dirs),metadata],ensure_ascii=True))
'''

def snapshot(usb,name):
    launch,folder,*_=SPECS[name]
    if hasattr(usb,'snapshot_reviewed_batch'):
        return usb.snapshot_reviewed_batch(name)
    cmd='python3 -c '+_q(_SNAPSHOT)+' '+' '.join(_q(v) for v in (launch,folder,usb.roots[PORTS]))
    if len(cmd.encode())>3800:raise ValueError('Snapshot command too long')
    inv,meta=json.loads(usb.shell(cmd).decode('utf-8','strict'))
    return tuple(tuple(x) for x in inv),meta


def _verify(installed,meta,manifest,expected_meta,name):
    _,folder,*_=SPECS[name]; mp=PORTS+'/'+folder+'/port.json'
    actual={p:(int(identity.split(':')[2]),digest) for p,identity,digest in installed if digest!='-dir-'}
    if set(actual)!=set(manifest) or meta!=expected_meta:
        raise ValueError('Installed port manifest or metadata differs; stop and inspect')
    if any(v not in manifest[p] for p,v in actual.items() if p!=mp):
        raise ValueError('Installed file differs from reviewed release; stop and inspect')


def install_reviewed_usb(staged,source,serial,*,device_factory=USB):
    """Consume an owned Link stage receipt; leave installed port and return ownership."""
    with _LOCK:
        if not isinstance(staged,USBStageResult) or staged.name not in SPECS or staged.already_present or staged.serial!=serial or _RECEIPTS.get(staged.receipt)!=staged:
            raise ValueError('No fresh owned reviewed-stage receipt')
        launch,folder,size,md5,sha=SPECS[staged.name]
        if staged.destination!=AUTO+'/'+staged.name or set(staged.top_levels)!={launch,folder} or (staged.size,staged.sha256)!=(size,sha):raise ValueError('Unexpected staged package')
        manifest,meta=expected_manifest(staged.name,source)
        usb=device_factory(serial)
        if any(usb.alias_exists(PORTS+'/'+n) for n in (launch,folder)):raise FileExistsError('Port already exists')
        if usb.file_identity(staged.destination)!=staged.file_identity:raise ValueError('Staged archive identity changed')
        usb.readback(staged.destination,size,sha)
        groups=_pm_groups(usb.pm('ports'))
        if any(staged.name in v or launch.casefold() in v for v in groups.values()):raise FileExistsError('PortMaster already knows this port')
        usb.pm('install',staged.destination)
        groups=_pm_groups(usb.pm('ports'))
        if staged.name not in groups['installed'] or staged.name in groups['broken']:raise RuntimeError('PortMaster installation not verified; no further writes')
        installed,actual_meta=snapshot(usb,staged.name)
        _verify(installed,actual_meta,manifest,meta,staged.name)
        if usb.exists(staged.destination,'f'):usb.remove_verified(staged.destination,size,sha,staged.file_identity)
        elif usb.exists(staged.destination):raise ValueError('Unexpected archive path')
        _RECEIPTS.pop(staged.receipt,None)
        result=BatchPortReceipt(staged.name,serial,uuid.uuid4().hex,installed)
        _RECEIPTS_INSTALLED[result.receipt]=result
        return result


def uninstall_reviewed_usb(receipt,serial,*,device_factory=USB):
    """Delete only the same freshly installed unchanged test port (no added saves)."""
    with _LOCK:
        if not isinstance(receipt,BatchPortReceipt) or receipt.serial!=serial or receipt.name not in SPECS or _RECEIPTS_INSTALLED.get(receipt.receipt)!=receipt:raise ValueError('No owned fresh installed receipt')
        usb=device_factory(serial); launch,folder,*_=SPECS[receipt.name]
        if snapshot(usb,receipt.name)[0]!=receipt.inventory:raise ValueError('Port inventory changed; no uninstall')
        if receipt.name not in _pm_groups(usb.pm('ports'))['installed']:raise ValueError('PortMaster no longer recognizes port')
        usb.pm('uninstall',receipt.name)
        if receipt.name in _pm_groups(usb.pm('ports'))['installed'] or any(usb.alias_exists(PORTS+'/'+n) for n in (launch,folder)):
            raise RuntimeError('Official uninstall not verified; no manual cleanup')
        _RECEIPTS_INSTALLED.pop(receipt.receipt,None)
