"""Read-only exact-package PortMaster update detection for the connected KNULLI.

No release payload downloads, no game/save reads, no firmware/device mutation.
Checksum equality is definitive for the installed package revision. A differing
checksum is only a confirmed newer release when prior official provenance is
known for that same package and edition. Unverified mismatches are not updates.
"""
from dataclasses import dataclass,asdict
from datetime import datetime,timezone
import hashlib,json,re
from pathlib import Path
from urllib.request import Request,build_opener,HTTPRedirectHandler
from link import transport
from link_v2.usb_installs import USB,PORTS,ROOT
from link_v2.installed_metadata import marker,is_owned,read_adb,MAX_MANIFEST

OFFICIAL='https://raw.githubusercontent.com/PortsMaster/PortMaster-Info/main/ports.json'
MAX_CATALOG=64*1024**2
_PACKAGE=re.compile(r'[A-Za-z0-9._+-]{1,120}\.zip\Z')
_MD5=re.compile(r'[0-9a-fA-F]{32}\Z')
_RELEASE=re.compile(r'\d{4}-\d{2}-\d{2}_\d{4}\Z')
_URL=re.compile(r'https://github\.com/PortsMaster/PortMaster-(?:New|Releases)/releases/download/([^/]+)/([^/]+)\Z')
_CANCEL=lambda:False
_PROGRESS=lambda *a:None

@dataclass(frozen=True)
class UpdateCheck:
    record_id:str
    title:str
    package:str
    state:str
    reason:str
    installed_md5:str=''
    latest_md5:str=''
    latest_release:str=''
    update_available:bool=False
    install_eligible:bool=False
    latest_entry:dict|None=None

    def as_row(self):
        """UI role names; never offer a destructive update merely from a mismatch."""
        return {'id':self.record_id,'updateState':self.state,'updateReason':self.reason,
                'updateAvailable':self.update_available,'updateInstallEligible':self.install_eligible,
                'installedChecksum':self.installed_md5,'latestChecksum':self.latest_md5,
                'latestRelease':self.latest_release,'updateEntry':self.latest_entry}

class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):raise ValueError('Unexpected official catalog redirect')


def fetch_official_catalog(cancel=_CANCEL):
    transport._check(cancel)
    request=Request(OFFICIAL,headers={'User-Agent':'AnberHub-Link/2','Accept-Encoding':'identity','Cache-Control':'no-cache'})
    with build_opener(_NoRedirect()).open(request,timeout=20) as r:
        raw=bytearray()
        while True:
            transport._check(cancel);block=r.read(1024*1024)
            if not block:break
            raw.extend(block)
            if len(raw)>MAX_CATALOG:raise ValueError('Official catalog too large')
    return parse_official_catalog(raw)


def _release(value):
    if not isinstance(value,str) or not _RELEASE.fullmatch(value):return None
    try:return datetime.strptime(value,'%Y-%m-%d_%H%M').replace(tzinfo=timezone.utc)
    except ValueError:return None


def _identity(name,url,digest):
    if not isinstance(name,str) or not _PACKAGE.fullmatch(name) or not isinstance(digest,str) or not _MD5.fullmatch(digest) or not isinstance(url,str):return None
    m=_URL.fullmatch(url)
    if not m or m[2]!=name or not _release(m[1]):return None
    return digest.lower(),m[1]


def _items(items):
    if not isinstance(items,list) or len(items)!=2 or not all(isinstance(x,str) and x for x in items):return None
    out=frozenset(x.rstrip('/') for x in items)
    if len(out)!=2 or any('/' in x or '\\' in x or x in ('.','..') for x in out):return None
    return out


def parse_official_catalog(raw):
    if len(raw)>MAX_CATALOG:raise ValueError('Official catalog too large')
    data=json.loads(raw);rows=data.get('ports') if isinstance(data,dict) else None
    if not isinstance(rows,dict) or not rows or len(rows)>50000:raise ValueError('Unexpected official catalog')
    result={}
    for key,row in rows.items():
        if not isinstance(row,dict):continue
        name=row.get('name',key); source=row.get('source');attr=row.get('attr')
        if not isinstance(source,dict) or not isinstance(attr,dict) or key!=name:continue
        ident=_identity(name,source.get('url'),source.get('md5'))
        if not ident or source.get('release_id')!=ident[1] or type(source.get('size')) is not int or not 0<source['size']<=4*1024**3:continue
        if name.casefold() in result:raise ValueError('Ambiguous official package names')
        items=_items(row.get('items')); title=attr.get('title')
        if not items or not isinstance(title,str) or not title:continue
        compatible='rg40xx-h:ALL' in (attr.get('avail') or []) or 'rg40xx-h:knulli' in (attr.get('avail') or [])
        entry={'id':'pm:'+name.casefold(),'source':'PortMaster','title':title,'kind':'Ready to run' if attr.get('rtr') is True else 'Game files required',
               'status':'Available','compatible':'RG40XX H / muOS' if compatible else 'Not verified','size':source['size'],'checksum':ident[0],
               'package':name,'url':source['url'],'info':'https://portmaster.games/port/?name='+name[:-4].casefold()}
        result[name.casefold()]={'name':name,'md5':ident[0],'release':ident[1],'items':items,'entry':entry,'compatible':compatible}
    if not result:raise ValueError('No verified official packages')
    return result


