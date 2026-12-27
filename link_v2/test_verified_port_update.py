import hashlib,json,struct,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
from link_v2.verified_port_update import update_verified_usb
from link_v2.port_update_swap import swap,_di
from link_v2.direct_port_install import _prepare
from link_v2.port_updates import parse_official_catalog
from link_v2.test_usb_installs import FakeUSB
from link_v2.usb_installs import PORTS,AUTO

class SwapFake(FakeUSB):
    def __init__(self,root):super().__init__(root);self.dev=self;self.inject_fail='';self.failed=False
    def names(self,directory,pattern):return [p.name for p in self.p(directory).glob(pattern) if p.is_file()]
    def directories(self,directory):return [p.name for p in self.p(directory).iterdir() if p.is_dir()]
    def update_swap_fixture(self,stage,new,hashes):
        ports=self.p(PORTS);userdata=self.p('/userdata');tmp=self.p(stage.path)
        def move(args,check):
            src,dst=map(Path,args[-2:])
            if self.inject_fail and src.parent==tmp and dst.name==self.inject_fail and not self.failed:
                self.failed=True;raise FileExistsError('simulated publish failure')
            if dst.exists():raise FileExistsError(dst)
            src.rename(dst)
        with patch('subprocess.run',move):r=swap(ports,userdata,tmp,_di(ports),_di(tmp),new.launcher,new.folder,hashes['payload.part'],hashes['manifest.json'])
        r['backup']='/userdata/'+Path(r['backup']).name;return r

class UpdateTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup);self.base=Path(d.name);(self.base/'docs').mkdir();self.usb=SwapFake(self.base/'device');self.factory=lambda serial:self.usb
        self.old=self.base/'old.zip';self.new=self.base/'new.zip';self.old_entry=self.make(self.old,'2026-01-01_1200',b'old');self.new_entry=self.make(self.new,'2026-12-01_1200',b'new')
        (self.base/'docs/catalog.json').write_text(json.dumps({'entries':[self.old_entry]}))
        launch='Game.sh';folder='game';work=self.base/'prepare';work.mkdir();old,prepared=_prepare(self.old_entry,self.old,work,self.base,lambda:False,lambda *a:None)
        with zipfile.ZipFile(prepared) as z:
            for i in z.infolist():
                p=self.usb.p(PORTS+'/'+i.filename);p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(z.read(i))
        self.oldbytes=self.usb.p(PORTS+'/game/game').read_bytes();self.oldmanifest=self.usb.p(PORTS+'/game/port.json').read_bytes();self.record={'id':'installed:'+hashlib.sha256((PORTS+'/Game.sh').encode()).hexdigest()[:24],'title':'Game','location':PORTS+'/Game.sh','recordType':'port','package':'game.zip','catalogId':'pm:game.zip'}
        p=patch('link_v2.port_updates.read_adb',lambda dev,path,limit:dev.p(path).read_bytes() if dev.p(path).is_file() else None);p.start();self.addCleanup(p.stop)
    def make(self,p,release,content):
        elf=bytearray(64);elf[:6]=b'\x7fELF\x02\x01';struct.pack_into('<HH',elf,16,2,183)
        with zipfile.ZipFile(p,'w') as z:
            z.writestr('Game.sh',b'#!/bin/bash\n# fixture only\n');z.writestr('game/port.json',json.dumps({'version':2,'name':'game.zip','items':['Game.sh','game/'],'attr':{'rtr':True,'arch':['aarch64'],'runtime':None,'reqs':[]}}));z.writestr('game/game',elf+content)
        data=p.read_bytes();return {'id':'pm:game.zip','source':'PortMaster','kind':'Ready to run','compatible':'RG40XX H / muOS','package':'game.zip','size':len(data),'checksum':hashlib.md5(data,usedforsecurity=False).hexdigest(),'url':f'https://github.com/PortsMaster/PortMaster-New/releases/download/{release}/game.zip'}
    def latest(self,c):
        e=self.new_entry;r={'name':'game.zip','items':['Game.sh','game/'],'source':{'md5':e['checksum'],'size':e['size'],'release_id':'2026-12-01_1200','url':e['url']},'attr':{'title':'Game','rtr':True,'avail':['rg40xx-h:ALL']}}
        return parse_official_catalog(json.dumps({'ports':{'game.zip':r}}).encode())
    def update(self):return update_verified_usb('fixture',self.record,self.old,self.new,root=self.base,device_factory=self.factory,catalog_fetch=self.latest)
    def test_exact_swap_retains_backup(self):
        r=self.update();self.assertEqual(r.status,'updated');self.assertTrue(self.usb.p(PORTS+'/game/game').read_bytes().endswith(b'new'));self.assertEqual(self.usb.p(r.backup+'/game/game').read_bytes(),self.oldbytes);self.assertEqual(self.usb.p(r.backup+'/game/port.json').read_bytes(),self.oldmanifest);self.assertFalse(any(self.usb.p(PORTS).glob('.anberhub-usb-*')))
    def test_saved_file_blocks_no_changes(self):
        save=self.usb.p(PORTS+'/game/save.dat');save.write_bytes(b'private save');self.assertRaisesRegex(ValueError,'differ',self.update);self.assertEqual(save.read_bytes(),b'private save');self.assertEqual(self.usb.p(PORTS+'/game/game').read_bytes(),self.oldbytes);self.assertFalse(any(self.usb.p('/userdata').glob('.anberhub-port-update-*')))
    def test_modified_file_blocks(self):
        self.usb.p(PORTS+'/game/game').write_bytes(b'changed');self.assertRaisesRegex(ValueError,'differ',self.update);self.assertEqual(self.usb.p(PORTS+'/game/game').read_bytes(),b'changed')
    def test_extra_empty_dir_blocks(self):
        p=self.usb.p(PORTS+'/game/save');p.mkdir();self.assertRaisesRegex(ValueError,'differ',self.update);self.assertTrue(p.is_dir())
    def test_rollback_after_folder_publication(self):
        self.usb.inject_fail='Game.sh';self.assertRaisesRegex(RuntimeError,'original exact package restored',self.update);self.assertEqual(self.usb.p(PORTS+'/game/game').read_bytes(),self.oldbytes);self.assertEqual(self.usb.p(PORTS+'/game/port.json').read_bytes(),self.oldmanifest);self.assertTrue(self.usb.p(PORTS+'/Game.sh').exists());self.assertFalse(any(self.usb.p('/userdata').glob('.anberhub-port-update-*')))
    def test_unverified_new_zip_blocks(self):
        self.new.write_bytes(b'changed');self.assertRaises(ValueError,self.update);self.assertEqual(self.usb.p(PORTS+'/game/game').read_bytes(),self.oldbytes)
    def test_existing_queue_blocks(self):
        self.usb.p(AUTO+'/game.zip').write_bytes(self.new.read_bytes());self.assertRaisesRegex(ValueError,'Pending',self.update);self.assertEqual(self.usb.p(PORTS+'/game/game').read_bytes(),self.oldbytes);self.assertTrue(self.usb.p(AUTO+'/game.zip').exists())
