"""Declarative HTTP sources; no site-specific implementation, no JS evaluation.
Only explicit allowed HTTPS origins; parser config is local and never executed.
"""
import contextlib, hashlib, html, http.client, ipaddress, itertools, json, logging, os, re, shutil, signal, socket, ssl, stat, subprocess, tempfile, time, uuid
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit, quote

MAX_CONFIG=128*1024
MAX_PAGE=2*1024*1024
MAX_URL=4096
MAX_CONFIGS=24
MAX_POSTS=4
MAX_DELAY=60
MAX_FORM=16*1024
MAX_CAPTURE=2048
ARCHIVE=re.compile(r'\.(zip|7z|rar)$',re.I)
ID=re.compile(r'[a-z0-9][a-z0-9_-]{0,39}\Z')
HOST=re.compile(r'[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?\Z')
class ProviderError(ValueError):pass


def catalog_error_reason(exc):
    if isinstance(exc, socket.gaierror):return 'Source DNS resolution failed'
    if isinstance(exc, ssl.SSLCertVerificationError):return 'Source TLS certificate verification failed'
    if isinstance(exc, ssl.SSLError):return 'Source TLS connection failed'
    if isinstance(exc, TimeoutError):return 'Source connection timed out'
    if isinstance(exc, ProviderError):
        detail=str(exc)
        if re.fullmatch(r'HTTP [1-5][0-9]{2} from source',detail):return detail
        if detail in {
            'Catalog response too large','Catalog request time limit exceeded',
            'Cannot connect to source','Expected HTML or archive URL',
            'Invalid catalog','Invalid catalog cache','Private or local source address refused',
            'Redirect disabled or missing location','URL host not allowlisted',
            'Source hop limit exceeded','Source link loop','Unsupported HTTP encoding',
            'Required license marker not found','Regex time limit exceeded',
            'Multiple matching links; refine source selector',
            'Invalid transport',
            'curl not available on this firmware',
            'curl request failed',
        }:return detail
    if isinstance(exc,http.client.HTTPException):return 'Invalid HTTP response from source'
    return 'Catalog request or cache operation failed'

def require(ok,message):
    if not ok:raise ProviderError(message)

def text(value,maxlen):return isinstance(value,str) and 0<len(value)<=maxlen and all(32<=ord(c)<127 for c in value)

def label_text(value,maxlen):return isinstance(value,str) and 0<len(value)<=maxlen and all(ord(c)>=32 and ord(c)!=127 for c in value)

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

def bounded_regex(pattern,value,limit=65):
    old=signal.signal(signal.SIGALRM,lambda *_: (_ for _ in ()).throw(ProviderError('Regex time limit exceeded')))
    signal.setitimer(signal.ITIMER_REAL,.3)
    try:return list(itertools.islice(re.finditer(pattern,value),limit))
    finally:signal.setitimer(signal.ITIMER_REAL,0);signal.signal(signal.SIGALRM,old)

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
        key=attr.lower()
        if key not in attrs:return False
        v=attrs[key]
        if op and (v is None or not {'=':lambda:v==val,'^=':lambda:v.startswith(val),'$=':lambda:v.endswith(val),'*=':lambda:val in v}[op]()):return False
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

_AJAX_NAME=re.compile(r'[A-Za-z][A-Za-z0-9_]{0,39}\Z')
_AJAX_VAR=re.compile(r'\{([A-Za-z][A-Za-z0-9_]{0,39})\}')
_AJAX_FIELDS={'url','method','form','headers','response_json','capture_regex','capture_name',
              'delay_from_regex','delay_default','extract_regex','extract_unescape'}
_AJAX_HEADERS={'X-Requested-With','Origin','Referer'}

def _ajax_pattern(pattern):
    require(text(pattern,250),'Invalid ajax step')
    try:r=re.compile(pattern)
    except re.error:raise ProviderError('Invalid ajax step')
    require(r.groups<=1,'Invalid ajax step')
    return pattern

def _ajax_template(template,variables,mode):
    require(isinstance(template,str) and len(template)<=(MAX_FORM if mode=='form' else MAX_URL)
            and all(32<=ord(ch)<127 for ch in template),'Invalid ajax step')
    matches=list(_AJAX_VAR.finditer(template))
    rest=_AJAX_VAR.sub('',template)
    require('{' not in rest and '}' not in rest,'Invalid ajax step')
    out=[];end=0
    for m in matches:
        name=m.group(1)
        require(name in variables,'AJAX step failed')
        value=variables[name]
        if mode!='form' and m.start()==0 and name in ('base_url','current_url'):
            require(m.end()==len(template) or template[m.end()] in '/?','Invalid ajax step')
            out.append(template[end:m.start()]);out.append(value)
        else:
            if mode!='form':
                prefix=template[:m.start()]
                if prefix.startswith('https://'):
                    require(any(ch in prefix[8:] for ch in '/?'),'Invalid ajax step')
                else:
                    require(prefix.startswith(('{base_url}','{current_url}')),'Invalid ajax step')
            out.append(template[end:m.start()]);out.append(quote(value,safe=''))
        end=m.end()
    out.append(template[end:]);value=''.join(out)
    require(len(value)<=(MAX_FORM if mode=='form' else MAX_URL),'Invalid ajax step')
    return value

