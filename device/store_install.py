"""On-device acquisition for the owner's Steam library and local original assets.
No account passwords, persistent sessions, store tokens, game files, or QR codes in logs.
Only audited recipes may select files and destinations; the existing port must be installed.
"""
import os, re, shutil, signal, stat, subprocess, sys, tempfile, time, http.client, ssl, json
import urllib.request, urllib.parse, zipfile, struct
from pathlib import Path
try:
    import link_core as core
except ModuleNotFoundError:
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'link'))
    import link_core as core
from recipes import RECIPES
import providers, source_bridge, archive_reader

STEAM_URL='https://github.com/SteamRE/DepotDownloader/releases/download/DepotDownloader_3.4.0/DepotDownloader-linux-arm64.zip'
STEAM_ARCHIVE_SIZE=32026406
STEAM_ARCHIVE_SHA='d9fb612ccebc1db8eeea3b4045d2221ec70431381393ce908fb72f01d4f9c812'
STEAM_BINARY_SIZE=86069651
STEAM_BINARY_SHA='07190213d6eb59799a59fb2cc763f52f51a59bfe8ad0f72c36044fff0fce9a09'

class Status:
    def __init__(self, path):self.path=Path(path)
    def write(self,kind,detail='',rows=()):
        if self.path.is_symlink():raise ValueError('Unsafe status path')
        detail=re.sub(r'[^A-Za-z0-9 .%_/-]',' ',detail)[:85]
        if rows and (not 21<=len(rows)<=97 or any(len(row)!=len(rows) or set(row)-{'0','1'} for row in rows)):raise ValueError('Invalid QR matrix')
        data=('ANBERHUB-STORE\t1\n'+kind+'\t'+detail+'\n'+''.join(x+'\n' for x in rows)).encode('ascii')
        fd,tmp=tempfile.mkstemp(prefix='.store-status-',dir=self.path.parent)
        try:
            with os.fdopen(fd,'wb') as f:f.write(data)
            os.replace(tmp,self.path)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)

def sha(path):
    with Path(path).open('rb') as f:return core.digest(f)

def plain_dir(path,create=False):
    path=Path(path)
    if create and not path.exists():path.mkdir()
    if not path.is_dir() or not core.plain(path):raise ValueError('Unsafe or missing directory')
    return path

def child_dir(root,name,create=False):
    core.safe_component(name)
    matches=[p for p in root.iterdir() if p.name.casefold()==name.casefold()]
    if len(matches)>1:raise ValueError('Ambiguous directory')
    return plain_dir(matches[0] if matches else root/name,create)

def destination(ports,recipe,create=False):
    d=child_dir(plain_dir(ports),recipe.port_dir)
    for comp in recipe.destination_suffix:d=child_dir(d,comp,create)
    return d

def target_file(dest,name,create=False):
    parts=name.split('/');p=dest
    for part in parts[:-1]:
        try:p=child_dir(p,part,create)
        except FileNotFoundError:return None
        except ValueError:
            if not create and not (p/part).exists():return None
            raise
    leaf=parts[-1];core.safe_component(leaf)
    matches=[x for x in p.iterdir() if x.name.casefold()==leaf.casefold()]
    if len(matches)>1:raise ValueError('Case-colliding destination')
    q=matches[0] if matches else p/leaf
    if q.exists() or q.is_symlink():
        if not core.plain(q) or not q.is_file():raise ValueError('Unsafe existing target')
    return q

