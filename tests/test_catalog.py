import json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from sync_catalog import portmaster,oldbits,write_catalog,package_url,port_art
class Tests(unittest.TestCase):
    def test_portmaster(self):
        raw={"ports":{"demo.zip":{"name":"demo.zip","attr":{"title":" Demo\nGame","rtr":True,"avail":["rg40xx-h:ALL"]},"source":{"url":"https://github.com/PortsMaster/PortMaster-New/releases/download/test/demo.zip","size":20,"md5":"a"*32}}}}
        r=portmaster(json.dumps(raw).encode())
        self.assertEqual(r[0]["title"],"Demo Game")
        self.assertEqual(r[0]["package"],"demo.zip")
        self.assertFalse(package_url("https://github.com.evil.example/PortsMaster/PortMaster-New/releases/download/x/demo.zip","demo.zip"))
        self.assertFalse(package_url("https://github.com/PortsMaster/PortMaster-New/releases/download/x/demo.zip","../demo.zip"))
        raw["ports"]["demo.zip"]["source"]["url"]="https://example.com/demo.zip"
        self.assertEqual(portmaster(json.dumps(raw).encode())[0]["url"],"")
    def test_port_art(self):
        url="https://github.com/PortsMaster/PortMaster-New/releases/download/test/demo.zip"
        self.assertEqual(port_art("demo.zip",url,{"image":{"covers":["cover.png"]}}),"https://raw.githubusercontent.com/PortsMaster/PortMaster-New/refs/heads/main/ports/demo/cover.png")
        self.assertTrue(port_art("demo.zip",url,{"image":{"covers":["../unsafe.png"],"screenshot":"shot.jpg"}}).endswith("/demo/shot.jpg"))
        self.assertEqual(port_art("demo.zip","",{"image":{"covers":["cover.png"]}}),"")
    def test_oldbits(self):
        r=oldbits(b'<ul><li><a href="/games/example">Example &amp; More</a> (Xbox, Coming soon)</li><li><a href="/games/secret">???</a> (PC)</li></ul>')
        self.assertEqual(len(r),1);self.assertEqual(r[0]["status"],"Coming soon");self.assertEqual(r[0]["url"],"")
        with tempfile.TemporaryDirectory() as d:
            write_catalog(r,Path(d));self.assertEqual(json.loads((Path(d)/"catalog.json").read_text())["entries"][0]["id"],"ob:example")
            self.assertTrue((Path(d)/"catalog.tsv").read_text().startswith("ANBERHUB\t1"))
    def test_oldbits_available_is_metadata_only(self):
        r=oldbits(b'<li><a href="/games/example">Example</a> (Xbox)</li>')
        self.assertEqual(r[0]["status"],"Available")
        self.assertEqual(r[0]["package"],"")
        self.assertEqual(r[0]["url"],"")
    def test_deokma_catalog(self):
        from sync_catalog import deokma_ports
        import hashlib
        entries=deokma_ports()
        self.assertEqual(len(entries),5)
        by_id={e["id"]:e for e in entries}
        self.assertEqual(set(by_id),{"deokma:everlastingsummer","deokma:sonicdx","deokma:graveyardkeeper","deokma:tinybunny","deokma:harrypotter"})
        for key in ("deokma:graveyardkeeper","deokma:tinybunny","deokma:harrypotter"):
            self.assertEqual(by_id[key]["url"],"")
        e=by_id["deokma:everlastingsummer"]
        raw=(Path(__file__).resolve().parents[1]/"docs/download/ports/everlastingsummer.zip").read_bytes()
        self.assertEqual(len(raw),e["size"])
        self.assertEqual(hashlib.sha256(raw).hexdigest(),e["checksum"])
        import zipfile
        e=by_id["deokma:sonicdx"]
        assets=Path(__file__).resolve().parents[1]/"docs/download/ports"
        raw=(assets/e["package"]).read_bytes()
        self.assertEqual(len(raw),e["size"])
        self.assertEqual(hashlib.sha256(raw).hexdigest(),e["checksum"])
        self.assertEqual(e["url"],"https://deokma.github.io/AnberHub/download/ports/"+e["package"])
        with zipfile.ZipFile(assets/e["package"]) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.read("sonicdx/sonic-dx.aarch64"),(assets/"sonic-dx-r12-ui-cache.aarch64").read_bytes())
        self.assertTrue((assets/"sonicdx-muos-r12-ui-cache-source.tar.gz").is_file())


