import hashlib,json,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
from link_v2.usb_installs import AUTO,PORTS,stage_usb
from link_v2.portmaster_batch import SPECS,install_reviewed_usb,uninstall_reviewed_usb,expected_manifest
from link_v2.test_usb_installs import FakeUSB

class FakeBatch(FakeUSB):
    def __init__(self,root):
        super().__init__(root); self.names=set()
    def pm(self,action,arg=''):
        self.calls.append((action,arg))
        if action=='ports':return 'Installed Ports:\n'+''.join('- '+n+'\n' for n in self.names)
        n=Path(arg).name;launch,folder,*_=SPECS[n]
        if action=='install':
            with zipfile.ZipFile(self.p(arg)) as z:
                for name in z.namelist():
                    p=self.p(PORTS+'/'+name);p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(z.read(name))
            p=self.p(PORTS+'/'+launch); a,b=p.read_bytes().split(b'\n',1);p.write_bytes(a+b'\n# PORTMASTER: '+n.encode()+b', '+launch.encode()+b'\n'+b)
            p=self.p(PORTS+'/'+folder+'/port.json'); m=json.loads(p.read_bytes());m['version']=4;m['attr']['rtr']=False;m['items']=sorted(m['items'],key=str.casefold);m['status']={'source':'file','md5':SPECS[n][3],'status':'Installed'};m['files']={'port.json':folder+'/port.json',launch:launch,folder+'/':folder+'/'};p.write_text(json.dumps(m));self.names.add(n)
        elif action=='uninstall':
            self.p(PORTS+'/'+launch).unlink(); f=self.p(PORTS+'/'+folder)
            for p in f.iterdir():p.unlink()
            f.rmdir();self.names.remove(n)
        return ''
    def snapshot_reviewed_batch(self,name):
        launch,folder,*_=SPECS[name]; files=[self.p(PORTS+'/'+launch),*self.p(PORTS+'/'+folder).rglob('*')];out=[]
        for p in sorted(x for x in files if x.is_file()):
            n='/'+p.relative_to(self.root).as_posix();out.append((n,self.file_identity(n),self.readback(n,p.stat().st_size)))
        return tuple(out),json.loads(self.p(PORTS+'/'+folder+'/port.json').read_bytes())

class BatchTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.base=Path(t.name);self.usb=FakeBatch(self.base/'device');self.factory=lambda serial:self.usb;self.entries={};self.sources={};fixtures={}
        for n in ('sdlsopwith.zip','nonny.zip'):
            launch,folder,*_=SPECS[n];p=self.base/n
            with zipfile.ZipFile(p,'w') as z:
                z.writestr(launch,b'#!/bin/bash\n# fixture only\n');z.writestr(folder+'/port.json',json.dumps({'version':2,'name':n,'items':[folder+'/',launch],'attr':{'rtr':True,'runtime':[]}}));z.writestr(folder+'/game',b'fixture')
            data=p.read_bytes();md5=hashlib.md5(data,usedforsecurity=False).hexdigest();sha=hashlib.sha256(data).hexdigest();fixtures[n]=(launch,folder,len(data),md5,sha);self.sources[n]=p;self.entries[n]={'id':'pm:'+n,'source':'PortMaster','kind':'Ready to run','compatible':'RG40XX H / muOS','package':n,'size':len(data),'checksum':md5,'url':'https://github.com/PortsMaster/PortMaster-New/releases/download/test/'+n}
        pact=patch.dict(SPECS,fixtures,clear=True);pact.start();self.addCleanup(pact.stop)
    def install(self,n):
        s=stage_usb(self.entries[n],self.sources[n],'fixture',device_factory=self.factory);return install_reviewed_usb(s,self.sources[n],'fixture',device_factory=self.factory)
    def test_batch_then_delete_one(self):
        a=self.install('sdlsopwith.zip');b=self.install('nonny.zip');self.assertEqual(self.usb.names,{'sdlsopwith.zip','nonny.zip'});uninstall_reviewed_usb(a,'fixture',device_factory=self.factory);self.assertEqual(self.usb.names,{'nonny.zip'});self.assertTrue(self.usb.exists(PORTS+'/Nonny.sh'));self.assertFalse(self.usb.exists(AUTO+'/nonny.zip'))
    def test_save_prevents_delete(self):
        a=self.install('sdlsopwith.zip');self.usb.p(PORTS+'/sdlsopwith/save').write_bytes(b'save');self.assertRaises(ValueError,uninstall_reviewed_usb,a,'fixture',device_factory=self.factory);self.assertTrue(self.usb.exists(PORTS+'/sdlsopwith/save'))
    def test_changed_archive_refused(self):
        n='nonny.zip';s=stage_usb(self.entries[n],self.sources[n],'fixture',device_factory=self.factory);self.sources[n].write_bytes(b'changed');self.assertRaises(ValueError,install_reviewed_usb,s,self.sources[n],'fixture',device_factory=self.factory);self.assertEqual(self.usb.names,set())
    def test_existing_collision_refused(self):
        n='nonny.zip';self.usb.p(PORTS+'/Nonny.sh').write_bytes(b'existing');self.assertRaises(FileExistsError,stage_usb,self.entries[n],self.sources[n],'fixture',device_factory=self.factory);self.assertEqual(self.usb.p(PORTS+'/Nonny.sh').read_bytes(),b'existing')