def install_assets(src,ports,recipe,status):
    # First verify the complete source layout and all files. No output is touched yet.
    status.write('checking','Checking original game files')
    items=core.prepare(src,recipe=recipe)
    dest=destination(ports,recipe,create=True)
    pending=[];total=sum(x.size for x in items)
    for item in items:
        q=target_file(dest,item.name)
        if q is not None and q.exists():
            if q.stat().st_size!=item.size or sha(q)!=item.sha256:raise ValueError('Existing file differs. Kept untouched.')
        else:pending.append(item)
    need=sum(x.size for x in pending)
    if shutil.disk_usage(dest).free < need+max((x.size for x in pending),default=0)+8*1024*1024:raise ValueError('Not enough space on SD card')
    done=total-need;status.write('installing',f'Installing files {done*100//max(1,total)}%')
    # Stage and read back each file; publish without replacing a pre-existing file.
    for item in pending:
        q=target_file(dest,item.name,True)
        fd,tmp=tempfile.mkstemp(prefix='.anberhub-data-',dir=q.parent)
        try:
            with os.fdopen(fd,'wb') as out,item.source.open('rb') as inp:
                shutil.copyfileobj(inp,out,1024*1024);out.flush();os.fsync(out.fileno())
            if Path(tmp).stat().st_size!=item.size or sha(tmp)!=item.sha256:raise ValueError('Copy verification failed')
            # Hard links may be unsupported on FAT/exFAT. O_EXCL always refuses overwrite.
            try:os.link(tmp,q)
            except OSError:
                fd2=os.open(q,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o644)
                own=os.fstat(fd2)
                try:
                    with os.fdopen(fd2,'wb') as out,open(tmp,'rb') as inp:
                        shutil.copyfileobj(inp,out,1024*1024);out.flush();os.fsync(out.fileno())
                    if q.stat().st_size!=item.size or sha(q)!=item.sha256:raise ValueError('Final copy verification failed')
                except BaseException:
                    try:
                        now=q.lstat()
                        if (now.st_dev,now.st_ino)==(own.st_dev,own.st_ino):q.unlink()
                    except OSError:pass
                    raise
            done+=item.size;status.write('installing',f'Installing files {done*100//max(1,total)}%')
        finally:
            try:os.unlink(tmp)
            except FileNotFoundError:pass
    status.write('complete','Game files verified. Find the port in Ports.')

def ensure_steam(app,status):
    tools=child_dir(app,'store-backends',True);target=tools/'steam';exe=target/'DepotDownloader'
    if target.exists():
        plain_dir(target)
        if not exe.is_file() or not core.plain(exe) or exe.stat().st_size!=STEAM_BINARY_SIZE or sha(exe)!=STEAM_BINARY_SHA:raise ValueError('Steam helper integrity check failed')
        return exe
    if shutil.disk_usage(tools).free<160*1024*1024:raise ValueError('Need 160 MB to install Steam helper')
    status.write('backend','Downloading Steam ARM64 helper')
    with tempfile.TemporaryDirectory(prefix='.steam-stage-',dir=tools) as td:
        stage=Path(td);archive=stage/'client.zip';request=urllib.request.Request(STEAM_URL,headers={'User-Agent':'AnberHub'})
        with urllib.request.urlopen(request,timeout=45) as src,archive.open('xb') as dst:
            count=0
            while True:
                b=src.read(1024*1024)
                if not b:break
                count+=len(b)
                if count>STEAM_ARCHIVE_SIZE:raise ValueError('Helper archive too large')
                dst.write(b);status.write('backend',f'Steam helper {count*100//STEAM_ARCHIVE_SIZE}%')
        if archive.stat().st_size!=STEAM_ARCHIVE_SIZE or sha(archive)!=STEAM_ARCHIVE_SHA:raise ValueError('Helper archive integrity check failed')
        built=stage/'steam';built.mkdir()
        with zipfile.ZipFile(archive) as z:
            if sorted(z.namelist())!=['DepotDownloader','LICENSE']:raise ValueError('Unexpected helper archive')
            for name in ('DepotDownloader','LICENSE'):
                with z.open(name) as src,(built/name).open('xb') as dst:shutil.copyfileobj(src,dst)
        b=built/'DepotDownloader'
        if b.stat().st_size!=STEAM_BINARY_SIZE or sha(b)!=STEAM_BINARY_SHA:raise ValueError('Helper binary integrity check failed')
        b.chmod(0o755);os.rename(built,target)
    return exe

def filelist(recipe):
    patterns=[]
    for name in recipe.required_files:patterns.append('regex:(?i)^'+re.escape(name)+'$')
    for folder in recipe.required_dirs:patterns.append('regex:(?i)^'+re.escape(folder)+r'[/\\].+$')
    for p in recipe.file_patterns:patterns.append('regex:(?i)^'+re.escape(p).replace(r'\*','.*').replace(r'\?','.')+'$')
    return '\n'.join(patterns)+'\n'