def _ajax_url(template,variables,c):
    return exact_url(_ajax_template(template,variables,'url'),c)

def _ajax_headers(headers,variables,c):
    require(isinstance(headers,dict) and set(headers)<=_AJAX_HEADERS,'Invalid ajax step')
    result={}
    for name,value in headers.items():
        if name=='X-Requested-With':
            require(value=='XMLHttpRequest','Invalid ajax step')
            result[name]=value;continue
        require(isinstance(value,str) and all(m.group(1) in ('base_url','current_url') for m in _AJAX_VAR.finditer(value)),'Invalid ajax step')
        url=_ajax_url(value,variables,c)
        if name=='Origin':
            p=parts(url);result[name]=urlunsplit((p.scheme,p.netloc,'','',''))
        else:result[name]=clean_ref(url)
    return result

def _validate_ajax(c):
    declared=c.get('ajax_steps',[])
    require(isinstance(declared,list) and len(declared)<=MAX_POSTS,'Invalid ajax step')
    variables={'base_url':c['base_url'].rstrip('/'),'current_url':c['base_url'].rstrip('/')+'/preview'}
    steps=[]
    for raw in declared:
        require(isinstance(raw,dict) and set(raw)<=_AJAX_FIELDS and raw.get('method')=='POST' and 'url' in raw,'Invalid ajax step')
        step=dict(raw)
        step.setdefault('form','');step.setdefault('headers',{})
        step.setdefault('response_json',False);step.setdefault('extract_unescape',False)
        require(type(step['response_json']) is bool and type(step['extract_unescape']) is bool,'Invalid ajax step')
        require(all(name in step for name in ('capture_regex','capture_name')) or not any(name in step for name in ('capture_regex','capture_name')),'Invalid ajax step')
        require(any(name in step for name in ('capture_regex','delay_from_regex','delay_default','extract_regex')),'Invalid ajax step')
        for name in ('capture_regex','delay_from_regex','extract_regex'):
            if name in step:_ajax_pattern(step[name])
        delay=step.get('delay_default',0)
        require(type(delay) is int and delay>=0,'Invalid ajax step')
        require(delay<=MAX_DELAY,'AJAX delay exceeds limit')
        _ajax_url(step['url'],variables,c);_ajax_template(step['form'],variables,'form')
        _ajax_headers(step['headers'],variables,c)
        if 'capture_name' in step:
            name=step['capture_name']
            require(isinstance(name,str) and _AJAX_NAME.fullmatch(name) is not None and name not in variables,'Invalid ajax step')
            variables[name]='preview'
        steps.append(step)
    require(not steps or 'extract_regex' in steps[-1],'Invalid ajax step')
    require(not any('extract_regex' in step for step in steps[:-1]),'Invalid ajax step')
    if 'ajax_steps' in c:c['ajax_steps']=steps

def validate(cfg):
    require(isinstance(cfg,dict),'Source configuration must be an object')
    allowed={'id','name','base_url','license_note','platform_map','game_url_template','selectors','archive_patterns','inline_patterns','headers','max_hops','follow_redirects','timeout','transport','allowed_hosts','required_license','archive_selectors','ajax_steps','system','catalog'}
    require(set(cfg)<=allowed,'Unknown source configuration field')
    c=dict(cfg);require(isinstance(c.get('id'),str) and ID.fullmatch(c['id']),'Invalid source ID')
    if 'system' in c and not ('catalog' in c and c.get('platform_map')):
        from systems import SYSTEMS
        require(isinstance(c['system'],str) and c['system'] in SYSTEMS,'Invalid system')
    require(label_text(c.get('name'),80) and label_text(c.get('license_note'),500),'Name and license note required')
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
    if 'Referer' in h:require(parts(h['Referer']).hostname in c['allowed_hosts'],'Referer host not allowlisted')
    c['headers']=h
    c['timeout']=c.get('timeout',20);c['max_hops']=c.get('max_hops',4);c['follow_redirects']=c.get('follow_redirects',True)
    require(type(c['timeout']) is int and 2<=c['timeout']<=60 and type(c['max_hops']) is int and 1<=c['max_hops']<=8 and type(c['follow_redirects']) is bool,'Invalid timeout or hop limit')
    pm=c.get('platform_map',{});require(isinstance(pm,dict) and len(pm)<=32 and all(text(k,40) and text(v,80) and re.fullmatch(r'[A-Za-z0-9_-]+',v) for k,v in pm.items()),'Invalid platform map')
    c['platform_map']=pm;tpl=c.get('game_url_template','');require(isinstance(tpl,str) and len(tpl)<512,'Invalid URL template')
    if tpl:require(all(x in ('{base_url}','{platform}','{game}','{repo}') for x in re.findall(r'\{[^}]*\}',tpl)),'Unknown template field')
    c['game_url_template']=tpl
    req=c.get('required_license')
    if req is not None:
        require(isinstance(req,dict) and set(req)=={'css','attr','values'} and text(req['css'],150) and req['attr'] in ('href','content') and isinstance(req['values'],list) and 1<=len(req['values'])<=12 and all(text(v,512) for v in req['values']),'Invalid license rule');selector(req['css'])
    transport=c.get('transport','python')
    require(transport in ('python','curl'),'Invalid transport')
    c['transport']=transport
    _validate_ajax(c)
    if "catalog" in c:_validate_catalog(c)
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
    require(isinstance(configs,list) and len(configs)<=MAX_CONFIGS,'sources.json must contain a sources list')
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