def _historical(root):
    try:rows=json.loads((Path(root)/'docs/catalog.json').read_text(encoding='utf-8'))['entries']
    except (OSError,ValueError,TypeError,KeyError):return {}
    result={}
    for row in rows:
        if not isinstance(row,dict) or row.get('source')!='PortMaster':continue
        name=row.get('package'); ident=_identity(name,row.get('url'),row.get('checksum'))
        if ident and row.get('id')=='pm:'+name.casefold():
            result.setdefault((name.casefold(),ident[0]),set()).add(ident[1])
    return result


def _check(record_id,title,package,launcher,meta,latest,history):
    def result(state,reason,old='',new='',release='',available=False,entry=None):
        return UpdateCheck(record_id,title,package,state,reason,old,new,release,available,False,entry)
    folder=package[:-4];status=meta.get('status') if isinstance(meta,dict) else None
    if (not isinstance(status,dict) or status.get('status')!='Installed' or status.get('source') not in ('PortMaster','file')
            or not isinstance(status.get('md5'),str) or not _MD5.fullmatch(status['md5'])
            or meta.get('name')!=package or _items(meta.get('items'))!={launcher,folder}
            or meta.get('files')!={'port.json':folder+'/port.json',launcher:launcher,folder+'/':folder+'/'}):
        return result('unknown','Installed package revision or ownership is not verified')
    old=status['md5'].lower()
    if latest is None:return result('catalog_unavailable','Current official catalog unavailable; no update inferred',old)
    current=latest.get(package.casefold())
    if not current:return result('not_listed','Exact package is absent from current official catalog',old)
    new=current['md5']; release=current['release']
    if current['name']!=package or current['items']!={launcher,folder}:
        return result('different_edition','Official package identity or owned paths differ; not treated as an update',old,new,release)
    if old==new:return result('current','Installed package checksum matches current official release',old,new,release)
    prior=history.get((package.casefold(),old),set())
    if len(prior)!=1 or _release(next(iter(prior)))>=_release(release):
        return result('different_unverified','Package checksum differs; previous official revision not proven',old,new,release)
    if not current['compatible']:
        return result('incompatible','Newer exact release exists but KNULLI compatibility is not verified',old,new,release)
    return result('update_available','Newer official package revision confirmed; update requires both verified ZIPs and an unchanged installed inventory',old,new,release,True,current['entry'])


def _record_id(path):return 'installed:'+hashlib.sha256(path.encode()).hexdigest()[:24]


def check_updates_usb(serial,records=None,cancel=_CANCEL,progress=_PROGRESS,*,root=ROOT,device_factory=USB,catalog_fetch=fetch_official_catalog):
    """Return checks for all local launcher records or the user's selected rows.

    One official metadata request, no package assets. Offline returns explicit
    unavailable state, never guesses from stale bundled catalog. No updates run.
    """
    usb=device_factory(serial);dev=usb.dev;transport._check(cancel)
    names=dev.names(PORTS,'*.sh')
    if len(names)>256:raise ValueError('Too many launchers to verify unique package ownership')
    folders=dev.directories(PORTS);headers={};owners={}
    for name in names:
        transport._check(cancel)
        if not isinstance(name,str) or not name.endswith('.sh') or any(c in name for c in ('/','\\','\x00')):continue
        raw=read_adb(dev,PORTS+'/'+name,MAX_MANIFEST)
        package=marker(raw or b'',name);headers[name]=package
        if package:owners.setdefault(package.casefold(),[]).append(name)
    try:latest=catalog_fetch(cancel)
    except (OSError,ValueError,TypeError,KeyError):
        transport._check(cancel);latest=None
    history=_historical(root)
    if records is None:
        rows=[{'id':_record_id(PORTS+'/'+n),'title':n[:-3],'location':PORTS+'/'+n,'recordType':'port'} for n in names if n.casefold() not in ('portmaster.sh','anberhub.sh')]
    else:rows=list(records)
    out=[]
    for idx,row in enumerate(rows):
        transport._check(cancel);rid=str(row.get('id',''));title=str(row.get('title',''));path=row.get('location')
        def skip(state,reason,package=''):out.append(UpdateCheck(rid,title,package,state,reason))
        if row.get('recordType')!='port':skip('not_applicable','Only exact PortMaster port package revisions can be checked')
        elif not isinstance(path,str) or not path.startswith(PORTS+'/') or rid!=_record_id(path):skip('unknown','Installed record path changed; refresh library')
        else:
            name=path[len(PORTS)+1:];package=headers.get(name)
            if not package or owners.get(package.casefold())!=[name] or not _PACKAGE.fullmatch(package):skip('unknown','Exact unique PortMaster package launcher not verified')
            elif (row.get('catalogId') and row['catalogId']!='pm:'+package.casefold()) or (row.get('package') and row['package']!=package):skip('different_edition','Selected catalog identity differs from on-device package',package)
            else:
                folder=package[:-4]
                if [x for x in folders if x.casefold()==folder.casefold()]!=[folder]:skip('unknown','Exact private package directory missing or ambiguous',package)
                else:
                    p=PORTS+'/'+folder+'/port.json';raw=read_adb(dev,p,MAX_MANIFEST)
                    try:meta=json.loads(raw) if raw else None
                    except (ValueError,TypeError):meta=None
                    out.append(_check(rid,title,package,name,meta,latest,history))
        progress(idx+1,len(rows),'check_updates')
    return tuple(out)
