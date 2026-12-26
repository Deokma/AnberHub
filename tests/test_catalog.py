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
        for key in ("deokma:graveyardkeeper","deokma:harrypotter"):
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
        e=by_id["deokma:tinybunny"]
        raw=(assets/e["package"]).read_bytes()
        self.assertEqual(len(raw),e["size"])
        self.assertEqual(hashlib.sha256(raw).hexdigest(),e["checksum"])
        self.assertEqual(e["url"],"https://deokma.github.io/AnberHub/download/ports/tinybunny.zip")
        self.assertEqual(e["kind"],"Bring your own game files")
        with zipfile.ZipFile(assets/e["package"]) as z:
            self.assertIsNone(z.testzip())
            self.assertIn("Tiny Bunny.sh",z.namelist())
            self.assertEqual([x for x in z.namelist() if x.startswith("tinybunny/game/")],["tinybunny/game/README.txt"])
            self.assertFalse(any(x.lower().endswith((".rpa",".rpyc",".ogg",".mp3",".wav",".squashfs")) for x in z.namelist()))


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
            self.assertIsNone(data['items'][0]['size'])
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
        with self.assertRaisesRegex(p.ProviderError,'Invalid catalog: no known systems in platform_map'):p.validate(self.config(platform_map={'unknown':'valid'}))
        with self.assertRaises(p.ProviderError):p.validate(self.config(platform_map={'gb':'../../invalid'}))
    def test_unknown_platform_entries_are_filtered_once(self):
        raw=self.config(platform_map={'gb':'handheld','unknown':'other','unmapped':'other'})
        with self.assertLogs(p.__name__,level='WARNING') as logs:
            c=p.parse_configs(json.dumps({'sources':[raw]}).encode())['fixture-library']
        self.assertEqual(c['platform_map'],{'gb':'handheld'})
        self.assertEqual(len(logs.output),1)
        self.assertIn("platform_map: skipped unknown system 'unknown'",logs.output[0])
        self.assertIn("skipped unknown system 'unmapped'",logs.output[0])
        self.assertIn('unknown',raw['platform_map'])
        self.assertFalse(p.source_supports(c,'unknown'))
        self.assertEqual(p.validate(c),c)
    def test_all_unknown_platforms_do_not_fall_back_to_system(self):
        with self.assertLogs(p.__name__,level='WARNING'):
            with self.assertRaisesRegex(p.ProviderError,'Invalid catalog: no known systems in platform_map'):
                p.validate(self.config(platform_map={'unknown':'safe'},system='gb'))
    def test_local_import_persists_only_normalized_platforms(self):
        import store_install
        with tempfile.TemporaryDirectory() as d:
            app=Path(d)
            source=app/'sources.import.json'
            source.write_text(json.dumps({'sources':[self.config(platform_map={'gb':'handheld','unknown':'other','genesis':'sixteen-bit'})]}))
            original=source.read_bytes()
            status=store_install.Status(app/'.store-status')
            with patch.object(p,'Client',side_effect=AssertionError('unexpected network')):
                with self.assertLogs(p.__name__,level='WARNING'):
                    store_install.import_source_config(app,status,'local')
                stored=json.loads((app/'sources.json').read_text())
                self.assertEqual(stored['sources'][0]['platform_map'],{'gb':'handheld','megadrive':'sixteen-bit'})
                self.assertEqual(source.read_bytes(),original)
                self.assertEqual(p.load_configs(app/'sources.json')['fixture-library']['platform_map'],stored['sources'][0]['platform_map'])
    def test_local_import_all_unknown_preserves_existing_file(self):
        import store_install
        with tempfile.TemporaryDirectory() as d:
            app=Path(d)
            (app/'sources.import.json').write_text(json.dumps({'sources':[self.config(platform_map={'unknown':'other'})]}))
            status=store_install.Status(app/'.store-status')
            with self.assertLogs(p.__name__,level='WARNING'):
                with self.assertRaisesRegex(p.ProviderError,'Invalid catalog: no known systems in platform_map') as error:
                    store_install.import_source_config(app,status,'local')
            self.assertFalse((app/'sources.json').exists())
            self.assertEqual(store_install.safe_error_reason(error.exception),'Invalid catalog: no known systems in platform_map')
    def test_platform_aliases_normalize_and_conflicts_fail(self):
        c=p.validate(self.config(platform_map={'genesis':'sixteen-bit','super-nintendo':'sfc','ps1':'disc','game-boy':'handheld'}))
        self.assertEqual(c['platform_map'],{'megadrive':'sixteen-bit','snes':'sfc','psx':'disc','gb':'handheld'})
        self.assertTrue(p.source_supports(c,'megadrive'))
        self.assertFalse(p.source_supports(c,'genesis'))
        self.assertEqual(p.validate(c),c)
        self.assertEqual(p.validate(self.config(platform_map={'genesis':'same','megadrive':'same'}))['platform_map'],{'megadrive':'same'})
        with self.assertRaisesRegex(p.ProviderError,'Conflicting catalog platform aliases'):
            p.validate(self.config(platform_map={'genesis':'one','megadrive':'two'}))
    def test_legacy_template_map_is_not_normalized(self):
        raw=self.config(platform_map={'PC':'windows','genesis':'legacy'})
        raw.pop('catalog')
        raw['game_url_template']='{base_url}/{platform}/{game}'
        c=p.validate(raw)
        self.assertEqual(c['platform_map'],raw['platform_map'])
        self.assertEqual(p.game_url(c,'auto',platform='PC',game='demo'),'https://example.test/windows/demo')
        with self.assertRaisesRegex(p.ProviderError,'Invalid platform map'):
            p.validate({**raw,'platform_map':{'PC':'../bad'}})
    def test_catalog_failure_reports_http_status_and_preserves_cache(self):
        import store_install
        with tempfile.TemporaryDirectory() as d:
            app=Path(d);cfg=p.validate(self.config())
            (app/'sources.json').write_text(json.dumps({'sources':[cfg]}))
            _,client=self.entries('gb')
            p.catalog_cached(app,cfg,'gb',client=client)
            path=app/'catalog-cache/fixture-library-gb.json';before=path.read_bytes()
            with patch.object(p,'catalog',side_effect=p.ProviderError('HTTP 403 from source')) as fetch:
                self.assertEqual(store_install.main(['catalog-refresh',str(app),'gb','fixture-library']),0)
                fetch.assert_called_once()
            self.assertIn('Catalog fetch failed - HTTP 403 from source',(app/'.store-status').read_text())
            self.assertEqual(path.read_bytes(),before)
            self.assertIn('available\tfixture-library\tFixture gb\t0',(app/'.rom-list.tsv').read_text())
    def test_catalog_error_reason_no_raw_details(self):
        import socket,ssl
        cases=[
            (p.ProviderError('HTTP 404 from source'),'HTTP 404 from source'),
            (p.ProviderError('Catalog response too large'),'Catalog response too large'),
            (socket.gaierror(-2,'private.local'),'Source DNS resolution failed'),
            (ssl.SSLCertVerificationError('private token'),'Source TLS certificate verification failed'),
            (TimeoutError('https://secret.test/?token=private'),'Source connection timed out'),
            (p.ProviderError('https://secret.test/?token=private'),'Catalog request or cache operation failed')
        ]
        for error,expected in cases:
            self.assertEqual(p.catalog_error_reason(error),expected)
    def test_selected_catalog_command_cache_and_no_network_on_repeat(self):
        import store_install
        raw=self.config()
        with tempfile.TemporaryDirectory() as d:
            app=Path(d);(app/'sources.json').write_text(json.dumps({'sources':[raw]}))
            url,client=self.entries('gb')
            with patch.object(p,'Client',return_value=client):
                self.assertEqual(store_install.main(['catalog',str(app),'gb','fixture-library']),0)
            self.assertEqual(client.calls,[url])
            self.assertTrue((app/'catalog-cache/fixture-library-gb.json').is_file())
            with patch.object(p,'Client',side_effect=AssertionError('unexpected network')):
                self.assertEqual(store_install.main(['catalog',str(app),'gb','fixture-library']),0)
            self.assertIn('available\tfixture-library\tFixture gb\t0',(app/'.rom-list.tsv').read_text())
    def test_catalog_get_only_for_license_checked_non_ajax_source(self):
        import store_install
        rule={'css':'meta[name="license"]','attr':'content','values':['CC0']}
        c=p.validate(self.config(required_license=rule))
        url,_=self.entries('gb')
        body='<meta name="license" content="CC0"><a class="item" href="/title/gb">Fixture gb</a>'
        with tempfile.TemporaryDirectory() as d:
            app=Path(d);(app/'sources.json').write_text(json.dumps({'sources':[c]}))
            data=p.catalog_cached(app,c,'gb',client=FixtureClient({url:body}))
            token=rom_sources.catalog_item_token(c,'gb',data['items'][0])
            self.assertTrue(rom_sources.catalog_downloadable(c,rom_sources.selected_system(app,'gb'),data['items'][0]))
            with patch.object(rom_sources,'download') as get:
                self.assertEqual(store_install.main(['catalog-get',str(app),'gb','fixture-library|'+token]),0)
                self.assertEqual(get.call_args.args[3],'parser:fixture-library|https://example.test/title/gb')
            with patch.object(rom_sources,'download',side_effect=AssertionError('unexpected download')):
                self.assertEqual(store_install.main(['catalog-get',str(app),'gb','fixture-library|'+'0'*64]),1)
                self.assertFalse(rom_sources.catalog_downloadable({**c,'required_license':None},rom_sources.selected_system(app,'gb'),data['items'][0]))
                # ajax_steps should prevent catalog download (requires license check)
                self.assertFalse(rom_sources.catalog_downloadable({**c,'ajax_steps':[{}]},rom_sources.selected_system(app,'gb'),data['items'][0]))
                # archive_patterns should allow catalog download (has resolve chain)
                self.assertTrue(rom_sources.catalog_downloadable({**c,'archive_patterns':['*.zip']},rom_sources.selected_system(app,'gb'),data['items'][0]))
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
    def batch_fixture(self,count=7):
        c=p.validate(self.config())
        url,_=self.entries('gb')
        pages={}
        for i in range(1,count+1):
            link=f'<link rel="next" href="?page={i+1}">' if i<count else ''
            page=url if i==1 else url+f'?page={i}'
            pages[page]=f'<a class="item" href="/title/{i}">Title {i}</a>'+link
        return c,url,pages

    def test_batch_resume_and_total_limit(self):
        c,url,pages=self.batch_fixture()
        client=FixtureClient(pages)
        first=p.catalog_batch(c,'gb',batch_pages=3,client=client)
        self.assertEqual(len(client.calls),3)
        self.assertEqual(first['next_url'],url+'?page=4')
        self.assertFalse(first['exhausted'])
        second=p.catalog_batch(c,'gb',batch_pages=3,max_pages_total=4,pages_loaded=3,
                               resume_from_url=first['next_url'],client=client)
        self.assertEqual(second['loaded_pages'],1)
        self.assertTrue(second['exhausted'])
        self.assertEqual(second['items'][0]['title'],'Title 4')

    def test_load_more_cache_append_and_refresh(self):
        c,url,pages=self.batch_fixture()
        with tempfile.TemporaryDirectory() as d:
            app=Path(d);client=FixtureClient(pages)
            first=p.catalog_cached(app,c,'gb',client=client,now=1000)
            self.assertEqual(len(first['items']),3)
            self.assertEqual(p.catalog_cached(app,c,'gb',client=FixtureClient({}),now=1001),first)
            second=p.catalog_cached(app,c,'gb',load_more=True,client=client,now=1002)
            self.assertEqual(len(second['items']),6)
            self.assertEqual(second['pages_loaded'],6)
            third=p.catalog_cached(app,c,'gb',load_more=True,client=client,now=1003)
            self.assertEqual(len(third['items']),7)
            self.assertTrue(third['exhausted'])
            fresh=p.catalog_cached(app,c,'gb',refresh=True,client=client,now=1004)
            self.assertEqual(len(fresh['items']),3)
            self.assertEqual(fresh['pages_loaded'],3)

    def test_load_more_cli_snapshot_has_no_urls(self):
        import store_install
        c,url,pages=self.batch_fixture()
        with tempfile.TemporaryDirectory() as d:
            app=Path(d);(app/'sources.json').write_text(json.dumps({'sources':[c]}))
            with patch.object(p,'Client',return_value=FixtureClient(pages)):
                self.assertEqual(store_install.main(['catalog',str(app),'gb','fixture-library']),0)
                self.assertIn('catalog-state\tfixture-library\t3\t1',(app/'.rom-list.tsv').read_text())
                self.assertEqual(store_install.main(['catalog-load-more',str(app),'gb','fixture-library']),0)
            raw=(app/'.rom-list.tsv').read_text()
            self.assertIn('catalog-state\tfixture-library\t6\t1',raw)
            self.assertIn('Title 6',raw)
            self.assertNotIn('https://',raw)

    def test_batch_failure_keeps_continuation_and_items(self):
        c,url,pages=self.batch_fixture()
        with tempfile.TemporaryDirectory() as d:
            app=Path(d)
            p.catalog_cached(app,c,'gb',client=FixtureClient(pages),now=1000)
            path=app/'catalog-cache/fixture-library-gb.json';before=path.read_bytes()
            with patch.object(p,'catalog_batch',side_effect=p.ProviderError('Catalog request time limit exceeded')):
                with self.assertRaisesRegex(p.ProviderError,'Catalog request time limit exceeded'):
                    p.catalog_cached(app,c,'gb',load_more=True,client=FixtureClient({}),now=1001)
            self.assertEqual(path.read_bytes(),before)

    def test_batch_deadline_interrupts_slow_client(self):
        import time
        c,url,pages=self.batch_fixture()
        class Slow(FixtureClient):
            @contextlib.contextmanager
            def get(self,url):
                time.sleep(0.25)
                with super().get(url) as result:yield result
        with patch.object(p,'CATALOG_BATCH_SECONDS',0.03):
            with self.assertRaisesRegex(p.ProviderError,'Catalog request time limit exceeded'):
                p.catalog_batch(c,'gb',client=Slow(pages))

    def test_bounded_cache_retains_next_url(self):
        c,url,pages=self.batch_fixture()
        for key in pages:
            pages[key]=pages[key].replace('Title ','X'*180+' ')
        with tempfile.TemporaryDirectory() as d:
            app=Path(d)
            with patch.object(p,'CATALOG_MAX_BYTES',700):
                data=p.catalog_cached(app,c,'gb',client=FixtureClient(pages),now=1000)
                cache=app/'catalog-cache/fixture-library-gb.json'
                self.assertLessEqual(cache.stat().st_size,700)
                self.assertEqual(data['next_url'],url+'?page=4')
                self.assertLess(len(data['items']),3)
                self.assertEqual(p.read_catalog_cache(app,c,'gb',now=1001),data)

    def test_platform_open_is_cache_only(self):
        c,url,pages=self.batch_fixture()
        with tempfile.TemporaryDirectory() as d:
            app=Path(d);(app/'sources.json').write_text(json.dumps({'sources':[c]}))
            class Status:
                def write(self,*_):pass
            with patch.object(p,'Client',side_effect=AssertionError('unexpected network')):
                rom_sources.write_list(app,'gb',Status())
            self.assertIn('scope\tfixture-library\tgb\t1',(app/'.rom-list.tsv').read_text())
            self.assertFalse((app/'catalog-cache').exists())

    def test_empty_page_stops_and_resume_query_no_secret(self):
        c,url,pages=self.batch_fixture()
        empty=p.catalog_batch(c,'gb',client=FixtureClient({url:'<link rel="next" href="?page=2">'}))
        self.assertTrue(empty['exhausted'])
        self.assertEqual(empty['items'],[])
        body='<a class="item" href="/title/1">One</a><link rel="next" href="?token=private">'
        data=p.catalog_batch(c,'gb',batch_pages=1,client=FixtureClient({url:body}))
        self.assertIsNone(data['next_url'])

    def test_cache_refuses_symlink(self):
        c=p.validate(self.config())
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);app=root/'app';app.mkdir();outside=root/'other';outside.mkdir()
            (app/'catalog-cache').symlink_to(outside,target_is_directory=True)
            _,client=self.entries('gb')
            with self.assertRaises(OSError):p.catalog_cached(app,c,'gb',client=client)
            self.assertEqual(list(outside.iterdir()),[])

if __name__=="__main__": unittest.main()