class QrCollector:
    def __init__(self):self.rows=[];self.n=0;self.active=False
    def feed(self,line):
        s=re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', line).rstrip('\r\n')
        if s=='Use the Steam Mobile App to sign in with this QR code:':
            self.rows=[];self.n=0;self.active=True;return None
        if not self.active:return None
        if not s:return None
        if len(s)%2 or set(s)-{' ','█'}:
            self.active=False;self.rows=[];return None
        n=len(s)//2
        if not 21<=n<=97 or (self.n and self.n!=n):self.active=False;return None
        self.n=n;row=''
        for i in range(0,len(s),2):
            t=s[i:i+2]
            if t not in ('  ','██'):self.active=False;return None
            row+='1' if t=='██' else '0'
        self.rows.append(row)
        if len(self.rows)==n:
            self.active=False
            if self.rows[0]!='0'*n or self.rows[-1]!='0'*n:return None
            return tuple(self.rows)
        return None

def steam_download(app,ports,recipe,status):
    if not recipe.appid:raise ValueError('Steam recipe not available')
    # Do not download until the official port has been installed.
    destination(ports,recipe,True)
    exe=ensure_steam(app,status)
    cache=child_dir(child_dir(app,'store-cache',True),recipe.port_dir,True)
    env=dict(os.environ,DOTNET_SYSTEM_GLOBALIZATION_INVARIANT='1',TERM='dumb',NO_COLOR='1')
    env['LD_LIBRARY_PATH']='/opt/python/lib'+(':'+env['LD_LIBRARY_PATH'] if env.get('LD_LIBRARY_PATH') else '')
    with tempfile.TemporaryDirectory(prefix='anberhub-steam-auth-') as td:
        session=Path(td);env.update(HOME=str(session),XDG_CONFIG_HOME=str(session),XDG_DATA_HOME=str(session),XDG_CACHE_HOME=str(session))
        # Never pass a password or request remembered credentials. Account authorization stays with Steam Guard.
        try:probe=subprocess.run([str(exe),'--version'],cwd=session,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=20)
        except (OSError,subprocess.TimeoutExpired):raise ValueError('Steam ARM64 client cannot run on this firmware')
        if probe.returncode!=0:raise ValueError('Steam ARM64 client needs compatible system TLS libraries')
        listing=session/'files.txt';listing.write_text(filelist(recipe),encoding='utf-8')
        cmd=[str(exe),'-app',recipe.appid,'-qr','-os','windows','-dir',str(cache),'-filelist',str(listing),'-max-downloads','2']
        status.write('auth','Open Steam mobile and scan QR')
        with subprocess.Popen(cmd,cwd=session,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,errors='replace',bufsize=1) as proc:
            parser=QrCollector()
            try:
                for line in proc.stdout:
                    rows=parser.feed(line)
                    if rows:status.write('qr','Scan with Steam Guard',rows);continue
                    if parser.active:continue
                    if 'Logged on' in line or 'Success!' in line:status.write('downloading','Steam authorized. Downloading your files')
                    m=re.search(r'(?<!\d)([0-9]{1,3}(?:\.[0-9]+)?)%',line)
                    if m:status.write('downloading',f'Downloading game files {m[1]}%')
                if proc.wait()!=0:raise ValueError('Steam download failed or account lacks access')
            except BaseException:
                if proc.poll() is None:proc.terminate()
                try:proc.wait(timeout=5)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()
                raise
    install_assets(cache,ports,recipe,status)

MAX_CUSTOM_ARCHIVE=8*1024**3

def custom_url(url):
    if len(url)>512 or not re.fullmatch(r'https://[A-Za-z0-9.\-_:]+/[A-Za-z0-9._~:/%+\-]+',url):raise ValueError('Enter a direct HTTPS ZIP address without credentials')
    try:
        parsed=urllib.parse.urlsplit(url);port=parsed.port
    except ValueError:raise ValueError('Invalid HTTPS address')
    if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:raise ValueError('Invalid HTTPS address')
    if port not in (None,443):raise ValueError('HTTPS port 443 required')
    return url

class HttpsRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        try:parsed=urllib.parse.urlsplit(newurl);port=parsed.port
        except ValueError:raise ValueError('Invalid HTTPS address')
        if parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.password:raise ValueError('Insecure redirect refused')
        if port not in (None,443):raise ValueError('HTTPS port 443 required')
        return super().redirect_request(req,fp,code,msg,headers,newurl)

MAX_ZIP_DIRECTORY=16*1024*1024

def preflight_zip(archive):
    # Read the standard EOCD and fixed-size ZIP64 records ourselves: the public
    # ZipFile constructor allocates the central directory before infolist(),
    # and private zipfile APIs are not stable across firmware versions.
    invalid='Invalid ZIP central directory'
    excess='ZIP central directory exceeds limits'
    with archive.open('rb') as f:
        f.seek(0,os.SEEK_END);size=f.tell()
        tail_size=min(size,22+65535);f.seek(size-tail_size)
        tail=f.read(tail_size);pos=tail.rfind(b'PK\x05\x06')
        if pos<0 or len(tail)-pos<22:raise ValueError(invalid)
        _,disk,cd_disk,on_disk,count,cd_size,cd_offset,comment=struct.unpack_from('<4s4H2LH',tail,pos)
        if pos+22+comment!=len(tail):raise ValueError(invalid)
        eocd=size-tail_size+pos;end=eocd
        locator=b''
        if eocd>=20:f.seek(eocd-20);locator=f.read(20)
        if locator.startswith(b'PK\x06\x07'):
            _,disk64,record_offset,disks=struct.unpack('<4sLQL',locator)
            # Extensible ZIP64 records or multi-volume archives are refused,
            # never passed to ZipFile without preflight.
            if disk64 or disks!=1 or eocd<76:raise ValueError(invalid)
            end=eocd-76;f.seek(end);record=f.read(56)
            if len(record)!=56:raise ValueError(invalid)
            signature,length,_,_,disk,cd_disk,on_disk,count,cd_size,cd_offset=struct.unpack('<4sQ2H2L4Q',record)
            if signature!=b'PK\x06\x06' or length!=44:raise ValueError(invalid)
            if record_offset!=cd_offset+cd_size:raise ValueError(invalid)
        if disk or cd_disk or on_disk!=count:raise ValueError(invalid)
        if count>core.MAX_FILES or cd_size>MAX_ZIP_DIRECTORY:raise ValueError(excess)
        if cd_offset>end-cd_size:raise ValueError(invalid)
        # Verify the actual member count and lengths before ZipFile constructs
        # individual ZipInfo objects; a forged EOCD cannot hide extra members.
        f.seek(end-cd_size);remaining=cd_size;seen=0
        while remaining:
            if remaining<46:raise ValueError(invalid)
            header=f.read(46)
            if len(header)!=46 or header[:4]!=b'PK\x01\x02':raise ValueError(invalid)
            variable=sum(struct.unpack_from('<3H',header,28))
            if variable>remaining-46:raise ValueError(invalid)
            f.seek(variable,os.SEEK_CUR);remaining-=46+variable;seen+=1
            if seen>core.MAX_FILES:raise ValueError(excess)
            if seen>count:raise ValueError(invalid)
        if seen!=count:raise ValueError(invalid)
    return count,cd_size

def extract_custom(archive,out):
    preflight_zip(archive)
    with zipfile.ZipFile(archive) as z:
        entries=z.infolist();seen=set();total=0
        if len(entries)>core.MAX_FILES:raise ValueError('Too many ZIP members')
        for entry in entries:
            name=entry.filename;filename=name.rstrip('/');parts=filename.split('/')
            if not filename or len(parts)>24 or any(not part for part in parts):raise ValueError('Unsafe ZIP path')
            for part in parts:core.safe_component(part)
            if filename.casefold() in seen:raise ValueError('Duplicate ZIP member')
            seen.add(filename.casefold());mode=stat.S_IFMT(entry.external_attr>>16)
            if mode not in (0,stat.S_IFREG,stat.S_IFDIR) or entry.flag_bits&1:raise ValueError('Unsupported ZIP member')
            total+=entry.file_size
            if total>MAX_CUSTOM_ARCHIVE:raise ValueError('ZIP expands beyond supported size')
        if shutil.disk_usage(out).free<total+8*1024*1024:raise ValueError('Not enough space to unpack ZIP')
        for entry in entries:
            q=out.joinpath(*entry.filename.rstrip('/').split('/'))
            if entry.is_dir():q.mkdir(parents=True,exist_ok=True);continue
            q.parent.mkdir(parents=True,exist_ok=True)
            with z.open(entry) as src,q.open('xb') as dst:shutil.copyfileobj(src,dst,1024*1024)
    return out

