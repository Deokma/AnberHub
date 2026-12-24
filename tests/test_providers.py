#!/usr/bin/env python3
"""Offline provider tests: synthetic HTML/archives; no external game downloads."""
import contextlib, ctypes as C, ctypes.util, io, json, os, pathlib, sys, tempfile, unittest, zipfile
from unittest.mock import patch, Mock
ROOT=pathlib.Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'device'))
import providers as p, source_bridge, store_install as s, archive_reader

BASE={'id':'demo','name':'Own files','license_note':'Synthetic test only','base_url':'https://example.test','allowed_hosts':['example.test','cdn.example.test'],'platform_map':{'PC':'windows'},'game_url_template':'{base_url}/{platform}/{game}','selectors':[{'css':'a.download','attr':'href'}],'archive_selectors':[{'css':'a[href$=".zip"]','attr':'href'}],'archive_patterns':[],'inline_patterns':['"(https://cdn\\.example\\.test/[^" ]+\\.zip)"'],'max_hops':6,'follow_redirects':True,'timeout':10}
class Response(io.BytesIO):
    def __init__(self,data,mime='text/html'):super().__init__(data);self.h={'Content-Type':mime,'Content-Length':str(len(data))}
    def getheader(self,k,default=None):return self.h.get(k,default)
class FakeClient:
    def __init__(self,config,entries):self.config=config;self.entries=entries;self.calls=[]
    @contextlib.contextmanager
    def get(self,url):
        self.calls.append(url);p.exact_url(url,self.config);yield url,Response(*self.entries[url])