class _CurlResponse:
    """Ответ системного curl в форме, совместимой с http.client.HTTPResponse."""
    def __init__(self,status,headers,body):
        self.status=status
        self._headers={k.lower():v for k,v in headers.items()}
        self._body=body
        self._pos=0
    def getheader(self,name,default=None):
        return self._headers.get(name.lower(),default)
    def read(self,n=None):
        if n is None:
            r=self._body[self._pos:];self._pos=len(self._body);return r
        r=self._body[self._pos:self._pos+n];self._pos+=len(r);return r

class Client:
    def __init__(self,c):
        self.c=c;self.remaining=c['max_hops'];self.post_remaining=MAX_POSTS
        self.previous=None;self.context=ssl.create_default_context()
        self.transport=c.get('transport','python')
    def get(self,url):return self._request(url,'GET')
    def post(self,url,form,extra_headers):
        require(isinstance(form,str) and len(form)<=MAX_FORM and all(32<=ord(ch)<127 for ch in form),'Invalid ajax step')
        extra_headers=_ajax_headers(extra_headers,{},self.c)
        return self._request(url,'POST',form.encode('utf-8'),extra_headers)
    def _curl_fetch(self,url,method,body,extra_headers):
        curl=shutil.which('curl')
        require(curl is not None,'curl not available on this firmware')
        p=parts(url)
        addrs=socket.getaddrinfo(p.hostname,443,type=socket.SOCK_STREAM)
        require(addrs and all(ipaddress.ip_address(a[4][0]).is_global for a in addrs),
                'Private or local source address refused')
        ips=list(dict.fromkeys(a[4][0] for a in addrs if ipaddress.ip_address(a[4][0]).is_global))
        require(bool(ips),'Private or local source address refused')
        ip=ips[0]
        resolve=f'{p.hostname}:443:[{ip}]' if ':' in ip else f'{p.hostname}:443:{ip}'
        hfd,hpath=tempfile.mkstemp(prefix='.curlh-');os.close(hfd)
        bfd,bpath=tempfile.mkstemp(prefix='.curlb-');os.close(bfd)
        try:
            cmd=[curl,'-sS','--proto','=https','--tlsv1.2',
                 '-A',self.c['headers'].get('User-Agent','AnberHub/0.3'),
                 '--max-filesize',str(MAX_PAGE),
                 '--resolve',resolve,
                 '-D',hpath,'-o',bpath,'-w','%{http_code}',
                 url]
            if method=='POST':
                require(isinstance(body,bytes) and len(body)<=MAX_FORM,'Invalid ajax step')
                cmd[1:1]=['-X','POST','--data-binary',body.decode('utf-8'),
                          '-H','Content-Type: application/x-www-form-urlencoded']
            for k,v in (extra_headers or {}).items():
                cmd[1:1]=['-H',f'{k}: {v}']
            try:
                r=subprocess.run(cmd,capture_output=True,timeout=self.c['timeout']+5)
            except subprocess.TimeoutExpired:
                raise ProviderError('curl request failed')
            if r.returncode!=0:
                raise ProviderError('curl request failed')
            code=r.stdout.decode('utf-8','replace').strip()
            try:status=int(code)
            except ValueError:raise ProviderError('curl request failed')
            headers={}
            try:
                with open(hpath,'r',encoding='utf-8',errors='replace') as f:
                    for line in f:
                        line=line.rstrip('\r\n')
                        if ':' in line:
                            k,v=line.split(':',1)
                            headers[k.strip().lower()]=v.strip()
            except OSError:
                pass
            try:
                with open(bpath,'rb') as f:
                    data=f.read(MAX_PAGE+1)
            except OSError:
                data=b''
            require(len(data)<=MAX_PAGE,'Source page too large')
            return _CurlResponse(status,headers,data)
        finally:
            for path in (hpath,bpath):
                try:os.unlink(path)
                except OSError:pass
    def _curl_request_chain(self,url,method,body,extra_headers):
        while True:
            exact_url(url,self.c);p=parts(url)
            if method=='GET':
                require(self.remaining>0,'Source hop limit exceeded');self.remaining-=1
            else:
                require(self.post_remaining>0,'AJAX step failed');self.post_remaining-=1
            response=self._curl_fetch(url,method,body,extra_headers)
            if response.status in (301,302,303,307,308):
                location=response.getheader('Location')
                require(self.c['follow_redirects'] and location,'Redirect disabled or missing location')
                target=urljoin(url,location);exact_url(target,self.c)
                if method=='POST':
                    require(response.status in (307,308) and parts(target).hostname==p.hostname,
                            'AJAX step failed')
                self.previous=url;url=target;continue
            require(response.status==200,f'HTTP {response.status} from source')
            require(response.getheader('Content-Encoding','identity')=='identity',
                    'Unsupported HTTP encoding')
            self.previous=url
            return url,response
    @contextlib.contextmanager
    def _request(self,url,method,body=None,extra_headers=None):
        if self.transport=='curl':
            yield self._curl_request_chain(url,method,body,extra_headers)
            return
        while True:
            exact_url(url,self.c);p=parts(url)
            if method=='GET':
                require(self.remaining>0,'Source hop limit exceeded');self.remaining-=1
            else:
                require(self.post_remaining>0,'AJAX step failed');self.post_remaining-=1
            addrs=socket.getaddrinfo(p.hostname,443,type=socket.SOCK_STREAM)
            require(addrs and all(ipaddress.ip_address(a[4][0]).is_global for a in addrs),'Private or local source address refused')
            c=http.client.HTTPSConnection(p.hostname,443,timeout=self.c['timeout'],context=self.context)
            try:
                ips=list(dict.fromkeys(addr[4][0] for addr in addrs))
                deadline=time.monotonic()+self.c['timeout'];sock=None
                for i,ip in enumerate(ips):
                    left=deadline-time.monotonic()
                    if left<=0:break
                    try:sock=socket.create_connection((ip,443),timeout=left/(len(ips)-i));break
                    except OSError:continue
                require(sock is not None,'Cannot connect to source')
                try:c.sock=self.context.wrap_socket(sock,server_hostname=p.hostname)
                except BaseException:sock.close();raise
                headers={'User-Agent':self.c['headers'].get('User-Agent','AnberHub/0.3'),'Accept-Encoding':'identity'}
                same=p.hostname==parts(self.c['base_url']).hostname
                if same and 'Cookie' in self.c['headers']:headers['Cookie']=self.c['headers']['Cookie']
                if 'Referer' in self.c['headers']:
                    ref=self.c['headers']['Referer'];exact_url(ref,self.c);headers['Referer']=clean_ref(ref)
                elif self.previous and parts(self.previous).hostname==p.hostname:headers['Referer']=clean_ref(self.previous)
                path=urlunsplit(('', '',p.path or '/',p.query,''))
                if method=='POST':
                    headers.update(extra_headers or {})
                    headers['Content-Type']='application/x-www-form-urlencoded';headers['Content-Length']=str(len(body))
                    c.request(method,path,body=body,headers=headers)
                else:c.request(method,path,headers=headers)
                r=c.getresponse()
                if r.status in (301,302,303,307,308):
                    require(self.c['follow_redirects'] and r.getheader('Location'),'Redirect disabled or missing location')
                    target=urljoin(url,r.getheader('Location'));exact_url(target,self.c)
                    if method=='POST':
                        require(r.status in (307,308) and parts(target).hostname==p.hostname,'AJAX step failed')
                    self.previous=url;url=target;continue
                require(r.status==200, f'HTTP {r.status} from source');require(r.getheader('Content-Encoding','identity')=='identity','Unsupported HTTP encoding');self.previous=url
                yield url,r;return
            finally:c.close()