def custom_download(app,ports,recipe,status,url):
    url=custom_url(url);destination(ports,recipe,True)
    cache=child_dir(app,'custom-cache',True)
    with tempfile.TemporaryDirectory(prefix='.source-',dir=cache) as td:
        folder=Path(td);archive=folder/'source.zip';out=folder/'files';out.mkdir()
        status.write('downloading','Downloading your archive')
        opener=urllib.request.build_opener(HttpsRedirect())
        with opener.open(urllib.request.Request(url,headers={'User-Agent':'AnberHub'}),timeout=30) as src:
            try:parsed=urllib.parse.urlsplit(src.geturl());port=parsed.port
            except ValueError:raise ValueError('Invalid HTTPS address')
            if parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.password:raise ValueError('Insecure response refused')
            if port not in (None,443):raise ValueError('HTTPS port 443 required')
            stream_source(src,archive,status)
        with archive.open('rb') as f:magic=f.read(8)
        if not magic.startswith(b'PK'):raise ValueError('Downloaded file is not ZIP')
        status.write('checking','Checking and unpacking ZIP');extract_custom(archive,out)
        candidates=[out]+[p for p in out.iterdir() if p.is_dir()]
        valid=[p for p in candidates if core.valid_source(p,recipe)]
        if len(valid)!=1:raise ValueError('Archive does not contain one matching game layout')
        install_assets(valid[0],ports,recipe,status)

def stream_source(response,archive,status):
    # All callers stage in private temporary directories. Do not pass a
    # partial HTTP response to the installer, even for an uncompressed ROM.
    header=response.getheader if hasattr(response,'getheader') else response.headers.get
    length=header('Content-Length')
    if (getattr(response,'status',200)!=200 or header('Content-Range') is not None
            or (length is not None and not re.fullmatch(r'[0-9]{1,20}',length.strip()))):
        raise ValueError('Invalid HTTP response from source')
    size=int(length) if length is not None else None
    limit=min(MAX_CUSTOM_ARCHIVE,max(0,shutil.disk_usage(archive.parent).free-16*1024*1024))
    if size is not None and size>limit:raise ValueError('Archive is too large for SD card')
    done=0;last=0;deadline=time.monotonic()+7200
    read=getattr(response,'read1',response.read)
    with archive.open('xb') as dst:
        while True:
            if time.monotonic()>deadline:raise ValueError('Download time limit exceeded')
            chunk=read(1024*1024)
            if time.monotonic()>deadline:raise ValueError('Download time limit exceeded')
            if not chunk:break
            done+=len(chunk)
            if size is not None and done>size:raise ValueError('Incomplete download')
            if done>limit:raise ValueError('Archive is too large for SD card')
            dst.write(chunk)
            if done-last>=1024*1024:
                status.write('downloading',f'Downloading archive {done*100//size}%' if size else f'Downloaded {done//1024**2} MB');last=done
    if not done or (size is not None and done!=size):raise ValueError('Incomplete download')


