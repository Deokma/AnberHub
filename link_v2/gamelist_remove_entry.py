"""Standalone KNULLI exact gamelist entry removal, run only after game backup."""
import hashlib,json,os,re,stat,sys,tempfile
from pathlib import Path
from xml.parsers import expat

MAX_XML=2*1024*1024

def ident(st):
    return f'{st.st_dev}:{st.st_ino}:{st.st_size}:{int(st.st_mtime)}'

def directory(path):
    for p in (*reversed(path.parents),path):
        st=p.lstat()
        if not stat.S_ISDIR(st.st_mode) or getattr(st,'st_file_attributes',0)&0x400:raise ValueError('Unsafe directory')
    return f'{st.st_dev}:{st.st_ino}'

def read(path):
    st=path.lstat()
    if not stat.S_ISREG(st.st_mode) or getattr(st,'st_file_attributes',0)&0x400 or st.st_size>MAX_XML:raise ValueError('Unsafe gamelist')
    with os.fdopen(os.open(path,os.O_RDONLY|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_BINARY',0)),'rb') as f:
        pre=os.fstat(f.fileno()); raw=f.read(MAX_XML+1);post=os.fstat(f.fileno())
    if ident(pre)!=ident(st) or pre.st_mtime_ns!=post.st_mtime_ns or ident(pre)!=ident(post) or len(raw)!=st.st_size:raise ValueError('Gamelist changed')
    return st,raw

def hashbytes(raw):return hashlib.sha256(raw).hexdigest()

def span(raw,target):
    raw.decode('utf-8','strict')
    if b'\x00' in raw or re.search(rb'<!\s*(DOCTYPE|ENTITY)',raw,re.I):raise ValueError('Unsupported XML')
    parser=expat.ParserCreate('UTF-8');stack=[];game=None;matches=[];paths=[];text=[]
    def start(tag,attrs):
        nonlocal game,text
        if not stack and tag!='gameList':raise ValueError('Unexpected XML root')
        stack.append(tag)
        if stack==['gameList','game']:game=parser.CurrentByteIndex;paths.clear()
        if stack==['gameList','game','path']:text=[]
        if stack[:3]==['gameList','game','path'] and len(stack)>3:raise ValueError('Nested path')
    def chars(data):
        if stack==['gameList','game','path']:text.append(data)
    def end(tag):
        if stack==['gameList','game','path']:paths.append(''.join(text))
        if stack==['gameList','game'] and target in paths:
            if paths!=[target]:raise ValueError('Ambiguous game path')
            end=parser.CurrentByteIndex; m=re.match(rb'</game\s*>',raw[end:])
            if m is None:raise ValueError('Cannot isolate exact XML element')
            matches.append((game,end+m.end()))
        stack.pop()
    parser.StartElementHandler=start;parser.CharacterDataHandler=chars;parser.EndElementHandler=end
    parser.Parse(raw,True)
    if len(matches)>1:raise ValueError('Duplicate game records')
    return matches[0] if matches else None

def component(name):
    if not name or name in ('.','..') or any(c in name for c in '/\\:\x00') or name.startswith('.') or any(ord(c)<32 for c in name):raise ValueError('Unsafe path component')
    return name

def remove(root,p):
    root=Path(root).absolute(); parent=root/'roms'/component(p['system']); backup=root/p['backup'];name=component(p['name'])
    if not re.fullmatch(r'\.anberhub-game-removed-[0-9a-f]{32}',p['backup']):raise ValueError('Invalid recovery folder')
    path=parent/'gamelist.xml'; target='./'+name
    def guard():
        if directory(parent)!=p['parentId'] or directory(backup)!=p['backupId']:raise ValueError('Directory identity changed')
        for original,expected,isdir in p['moved']:
            component(original)
            if os.path.lexists(parent/original):raise ValueError('Original game still exists')
            recovered=backup/original
            if isdir: actual=directory(recovered)
            else:
                st=recovered.lstat()
                if not stat.S_ISREG(st.st_mode) or getattr(st,'st_file_attributes',0)&0x400:raise ValueError('Unsafe recovery file')
                actual=ident(st)
            if actual!=expected:raise ValueError('Recovery identity changed')
        if p['pending']:
            auto=parent/'autoinstall';directory(auto)
            if any(x.name.casefold()==component(p['pending']).casefold() for x in auto.iterdir()):raise ValueError('Pending PortMaster installation exists')
    if not p['moved'] or p['moved'][0][0]!=name:raise ValueError('No matching moved game')
    guard();st,raw=read(path)
    if ident(st)!=p['xmlId'] or hashbytes(raw)!=p['sha']:raise ValueError('Gamelist changed since inspection')
    match=span(raw,target)
    if match is None:return {'state':'record_absent'}
    a,b=match;new=raw[:a]+raw[b:]
    if span(new,target) is not None:raise ValueError('Exact record isolation failed')
    original=backup/'gamelist.xml.original'
    with os.fdopen(os.open(original,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,'O_BINARY',0),0o600),'wb') as f:
        f.write(raw);f.flush();os.fsync(f.fileno())
    if read(original)[1]!=raw:raise ValueError('Recovery XML readback failed')
    fd,temp=tempfile.mkstemp(prefix='.anberhub-gamelist-',suffix='.part',dir=parent)
    try:
        with os.fdopen(fd,'wb') as f:
            os.chmod(temp,stat.S_IMODE(st.st_mode))
            if hasattr(os,'fchown'):
                own=os.fstat(f.fileno())
                if (own.st_uid,own.st_gid)!=(st.st_uid,st.st_gid):os.fchown(f.fileno(),st.st_uid,st.st_gid)
            f.write(new);f.flush();os.fsync(f.fileno())
        guard();current,again=read(path)
        if ident(current)!=p['xmlId'] or current.st_mtime_ns!=st.st_mtime_ns or again!=raw:raise ValueError('Gamelist changed before replacement')
        os.replace(temp,path);temp=None
        if read(path)[1]!=new:raise RuntimeError('Gamelist readback failed')
        return {'state':'removed','sha256':hashbytes(new),'original_sha256':p['sha']}
    finally:
        if temp is not None:os.unlink(temp)

if __name__=='__main__':
    print(json.dumps(remove('/userdata',json.loads(sys.argv[1]))))
