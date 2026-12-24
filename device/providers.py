"""Declarative HTTP sources; no site-specific implementation, no JS evaluation.
Only explicit allowed HTTPS origins; parser config is local and never executed.
"""
import contextlib, html, http.client, ipaddress, itertools, json, os, re, signal, socket, ssl, stat
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit, quote

MAX_CONFIG=128*1024
MAX_PAGE=2*1024*1024
MAX_URL=4096
MAX_CONFIGS=24
ARCHIVE=re.compile(r'\.(zip|7z|rar)$',re.I)
ID=re.compile(r'[a-z0-9][a-z0-9_-]{0,39}\Z')
HOST=re.compile(r'[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?\Z')
class ProviderError(ValueError):pass

def require(ok,message):
    if not ok:raise ProviderError(message)

def text(value,maxlen):return isinstance(value,str) and 0<len(value)<=maxlen and all(32<=ord(c)<127 for c in value)

def parts(url):
    require(text(url,MAX_URL) and '\\' not in url,'Invalid HTTPS URL')
    try:p=urlsplit(url);port=p.port
    except ValueError:raise ProviderError('Invalid HTTPS URL')
    require(p.scheme=='https' and p.hostname and not p.username and not p.password and not p.fragment and port in (None,443),'HTTPS port 443 required; no credentials or fragments')
    require(HOST.fullmatch(p.hostname) is not None,'Invalid source hostname')
    return p

def clean_ref(url):
    p=parts(url);return urlunsplit((p.scheme,p.netloc,p.path,'',''))

def exact_url(url,config):
    p=parts(url);require(p.hostname in config['allowed_hosts'],'URL host not allowlisted');return url

def bounded_regex(pattern,value):
    # All resolution runs in the main thread; a local configuration cannot hang on regex.
    old=signal.signal(signal.SIGALRM,lambda *_: (_ for _ in ()).throw(ProviderError('Regex time limit exceeded')))
    signal.setitimer(signal.ITIMER_REAL,.3)
    try:return list(itertools.islice(re.finditer(pattern,value),65))
    finally:signal.setitimer(signal.ITIMER_REAL,0);signal.signal(signal.SIGALRM,old)

# Deliberate CSS subset: one simple tag/class/id/attribute selector. No scripts or XPath.
CSS=re.compile(r'^([A-Za-z][A-Za-z0-9_-]*|\*)?((?:[.#][A-Za-z0-9_-]+)*)(?:\[([A-Za-z0-9_:-]+)(?:(\^=|\$=|\*=|=)[\"\']([^\"\']*)[\"\'])?\])?$')

def selector(spec):
    m=CSS.fullmatch(spec);require(m is not None and bool(spec),'Unsupported CSS selector')
    tag,mods,attr,op,val=m.groups();return tag,mods,attr,op,val

def matches(tag,attrs,spec):
    name,mods,attr,op,val=selector(spec)
    if name and name!='*' and tag!=name.lower():return False
    for token in re.findall(r'[.#][A-Za-z0-9_-]+',mods):
        if token[0]=='#' and attrs.get('id')!=token[1:]:return False
        if token[0]=='.' and token[1:] not in (attrs.get('class') or '').split():return False
    if attr:
        v=attrs.get(attr.lower());
        if v is None:return False
        if op and not {'=':lambda:v==val,'^=':lambda:v.startswith(val),'$=':lambda:v.endswith(val),'*=':lambda:val in v}[op]():return False
    return True

class Page(HTMLParser):
    def __init__(self,body):
        super().__init__(convert_charrefs=True);self.nodes=[];self.scripts=[];self.in_script=False;self.feed(body)
    def handle_starttag(self,tag,attrs):
        if len(self.nodes)>=50000:raise ProviderError('Too many HTML nodes')
        self.nodes.append((tag,dict(attrs)));self.in_script=tag=='script' or self.in_script
    def handle_endtag(self,tag):
        if tag=='script':self.in_script=False
    def handle_data(self,data):
        if self.in_script:self.scripts.append(data)
    def values(self,items):
        for item in items:
            vals=[attrs.get(item['attr']) for tag,attrs in self.nodes if matches(tag,attrs,item['css'])]
            vals=[v for v in vals if v]
            if vals:yield vals