def provider_download(app,ports,recipe,status,spec):
    match=re.fullmatch(r'parser:([a-z0-9][a-z0-9_-]{0,39})\|(.{1,512})',spec)
    if not match:raise ValueError('Invalid saved parser source')
    cfgid,gameurl=match.groups()
    if not (app/'sources.json').exists():raise ValueError('Import sources.json first')
    configs=providers.load_configs(app/'sources.json')
    if cfgid not in configs:raise ValueError('Source ID not present in sources.json')
    config=configs[cfgid]
    destination(ports,recipe,True)
    def install(req):
        if req['targetDir']!=recipe.port_dir:raise ValueError('Unknown install target')
        slug=re.sub(r'[^a-z0-9]+','-',recipe.title.lower()).strip('-')
        url=providers.game_url(config,req['gameUrl'],game=slug)
        client=providers.Client(config);resolved=providers.resolve(config,url,client,lambda detail:status.write('checking',detail))
        cache=child_dir(app,'custom-cache',True)
        with tempfile.TemporaryDirectory(prefix='.parser-',dir=cache) as td:
            folder=Path(td);archive=folder/'source.archive';out=folder/'files';out.mkdir();status.write('downloading','Downloading your archive')
            with client.get(resolved) as (final,response):stream_source(response,archive,status)
            status.write('checking','Validating and unpacking archive')
            with archive.open('rb') as f:magic=f.read(8)
            if magic.startswith(b'PK'):extract_custom(archive,out)
            elif magic.startswith((b'7z\xbc\xaf\x27\x1c',b'Rar!\x1a\x07')):archive_reader.unpack_bounded(archive,out,safe_component=core.safe_component,max_files=core.MAX_FILES,max_bytes=MAX_CUSTOM_ARCHIVE)
            else:raise ValueError('Downloaded file is not ZIP, 7z or RAR')
            valid=[p for p in [out]+[p for p in out.iterdir() if p.is_dir()] if core.valid_source(p,recipe)]
            if len(valid)!=1:raise ValueError('Archive does not contain one matching game layout')
            install_assets(valid[0],ports,recipe,status)
    # Bind only localhost, an ephemeral port and a one-time token. Never trust targetDir from a web page.
    source_bridge.run({'sourceConfig':cfgid,'gameUrl':gameurl,'targetDir':recipe.port_dir},install)

def import_source_config(app,status,source):
    status.write('checking','Importing source configuration')
    if source=='local':
        if not (app/'sources.import.json').exists():raise ValueError('Missing sources.import.json beside catalog')
        new=providers.load_configs(app/'sources.import.json')
    else:
        url=providers.parts(source);cfg=providers.validate({'id':'import','name':'Import config','license_note':'User provided configuration','base_url':f'https://{url.hostname}','max_hops':3})
        with providers.Client(cfg).get(source) as (_,r):new=providers.parse_configs(r.read(providers.MAX_CONFIG+1))
        if any('Cookie' in c['headers'] for c in new.values()):raise ValueError('Remote config must not include Cookie')
    target=app/'sources.json'
    old=providers.load_configs(target) if target.exists() or target.is_symlink() else {}
    for key,c in new.items():
        if key in old and old[key]!=c:raise ValueError('Source ID already exists with different settings')
        old[key]=c
    if len(old)>providers.MAX_CONFIGS:raise ValueError('Too many providers')
    data=json.dumps({'sources':list(old.values())},ensure_ascii=False,indent=2).encode('utf-8')
    if len(data)>providers.MAX_CONFIG:raise ValueError('Source configuration too large')
    fd,tmp=tempfile.mkstemp(prefix='.providers-',dir=app)
    try:
        with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(tmp,target)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
    status.write('complete',f'Imported {len(new)} source configs. Open My sources.')

