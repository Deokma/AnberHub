"""Device-owned, versioned, bounded request mailbox over already authenticated SFTP.
No network listener, no credentials, no shell commands, no game bytes.
"""
from dataclasses import dataclass
import errno, posixpath, re, stat, uuid
from recipes import RECIPES

STORAGE=('Primary Storage','Secondary Storage','External Storage')
REQUEST='link-request.tsv'
STATUS='link-status.tsv'
REQUEST_MAGIC=b'ANBERHUB-LINK\t1\n'
STATUS_MAGIC=b'ANBERHUB-LINK-STATUS\t1\n'
MAX_RECORD=512
MAX_BYTES=(1<<63)-1
STATES=frozenset(('awaiting','working','complete','error','cancelled'))
NONCE=re.compile(r'[0-9a-f]{32}\Z')
@dataclass(frozen=True)
class Request:
    nonce: str
    catalog_id: str
    base: str

def stat_or_none(client,path):
    try:return client.lstat(path)
    except FileNotFoundError:return None
    except OSError as e:
        if e.errno==errno.ENOENT:return None
        raise

def child(client,base,name):
    matches=[n for n in client.listdir(base) if n.casefold()==name.casefold()]
    if not matches:return None
    if len(matches)!=1:raise ValueError('Ambiguous device folder: '+name)
    path=posixpath.join(base,matches[0])
    entry=client.lstat(path)
    if not stat.S_ISDIR(entry.st_mode):raise ValueError('Unsafe device folder: '+path)
    return path

def bases(client,storage):
    if storage not in STORAGE:raise ValueError('Unsupported storage alias')
    root=child(client,'/',storage)
    if not root:return []
    results=[]
    direct=child(client,root,'ports')
    roms=child(client,root,'ROMS')
    nested=child(client,roms,'Ports') if roms else None
    for ports in (direct,nested):
        if not ports:continue
        app=child(client,ports,'anberhub')
        if app and app not in results:results.append(app)
    return results

def valid_base(client,base):
    # Only the exact fixed mailbox roots; validate each component using lstat every time.
    parts=base.split('/')
    if len(parts) not in (4,5) or parts[0]!='' or parts[1] not in STORAGE or parts[-1].casefold()!='anberhub':
        raise ValueError('Unsafe request base')
    wanted=('/'+'/'.join(parts[1:])).casefold()
    matches=[p for p in bases(client,parts[1]) if p.casefold()==wanted]
    if len(matches)!=1 or matches[0]!=base:raise ValueError('Mailbox base not found or changed')
    if len(bases(client,parts[1]))!=1:raise ValueError('Ambiguous AnberHub installations')
    return base

def bounded_read(client,path):
    info=stat_or_none(client,path)
    if info is None:return None
    if not stat.S_ISREG(info.st_mode) or info.st_size>MAX_RECORD:
        raise ValueError('Unsafe mailbox record')
    with client.open(path,'rb') as f:raw=f.read(MAX_RECORD+1)
    if len(raw)>MAX_RECORD or len(raw)!=info.st_size:
        raise ValueError('Mailbox record changed or is too large')
    return raw

def parse_request(raw,base):
    if not raw.startswith(REQUEST_MAGIC) or not raw.endswith(b'\n'):
        raise ValueError('Invalid Link request version')
    try:
        row=raw[len(REQUEST_MAGIC):-1].decode('ascii')
        nonce,catalog_id=row.split('\t')
    except (UnicodeError,ValueError) as e:
        raise ValueError('Invalid Link request fields') from e
    if not NONCE.fullmatch(nonce) or catalog_id not in RECIPES:
        raise ValueError('Invalid Link request nonce or unsupported game')
    return Request(nonce,catalog_id,base)

def read_request(client,base):
    valid_base(client,base)
    raw=bounded_read(client,posixpath.join(base,REQUEST))
    if raw is None:return None
    return parse_request(raw,base)

def find_request(client,storage):
    options=bases(client,storage)
    if len(options)>1:raise ValueError('Ambiguous AnberHub installations')
    return read_request(client,options[0]) if options else None

def same_request(client,request):
    # An invalid/replaced mailbox cannot authorize a transfer.
    try:return read_request(client,request.base)==request
    except (ValueError,FileNotFoundError):return False

def write_status(client,request,state,done=0,total=0):
    if state not in STATES or type(done) is not int or type(total) is not int or not 0<=done<=total<=MAX_BYTES:
        raise ValueError('Invalid Link status')
    if state=='complete' and done!=total:raise ValueError('Incomplete transfer cannot be marked complete')
    if not same_request(client,request):raise ValueError('Request changed or was cancelled')
    base=valid_base(client,request.base)
    dest=posixpath.join(base,STATUS)
    existing=stat_or_none(client,dest)
    if existing is not None and not stat.S_ISREG(existing.st_mode):
        raise ValueError('Unsafe existing mailbox status')
    payload=STATUS_MAGIC+f'{request.nonce}\t{state}\t{done}\t{total}\n'.encode('ascii')
    tmp=posixpath.join(base,'.link-status-'+uuid.uuid4().hex+'.part')
    created=False
    try:
        with client.open(tmp,'wxb') as f:
            created=True
            f.write(payload)
        if not same_request(client,request):raise ValueError('Request changed or was cancelled')
        existing=stat_or_none(client,dest)
        if existing is not None and not stat.S_ISREG(existing.st_mode):
            raise ValueError('Unsafe existing mailbox status')
        if existing is None:
            client.rename(tmp,dest)
        else:
            # This is an AnberHub-owned status record, never a game file. Require atomic replacement.
            if not hasattr(client,'posix_rename'):raise ValueError('Device lacks atomic mailbox status replacement')
            client.posix_rename(tmp,dest)
        created=False
    finally:
        if created:
            try:client.remove(tmp)
            except OSError:pass

def read_status(client,request):
    """Return (state, done, total) only for the current valid request."""
    if not same_request(client,request):return None
    raw=bounded_read(client,posixpath.join(request.base,STATUS))
    if raw is None:return None
    if not raw.startswith(STATUS_MAGIC) or not raw.endswith(b'\n'):raise ValueError('Invalid Link status record')
    try:
        nonce,state,done,total=raw[len(STATUS_MAGIC):-1].decode('ascii').split('\t')
        if nonce!=request.nonce:return None
        if not re.fullmatch(r'[0-9]{1,19}',done) or not re.fullmatch(r'[0-9]{1,19}',total):raise ValueError
        done,total=int(done),int(total)
    except (UnicodeError,ValueError) as e:raise ValueError('Invalid Link status fields') from e
    if state not in STATES or not 0<=done<=total<=MAX_BYTES or (state=='complete' and done!=total):
        raise ValueError('Invalid Link status values')
    return state,done,total
