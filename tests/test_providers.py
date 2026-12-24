#!/usr/bin/env python3
"""Offline provider tests: synthetic HTML/archives; no external game downloads."""
import contextlib, ctypes as C, ctypes.util, io, json, os, pathlib, sys, tempfile, unittest, zipfile
from unittest.mock import patch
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
            self.assertEqual(calls[0][3]['Cookie'],'local=fixture');self.assertNotIn('Cookie',calls[1][3]);self.assertNotIn('Referer',calls[1][3]);self.assertEqual(calls[1][3]['User-Agent'],'AnberHub fixture')
            with self.assertRaisesRegex(p.ProviderError,'Redirect disabled'):
                with p.Client({**config,'follow_redirects':False}).get('https://example.test/source'):pass
            with patch.object(Conn,'getresponse',return_value=R(403,{})):
                with self.assertRaisesRegex(p.ProviderError,'HTTP 403'):
                    with p.Client(config).get('https://example.test/source'):pass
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
        bad=self.root/'bad.7z';archive(bad,b'../outside');out2=self.root/'bad';out2.mkdir()
        with self.assertRaises(ValueError):archive_reader.unpack(bad,out2,safe_component=s.core.safe_component,max_files=100,max_bytes=1024)
        self.assertFalse((self.root/'outside').exists())
if __name__=='__main__':unittest.main()