SAFE_ERROR_REASONS=frozenset({
    'Emulator not found',
    'Emulator core not found',
    'Emulator failed to start',
    'Emulator exited with an error',
    'Invalid launch configuration',
    'ROM file not found',
    'Invalid systems registry',
    'Ambiguous ROM folder',
    'ROM copy verification failed',
    'Unsafe ROM descriptor',
    'Enter source URL without query parameters',
    'Source returned HTML instead of a ROM file',
    'Unknown system',
    'ROM file too large for system',
    'Unsupported ROM extension',
    'No matching ROM files in archive',
    'ROM folder not found',
    'Invalid system',
    'Invalid ROM filename',
    'Invalid ROM list',
    'Too many ROM files in archive',
    'ROM source does not match system',
    'ROM file already exists',
    'Unsafe ROM folder',
    'Unsafe ROM file',
    'Too many ROM files',
    'AJAX step failed',
    'AJAX response too large',
    'AJAX JSON parse failed',
    'AJAX delay exceeds limit',
    'Invalid ajax step',
    'Archive worker unavailable',
    '7z or RAR decompression timed out',
    '7z or RAR requires libarchive on this firmware',
    '7z or RAR unavailable, unsafe or exceeds memory limit',
    '7z/RAR decompression timed out',
    '7z/RAR requires libarchive on this firmware',
    '7z/RAR unavailable, unsafe or exceeds memory limit',
    'Ambiguous directory',
    'Ambiguous or excessive source directories',
    'Archive decompression failed',
    'Archive does not contain one matching game layout',
    'Archive expands beyond available space',
    'Archive is too large for SD card',
    'Cannot allocate archive reader',
    'Cannot connect to source',
    'Case-colliding destination',
    'Case-colliding paths',
    'Copy verification failed',
    'Download time limit exceeded',
    'Downloaded file is not ZIP',
    'Downloaded file is not ZIP, 7z or RAR',
    'Duplicate ZIP member',
    'Duplicate or excessive archive members',
    'Duplicate source ID',
    'Enter a direct HTTPS ZIP address without credentials',
    'Existing file differs. Kept untouched.',
    'Expected HTML or archive URL',
    'Final copy verification failed',
    'HTTPS port 443 required',
    'HTTPS port 443 required; no credentials or fragments',
    'Helper archive integrity check failed',
    'Helper archive too large',
    'Helper binary integrity check failed',
    'Import sources.json first',
    'Incomplete archive member',
    'Incomplete download',
    'Insecure redirect refused',
    'Insecure response refused',
    'Invalid HTTPS URL',
    'Invalid HTTPS address',
    'Invalid QR matrix',
    'Invalid URL template',
    'Invalid ZIP central directory',
    'Invalid allowed_hosts',
    'Invalid archive path',
    'Invalid game URL template',
    'Invalid headers',
    'Invalid license rule',
    'Invalid platform map',
    'Invalid catalog',
    'Catalog fetch failed',
    'Catalog request time limit exceeded',
    'Source DNS resolution failed',
    'Cannot connect to source',
    'Source TLS certificate verification failed',
    'Source TLS connection failed',
    'Invalid HTTP response from source',
    'Catalog response too large',
    'Invalid catalog selection',
    'Catalog changed; Start Refresh',
    'Catalog item requires authorized download',
    'Invalid catalog: no known systems in platform_map',
    'Conflicting catalog platform aliases',
    'Invalid recipe pattern',
    'Invalid regex pattern',
    'Invalid regex patterns',
    'Invalid saved parser source',
    'Invalid selector',
    'Invalid selectors',
    'Invalid source ID',
    'Invalid source hostname',
    'Invalid sources.json',
    'Invalid sources.json size',
    'Invalid timeout or hop limit',
    'Linked data file refused',
    'Linked or non-file source refused',
    'Linked source directory refused',
    'Local source bridge refused request',
    'Missing sources.import.json beside catalog',
    'Multiple matching links; refine source selector',
    'Name and license note required',
    'Need 160 MB to install Steam helper',
    'No matching archive or download page',
    'No original game files found',
    'Non-regular input file refused',
    'Not enough space on SD card',
    'Not enough space to unpack ZIP',
    'Private or local source address refused',
    'Redirect disabled or missing location',
    'Referer host not allowlisted',
    'Referer must belong to an allowed host',
    'Referer must belong to base host',
    'Regex must use at most one capture group',
    'Regex time limit exceeded',
    'Remote config must not include Cookie',
    'Required license marker not found',
    'Source ID already exists with different settings',
    'Source ID not present in sources.json',
    'Source configuration must be an object',
    'Source configuration too large',
    'Source connection timed out',
    'Source hop limit exceeded',
    'Source link loop',
    'Source needs a game page URL',
    'Source page too large',
    'Steam ARM64 client cannot run on this firmware',
    'Steam ARM64 client needs compatible system TLS libraries',
    'Steam download failed or account lacks access',
    'Steam helper integrity check failed',
    'Steam recipe not available',
    'Too many HTML nodes',
    'Too many ZIP members',
    'Too many files',
    'Too many providers',
    'URL host not allowlisted',
    'Unexpected archive member length',
    'Unexpected helper archive',
    'Unknown install target',
    'Unknown or untrusted game recipe',
    'Unknown source configuration field',
    'Unknown template field',
    'Unsafe ZIP path',
    'Unsafe archive member',
    'Unsafe archive path',
    'Unsafe existing target',
    'Unsafe file name',
    'Unsafe or missing directory',
    'Unsafe source directory',
    'Unsafe source file',
    'Unsafe status path',
    'Unsupported CSS selector',
    'Unsupported HTTP encoding',
    'Unsupported ZIP member',
    'Unsupported or damaged 7z or RAR archive',
    'Unsupported or damaged 7z/RAR archive',
    'Unsupported platform',
    'Unsupported store',
    'ZIP central directory exceeds limits',
    'ZIP expands beyond supported size',
    'sources.json must contain a sources list',
})