def archive_url(u):return bool(ARCHIVE.search(urlsplit(u).path))

def choose(values,base,c,archive_only,accept_url=archive_url):
    out=[]
    for v in values:
        if not isinstance(v,str) or not v:continue
        try:
            u=urljoin(base,html.unescape(v).replace('\\/','/'));exact_url(u,c)
        except ValueError:continue
        if archive_only and not accept_url(u):continue
        if u not in out:out.append(u)
    require(len(out)<=1,'Multiple matching links; refine source selector')
    return out[0] if out else None

def pattern_values(patterns,body):
    for pattern in patterns:
        vals=[]
        for m in bounded_regex(pattern,body):
            v=m.group(1) if m.re.groups else m.group(0)
            if v:vals.append(v)
        yield vals

def _ajax_match(pattern,body):
    values=next(pattern_values([pattern],body))
    unique=list(dict.fromkeys(values))
    require(len(unique)<=1,'AJAX step failed')
    return unique[0] if unique else None

def _resolve_ajax(c,current,client,progress,accept_url=archive_url):
    variables={'base_url':c['base_url'].rstrip('/'),'current_url':current}
    for number,step in enumerate(c['ajax_steps'],1):
        progress(f'Resolving source request {number}')
        url=_ajax_url(step['url'],variables,c)
        form=_ajax_template(step.get('form',''),variables,'form')
        headers=_ajax_headers(step.get('headers',{}),variables,c)
        with client.post(url,form,headers) as (final,response):
            raw=response.read(MAX_PAGE+1)
            require(len(raw)<=MAX_PAGE,'AJAX response too large')
        try:body=raw.decode('utf-8')
        except UnicodeError:raise ProviderError('AJAX JSON parse failed' if step.get('response_json') else 'AJAX step failed')
        if step.get('response_json'):
            try:decoded=json.loads(body,parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
            except (ValueError,RecursionError):raise ProviderError('AJAX JSON parse failed')
            if isinstance(decoded,dict) and decoded.get('success') is False:raise ProviderError('AJAX step failed')
        if 'capture_regex' in step:
            value=_ajax_match(step['capture_regex'],body)
            require(value is not None and len(value)<=MAX_CAPTURE,'AJAX step failed')
            variables[step['capture_name']]=value
        delay=step.get('delay_default',0)
        if 'delay_from_regex' in step:
            value=_ajax_match(step['delay_from_regex'],body)
            if value is not None:
                require(re.fullmatch(r'[0-9]{1,10}',value) is not None,'AJAX delay exceeds limit')
                delay=int(value)
        require(0<=delay<=MAX_DELAY,'AJAX delay exceeds limit')
        if delay:
            progress('Waiting for source response')
            time.sleep(delay)
        if 'extract_regex' in step:
            result=_ajax_match(step['extract_regex'],body)
            require(result is not None,'AJAX step failed')
            if step.get('extract_unescape'):result=result.replace(r'\/','/')
            exact_url(result,c);require(accept_url(result),'AJAX step failed')
            return result
    raise ProviderError('AJAX step failed')

def resolve(c,url,client,progress=lambda _:None,*,accept_url=archive_url):
    visited=set();license_ok=c.get('required_license') is None
    while True:
        exact_url(url,c);require(url not in visited,'Source link loop');visited.add(url)
        if accept_url(url):
            require(license_ok,'Required license marker not found');return url
        progress('Resolving source page')
        with client.get(url) as (final,r):
            exact_url(final,c)
            if accept_url(final):
                require(license_ok,'Required license marker not found');return final
            require('text/html' in r.getheader('Content-Type','').lower() or 'application/xhtml' in r.getheader('Content-Type','').lower(),'Expected HTML or archive URL')
            raw=r.read(MAX_PAGE+1);require(len(raw)<=MAX_PAGE,'Source page too large');body=raw.decode('utf-8','replace')
        page=Page(body);rule=c.get('required_license')
        if rule and not license_ok:
            got=[v for group in page.values([{'css':rule['css'],'attr':rule['attr']}]) for v in group];license_ok=any(v in rule['values'] for v in got)
            require(license_ok,'Required license marker not found')
        found=None
        for group in page.values(c['archive_selectors']):
            found=choose(group,final,c,True,accept_url)
            if found:break
        if not found:
            for group in pattern_values(c['archive_patterns'],body):
                found=choose(group,final,c,True,accept_url)
                if found:break
        if not found:
            for group in page.values(c['selectors']):
                found=choose(group,final,c,False)
                if found:break
        if not found:
            for group in pattern_values(c['inline_patterns'],'\n'.join(page.scripts)):
                found=choose(group,final,c,True,accept_url)
                if found:break
        if not found and c.get('ajax_steps'):
            require(license_ok,'Required license marker not found')
            return _resolve_ajax(c,final,client,progress,accept_url)
        require(found,'No matching archive or download page');url=found


CATALOG_TTL=24*60*60
CATALOG_MAX_BYTES=1024*1024
CATALOG_MAX_SECONDS=90  # legacy full-catalog CLI
CATALOG_BATCH_SECONDS=30
CATALOG_TOTAL_MAX_SECONDS=600
CATALOG_TOTAL_MAX_PAGES=50
_CATALOG_FIELDS={'list_url','next_page_regex','item_regex','item_url_group',
                 'item_title_group','max_pages','max_items','timeout'}

def source_supports(c,system):
    mapping=c.get('platform_map',{})
    if mapping:return system in mapping
    return c.get('system')==system if 'system' in c else 'catalog' not in c

def _catalog_url(c,system):
    require(source_supports(c,system),'System not supported by source')
    slug=c.get('platform_map',{}).get(system,system)
    return _ajax_url(c['catalog']['list_url'],{'base_url':c['base_url'].rstrip('/'),
                                             'system_slug':slug},c)

def _catalog_pattern(pattern):
    require(text(pattern,600),'Invalid catalog')
    try:return re.compile(pattern)
    except re.error:raise ProviderError('Invalid catalog')

def _normalize_catalog_platform_map(mapping):
    from systems import SYSTEMS, SYSTEM_ALIASES
    normalized={}
    skipped=[]
    for key,slug in mapping.items():
        canonical=key if key in SYSTEMS else SYSTEM_ALIASES.get(key)
        if canonical is None:
            skipped.append(key)
            continue
        require(canonical not in normalized or normalized[canonical]==slug,
                'Conflicting catalog platform aliases')
        normalized[canonical]=slug
    if skipped:
        logging.getLogger(__name__).warning(
            'platform_map: %s', '; '.join(f"skipped unknown system {key!r}" for key in skipped))
    require(bool(normalized),'Invalid catalog: no known systems in platform_map')
    return normalized


def _validate_catalog(c):
    from systems import SYSTEMS
    rule=c['catalog'];mapping=c.get('platform_map',{})
    require(isinstance(rule,dict) and set(rule)<=_CATALOG_FIELDS,'Invalid catalog')
    if mapping:
        mapping=_normalize_catalog_platform_map(mapping)
        c['platform_map']=mapping
    else:
        require(c.get('system') in SYSTEMS,'Invalid catalog')
    rule=dict(rule)
    for key,default,maximum in [('max_pages',5,20),('max_items',100,500),('timeout',20,60)]:
        rule.setdefault(key,default)
        require(type(rule[key]) is int and (2 if key=='timeout' else 1)<=rule[key]<=maximum,'Invalid catalog')
    require('list_url' in rule and 'item_regex' in rule and 'item_url_group' in rule and 'item_title_group' in rule,'Invalid catalog')
    require(text(rule['list_url'],512) and '{system_slug}' in rule['list_url'],'Invalid catalog')
    pattern=_catalog_pattern(rule['item_regex'])
    groups=[rule['item_url_group'],rule['item_title_group']]
    require(all(type(g) is int and 1<=g<=pattern.groups for g in groups) and groups[0]!=groups[1] and pattern.groups<=8,'Invalid catalog')
    if rule.get('next_page_regex'):
        require(_catalog_pattern(rule['next_page_regex']).groups==1,'Invalid catalog')
    elif 'next_page_regex' in rule:require(rule['next_page_regex']=='','Invalid catalog')
    c['catalog']=rule
    if mapping:c.pop('system',None)
    for system in mapping or [c['system']]:_catalog_url(c,system)

def _catalog_item(c,url,title):
    require(isinstance(url,str) and isinstance(title,str),'Invalid catalog')
    exact_url(url,c)
    require(not parts(url).query and len(url)<=512,'Invalid catalog item')
    title=' '.join(html.unescape(title).split())
    require(label_text(title,200) and len(title.encode('utf-8'))<=400 and
            all(ord(ch) not in range(127,160) and ch not in '\u2028\u2029' for ch in title),'Invalid catalog item')
    return {'url':url,'title':title,'size':None}

def _catalog_walk(c,system,client,progress,*,pages,seconds,start=None,allow_resume=False):
    """Bounded HTML metadata only; never resolve or download game archives."""
    require('catalog' in c,'Invalid catalog')
    url=_catalog_url(c,system)
    if start is not None:url=exact_url(start,c)
    rule=c['catalog'];result=[];seen=set();visited=set()
    client=client if client is not None else Client({**c,'timeout':rule['timeout'],'max_hops':min(40,pages*2)})
    last=clean_ref(url);deadline=time.monotonic()+seconds
    loaded=0;next_url=None
    for page in range(pages):
        require(time.monotonic()<deadline,'Catalog request time limit exceeded')
        require(url not in visited,'Source link loop');visited.add(url)
        progress(f'Loading catalog page {page+1}/{pages}')
        remaining=deadline-time.monotonic()
        require(remaining>0,'Catalog request time limit exceeded')
        alarm=signal.signal(signal.SIGALRM,lambda *_: (_ for _ in ()).throw(ProviderError('Catalog request time limit exceeded')))
        signal.setitimer(signal.ITIMER_REAL,remaining)
        try:
            with client.get(url) as (final,response):
                exact_url(final,c)
                require('text/html' in response.getheader('Content-Type','').lower() or
                        'application/xhtml' in response.getheader('Content-Type','').lower(),'Expected HTML or archive URL')
                raw=response.read(MAX_PAGE+1);require(len(raw)<=MAX_PAGE,'Catalog response too large')
        finally:
            signal.setitimer(signal.ITIMER_REAL,0);signal.signal(signal.SIGALRM,alarm)
        body=raw.decode('utf-8','replace')
        if c.get('required_license'):
            license=c['required_license'];values=[v for group in Page(body).values([{'css':license['css'],'attr':license['attr']}]) for v in group]
            require(any(v in license['values'] for v in values),'Required license marker not found')
        last=clean_ref(final);loaded+=1;valid_page_items=0
        for match in bounded_regex(rule['item_regex'],body,rule['max_items']+1):
            href=match.group(rule['item_url_group']);title=match.group(rule['item_title_group'])
            if not href or not title:continue
            try:item=_catalog_item(c,urljoin(final,html.unescape(href)),title)
            except ProviderError:continue
            valid_page_items+=1
            if item['url'] not in seen:
                seen.add(item['url']);result.append(item)
            if len(result)>=rule['max_items']:break
        if len(result)>=rule['max_items'] or not valid_page_items or not rule.get('next_page_regex'):break
        nxt=choose(next(pattern_values([rule['next_page_regex']],body)),final,c,False)
        require(time.monotonic()<deadline,'Catalog request time limit exceeded')
        if not nxt or nxt in visited:break
        if page+1>=pages:
            if allow_resume:next_url=_safe_catalog_resume(c,nxt)
            break
        url=nxt
    require(time.monotonic()<deadline,'Catalog request time limit exceeded')
    return {'source':c['id'],'system':system,'fetched_at':int(time.time()),'last_url':last,'items':result,
            'next_url':next_url,'exhausted':next_url is None,'requested_pages':pages,'loaded_pages':loaded}

def _safe_catalog_resume(c,url):
    # Keep ordinary page numbers, never persist credentials or opaque query tokens.
    exact_url(url,c)
    query=parts(url).query
    if len(url)>512 or (query and not re.fullmatch(r'(?:page|paged|p|offset|start)=[0-9]{1,9}(?:&(?:page|paged|p|offset|start)=[0-9]{1,9})*',query)):
        return None
    return url


def catalog_batch(c,system,*,batch_pages=3,max_pages_total=CATALOG_TOTAL_MAX_PAGES,
                  client=None,progress=lambda _:None,resume_from_url=None,pages_loaded=0,
                  remaining_time=CATALOG_BATCH_SECONDS):
    """Fetch one bounded batch of metadata. A resume URL is validated again."""
    require(type(batch_pages) is int and 1<=batch_pages<=20 and type(max_pages_total) is int
            and 1<=max_pages_total<=CATALOG_TOTAL_MAX_PAGES and type(pages_loaded) is int
            and 0<=pages_loaded<=max_pages_total,'Invalid catalog')
    start=_catalog_url(c,system)
    if resume_from_url is not None:
        require(_safe_catalog_resume(c,resume_from_url)==resume_from_url,'Invalid catalog cache')
    count=min(batch_pages,c['catalog']['max_pages'],max_pages_total-pages_loaded)
    if count==0:
        return {'source':c['id'],'system':system,'fetched_at':int(time.time()),'last_url':clean_ref(start),
                'items':[],'next_url':None,'exhausted':True,'requested_pages':batch_pages,'loaded_pages':0}
    require(remaining_time>0,'Catalog request time limit exceeded')
    data=_catalog_walk(c,system,client,progress,pages=count,seconds=min(CATALOG_BATCH_SECONDS,remaining_time),
                       start=resume_from_url,allow_resume=True)
    data['requested_pages']=batch_pages
    if pages_loaded+data['loaded_pages']>=max_pages_total:
        data.update(next_url=None,exhausted=True)
    return data


def catalog(c,system,client=None,progress=lambda _:None,**batch):
    """Legacy full catalog; UI uses catalog_cached for bounded batches."""
    if batch:return catalog_batch(c,system,client=client,progress=progress,**batch)
    return _catalog_walk(c,system,client,progress,pages=c['catalog']['max_pages'],seconds=CATALOG_MAX_SECONDS)


def _catalog_fingerprint(c):
    return hashlib.sha256(json.dumps(c,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def _catalog_cache_dir(app,create=False):
    from systems import open_directory
    path=Path(app)/'catalog-cache'
    if create:
        with open_directory(Path(app)) as fd:
            try:os.mkdir('catalog-cache',mode=0o700,dir_fd=fd)
            except FileExistsError:pass
    return open_directory(path)

def _catalog_cache_name(c,system):
    require(ID.fullmatch(c['id']) and ID.fullmatch(system),'Invalid catalog')
    _catalog_url(c,system)
    return c['id']+'-'+system+'.json'

def read_catalog_cache(app,c,system,now=None):
    name=_catalog_cache_name(c,system)
    try:
        with _catalog_cache_dir(app) as directory:
            fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=directory)
            with os.fdopen(fd,'rb') as f:
                require(stat.S_ISREG(os.fstat(f.fileno()).st_mode),'Invalid catalog cache')
                raw=f.read(CATALOG_MAX_BYTES+1)
        require(len(raw)<=CATALOG_MAX_BYTES,'Invalid catalog cache')
        data=json.loads(raw);require(isinstance(data,dict),'Invalid catalog cache')
        require(data.get('source')==c['id'] and data.get('system')==system and
                data.get('config_sha256')==_catalog_fingerprint(c),'Invalid catalog cache')
        t=data.get('fetched_at');require(type(t) is int and 0<=t<=(time.time() if now is None else now),'Invalid catalog cache')
        last=data['last_url'];exact_url(last,c);require(not parts(last).query,'Invalid catalog cache')
        items=data['items'];require(isinstance(items,list) and len(items)<=c['catalog']['max_items'],'Invalid catalog cache')
        normalized=[]
        for i in items:
            require(isinstance(i,dict) and set(i) in ({'url','title'},{'url','title','size'}) and i.get('size') is None,'Invalid catalog cache')
            item=_catalog_item(c,i['url'],i['title'])
            require(item=={**i,'size':None},'Invalid catalog cache')
            normalized.append(item)
        data['items']=normalized
        if 'next_url' in data:
            nxt=data['next_url']
            require(nxt is None or (isinstance(nxt,str) and _safe_catalog_resume(c,nxt)==nxt),'Invalid catalog cache')
            require(type(data.get('exhausted')) is bool and data['exhausted']==(nxt is None),'Invalid catalog cache')
            pages=data.get('pages_loaded');started=data.get('cache_started_at')
            require(type(pages) is int and 0<=pages<=CATALOG_TOTAL_MAX_PAGES and
                    type(started) is int and 0<=started<=t,'Invalid catalog cache')
        else:
            data.update(next_url=None,exhausted=True,pages_loaded=0,cache_started_at=t)
        return data
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError):return None

def catalog_cached(app,c,system,*,refresh=False,load_more=False,client=None,progress=lambda _:None,now=None):
    name=_catalog_cache_name(c,system)
    old=read_catalog_cache(app,c,system,now)
    clock=time.time() if now is None else now
    if not refresh and old is not None:
        if load_more and old['exhausted']:return old
        if not load_more and clock-old['fetched_at']<CATALOG_TTL:return old
    # Expired snapshots without a continuation restart. An old partial snapshot
    # may resume within its overall time budget.
    resume=not refresh and old is not None and not old['exhausted'] and (
        load_more or clock-old['cache_started_at']<CATALOG_TOTAL_MAX_SECONDS)
    start=old['cache_started_at'] if resume else int(clock)
    loaded=old['pages_loaded'] if resume else 0
    data=catalog(c,system,client,progress,batch_pages=3,pages_loaded=loaded,
                 resume_from_url=old['next_url'] if resume else None,
                 remaining_time=CATALOG_TOTAL_MAX_SECONDS-(clock-start))
    data['pages_loaded']=loaded+data['loaded_pages']
    data['cache_started_at']=start
    combined={i['url']:i for i in old['items']} if resume else {}
    for item in data['items']:combined.setdefault(item['url'],item)
    data['items']=list(combined.values())[:c['catalog']['max_items']]
    if len(data['items'])>=c['catalog']['max_items']:
        data.update(next_url=None,exhausted=True)
    data['config_sha256']=_catalog_fingerprint(c)
    data['fetched_at']=int(clock)
    raw=json.dumps(data,ensure_ascii=False).encode()
    while len(raw)>CATALOG_MAX_BYTES and data['items']:
        data['items'].pop()
        raw=json.dumps(data,ensure_ascii=False).encode()
    require(len(raw)<=CATALOG_MAX_BYTES,'Invalid catalog cache')
    with _catalog_cache_dir(app,True) as directory:
        tmp='.catalog-'+uuid.uuid4().hex+'.tmp'
        fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o600,dir_fd=directory)
        try:
            with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
            try:require(stat.S_ISREG(os.stat(name,dir_fd=directory,follow_symlinks=False).st_mode),'Invalid catalog cache')
            except FileNotFoundError:pass
            os.replace(tmp,name,src_dir_fd=directory,dst_dir_fd=directory)
        finally:
            try:os.unlink(tmp,dir_fd=directory)
            except FileNotFoundError:pass
    return data