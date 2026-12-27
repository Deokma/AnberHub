import hashlib,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from link_v2.port_updates import parse_official_catalog,check_updates_usb
from link_v2.usb_installs import PORTS

OLD='1'*32; LATEST='2'*32; NEW_RELEASE='2026-12-01_1200'; OLD_RELEASE='2026-10-01_1200'

def row(name='test.zip',digest=LATEST,release=NEW_RELEASE,items=None,compatible=True):
 return {'name':name,'items':items or ['Test.sh','test/'],'source':{'md5':digest,'release_id':release,'size':100,'url':f'https://github.com/PortsMaster/PortMaster-New/releases/download/{release}/{name}'},'attr':{'title':'Test','rtr':True,'avail':['rg40xx-h:ALL'] if compatible else []}}

def catalog(**kw):
 r=row(**kw);return parse_official_catalog(json.dumps({'ports':{r['name']:r}}).encode())

def check_id(path):return 'installed:'+hashlib.sha256(path.encode()).hexdigest()[:24]

class FakeDev:
    def __init__(self):self.launchers=['Test.sh'];self.folders=['test'];self.files={}
    def names(self,*a):return self.launchers
    def directories(self,*a):return self.folders

class FakeUSB:
    def __init__(self):self.dev=FakeDev()

class Checks(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup);self.root=Path(d.name);(self.root/'docs').mkdir();self.usb=FakeUSB();self.current=catalog();self.old=True;self.set_hash(OLD)
        self.record={'id':check_id(PORTS+'/Test.sh'),'title':'Test','location':PORTS+'/Test.sh','recordType':'port','package':'test.zip','catalogId':'pm:test.zip'}
        p=patch('link_v2.port_updates.read_adb',lambda dev,path,limit:dev.files.get(path));p.start();self.addCleanup(p.stop)
        self.history()
    def history(self,release=OLD_RELEASE,digest=OLD):
        row={'id':'pm:test.zip','source':'PortMaster','package':'test.zip','url':f'https://github.com/PortsMaster/PortMaster-New/releases/download/{release}/test.zip','checksum':digest}
        (self.root/'docs/catalog.json').write_text(json.dumps({'entries':[row]}))
    def set_hash(self,h):
        self.usb.dev.files[PORTS+'/Test.sh']=b'#!/bin/bash\n# PORTMASTER: test.zip, Test.sh\n'
        self.meta={'name':'test.zip','items':['Test.sh','test/'],'status':{'source':'file','md5':h,'status':'Installed'},'files':{'port.json':'test/port.json','Test.sh':'Test.sh','test/':'test/'}}
        self.usb.dev.files[PORTS+'/test/port.json']=json.dumps(self.meta).encode()
    def check(self,rows=None,fetch=None):
        return check_updates_usb('fixture',rows or [self.record],root=self.root,device_factory=lambda s:self.usb,catalog_fetch=fetch or (lambda c:self.current))
    def test_exact_fresh_equal(self):
        self.set_hash(LATEST);c=self.check()[0];self.assertEqual(c.state,'current');self.assertFalse(c.update_available);self.assertEqual(c.as_row()['latestChecksum'],LATEST)
    def test_confirmed_older_hash(self):
        c=self.check()[0];self.assertEqual(c.state,'update_available');self.assertTrue(c.update_available);self.assertFalse(c.install_eligible);self.assertEqual(c.latest_entry['package'],'test.zip')
    def test_unknown_hash_never_update(self):
        self.set_hash('a'*32);c=self.check()[0];self.assertEqual(c.state,'different_unverified');self.assertFalse(c.update_available)
    def test_same_or_newer_prior_never_update(self):
        self.history(NEW_RELEASE);self.assertEqual(self.check()[0].state,'different_unverified')
        self.history('2027-01-01_1200');self.assertEqual(self.check()[0].state,'different_unverified')
    def test_edition_or_launcher_change_rejected(self):
        self.current=catalog(items=['Other.sh','test/']);self.assertEqual(self.check()[0].state,'different_edition')
        self.current=catalog(name='other.zip');self.assertEqual(self.check()[0].state,'not_listed')
    def test_offline_never_old_catalog_fallback(self):
        def fail(c):raise OSError('offline')
        self.set_hash(OLD);self.assertEqual(self.check(fetch=fail)[0].state,'catalog_unavailable')
    def test_shared_duplicate_rejected(self):
        self.usb.dev.launchers.append('Other.sh');self.usb.dev.files[PORTS+'/Other.sh']=b'#!/bin/bash\n# PORTMASTER: test.zip, Other.sh\n';self.assertEqual(self.check()[0].state,'unknown')
    def test_rom_not_applicable(self):
        c=self.check([{'id':'rom','recordType':'rom','title':'ROM'}])[0];self.assertEqual(c.state,'not_applicable')
    def test_unverified_installed_metadata(self):
        self.meta['status']['source']='Unknown';self.usb.dev.files[PORTS+'/test/port.json']=json.dumps(self.meta).encode();self.assertEqual(self.check()[0].state,'unknown')
    def test_knulli_incompatible(self):
        self.current=catalog(compatible=False);self.assertEqual(self.check()[0].state,'incompatible')
    def test_official_url_and_tag_must_match(self):
        x=row();x['source']['url']='https://example.com/test.zip';self.assertRaises(ValueError,parse_official_catalog,json.dumps({'ports':{'test.zip':x}}).encode());x=row();x['source']['release_id']=OLD_RELEASE;self.assertRaises(ValueError,parse_official_catalog,json.dumps({'ports':{'test.zip':x}}).encode())