# Independent authorized-source metadata fixtures. No network or ROM payloads.
import contextlib, io
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"device"))
import providers as p
import rom_sources

class FixtureClient:
    def __init__(self,pages):self.pages=pages;self.calls=[]
    @contextlib.contextmanager
    def get(self,url):
        self.calls.append(url)
        body=self.pages[url].encode()
        class Response(io.BytesIO):
            def getheader(self,k,default=None):return 'text/html' if k=='Content-Type' else default
        yield url,Response(body)

class SourceCatalogTests(unittest.TestCase):
    def config(self,**changes):
        config={'id':'fixture-library','name':'Authorized test catalog','license_note':'Synthetic test only',
          'base_url':'https://example.test','platform_map':{'gb':'handheld','snes':'sixteen-bit','psx':'disc'},
          'catalog':{'list_url':'{base_url}/library/{system_slug}/','next_page_regex':r'<link rel="next" href="([^"]+)"',
                     'item_regex':r'<a class="item" href="([^"]+)">([^<]+)</a>',
                     'item_url_group':1,'item_title_group':2,'max_pages':3,'max_items':10,'timeout':5}}
        return {**config,**changes}
    def entries(self,system):
        slug={'gb':'handheld','snes':'sixteen-bit','psx':'disc'}[system]
        url='https://example.test/library/'+slug+'/'
        return url,FixtureClient({url:f'<a class="item" href="/title/{system}">Fixture {system}</a>'})
    def test_platform_slugs_and_filter(self):
        c=p.validate(self.config(system='nes'))
        self.assertNotIn('system',c)
        for sid in ('gb','snes','psx'):
            url,client=self.entries(sid)
            data=p.catalog(c,sid,client)
            self.assertEqual(client.calls,[url]);self.assertEqual(data['system'],sid)
            self.assertEqual(data['items'][0]['title'],'Fixture '+sid)
            self.assertTrue(rom_sources._eligible(c,sid))
        self.assertFalse(rom_sources._eligible(c,'gba'))
        with self.assertRaisesRegex(p.ProviderError,'System not supported by source'):p.catalog(c,'gba',FixtureClient({}))
    def test_cache_scoped_ttl_refresh_and_failure(self):
        c=p.validate(self.config())
        with tempfile.TemporaryDirectory() as d:
            app=Path(d);_,gb=self.entries('gb');_,snes=self.entries('snes')
            one=p.catalog_cached(app,c,'gb',client=gb,now=100000)
            two=p.catalog_cached(app,c,'snes',client=snes,now=100001)
            paths=app/'catalog-cache'
            a=paths/'fixture-library-gb.json';b=paths/'fixture-library-snes.json'
            original=a.read_bytes();other=b.read_bytes()
            self.assertNotEqual(one['system'],two['system'])
            self.assertEqual(p.catalog_cached(app,c,'gb',client=FixtureClient({}),now=100002),one)
            self.assertEqual(a.read_bytes(),original);self.assertEqual(b.read_bytes(),other)
            _,fresh=self.entries('gb')
            p.catalog_cached(app,c,'gb',client=fresh,now=100000+p.CATALOG_TTL)
            self.assertEqual(len(fresh.calls),1)
            _,fresh=self.entries('gb')
            p.catalog_cached(app,c,'gb',refresh=True,client=fresh,now=100001+p.CATALOG_TTL)
            self.assertEqual(len(fresh.calls),1);self.assertEqual(b.read_bytes(),other)
            before=a.read_bytes()
            with self.assertRaises(KeyError):p.catalog_cached(app,c,'gb',refresh=True,client=FixtureClient({}),now=200000)
            self.assertEqual(a.read_bytes(),before)
    def test_single_scope_fallback_and_invalid(self):
        c=p.validate(self.config(platform_map={},system='gb'))
        url='https://example.test/library/gb/'
        self.assertEqual(p.catalog(c,'gb',FixtureClient({url:'<a class="item" href="/title/gb">Fixture</a>'}))['last_url'],url)
        self.assertFalse(p.source_supports(c,'psx'))
        with self.assertRaisesRegex(p.ProviderError,'Invalid catalog'):p.validate(self.config(platform_map={}))
        with self.assertRaisesRegex(p.ProviderError,'Invalid catalog platform map'):p.validate(self.config(platform_map={'unknown':'valid'}))
        with self.assertRaises(p.ProviderError):p.validate(self.config(platform_map={'gb':'../../invalid'}))
    def test_pagination_urls_and_limits(self):
        c=p.validate(self.config())
        url,_=self.entries('gb');nexturl=url+'?page=2'
        pages={url:'<a class="item" href="/title/a">One</a><a class="item" href="https://elsewhere.test/forbidden">Skip</a><link rel="next" href="?page=2">',
               nexturl:'<a class="item" href="/title/a">Duplicate</a><a class="item" href="/title/b">Two &amp; More</a>'}
        client=FixtureClient(pages)
        data=p.catalog(c,'gb',client)
        self.assertEqual(client.calls,[url,nexturl]);self.assertEqual([x['title'] for x in data['items']],['One','Two & More'])
        self.assertEqual(data['last_url'],url) # pagination query is not persisted
    def test_large_page_and_config_change(self):
        raw=self.config()
        raw['catalog']['max_items']=100
        c=p.validate(raw);url,_=self.entries('gb')
        body=''.join(f'<a class="item" href="/title/{i}">Title {i}</a>' for i in range(120))
        with tempfile.TemporaryDirectory() as d:
            app=Path(d);data=p.catalog_cached(app,c,'gb',client=FixtureClient({url:body}))
            self.assertEqual(len(data['items']),100)
            self.assertEqual(data['items'][-1]['title'],'Title 99')
            changed=p.validate({**raw,'name':'Different configuration'})
            self.assertIsNone(p.read_catalog_cache(app,changed,'gb'))
    def test_snapshot_filters_and_metadata_only(self):
        c=p.validate(self.config())
        with tempfile.TemporaryDirectory() as d:
            app=Path(d);(app/'sources.json').write_text(json.dumps({'sources':[c]}))
            _,client=self.entries('gb')
            p.catalog_cached(app,c,'gb',client=client)
            class Status:
                def write(self,*_):pass
            with patch.object(p,'Client',side_effect=AssertionError('unexpected network')):
                rom_sources.write_list(app,'gb',Status())
                raw=(app/'.rom-list.tsv').read_text()
                self.assertIn('scope\tfixture-library\tgb\t1',raw)
                self.assertIn('available\tfixture-library\tFixture gb\t0',raw)
                self.assertNotIn('https://',raw)
                rom_sources.write_list(app,'gba',Status())
                self.assertNotIn('source\tfixture-library\t',(app/'.rom-list.tsv').read_text())
    def test_cache_refuses_symlink(self):
        c=p.validate(self.config())
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);app=root/'app';app.mkdir();outside=root/'other';outside.mkdir()
            (app/'catalog-cache').symlink_to(outside,target_is_directory=True)
            _,client=self.entries('gb')
            with self.assertRaises(OSError):p.catalog_cached(app,c,'gb',client=client)
            self.assertEqual(list(outside.iterdir()),[])

if __name__=="__main__": unittest.main()
