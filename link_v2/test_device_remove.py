"""Synthetic exercise of exact game removal entry points; no physical writes."""
import hashlib,json,posixpath,re,shlex,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from link_v2.device_remove import inspect_device_removal,remove_device_game,PORTS,ROM_ROOT
from link_v2.rom_inventory import record_rom,SYSTEMS
from link_v2.test_usb_installs import FakeUSB

class Fixture(FakeUSB):
    def __init__(self,path):
        super().__init__(path);self.dev=self;self.roots={'/userdata':self.identity('/userdata'),PORTS:self.identity(PORTS)}
        self.mutations=[];self.fail_move=False
        self.launcher=PORTS+'/Fixture.sh';self.folder=PORTS+'/fixture'
        self.p(self.folder).mkdir();self.p(self.launcher).write_bytes(b'#!/bin/sh\n# PORTMASTER: fixture.zip, Fixture.sh\n')
        self.manifest=self.folder+'/port.json';self.p(self.manifest).write_text(json.dumps({'name':'fixture.zip','items':['Fixture.sh','fixture/'],'files':{'port.json':'fixture/port.json','Fixture.sh':'Fixture.sh','fixture/':'fixture/'},'status':{'source':'PortMaster','status':'Installed'}}))
        self.p(self.folder+'/save.dat').write_bytes(b'user save');self.p(PORTS+'/Other.sh').write_bytes(b'#!/bin/sh\n')
        self.rom=ROM_ROOT+'/gba/Fixture.gba';self.p(self.rom).parent.mkdir();self.p(self.rom).write_bytes(b'synthetic game')
    def identity(self,path):
        p=self.p(path)
        if p.is_symlink() or not p.is_dir():raise ValueError('Unsafe folder')
        return f'1:{p.stat().st_ino}'
    def guard(self,extra=()):
        for path,identity in (*self.roots.items(),*extra):
            if self.identity(path)!=identity:raise ValueError('Identity changed')
        return 'true'
    def directories(self,path):return [p.name for p in self.p(path).iterdir() if p.is_dir()]
    def names(self,path,pattern):return [p.name for p in self.p(path).glob(pattern) if p.is_file()]
    def file_metadata(self,path,ext):return [(p.name,p.stat().st_size) for p in self.p(path).iterdir() if p.is_file() and p.suffix in ext]
    def mkdir(self,path,extra=()):self.mutations.append(('mkdir',path));return super().mkdir(path,extra)
    def readback(self,path,*args,**kwargs):
        if path.endswith('.gba'):raise AssertionError('ROM contents read')
        return super().readback(path,*args,**kwargs)
    def shell(self,command,cancel=lambda:False,timeout=120):
        if cancel():raise InterruptedError('Cancelled')
        if command.startswith('head -c 192 '):return self.p(command[len('head -c 192 '):].strip("'")).read_bytes()[:192]
        if command.startswith('python3 -c '):
            from link_v2.gamelist_remove_entry import remove,ident,directory
            payload=json.loads(shlex.split(command)[-1]);parent=self.root/'userdata'/'roms'/payload['system'];backup=self.root/'userdata'/payload['backup']
            # FakeUSB identities represent synthetic device IDs. Translate
            # to actual filesystem identity for the standalone helper fixture.
            payload['parentId']=directory(parent);payload['backupId']=directory(backup);payload['xmlId']=ident((parent/'gamelist.xml').lstat())
            payload['moved']=[[name,directory(backup/name) if is_dir else ident((backup/name).lstat()),is_dir] for name,_,is_dir in payload['moved']]
            return json.dumps(remove(self.root/'userdata',payload)).encode()
        if 'mv --no-copy -nT' not in command:
            if '/proc/self/mountinfo' in command:return b''
            raise AssertionError(command)
        self.mutations.append(('move',command));assert 'rm ' not in command
        backup=re.search(r'/userdata/\.anberhub-game-removed-[0-9a-f]{32}',command).group()
        if self.rom in command:
            assert 'sha256sum' not in command
            self.p(self.rom).rename(self.p(backup+'/Fixture.gba'));return b''
        for path in (self.launcher,self.manifest):assert hashlib.sha256(self.p(path).read_bytes()).hexdigest() in command
        self.p(self.launcher).rename(self.p(backup+'/Fixture.sh'))
        if self.fail_move:
            self.p(backup+'/Fixture.sh').rename(self.p(self.launcher));raise RuntimeError('simulated move failure')
        self.p(self.folder).rename(self.p(backup+'/fixture'));return b''

class DeviceRemoveTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.usb=Fixture(Path(self.tmp.name));self.factory=lambda serial:self.usb
        self.port={'id':'installed:'+hashlib.sha256(self.usb.launcher.encode()).hexdigest()[:24],'recordType':'port','catalogId':'pm:fixture.zip','package':'fixture.zip','location':self.usb.launcher}
        self.rom=record_rom(SYSTEMS['gba'],'Fixture.gba',self.usb.rom,self.usb.p(self.usb.rom).stat().st_size)
        for target,replacement in [('link_v2.device_remove._official_id',lambda p:p=='fixture.zip'),('link_v2.device_remove.read_adb',lambda dev,path,limit:dev.p(path).read_bytes() if dev.p(path).is_file() else None)]:
            mock=patch(target,replacement);mock.start();self.addCleanup(mock.stop)
    def inspect(self,row):return inspect_device_removal('fixture',row,device_factory=self.factory)
    def remove(self,row,**kwargs):return remove_device_game('fixture',row,device_factory=self.factory,**kwargs)
    def test_exact_port_preserves_save_and_other_game(self):
        self.assertTrue(self.inspect(self.port).eligible);self.assertEqual(self.usb.mutations,[])
        result=self.remove(self.port);self.assertFalse(self.usb.p(self.usb.launcher).exists());self.assertFalse(self.usb.p(self.usb.folder).exists())
        self.assertEqual(self.usb.p(result.backup+'/fixture/save.dat').read_bytes(),b'user save');self.assertTrue(self.usb.p(PORTS+'/Other.sh').exists())
    def test_rom_only_metadata_exact_single_file(self):
        self.assertTrue(self.inspect(self.rom).eligible);result=self.remove(self.rom)
        self.assertEqual(self.usb.p(result.backup+'/Fixture.gba').read_bytes(),b'synthetic game');self.assertTrue(self.usb.p(self.usb.folder).exists())
    def test_invalid_record_or_ambiguous_manifest_fails_closed(self):
        wrong=dict(self.port,catalogId='pm:other.zip');self.assertFalse(self.inspect(wrong).eligible)
        data=json.loads(self.usb.p(self.usb.manifest).read_text());data['items'].append('other/');self.usb.p(self.usb.manifest).write_text(json.dumps(data))
        self.assertFalse(self.inspect(self.port).eligible);self.assertEqual(self.usb.mutations,[])
        self.assertFalse(self.inspect(dict(self.rom,sizeBytes=1)).eligible)
    def test_duplicate_launcher_and_cancel(self):
        self.usb.p(PORTS+'/Other.sh').write_bytes(b'#!/bin/sh\n# PORTMASTER: fixture.zip, Other.sh\n');self.assertFalse(self.inspect(self.port).eligible)
        with self.assertRaises(InterruptedError):self.remove(self.rom,cancel=lambda:True)
        self.assertEqual(self.usb.mutations,[])
    def test_failed_second_move_restores_launcher(self):
        self.usb.fail_move=True
        with self.assertRaisesRegex(RuntimeError,'retained recovery folder'):self.remove(self.port)
        self.assertTrue(self.usb.p(self.usb.launcher).exists());self.assertEqual(self.usb.p(self.usb.folder+'/save.dat').read_bytes(),b'user save')
    def test_entry_point_exact_gamelist_cleanup_after_game_backup(self):
        path=self.usb.p(ROM_ROOT+'/gba/gamelist.xml')
        raw=b'<gameList><game><path>./Fixture.gba</path><name>Test</name></game><game><path>./Other.gba</path></game></gameList>'
        path.write_bytes(raw)
        result=self.remove(self.rom)
        self.assertEqual(result.gamelistState,'removed',result.gamelistReason)
        self.assertEqual(path.read_bytes(),b'<gameList><game><path>./Other.gba</path></game></gameList>')
        self.assertEqual(self.usb.p(result.backup+'/gamelist.xml.original').read_bytes(),raw)
    def test_official_offline_install_requires_catalog_checksum(self):
        data=json.loads(self.usb.p(self.usb.manifest).read_text());data['status']['source']='file';data['status']['md5']='a'*32
        self.usb.p(self.usb.manifest).write_text(json.dumps(data))
        with patch('link_v2.device_remove._official_checksum',return_value='a'*32):
            self.assertTrue(self.inspect(self.port).eligible)
        with patch('link_v2.device_remove._official_checksum',return_value='b'*32):
            plan=self.inspect(self.port);self.assertFalse(plan.eligible);self.assertIn('checksum',plan.reason)
        with patch('link_v2.device_remove._official_checksum',return_value=None):
            self.assertFalse(self.inspect(self.port).eligible)
        self.assertEqual(self.usb.mutations,[])