def validate(cfg):
    require(isinstance(cfg,dict),'Source configuration must be an object')
    allowed={'id','name','base_url','license_note','platform_map','game_url_template','selectors','archive_patterns','inline_patterns','headers','max_hops','follow_redirects','timeout','allowed_hosts','required_license','archive_selectors'}
    require(set(cfg)<=allowed,'Unknown source configuration field')
    c=dict(cfg);require(isinstance(c.get('id'),str) and ID.fullmatch(c['id']),'Invalid source ID')
    require(isinstance(c.get('name'),str) and 0<len(c['name'])<=80 and isinstance(c.get('license_note'),str) and 0<len(c['license_note'])<=500,'Name and license note required')
    p=parts(c.get('base_url',''));hosts=c.get('allowed_hosts',[p.hostname]);require(isinstance(hosts,list) and 1<=len(hosts)<=16 and all(isinstance(h,str) and HOST.fullmatch(h) for h in hosts) and p.hostname in hosts,'Invalid allowed_hosts')
    c['allowed_hosts']=hosts
    for name in ('selectors','archive_selectors'):
        rules=c.get(name,[]);require(isinstance(rules,list) and len(rules)<=12,'Invalid selectors')
        for r in rules:
            require(isinstance(r,dict) and set(r)=={'css','attr'} and text(r['css'],150) and r['attr'] in ('href','src','data-url','content'),'Invalid selector')
            selector(r['css'])
        c[name]=rules
    for name in ('archive_patterns','inline_patterns'):
        patterns=c.get(name,[]);require(isinstance(patterns,list) and len(patterns)<=8,'Invalid regex patterns')
        for pattern in patterns:
            require(text(pattern,250),'Invalid regex pattern')
            try:r=re.compile(pattern)
            except re.error:raise ProviderError('Invalid regex pattern')
            require(r.groups<=1,'Regex must use at most one capture group')
        c[name]=patterns
    h=c.get('headers',{});require(isinstance(h,dict) and set(h)<={'User-Agent','Referer','Cookie'} and all(text(v,2048) for v in h.values()),'Invalid headers')
    if 'Referer' in h:require(parts(h['Referer']).hostname==p.hostname,'Referer must belong to base host')
    c['headers']=h
    c['timeout']=c.get('timeout',20);c['max_hops']=c.get('max_hops',4);c['follow_redirects']=c.get('follow_redirects',True)
    require(type(c['timeout']) is int and 2<=c['timeout']<=60 and type(c['max_hops']) is int and 1<=c['max_hops']<=8 and type(c['follow_redirects']) is bool,'Invalid timeout or hop limit')
    pm=c.get('platform_map',{});require(isinstance(pm,dict) and len(pm)<=32 and all(text(k,40) and text(v,80) and re.fullmatch(r'[A-Za-z0-9_-]+',v) for k,v in pm.items()),'Invalid platform map')
    c['platform_map']=pm;tpl=c.get('game_url_template','');require(isinstance(tpl,str) and len(tpl)<512,'Invalid URL template')
    if tpl:require(all(x in ('{base_url}','{platform}','{game}','{repo}') for x in re.findall(r'\{[^}]*\}',tpl)),'Unknown template field')
    c['game_url_template']=tpl
    req=c.get('required_license');
    if req is not None:
        require(isinstance(req,dict) and set(req)=={'css','attr','values'} and text(req['css'],150) and req['attr'] in ('href','content') and isinstance(req['values'],list) and 1<=len(req['values'])<=12 and all(text(v,512) for v in req['values']),'Invalid license rule');selector(req['css'])
    return c

