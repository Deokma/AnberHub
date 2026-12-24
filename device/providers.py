"""Declarative HTTP sources; no site-specific implementation, no JS evaluation.
Only explicit allowed HTTPS origins; parser config is local and never executed.
"""
import contextlib, html, http.client, ipaddress, itertools, json, os, re, signal, socket, ssl, stat, time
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

# POST is an opt-in facility for documented, authorized source APIs. No script
# execution, challenge solving, cookies jar or automatically discovered endpoints.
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
    # Captures never become raw URL/form syntax or header fields.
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
            # Prevent a substitution such as {base_url}.evil.invalid from
            # mutating the authority rather than appending a path or query.
            require(m.end()==len(template) or template[m.end()] in '/?','Invalid ajax step')
            out.append(template[end:m.start()]);out.append(value)
        else:
            if mode!='form':
                # The authority must be literal unless it is the entire URL
                # supplied by base_url or current_url at position zero.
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
        # At least one observable result per step. No unrelated fire-and-forget POST.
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
    # A finite chain must declare a final archive extraction.
    require(not steps or 'extract_regex' in steps[-1],'Invalid ajax step')
    require(not any('extract_regex' in step for step in steps[:-1]),'Invalid ajax step')
    if 'ajax_steps' in c:c['ajax_steps']=steps

def validate(cfg):
    require(isinstance(cfg,dict),'Source configuration must be an object')
    allowed={'id','name','base_url','license_note','platform_map','game_url_template','selectors','archive_patterns','inline_patterns','headers','max_hops','follow_redirects','timeout','allowed_hosts','required_license','archive_selectors','ajax_steps','system'}
    require(set(cfg)<=allowed,'Unknown source configuration field')
    c=dict(cfg);require(isinstance(c.get('id'),str) and ID.fullmatch(c['id']),'Invalid source ID')
    # Optional ROM scope is metadata; existing unscoped port configs stay unchanged.
    if 'system' in c:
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
    req=c.get('required_license');
    if req is not None:
        require(isinstance(req,dict) and set(req)=={'css','attr','values'} and text(req['css'],150) and req['attr'] in ('href','content') and isinstance(req['values'],list) and 1<=len(req['values'])<=12 and all(text(v,512) for v in req['values']),'Invalid license rule');selector(req['css'])
    _validate_ajax(c)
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

class Client:
    def __init__(self,c):self.c=c;self.remaining=c['max_hops'];self.post_remaining=MAX_POSTS;self.previous=None;self.context=ssl.create_default_context()
    def get(self,url):return self._request(url,'GET')
    def post(self,url,form,extra_headers):
        require(isinstance(form,str) and len(form)<=MAX_FORM and all(32<=ord(ch)<127 for ch in form),'Invalid ajax step')
        # Revalidate even direct calls; do not allow arbitrary user headers.
        extra_headers=_ajax_headers(extra_headers,{},self.c)
        return self._request(url,'POST',form.encode('utf-8'),extra_headers)
    @contextlib.contextmanager
    def _request(self,url,method,body=None,extra_headers=None):
        while True:
            exact_url(url,self.c);p=parts(url)
            if method=='GET':
                require(self.remaining>0,'Source hop limit exceeded');self.remaining-=1
            else:
                require(self.post_remaining>0,'AJAX step failed');self.post_remaining-=1
            # Pin the TCP address after validating all DNS answers; certificate still verifies original hostname.
            addrs=socket.getaddrinfo(p.hostname,443,type=socket.SOCK_STREAM)
            require(addrs and all(ipaddress.ip_address(a[4][0]).is_global for a in addrs),'Private or local source address refused')
            c=http.client.HTTPSConnection(p.hostname,443,timeout=self.c['timeout'],context=self.context)
            try:
                # Divide one TCP timeout budget across the validated numeric addresses.
                # A nonresponsive first IPv6 address must not consume the IPv4 fallback budget.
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
                        # A stateful form is not forwarded to a different
                        # host. Only unambiguous method-preserving redirects.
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
            # Validate JSON, then match the original serialized text. This
            # preserves the declared regex grammar and optional slash escaping.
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
            time.sleep(delay)  # InterruptedError/SIGTERM intentionally propagates.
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
        # Prefer specific direct archive selectors and regex, then approved navigation links, then literal script fallback.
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
