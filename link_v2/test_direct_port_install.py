import contextlib,hashlib,io,json,struct,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
from link_v2.direct_port_install import inspect_direct_install,direct_install_usb,_REMOTE
from link_v2.test_usb_installs import FakeUSB
from link_v2.usb_installs import PORTS,AUTO,PM
from link_v2.installed_metadata import marker,is_owned

class DirectFake(FakeUSB):
    def direct_extract_fixture(self,stage,plan,sha):
        root=self.p(PORTS);tmp=self.p(stage.path)
        def identity(p):s=p.stat();return f'{s.st_dev}:{s.st_ino}'
        argv=['fixture',str(tmp),identity(root),identity(tmp),plan.launcher,plan.folder,sha,str(plan.count)]
        def move(args,check):
            src,dest=map(Path,args[-2:]);
            if self.fail_publish==PORTS+'/'+dest.name:raise FileExistsError('fixture publication conflict')
            if dest.exists():raise FileExistsError('fixture destination conflict')
            src.rename(dest)
        stdout=io.StringIO()
        code=_REMOTE.replace("Path('/userdata/roms/ports')",'Path('+repr(str(root))+')')
        with patch('sys.argv',argv),patch('subprocess.run',move),contextlib.redirect_stdout(stdout):exec(compile(code,'<remote fixture>','exec'),{})
        return json.loads(stdout.getvalue())

class Tests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup);self.base=Path(d.name);(self.base/'docs').mkdir();self.source=self.base/'test.zip';self.usb=DirectFake(self.base/'device');self.factory=lambda serial:self.usb
        self.make()
    def make(self,arch='aarch64',runtime=None,extra=None,helper=False):
        elf=bytearray(64);elf[:6]=b'\x7fELF\x02\x01';struct.pack_into('<HH',elf,16,2,183)
        with zipfile.ZipFile(self.source,'w') as z:
            z.writestr('Test.sh',b'#!/bin/bash\n'+(b'# references PortMaster\n' if helper else b'')+b'# fixture not executed\n');z.writestr('test/port.json',json.dumps({'version':2,'name':'test.zip','items':['test/','Test.sh'],'attr':{'rtr':True,'arch':[arch],'runtime':runtime,'reqs':[]}}));z.writestr('test/game',elf)
            if extra:z.writestr(extra,b'data')
        data=self.source.read_bytes();self.entry={'id':'pm:test.zip','source':'PortMaster','kind':'Ready to run','compatible':'RG40XX H / muOS','package':'test.zip','size':len(data),'checksum':hashlib.md5(data,usedforsecurity=False).hexdigest(),'url':'https://github.com/PortsMaster/PortMaster-New/releases/download/test/test.zip'}
        (self.base/'docs/catalog.json').write_text(json.dumps({'entries':[self.entry]}))
    def install(self,**kwargs):return direct_install_usb(self.entry,self.source,'fixture',root=self.base,device_factory=self.factory,**kwargs)
    def test_complete_real_entrypoint(self):
        r=self.install();self.assertEqual(r.status,'installed');self.assertEqual(r.files,3)
        launcher=self.usb.p(PORTS+'/Test.sh').read_bytes();meta=self.usb.p(PORTS+'/test/port.json').read_bytes();self.assertEqual(marker(launcher,'Test.sh'),'test.zip');self.assertTrue(is_owned(meta,'test.zip','Test.sh','test'));self.assertFalse(any(p.name.startswith('.anberhub-usb-') for p in self.usb.p(PORTS).iterdir()));self.assertFalse(self.usb.calls)
    def test_existing_queue_requires_explicit_consume(self):
        self.usb.p(AUTO+'/test.zip').write_bytes(self.source.read_bytes());self.assertRaises(FileExistsError,self.install);self.assertEqual(self.usb.p(AUTO+'/test.zip').read_bytes(),self.source.read_bytes());self.assertEqual(self.install(consume_queued=True).status,'installed');self.assertFalse(self.usb.exists(AUTO+'/test.zip'))
    def test_queued_conflict_preserved(self):
        self.usb.p(AUTO+'/test.zip').write_bytes(b'different');self.assertRaises(ValueError,self.install,consume_queued=True);self.assertEqual(self.usb.p(AUTO+'/test.zip').read_bytes(),b'different');self.assertFalse(self.usb.exists(PORTS+'/Test.sh'))
    def test_queued_restore_before_publish(self):
        self.usb.p(AUTO+'/test.zip').write_bytes(self.source.read_bytes());self.usb.fail_publish=PORTS+'/test';self.assertRaises(FileExistsError,self.install,consume_queued=True);self.assertEqual(self.usb.p(AUTO+'/test.zip').read_bytes(),self.source.read_bytes());self.assertFalse(self.usb.exists(PORTS+'/test'))
    def test_partial_publish_preserved(self):
        self.usb.p(AUTO+'/test.zip').write_bytes(self.source.read_bytes());self.usb.fail_publish=PORTS+'/Test.sh';self.assertRaisesRegex(RuntimeError,'retained',self.install,consume_queued=True);self.assertTrue(self.usb.exists(PORTS+'/test'));self.assertFalse(self.usb.exists(PORTS+'/Test.sh'));self.assertFalse(self.usb.exists(AUTO+'/test.zip'));self.assertEqual(next(self.usb.p(PORTS).glob('.anberhub-usb-*/queued.original')).read_bytes(),self.source.read_bytes())
    def test_runtime_or_arch_setup_refused(self):
        for mode in ({'runtime':['Something']},{'arch':'armhf'},{'extra':'test/postinstall.sh'}):
            self.make(**mode);self.assertRaises(ValueError,self.install)
    def test_runtime_helper_presence(self):
        self.make(helper=True);self.assertRaisesRegex(ValueError,'helper missing',self.install)
        for n in ('control.txt','mod_knulli.txt','gptokeyb'):
            p=self.usb.p(PM+'/'+n);p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b'fixture never executed')
        self.assertEqual(self.install().status,'installed')
    def test_catalog_match_and_fresh_collision(self):
        wrong=dict(self.entry);wrong['url']=wrong['url'].replace('/test/','/unknown/');self.assertRaises(ValueError,inspect_direct_install,wrong,self.source,root=self.base)
        self.usb.p(PORTS+'/Test.sh').write_bytes(b'existing');self.assertRaises(FileExistsError,self.install);self.assertEqual(self.usb.p(PORTS+'/Test.sh').read_bytes(),b'existing')
