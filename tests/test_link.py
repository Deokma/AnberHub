import sys, tempfile, unittest, stat, os
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'link'))
import link_core as c

class LocalSFTP:
    # Implements the SFTP operations used by the transfer core, in a disposable local sandbox.
    def __init__(self,root):self.root=root
    def p(self,s):
        p=self.root.joinpath(*s.strip('/').split('/')); assert p.resolve().is_relative_to(self.root.resolve());return p
    def listdir(self,p):return os.listdir(self.p(p))
    def lstat(self,p):return self.p(p).lstat()
    def open(self,p,mode):return self.p(p).open('xb' if mode=='wxb' else mode)
    def mkdir(self,p):self.p(p).mkdir()
    def remove(self,p):self.p(p).unlink()
    def rename(self,a,b):
        if self.p(b).exists():raise FileExistsError(b)
        self.p(a).rename(self.p(b))

class LinkTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.source=self.root/'game';self.source.mkdir()
        for name in c.REQUIRED:(self.source/name).write_bytes((name+' synthetic').encode())
        (self.source/'data'/'art').mkdir(parents=True)
        (self.source/'data'/'art'/'sample.dat').write_bytes(b'synthetic game data')
        (self.source/'data'/'SAVEGAME').mkdir()
        (self.source/'data'/'SAVEGAME'/'private.sav').write_bytes(b'not transferred')
        self.device=self.root/'device';self.dest=self.device/'Primary Storage'/'ROMS'/'Ports'/'fallout2'
        self.dest.mkdir(parents=True);self.sftp=LocalSFTP(self.device)
    def tearDown(self):self.temp.cleanup()
    def test_prepare_and_transfer(self):
        plan=c.prepare(self.source)
        self.assertEqual(len(plan),4);self.assertFalse(any('SAVEGAME' in i.name for i in plan))
        path=c.transfer(self.sftp,c.STORAGE[0],plan)
        self.assertEqual(path,'/Primary Storage/ROMS/Ports/fallout2')
        for item in plan:self.assertEqual((self.dest/item.name).read_bytes(),item.source.read_bytes())
        c.transfer(self.sftp,c.STORAGE[0],plan) # idempotent retry
        self.assertFalse(any(self.dest.rglob('*.part')))
    def test_existing_diff_is_not_overwritten(self):
        (self.dest/'master.dat').write_bytes(b'user file')
        with self.assertRaises(ValueError):c.transfer(self.sftp,c.STORAGE[0],c.prepare(self.source))
        self.assertEqual((self.dest/'master.dat').read_bytes(),b'user file')
        self.assertFalse((self.dest/'critter.dat').exists())
    def test_changed_source(self):
        plan=c.prepare(self.source);(self.source/c.REQUIRED[0]).write_bytes(b'changed')
        with self.assertRaises(ValueError):c.transfer(self.sftp,c.STORAGE[0],plan)
        self.assertFalse((self.dest/c.REQUIRED[0]).exists())
        self.assertFalse(any(self.dest.rglob('*.part')))
    def test_cancel(self):
        plan=c.prepare(self.source)
        with self.assertRaises(InterruptedError):c.transfer(self.sftp,c.STORAGE[0],plan,lambda:True)
        self.assertEqual(list(self.dest.iterdir()),[])
    def test_missing_source(self):
        (self.source/'master.dat').unlink()
        with self.assertRaises(ValueError):c.prepare(self.source)
    def test_manifest(self):
        steam=self.root/'steam';game=steam/'steamapps/common/Fallout 2';game.parent.mkdir(parents=True)
        import shutil
        shutil.copytree(self.source,game)
        (steam/'steamapps/appmanifest_38410.acf').write_text('"AppState" { "appid" "38410" "installdir" "Fallout 2" }')
        self.assertEqual(c.steam_candidates([steam]),[game])
        (steam/'steamapps/appmanifest_38410.acf').write_text('"AppState" { "appid" "38410" "installdir" "../other" }')
        self.assertEqual(c.steam_candidates([steam]),[])
    def test_storage_and_address(self):
        with self.assertRaises(ValueError):c.device_folder(self.sftp,'Internal')
        with patch.object(c.socket,'getaddrinfo',return_value=[(2,1,6,'',('8.8.8.8',2022))]):
            with self.assertRaises(ValueError):c.private_address('public.example',2022)
        with patch.object(c.socket,'getaddrinfo',return_value=[(2,1,6,'',('192.168.0.10',2022))]):
            self.assertEqual(c.private_address('muos.local',2022),'192.168.0.10')
    def test_corrupt_remote_data(self):
        plan=c.prepare(self.source)
        with patch('transport.remote_sha',return_value='0'*64):
            with self.assertRaises(ValueError):c.transfer(self.sftp,c.STORAGE[0],plan)
        self.assertFalse(any(self.dest.rglob('*.part')))
        self.assertFalse((self.dest/c.REQUIRED[0]).exists())

if __name__=='__main__':unittest.main()