class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.c=p.validate(BASE);self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=pathlib.Path(self.temp.name)
    def test_multi_hop_regex_and_script(self):
        start=p.game_url(self.c,'auto',game='test');self.assertEqual(start,'https://example.test/windows/test')
        entries={start:(b'<a class="download" href="/download">files</a>','text/html'),'https://example.test/download':(b'<script>const file="https://cdn.example.test/own.zip";</script>','text/html')}
        client=FakeClient(self.c,entries);self.assertEqual(p.resolve(self.c,start,client),'https://cdn.example.test/own.zip');self.assertEqual(len(client.calls),2)
        client=FakeClient(self.c,{start:(b'<a href="/own.zip">file</a>','text/html')});self.assertEqual(p.resolve(self.c,start,client),'https://example.test/own.zip')
    def test_reject_ambiguous_offhost_and_no_license(self):
        start='https://example.test/page';cases=[b'<a href="https://other.invalid/file.zip">other</a>',b'<a href="/a.zip">A</a><a href="/b.zip">B</a>']
        for body in cases:
            with self.assertRaises(p.ProviderError):p.resolve(self.c,start,FakeClient(self.c,{start:(body,'text/html')}))
        cfg=p.validate({**BASE,'required_license':{'css':'a[rel="license"]','attr':'href','values':['https://creativecommons.org/publicdomain/zero/1.0/']}})
        with self.assertRaises(p.ProviderError):p.resolve(cfg,start,FakeClient(cfg,{start:(b'<a href="/own.zip">file</a>','text/html')}))
        page=b'<a rel="license" href="https://creativecommons.org/publicdomain/zero/1.0/">CC0</a><a href="/own.zip">file</a>'
        self.assertEqual(p.resolve(cfg,start,FakeClient(cfg,{start:(page,'text/html')})),'https://example.test/own.zip')
    def test_config_and_local_address(self):
        for changes in ({'headers':{'Cookie':'x\r\ny'}},{'headers':{'Authorization':'secret'}},{'max_hops':500},{'base_url':'http://example.test'},{'selectors':[{'css':'a > span','attr':'href'}]}):
            with self.assertRaises(p.ProviderError):p.validate({**BASE,**changes})
        for url in ('file:///tmp/x','https://user@example.test/a','https://127.0.0.1/a','https://example.test:444/a'):
            with self.assertRaises(p.ProviderError):p.exact_url(url,self.c)
        with patch.object(p.socket,'getaddrinfo',return_value=[(2,1,6,'',('127.0.0.1',443))]):
            with self.assertRaisesRegex(p.ProviderError,'Private'):
                with p.Client(self.c).get('https://example.test/a'):pass
    def test_headers_redirect_and_http_error(self):
        calls=[]
        class R:
            def __init__(self,status,headers):self.status=status;self.headers=headers
            def getheader(self,k,d=None):return self.headers.get(k,d)
        class Conn:
            def __init__(self,host,*a,**kw):self.host=host
            def request(self,method,path,headers):calls.append((self.host,method,path,dict(headers)))
            def getresponse(self):return R(302,{'Location':'https://cdn.example.test/file.zip'}) if self.host=='example.test' else R(200,{})
            def close(self):pass
        class Context:
            def wrap_socket(self,sock,server_hostname):return sock
        config=p.validate({**BASE,'headers':{'Cookie':'local=fixture','Referer':'https://example.test/own','User-Agent':'AnberHub fixture'}})
        with patch.object(p.socket,'getaddrinfo',return_value=[(2,1,6,'',('93.184.216.34',443))]),patch.object(p.socket,'create_connection',return_value=object()),patch.object(p.http.client,'HTTPSConnection',Conn),patch.object(p.ssl,'create_default_context',return_value=Context()):
            with p.Client(config).get('https://example.test/source') as (url,r):self.assertEqual(url,'https://cdn.example.test/file.zip')
            self.assertEqual(calls[0][3]['Cookie'],'local=fixture');self.assertNotIn('Cookie',calls[1][3]);self.assertEqual(calls[1][3]['Referer'],'https://example.test/own');self.assertEqual(calls[1][3]['User-Agent'],'AnberHub fixture')
            with self.assertRaisesRegex(p.ProviderError,'Redirect disabled'):
                with p.Client({**config,'follow_redirects':False}).get('https://example.test/source'):pass
            with patch.object(Conn,'getresponse',return_value=R(403,{})):
                with self.assertRaisesRegex(p.ProviderError,'HTTP 403'):
                    with p.Client(config).get('https://example.test/source'):pass
    def test_optional_capture_and_non_string(self):
        self.assertEqual(list(p.pattern_values([r'x(?:=(https://example\.test/own\.zip))?'], 'x x=https://example.test/own.zip')), [['https://example.test/own.zip']])
        self.assertIsNone(p.choose([None, '', 123], 'https://example.test/', self.c, True))
        self.assertEqual(p.choose([None, '/own.zip'], 'https://example.test/', self.c, True), 'https://example.test/own.zip')

    def test_config_maintenance_and_boolean_attr(self):
        self.assertEqual(p.parse_configs(b'{"sources":[]}'), {})
        for key in ('name','license_note'):
            with self.assertRaises(p.ProviderError):p.validate({**BASE,key:'bad\nname'})
        self.assertEqual(p.validate({**BASE,'name':'Свои игры'})['name'],'Свои игры')
        self.assertEqual(list(p.Page('<a download href="/own.zip">file</a>').values([{'css':'a[download]','attr':'href'}])),[['/own.zip']])
        self.assertFalse(p.matches('a',{'download':None},'a[download="x"]'))

    def test_public_dns_fallback_and_referer(self):
        c=p.validate({**BASE,'headers':{'Referer':'https://cdn.example.test/page?private=1','Cookie':'local=fixture'}})
        with self.assertRaises(p.ProviderError):p.validate({**BASE,'headers':{'Referer':'https://other.invalid/page'}})
        addrs=[(10,1,6,'',('2606:4700:4700::1111',443,0,0)),(2,1,6,'',('93.184.216.34',443))]
        sock=Mock();ctx=Mock();ctx.wrap_socket.return_value=sock;conn=Mock();conn.getresponse.return_value=Response(b'synthetic');conn.getresponse.return_value.status=200
        with patch.object(p.socket,'getaddrinfo',return_value=addrs),patch.object(p.socket,'create_connection',side_effect=[OSError('unreachable'),sock]) as tcp,patch.object(p.http.client,'HTTPSConnection',return_value=conn),patch.object(p.ssl,'create_default_context',return_value=ctx):
            with p.Client(c).get('https://cdn.example.test/file.zip'):pass
            self.assertEqual(tcp.call_count,2);ctx.wrap_socket.assert_called_once_with(sock,server_hostname='cdn.example.test')
            self.assertEqual(conn.request.call_args.kwargs['headers']['Referer'],'https://cdn.example.test/page')
            self.assertNotIn('Cookie',conn.request.call_args.kwargs['headers'])
        bad=addrs+[(2,1,6,'',('127.0.0.1',443))]
        with patch.object(p.socket,'getaddrinfo',return_value=bad),patch.object(p.socket,'create_connection') as tcp:
            with self.assertRaisesRegex(p.ProviderError,'Private'):
                with p.Client(c).get('https://cdn.example.test/file.zip'):pass
            tcp.assert_not_called()

    def test_direct_port_and_zip_preflight(self):
        self.assertEqual(s.custom_url('https://example.test:443/own.zip'),'https://example.test:443/own.zip')
        with self.assertRaises(ValueError):s.custom_url('https://example.test:444/own.zip')
        archive=self.root/'safe.zip';out=self.root/'out';out.mkdir()
        with zipfile.ZipFile(archive,'w') as z:z.writestr('Game/Data.rsdk',b'fixture')
        with patch.object(zipfile,'_EndRecData',None):
            s.preflight_zip(archive)
        s.extract_custom(archive,out)
        self.assertEqual((out/'Game'/'Data.rsdk').read_bytes(),b'fixture')
        raw=bytearray(archive.read_bytes());e=raw.rfind(b'PK\x05\x06')
        raw[e+12:e+16]=(16*1024*1024+1).to_bytes(4,'little')
        bad=self.root/'bad.zip';bad.write_bytes(raw)
        with self.assertRaises(ValueError):s.preflight_zip(bad)

    def test_qr_ansi_and_blank(self):
        q=s.QrCollector();q.feed('\x1b[32mUse the Steam Mobile App to sign in with this QR code:\x1b[0m\n')
        rows=[' '*42]+['  '+'██'*19+'  ']*19+[' '*42]
        for row in rows[:-1]:
            self.assertIsNone(q.feed('\x1b[32m'+row+'\x1b[0m\n'))
            self.assertIsNone(q.feed('\n'))
        self.assertEqual(len(q.feed(rows[-1]+'\n')),21)

    def test_bridge_rejects_unrelated_request_then_accepts_once(self):
        import http.client, socket
        Original=http.client.HTTPConnection
        wrong=[]
        def connection(host,port,*args,**kwargs):
            with socket.create_connection((host,port),timeout=2) as outsider:
                outsider.sendall((f'POST /install HTTP/1.1\r\nHost: {host}:{port}\r\nContent-Length: 2\r\nAuthorization: Bearer invalid\r\nConnection: close\r\n\r\n{{}}').encode('ascii'))
                wrong.append(outsider.recv(1024))
            return Original(host,port,*args,**kwargs)
        seen=[];request={'sourceConfig':'demo','gameUrl':'auto','targetDir':'synthetic'}
        with patch.object(http.client,'HTTPConnection',side_effect=connection):
            self.assertEqual(source_bridge.run(request,lambda data:seen.append(data) or 'ok'),'ok')
        self.assertIn(b'403',wrong[0]);self.assertEqual(seen,[request])

    @unittest.skipUnless(hasattr(os,'fork'),'POSIX fork required')
    def test_archive_timeout(self):
        import time
        start=time.monotonic()
        with patch.object(archive_reader,'DECOMPRESSION_TIMEOUT',.15),patch.object(archive_reader,'unpack',side_effect=lambda *a,**kw:time.sleep(10)):
            with self.assertRaisesRegex(ValueError,'decompression timed out'):
                archive_reader.unpack_bounded(self.root/'a.7z',self.root)
        self.assertLess(time.monotonic()-start,3)

    def test_no_destination_before_config_and_safe_errors(self):
        app=self.root/'anberhub';app.mkdir();ports=self.root/'ports';ports.mkdir()
        recipe=s.RECIPES['pm:sonic.mania.zip'];status=s.Status(app/'.store-status')
        with patch.object(s,'destination') as destination:
            with self.assertRaisesRegex(ValueError,'Import sources.json first'):
                s.provider_download(app,ports,recipe,status,'parser:demo|auto')
            (app/'sources.json').write_text('{"sources":[]}')
            with self.assertRaisesRegex(ValueError,'Source ID not present'):
                s.provider_download(app,ports,recipe,status,'parser:demo|auto')
            destination.assert_not_called()
        self.assertEqual(s.safe_error_reason(ValueError('7z or RAR decompression timed out')),'7z or RAR decompression timed out')
        self.assertNotIn('secret',s.safe_error_reason(ValueError('secret token in URL')))
        with patch.object(s,'provider_download',side_effect=TypeError('private token')):
            self.assertEqual(s.main(['parser',str(app),str(ports),'pm:sonic.mania.zip','parser:demo|auto']),1)
        self.assertNotIn('private token',status.path.read_text())

    def test_custom_html_is_not_zip(self):
        app=self.root/'anberhub';app.mkdir();ports=self.root/'ports';ports.mkdir();(ports/'sonicmania').mkdir()
        class Html(io.BytesIO):
            headers={}
            def geturl(self):return 'https://example.test/own.zip'
        opener=Mock();opener.open.return_value=Html(b'<html>not an archive</html>')
        with patch.object(s.urllib.request,'build_opener',return_value=opener):
            self.assertEqual(s.main(['custom',str(app),str(ports),'pm:sonic.mania.zip','https://example.test/own.zip']),1)
        self.assertIn('Downloaded file is not ZIP',(app/'.store-status').read_text())

    def test_bridge_and_provider_install(self):
        self.assertEqual(source_bridge.run({'sourceConfig':'demo','gameUrl':'auto','targetDir':'synthetic'},lambda d:d['sourceConfig']),'demo')
        app=self.root/'anberhub';app.mkdir();ports=self.root/'ports';ports.mkdir();dest=ports/'sonicmania';dest.mkdir()
        (app/'sources.json').write_text(json.dumps({'sources':[BASE]}));archive=io.BytesIO()
        with zipfile.ZipFile(archive,'w') as z:z.writestr('Game/Data.rsdk',b'fixture archive only')
        start='https://example.test/page';final='https://cdn.example.test/own.zip';entries={start:(f'<a href="{final}">archive</a>'.encode(),'text/html'),final:(archive.getvalue(),'application/zip')}
        args=['parser',str(app),str(ports),'pm:sonic.mania.zip','parser:demo|'+start]
        with patch.object(p,'Client',side_effect=lambda cfg:FakeClient(cfg,entries)):
            self.assertEqual(s.main(args),0);self.assertEqual((dest/'Data.rsdk').read_bytes(),b'fixture archive only')
            (dest/'Data.rsdk').write_bytes(b'existing');self.assertEqual(s.main(args),1);self.assertEqual((dest/'Data.rsdk').read_bytes(),b'existing')
        self.assertEqual(list((app/'custom-cache').iterdir()),[])
    def test_import_local(self):
        app=self.root/'anberhub';app.mkdir();status=s.Status(app/'.store-status');(app/'sources.import.json').write_text(json.dumps({'sources':[BASE]}))
        s.import_source_config(app,status,'local');self.assertIn('demo',p.load_configs(app/'sources.json'))
        s.import_source_config(app,status,'local');self.assertIn('complete',status.path.read_text())
        (app/'sources.import.json').write_text(json.dumps({'sources':[{**BASE,'name':'different'}]}))
        with self.assertRaises(ValueError):s.import_source_config(app,status,'local')
    @unittest.skipUnless(ctypes.util.find_library('archive'),'libarchive absent')
    def test_7z_local(self):
        lib=C.CDLL(ctypes.util.find_library('archive'));P=C.c_void_p;I=C.c_int;S=C.c_char_p
        def f(n,r,*a):v=getattr(lib,n);v.restype=r;v.argtypes=a;return v
        def archive(path,member):
            a=f('archive_write_new',P)();e=f('archive_entry_new',P)()
            try:
                self.assertEqual(f('archive_write_set_format_7zip',I,P)(a),0);self.assertEqual(f('archive_write_open_filename',I,P,S)(a,os.fsencode(path)),0)
                f('archive_entry_set_pathname',None,P,S)(e,member);f('archive_entry_set_size',None,P,C.c_int64)(e,7);f('archive_entry_set_filetype',None,P,C.c_uint)(e,0o100000);f('archive_entry_set_perm',None,P,I)(e,0o644)
                self.assertEqual(f('archive_write_header',I,P,P)(a,e),0);self.assertEqual(f('archive_write_data',C.c_ssize_t,P,S,C.c_size_t)(a,b'fixture',7),7);self.assertEqual(f('archive_write_close',I,P)(a),0)
            finally:f('archive_entry_free',None,P)(e);f('archive_write_free',I,P)(a)
        path=self.root/'good.7z';archive(path,b'Game/Data.rsdk');out=self.root/'data';out.mkdir()
        archive_reader.unpack_bounded(path,out,safe_component=s.core.safe_component,max_files=100,max_bytes=1024)
        self.assertEqual((out/'Game'/'Data.rsdk').read_bytes(),b'fixture')
        class OlderLib:
            def __getattr__(self,name):
                if name=='archive_read_support_format_rar5':raise AttributeError(name)
                return getattr(lib,name)
        fallback=self.root/'oldlib';fallback.mkdir()
        with patch.object(archive_reader.C,'CDLL',return_value=OlderLib()):
            archive_reader.unpack(path,fallback,safe_component=s.core.safe_component,max_files=100,max_bytes=1024)
        self.assertEqual((fallback/'Game'/'Data.rsdk').read_bytes(),b'fixture')
        bad=self.root/'bad.7z';archive(bad,b'../outside');out2=self.root/'bad';out2.mkdir()
        with self.assertRaises(ValueError):archive_reader.unpack(bad,out2,safe_component=s.core.safe_component,max_files=100,max_bytes=1024)
        self.assertFalse((self.root/'outside').exists())

