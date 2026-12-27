"""Hide only the verified AnberHub internal scripts on KNULLI (no ES restart)."""
import hashlib,json,os,re,stat,sys,tempfile
from pathlib import Path
import xml.etree.ElementTree as ET

PORTS='/userdata/roms/ports'
RECOVERY='/userdata/system/configs/emulationstation/recovery/ports'
ITEMS={'./anberhub':'folder','./anberhub/update.sh':'game',
       './anberhub/versions/0.3.1/manage.sh':'game'}
MAX=2*1024*1024

def ident(s):
    return f'{s.st_dev}:{s.st_ino}:{s.st_size}:{int(s.st_mtime)}'

def directory(p):
    for node in (*reversed(p.parents),p):
        s=node.lstat()
        if not stat.S_ISDIR(s.st_mode) or getattr(s,'st_file_attributes',0)&0x400:
            raise ValueError('Unsafe directory')
    s=p.stat()
    return f'{s.st_dev}:{s.st_ino}'

def read(p):
    s=p.lstat()
    if not stat.S_ISREG(s.st_mode) or getattr(s,'st_file_attributes',0)&0x400 or s.st_size>MAX:
        raise ValueError('Unsafe metadata file')
    with os.fdopen(os.open(p,os.O_RDONLY|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_BINARY',0)),'rb') as f:
        a=os.fstat(f.fileno()); raw=f.read(MAX+1); b=os.fstat(f.fileno())
    if ident(s)!=ident(a) or a.st_mtime_ns!=b.st_mtime_ns or a.st_size!=b.st_size or len(raw)!=a.st_size:
        raise ValueError('Metadata changed during read')
    return a,raw

def tree(raw):
    if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper() or b'\x00' in raw:
        raise ValueError('Unsupported XML declaration')
    raw.decode('utf-8','strict')
    t=ET.fromstring(raw)
    if t.tag!='gameList':raise ValueError('Unexpected XML root')
    return t

def recovery_empty(p):
    # ES recovery parentHash is the main gamelist byte count. Never change it
    # while any pending record exists, and never edit ES recovery files.
    if not p.exists() and not p.is_symlink():
        directory(p.parent)
        return True
    directory(p)
    return not any(p.iterdir())

def hide(ports,recovery,expected_dir,expected_identity,expected_sha,allow_owned_pending=False):
    ports=Path(ports).absolute(); recovery=Path(recovery).absolute(); p=ports/'gamelist.xml'
    def guard():
        if directory(ports)!=expected_dir:raise ValueError('Ports changed')
        directory(ports/'anberhub'); directory(ports/'anberhub/versions/0.3.1')
        for path in ('AnberHub.sh','anberhub/update.sh','anberhub/versions/0.3.1/manage.sh'):
            s=(ports/path).lstat()
            if not stat.S_ISREG(s.st_mode):raise ValueError('Unexpected AnberHub file')
        return pending()
    def pending():
        if recovery_empty(recovery):return None
        if not allow_owned_pending or {n.name for n in recovery.iterdir()}!={'AnberHub.xml'}:
            return False
        r,rb=read(recovery/'AnberHub.xml'); rt=tree(rb)
        if rt.attrib!={'parentHash':str(int(expected_identity.split(':')[2]))} or len(rt)!=1:return False
        game=rt[0]
        if game.tag!='game' or game.attrib or [n.tag for n in game]!=['path','name','playcount','lastplayed','gametime'] or game.findtext('path')!='./AnberHub.sh' or game.findtext('name')!='AnberHub' or any(n.attrib or len(n) for n in game):return False
        if not all(re.fullmatch(r'[0-9]+',game.findtext(t,'')) for t in ('playcount','gametime')) or not re.fullmatch(r'[0-9]{8}T[0-9]{6}',game.findtext('lastplayed','')):return False
        m=re.search(rb'(?s)<game>.*?</game>',rb)
        if not m or tree(b'<gameList>'+m.group()+b'</gameList>')[0].findtext('path')!='./AnberHub.sh':return False
        return (ident(r),r.st_mtime_ns,rb,m.group())
    snapshot=guard()
    if snapshot is False:return {'hidden':False,'reason':'pending_es_recovery'}
    s,raw=read(p)
    if ident(s)!=expected_identity or hashlib.sha256(raw).hexdigest()!=expected_sha:
        raise ValueError('Gamelist changed since inspection')
    root=tree(raw); missing=[]
    for path,kind in ITEMS.items():
        matches=[n for n in root if n.findtext('path') in (path,path[2:],str(ports/path[2:]))]
        if len(matches)>1:raise ValueError('Duplicate AnberHub metadata')
        if matches:
            if matches[0].tag!=kind or matches[0].findtext('hidden')!='true':
                return {'hidden':False,'reason':'existing_entry_conflict'}
        else:missing.append((path,kind))
    if not missing:return {'hidden':True,'reason':'already_hidden'}
    if snapshot is not None and any(n.findtext('path') in ('./AnberHub.sh','AnberHub.sh',str(ports/'AnberHub.sh')) for n in root):
        return {'hidden':False,'reason':'existing_launcher_metadata_conflict'}
    end=re.search(rb'</gameList>[ \t\r\n]*\Z',raw)
    if not end:raise ValueError('Could not isolate closing tag')
    eol=b'\r\n' if b'\r\n' in raw else b'\n'
    insert=eol.join(f'  <{kind}><path>{path}</path><hidden>true</hidden></{kind}>'.encode() for path,kind in missing)+eol
    if snapshot is not None:insert+=b'  '+snapshot[3]+eol
    replacement=raw[:end.start()]+insert+raw[end.start():]
    tree(replacement)
    fd,temp=tempfile.mkstemp(prefix='.anberhub-hide-',suffix='.part',dir=ports)
    try:
        with os.fdopen(fd,'wb') as f:
            if hasattr(os,'fchmod'):os.fchmod(f.fileno(),stat.S_IMODE(s.st_mode))
            if hasattr(os,'fchown'):
                own=os.fstat(f.fileno())
                if (own.st_uid,own.st_gid)!=(s.st_uid,s.st_gid):os.fchown(f.fileno(),s.st_uid,s.st_gid)
            f.write(replacement);f.flush();os.fsync(f.fileno())
        if guard()!=snapshot:return {'hidden':False,'reason':'pending_es_recovery_changed'}
        current,again=read(p)
        if ident(current)!=expected_identity or current.st_mtime_ns!=s.st_mtime_ns or again!=raw:
            raise ValueError('Gamelist changed before publication')
        os.replace(temp,p);temp=None
        if read(p)[1]!=replacement:raise RuntimeError('Metadata readback failed')
        return {'hidden':True,'reason':'added','records':len(missing),'sha256':hashlib.sha256(replacement).hexdigest()}
    finally:
        if temp is not None:os.unlink(temp)

if __name__=='__main__':
    print(json.dumps(hide(PORTS,RECOVERY,*sys.argv[1:4],allow_owned_pending=sys.argv[4:] == ['owned'])))