def safe_error_reason(exc):
    if isinstance(exc,urllib.error.URLError):exc=exc.reason
    if isinstance(exc,(ConnectionResetError,http.client.IncompleteRead,http.client.RemoteDisconnected)):
        return 'Download interrupted. Please retry'
    if isinstance(exc,TimeoutError):return 'Source connection timed out'
    if isinstance(exc, (ssl.SSLError, http.client.HTTPException)):return providers.catalog_error_reason(exc)
    # Never surface arbitrary exception strings: archive paths, links, cookies,
    # account names and parser input may otherwise appear in the status file.
    if isinstance(exc,ValueError):
        reason=str(exc)
        if reason in SAFE_ERROR_REASONS or re.fullmatch(r'HTTP [1-5][0-9]{2} from source',reason):
            return reason
    return 'Cannot complete. Check port folder and files'

def main(argv):
    if len(argv)==4 and argv[0] in ('catalog','catalog-refresh','catalog-load-more','catalog-get'):
        provider,app,rid,value=argv
        argv=[provider,app,app,rid,value]
    if len(argv) not in (4,5):return 2
    provider,app,ports,rid=argv[:4];
    rom_actions=('rom','rom-list','rom-list-refresh','rom-config','rom-delete','rom-launch','catalog','catalog-refresh','catalog-load-more','catalog-get')
    if (provider in ('custom','parser','config','rom','rom-config','rom-delete','rom-launch','catalog','catalog-refresh','catalog-load-more','catalog-get'))!=(len(argv)==5):return 2
    # ROM operations do not require a Ports directory to exist.
    app=Path(app).absolute() if provider in rom_actions else Path(app).resolve()
    ports=Path(ports).resolve();status=Status(app/'.store-status')
    def stop(*_):raise InterruptedError()
    signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
    try:
        plain_dir(app)
        if provider in rom_actions:
            import rom_sources
            rom_sources.dispatch(provider,app,rid,status,argv[4] if len(argv)==5 else None,
                                 stream=stream_source,import_config=import_source_config)
            return 0
        plain_dir(ports);recipe=RECIPES[rid]
        if provider=='steam':steam_download(app,ports,recipe,status)
        elif provider=='custom':custom_download(app,ports,recipe,status,argv[4])
        elif provider=='parser':provider_download(app,ports,recipe,status,argv[4])
        elif provider=='config':import_source_config(app,status,argv[4])
        elif provider=='local':
            inbox=child_dir(child_dir(app,'import',True),recipe.port_dir,True)
            status.write('checking','Reading local original game files')
            if not any(inbox.iterdir()):status.write('error','Place original files in anberhub/import/'+recipe.port_dir);return 1
            install_assets(inbox,ports,recipe,status)
        else:raise ValueError('Unsupported store')
        return 0
    except InterruptedError:status.write('cancelled','Cancelled. Existing game files kept');return 130
    except (OSError,ValueError,TypeError,AttributeError,KeyError,RuntimeError,zipfile.BadZipFile,urllib.error.URLError,http.client.HTTPException,ssl.SSLError) as exc:
        # Exceptions can include real paths/account names; show only a fixed safe reason.
        reason=safe_error_reason(exc)
        if provider in rom_actions and reason=='Cannot complete. Check port folder and files':
            reason='Cannot complete. Check ROM folder and files'
        status.write('error',reason);return 1

if __name__=='__main__':raise SystemExit(main(sys.argv[1:]))