class AjaxProviderTests(unittest.TestCase):
    """No live HTTP or downloads: exercise generic documented APIs with test doubles."""
    start='https://example.test/library/item'
    detail='https://example.test/library/detail?private=query'
    final='https://cdn.example.test/fixture.zip?signature=synthetic'
    nonce='alpha&extra=bad/path'

    def steps(self):
        return [
            {'url':'{base_url}/api/reserve','method':'POST','form':'operation=reserve',
             'headers':{'X-Requested-With':'XMLHttpRequest','Origin':'{base_url}','Referer':'{current_url}'},
             'response_json':True,'capture_regex':r'"nonce"\s*:\s*"([^"]+)"','capture_name':'nonce',
             'delay_from_regex':r'"wait"\s*:\s*(-?\d+)','delay_default':5},
            {'url':'{base_url}/api/retrieve/{nonce}','method':'POST','form':'nonce={nonce}',
             'headers':{'Origin':'{base_url}','Referer':'{current_url}'},'response_json':True,
             'extract_regex':r'"archive"\s*:\s*"([^"]+)"','extract_unescape':True}
        ]

    def config(self,steps=None,**changes):
        return p.validate({**BASE,'ajax_steps':self.steps() if steps is None else steps,**changes})

    def fixture(self,c,first=None,second=None,detail=None):
        # The archive URL is only returned, never requested.
        owner=self
        class APIClient(FakeClient):
            def __init__(self):
                super().__init__(c,{
                    owner.start:(f'<a class="download" href="{owner.detail}">details</a>'.encode(),'text/html'),
                    owner.detail:(detail if detail is not None else b'<p>Authorized API data</p>','text/html')})
                self.posts=[]
                self.replies=iter([
                    first if first is not None else json.dumps({'nonce':owner.nonce,'wait':3}).encode(),
                    second if second is not None else json.dumps({'archive':owner.final}).replace('/','\\/').encode()
                ])
            @contextlib.contextmanager
            def post(self,url,form,extra_headers):
                p.exact_url(url,self.config)
                self.posts.append((url,form,dict(extra_headers)))
                yield url,Response(next(self.replies),'application/json')
        return APIClient()

    def test_ajax_resolves_generic_two_step_api(self):
        from urllib.parse import parse_qs, quote
        c=self.config();client=self.fixture(c);progress=[]
        with patch.object(p.time,'sleep') as sleep:
            self.assertEqual(p.resolve(c,self.start,client,progress.append),self.final)
        self.assertEqual(client.calls,[self.start,self.detail])
        self.assertEqual(len(client.posts),2)
        first,second=client.posts
        self.assertEqual(first[0],'https://example.test/api/reserve')
        self.assertEqual(parse_qs(first[1]),{'operation':['reserve']})
        self.assertEqual(first[2]['X-Requested-With'],'XMLHttpRequest')
        self.assertEqual(first[2]['Origin'],'https://example.test')
        self.assertEqual(first[2]['Referer'],'https://example.test/library/detail')
        self.assertEqual(second[0],'https://example.test/api/retrieve/'+quote(self.nonce,safe=''))
        self.assertEqual(parse_qs(second[1]),{'nonce':[self.nonce]})
        sleep.assert_called_once_with(3)
        self.assertGreaterEqual(len(progress),2)
        self.assertFalse(any(self.nonce in message for message in progress))

    def test_ajax_default_delay_and_invalid_delay(self):
        c=self.config();client=self.fixture(c,first=json.dumps({'nonce':self.nonce}).encode())
        with patch.object(p.time,'sleep') as sleep:
            self.assertEqual(p.resolve(c,self.start,client),self.final)
        sleep.assert_called_once_with(5)
        for wait in (-1,61):
            with self.subTest(wait=wait):
                client=self.fixture(c,first=json.dumps({'nonce':self.nonce,'wait':wait}).encode())
                with patch.object(p.time,'sleep') as sleep:
                    with self.assertRaises(p.ProviderError):p.resolve(c,self.start,client)
                sleep.assert_not_called();self.assertEqual(len(client.posts),1)

    def test_ajax_json_invalid_large_or_missing_capture_fail_closed(self):
        c=self.config()
        for body,message in (
            (b'not JSON with private secret','AJAX JSON parse failed'),
            (b'x'*(p.MAX_PAGE+1),'AJAX response too large'),
            (b'{"unrelated":"private secret"}','AJAX step failed')):
            with self.subTest(message=message):
                client=self.fixture(c,first=body)
                with patch.object(p.time,'sleep') as sleep:
                    with self.assertRaisesRegex(p.ProviderError,message) as error:p.resolve(c,self.start,client)
                self.assertNotIn('private secret',str(error.exception))
                self.assertEqual(len(client.posts),1);sleep.assert_not_called()

    def test_ajax_configuration_rejects_bad_templates_headers_and_limits(self):
        for changed in (
            {'url':'https://outside.invalid/api/reserve'},
            {'url':'http://example.test/api/reserve'},
            {'url':'https://example.test:444/api/reserve'},
            {'method':'GET'},
            {'form':'nonce={unknown}'},
            {'headers':{'Referer':'https://outside.invalid/path'}},
            {'headers':{'Origin':'https://outside.invalid'}},
            {'headers':{'Authorization':'private secret'}},
            {'headers':{'Cookie':'private secret'}},
            {'capture_regex':'(x)(y)'},
            {'delay_from_regex':'(x)(y)'},
            {'delay_default':61},
            {'delay_default':-1},
            {'response_json':'yes'},
        ):
            with self.subTest(changed=changed):
                steps=self.steps();steps[0].update(changed)
                with self.assertRaises(p.ProviderError):self.config(steps)
        steps=self.steps();steps[1]['extract_regex']='(x)(y)'
        with self.assertRaises(p.ProviderError):self.config(steps)
        with self.assertRaises(p.ProviderError):self.config(self.steps()*3)

    def test_ajax_required_license_and_direct_link_precedence(self):
        c=self.config(required_license={'css':'a[rel="license"]','attr':'href',
            'values':['https://creativecommons.org/publicdomain/zero/1.0/']})
        client=self.fixture(c)
        with self.assertRaises(p.ProviderError):p.resolve(c,self.start,client)
        self.assertEqual(client.posts,[])
        c=self.config();client=self.fixture(c,detail=b'<a href="/fixture.zip">direct fixture</a>')
        self.assertEqual(p.resolve(c,self.start,client),'https://example.test/fixture.zip')
        self.assertEqual(client.posts,[])

    def test_ajax_rejects_extracted_offhost_and_non_archive(self):
        c=self.config()
        for url in ('https://outside.invalid/fixture.zip','https://cdn.example.test/text',
                    'https://cdn.example.test:444/fixture.zip','http://cdn.example.test/fixture.zip'):
            with self.subTest(url=url):
                client=self.fixture(c,second=json.dumps({'archive':url}).encode())
                with patch.object(p.time,'sleep'):
                    with self.assertRaises(p.ProviderError):p.resolve(c,self.start,client)
                self.assertEqual(len(client.posts),2)

    def test_ajax_cancel_propagates_during_sleep(self):
        c=self.config();client=self.fixture(c)
        with patch.object(p.time,'sleep',side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):p.resolve(c,self.start,client)
        self.assertEqual(len(client.posts),1)

    @unittest.skipUnless(os.name=='posix','POSIX SIGTERM interruption required')
    def test_ajax_sigterm_interrupts_real_sleep(self):
        import signal, threading, time
        c=self.config();client=self.fixture(c)
        old=signal.signal(signal.SIGTERM,lambda *_: (_ for _ in ()).throw(InterruptedError()))
        timer=threading.Timer(.15,lambda:os.kill(os.getpid(),signal.SIGTERM))
        start=time.monotonic();timer.start()
        try:
            with self.assertRaises(InterruptedError):p.resolve(c,self.start,client)
        finally:
            timer.cancel();timer.join();signal.signal(signal.SIGTERM,old)
        self.assertEqual(len(client.posts),1)
        self.assertLess(time.monotonic()-start,2.5)


    def test_ajax_store_install_atomic_status_and_error_redaction(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            root=pathlib.Path(td);app=root/'anberhub';app.mkdir();ports=root/'ports';ports.mkdir()
            dest=ports/'sonicmania';dest.mkdir()
            cfg={**BASE,'ajax_steps':self.steps()}
            (app/'sources.json').write_text(json.dumps({'sources':[cfg]}))
            client=self.fixture(p.validate(cfg))
            archive=io.BytesIO()
            with zipfile.ZipFile(archive,'w') as z:z.writestr('Game/Data.rsdk',b'authorized synthetic archive data')
            client.entries[self.final]=(archive.getvalue(),'application/zip')
            args=['parser',str(app),str(ports),'pm:sonic.mania.zip','parser:demo|'+self.start]
            with patch.object(p,'Client',return_value=client),patch.object(p.time,'sleep'):
                self.assertEqual(s.main(args),0)
            status=app/'.store-status'
            self.assertIn('complete',status.read_text())
            self.assertEqual((dest/'Data.rsdk').read_bytes(),b'authorized synthetic archive data')
            self.assertEqual(client.calls,[self.start,self.detail,self.final])
            self.assertEqual(len(client.posts),2)
            self.assertNotIn(self.nonce,status.read_text())
            failed=self.fixture(p.validate(cfg),first=b'bad JSON private secret token')
            with patch.object(p,'Client',return_value=failed),patch.object(p.time,'sleep'):
                self.assertEqual(s.main(args),1)
            message=status.read_text()
            self.assertIn('error',message);self.assertIn('AJAX JSON parse failed',message)
            self.assertNotIn('private secret token',message)
            self.assertEqual((dest/'Data.rsdk').read_bytes(),b'authorized synthetic archive data')
            self.assertEqual(list((app/'custom-cache').iterdir()),[])


    def test_post_transport_tls_pinning_headers_and_distinct_budget(self):
        c=self.config(headers={'Cookie':'local=fixture','User-Agent':'Synthetic API fixture'})
        sock=Mock();ctx=Mock();ctx.wrap_socket.return_value=sock
        conn=Mock();response=Mock(status=200);response.getheader.side_effect=lambda k,d=None:d
        conn.getresponse.return_value=response
        dns=[(2,1,6,'',('93.184.216.34',443))]
        with patch.object(p.socket,'getaddrinfo',return_value=dns) as lookup,patch.object(p.socket,'create_connection',return_value=sock) as tcp,patch.object(p.http.client,'HTTPSConnection',return_value=conn),patch.object(p.ssl,'create_default_context',return_value=ctx):
            client=p.Client(c);initial=client.remaining
            for i in range(4):
                url='https://cdn.example.test/api/fixture'
                with client.post(url,'nonce=fixture',{'Origin':'https://example.test','Referer':'https://example.test/library/private?secret=x','X-Requested-With':'XMLHttpRequest'}) as (final,r):
                    self.assertEqual(final,url);self.assertIs(r,response)
            self.assertEqual(client.remaining,initial);self.assertEqual(client.post_remaining,0)
            self.assertEqual(tcp.call_count,4);self.assertEqual(ctx.wrap_socket.call_count,4)
            self.assertTrue(all(call.kwargs['server_hostname']=='cdn.example.test' for call in ctx.wrap_socket.call_args_list))
            self.assertTrue(all(call.args[0]==('93.184.216.34',443) for call in tcp.call_args_list))
            self.assertTrue(all(call.args[0]=='cdn.example.test' for call in lookup.call_args_list))
            request=conn.request.call_args
            method,path=request.args[:2];body=request.kwargs.get('body',request.args[2] if len(request.args)>2 else None)
            headers=request.kwargs.get('headers',request.args[3] if len(request.args)>3 else {})
            self.assertEqual((method,path),('POST','/api/fixture'))
            self.assertEqual(body,b'nonce=fixture')
            self.assertEqual(str(headers['Content-Length']),str(len(body)))
            self.assertEqual(headers['Content-Type'],'application/x-www-form-urlencoded')
            self.assertEqual(headers['Referer'],'https://example.test/library/private')
            self.assertEqual(headers['Origin'],'https://example.test')
            self.assertNotIn('Cookie',headers)
            with self.assertRaises(p.ProviderError):
                with client.post(url,'nonce=fixture',{}):pass
            self.assertEqual(tcp.call_count,4)
            with client.get('https://example.test/library/item'):pass
            self.assertEqual(client.remaining,initial-1)

    def test_post_rejects_private_dns_and_offhost_without_connecting(self):
        c=self.config()
        with patch.object(p.socket,'getaddrinfo',return_value=[(2,1,6,'',('93.184.216.34',443)),(2,1,6,'',('127.0.0.1',443))]),patch.object(p.socket,'create_connection') as connect:
            with self.assertRaises(p.ProviderError):
                with p.Client(c).post('https://example.test/api/fixture','nonce=fixture',{}):pass
            connect.assert_not_called()
        with patch.object(p.socket,'getaddrinfo') as lookup:
            with self.assertRaises(p.ProviderError):
                with p.Client(c).post('https://outside.invalid/api/fixture','nonce=fixture',{}):pass
            lookup.assert_not_called()

    def test_post_redirect_budget_and_cross_origin_refusal(self):
        c=self.config()
        def response(status,location=None):
            r=Mock(status=status)
            r.getheader.side_effect=lambda k,d=None:location if k=='Location' else d
            return r
        for location,expected_calls in (
            ('https://outside.invalid/api/next',1),
            ('https://cdn.example.test/api/next',1),
            ('https://example.test/api/next',4)):
            with self.subTest(location=location):
                conn=Mock();conn.getresponse.return_value=response(307,location)
                with patch.object(p.socket,'getaddrinfo',return_value=[(2,1,6,'',('93.184.216.34',443))]),patch.object(p.socket,'create_connection',return_value=Mock()) as connect,patch.object(p.http.client,'HTTPSConnection',return_value=conn),patch.object(p.ssl,'create_default_context',return_value=Mock()):
                    client=p.Client(c);initial=client.remaining
                    with self.assertRaises(p.ProviderError):
                        with client.post('https://example.test/api/fixture','nonce=fixture',{}):pass
                    self.assertEqual(connect.call_count,expected_calls)
                    self.assertEqual(client.remaining,initial)
                    self.assertEqual(client.post_remaining,4-expected_calls)

if __name__=='__main__':unittest.main()