def load_configs(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
    with os.fdopen(fd,'rb') as f:
        st=os.fstat(f.fileno());require(stat.S_ISREG(st.st_mode) and st.st_size<=MAX_CONFIG,'Invalid sources.json size');data=f.read(MAX_CONFIG+1)
    return parse_configs(data)

def parse_configs(data):
    require(len(data)<=MAX_CONFIG,'Source configuration too large')
    try:root=json.loads(data)
    except (ValueError,UnicodeError):raise ProviderError('Invalid sources.json')
    configs=root.get('sources') if isinstance(root,dict) else root
    require(isinstance(configs,list) and 0<len(configs)<=MAX_CONFIGS,'sources.json must contain a sources list')
    out={}
    for raw in configs:
        c=validate(raw);require(c['id'] not in out,'Duplicate source ID');out[c['id']]=c
    return out

def game_url(c,explicit,platform='PC',game='',repo=''):
    if explicit and explicit!='auto':return exact_url(explicit,c)
    require(c['game_url_template'] and game,'Source needs a game page URL')
    mapped=c['platform_map'].get(platform,platform);require(re.fullmatch(r'[A-Za-z0-9_-]+',mapped) is not None,'Unsupported platform')
    try:url=c['game_url_template'].format(base_url=c['base_url'].rstrip('/'),platform=mapped,game=quote(game,safe=''),repo='/'.join(quote(x,safe='') for x in repo.split('/')))
    except (KeyError,ValueError):raise ProviderError('Invalid game URL template')
    return exact_url(url,c)

class Client:
    def __init__(self,c):self.c=c;self.remaining=c['max_hops'];self.previous=None;self.context=ssl.create_default_context()
    @contextlib.contextmanager
    def get(self,url):
        while True:
            exact_url(url,self.c);require(self.remaining>0,'Source hop limit exceeded');self.remaining-=1;p=parts(url)
            # Pin the TCP address after validating all DNS answers; certificate still verifies original hostname.
            addrs=socket.getaddrinfo(p.hostname,443,type=socket.SOCK_STREAM)
            require(addrs and all(ipaddress.ip_address(a[4][0]).is_global for a in addrs),'Private or local source address refused')
            c=http.client.HTTPSConnection(p.hostname,443,timeout=self.c['timeout'],context=self.context)
            try:
                sock=socket.create_connection((addrs[0][4][0],443),timeout=self.c['timeout'])
                try:c.sock=self.context.wrap_socket(sock,server_hostname=p.hostname)
                except BaseException:sock.close();raise
                headers={'User-Agent':self.c['headers'].get('User-Agent','AnberHub/0.3'),'Accept-Encoding':'identity'}
                same=p.hostname==parts(self.c['base_url']).hostname
                if same and 'Cookie' in self.c['headers']:headers['Cookie']=self.c['headers']['Cookie']
                if same and 'Referer' in self.c['headers']:headers['Referer']=clean_ref(self.c['headers']['Referer'])
                elif self.previous and parts(self.previous).hostname==p.hostname:headers['Referer']=clean_ref(self.previous)
                path=urlunsplit(('', '',p.path or '/',p.query,''));c.request('GET',path,headers=headers);r=c.getresponse()
                if r.status in (301,302,303,307,308):
                    require(self.c['follow_redirects'] and r.getheader('Location'),'Redirect disabled or missing location');self.previous=url;url=urljoin(url,r.getheader('Location'));continue
                require(r.status==200, f'HTTP {r.status} from source');require(r.getheader('Content-Encoding','identity')=='identity','Unsupported HTTP encoding');self.previous=url
                yield url,r;return
            finally:c.close()

def archive_url(u):return bool(ARCHIVE.search(urlsplit(u).path))

def choose(values,base,c,archive_only):
    out=[]
    for v in values:
        u=urljoin(base,html.unescape(v).replace('\\/','/'))
        try:exact_url(u,c)
        except ProviderError:continue
        if archive_only and not archive_url(u):continue
        if u not in out:out.append(u)
    require(len(out)<=1,'Multiple matching links; refine source selector')
    return out[0] if out else None

def pattern_values(patterns,body):
    for pattern in patterns:
        yield [m.group(1) if m.re.groups else m.group(0) for m in bounded_regex(pattern,body)]

def resolve(c,url,client,progress=lambda _:None):
    visited=set();license_ok=c.get('required_license') is None
    while True:
        require(url not in visited,'Source link loop');visited.add(url)
        if archive_url(url):
            require(license_ok,'Required license marker not found');return url
        progress('Resolving source page')
        with client.get(url) as (final,r):
            if archive_url(final):
                require(license_ok,'Required license marker not found');return final
            require('text/html' in r.getheader('Content-Type','').lower() or 'application/xhtml' in r.getheader('Content-Type','').lower(),'Expected HTML or archive URL')
            raw=r.read(MAX_PAGE+1);require(len(raw)<=MAX_PAGE,'Source page too large');body=raw.decode('utf-8','replace')
        page=Page(body);rule=c.get('required_license')
        if rule and not license_ok:
            got=[v for group in page.values([{'css':rule['css'],'attr':rule['attr']}]) for v in group];license_ok=any(v in rule['values'] for v in got)
            require(license_ok,'Required license marker not found')
        # Prefer specific direct archive selectors and regex, then approved navigation links, then literal script fallback.
        found=None
        for group in page.values(c['archive_selectors']):
            found=choose(group,final,c,True)
            if found:break
        if not found:
            for group in pattern_values(c['archive_patterns'],body):
                found=choose(group,final,c,True)
                if found:break
        if not found:
            for group in page.values(c['selectors']):
                found=choose(group,final,c,False)
                if found:break
        if not found:
            for group in pattern_values(c['inline_patterns'],'\n'.join(page.scripts)):
                found=choose(group,final,c,True)
                if found:break
        require(found,'No matching archive or download page');url=found
