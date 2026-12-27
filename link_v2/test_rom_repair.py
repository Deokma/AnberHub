import base64,shlex,struct,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from link_v2.rom_repair import inspect_knulli_folder_preparation,prepare_knulli_rom_folder,REGISTRY,RETROARCH,ROM_ROOT,CORES
from link_v2.test_usb_installs import FakeUSB

XML=b'<systemList><system><name>gba</name><path>/userdata/roms/gba</path><extension>.gba .zip</extension><emulators><emulator name="libretro"><cores><core default="true">mgba</core><core>gpsp</core></cores></emulator></emulators></system></systemList>'
def elf():
    data=bytearray(64);data[:6]=b'\x7fELF\x02\x01';struct.pack_into('<HH',data,16,2,183);return bytes(data)
class Fake(FakeUSB):
    version='gladiator-ii'
    def __init__(self,root):super().__init__(root); self.dev=self;self.writes=[]
    def names(self,p,pattern):return [x.name for x in self.p(p).glob(pattern) if x.is_file()]
    def directories(self,p):return [x.name for x in self.p(p).iterdir() if x.is_dir()]
    def exists(self,p,kind=None):
        if kind=='x':return self.p(p).is_file()
        return super().exists(p,kind)
    def shell(self,cmd):
        # Only read-only ELF header probes accepted by synthetic device.
        a=shlex.split(cmd)
        assert a[:4]==['head','-c','64','--']
        return base64.b64encode(self.p(a[4]).read_bytes()[:64])
    def identity(self,p):
        s=self.p(p).stat();return f'1:{s.st_ino}'
    def guard(self,extra=()):return 'fixture_guard'
    def prepare_folder_fixture(self,state,cmd):
        assert 'mkdir -- /userdata/roms/gba' in cmd and 'sha256sum' in cmd and "stat -c" in cmd
        self.writes.append(state.path);self.p(state.path).mkdir()

class Tests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup);self.usb=Fake(Path(d.name)/'device');self.factory=lambda serial:self.usb
        for path,data in ((REGISTRY,XML),(RETROARCH,elf()),(CORES+'/mgba_libretro.so',elf())):
            p=self.usb.p(path);p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
        p=patch('link_v2.rom_repair.read_adb',lambda dev,path,limit:dev.p(path).read_bytes() if dev.p(path).is_file() else None);p.start();self.addCleanup(p.stop)
    def inspect(self):return inspect_knulli_folder_preparation('gba','fixture',device_factory=self.factory)
    def prepare(self,confirmed=True):return prepare_knulli_rom_folder('gba','fixture',confirmed=confirmed,device_factory=self.factory)
    def test_missing_folder_and_consent(self):
        self.assertTrue(self.inspect().can_prepare);self.assertEqual(self.inspect().state,'missing_registered_folder');self.assertRaises(ValueError,self.prepare,False);self.assertFalse(self.usb.writes)
        r=self.prepare();self.assertTrue(r.created);self.assertTrue(self.usb.p(ROM_ROOT+'/gba').is_dir());self.assertEqual(self.inspect().state,'folder_ready');self.assertFalse(self.prepare().created);self.assertEqual(len(self.usb.writes),1)
    def test_missing_core_does_not_create(self):
        self.usb.p(CORES+'/mgba_libretro.so').unlink();self.assertEqual(self.inspect().state,'missing_core');self.assertRaises(ValueError,self.prepare);self.assertFalse(self.usb.writes)
    def test_alternate_core(self):
        self.usb.p(CORES+'/mgba_libretro.so').unlink();self.usb.p(CORES+'/gpsp_libretro.so').write_bytes(elf());self.assertEqual(self.inspect().state,'alternate_core_available');self.assertRaises(ValueError,self.prepare);self.assertFalse(self.usb.writes)
    def test_wrong_architecture(self):
        self.usb.p(CORES+'/mgba_libretro.so').write_bytes(b'wrong');self.assertEqual(self.inspect().state,'missing_core');self.assertFalse(self.usb.writes)
    def test_emulator_missing(self):
        self.usb.p(RETROARCH).unlink();self.assertEqual(self.inspect().state,'missing_emulator');self.assertRaises(ValueError,self.prepare)
    def test_unregistered_or_wrong_folder(self):
        self.usb.p(REGISTRY).write_bytes(XML.replace(b'/roms/gba',b'/roms/other'));self.assertEqual(self.inspect().state,'not_registered');self.assertRaises(ValueError,self.prepare)
    def test_case_alias_conflict(self):
        self.usb.p(ROM_ROOT+'/GBA').write_bytes(b'existing');self.assertEqual(self.inspect().state,'path_conflict');self.assertRaises(ValueError,self.prepare);self.assertEqual(self.usb.p(ROM_ROOT+'/GBA').read_bytes(),b'existing')
    def test_custom_registry_refused(self):
        p=self.usb.p('/userdata/system/configs/emulationstation/es_systems.cfg');p.parent.mkdir(parents=True);p.write_bytes(XML);self.assertEqual(self.inspect().state,'custom_registry');self.assertRaises(ValueError,self.prepare)
    def test_secondary_registry_refused(self):
        self.usb.p('/usr/share/emulationstation/es_systems_gba.cfg').write_bytes(XML);self.assertEqual(self.inspect().state,'additional_registry');self.assertRaises(ValueError,self.prepare)
