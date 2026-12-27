import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QSettings, QUrl
from link_v2.rom_collection import find, title_key, validate
from link_v2.rom_environment import plan
from link_v2.rom_workflow import RomWorkflow


def gba(path):
    b = bytearray(256)
    b[4:8] = bytes.fromhex("24ffae51")
    b[0xB2] = 0x96
    b[0xBD] = (-sum(b[0xA0:0xBD])-25)&255
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(b)
    return path


class CollectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).absolute()
        self.spec = plan("gba")

    def tearDown(self):
        self.tmp.cleanup()

    def test_single_normalized_match_and_other_versions(self):
        p = gba(self.root/"gba"/"Pokemon - Emerald Version (USA, Europe).gba")
        gba(self.root/"gba"/"Pokemon - Emerald Version (Rev 1).gba")
        gba(self.root/"gba"/"Pokemon - Emerald Version (Hack).gba")
        hit = find(self.root,self.spec,"Pok\u00e9mon Emerald")
        self.assertEqual((hit.state,hit.path,hit.size),("found",p,256))
        self.assertNotEqual(title_key("Pokemon Emerald (Rev 1)"),title_key("Pokemon Emerald"))

    def test_ambiguous_never_autoselected(self):
        gba(self.root/"Pokemon Emerald (USA).gba")
        gba(self.root/"Pokemon Emerald (Europe).gba")
        self.assertEqual(find(self.root,self.spec,"Pokemon Emerald").state,"ambiguous")

    def test_invalid_archive_or_wrong_header(self):
        p=self.root/"Pokemon Emerald.gba"
        p.write_bytes(b"PK\x03\x04"+bytes(256))
        self.assertEqual(find(self.root,self.spec,"Pokemon Emerald").state,"invalid")
        with self.assertRaises(ValueError):
            validate(self.spec,p)
        gba(p)
        with p.open("r+b") as f:
            f.seek(0xBD);f.write(b"\x00")
        self.assertEqual(find(self.root,self.spec,"Pokemon Emerald").state,"invalid")

    def test_not_found_limit_cancel_or_unsupported(self):
        gba(self.root/"Totally Different.gba")
        self.assertEqual(find(self.root,self.spec,"Pokemon Emerald").state,"not-found")
        with patch("link_v2.rom_collection._MAX_ENTRIES",0):
            self.assertEqual(find(self.root,self.spec,"Pokemon Emerald").state,"error")
        self.assertEqual(find(self.root,self.spec,"Pokemon Emerald",cancel=lambda:True).state,"cancelled")
        self.assertEqual(find(self.root,plan("snes"),"Pokemon Emerald").state,"unsupported")


class ControllerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QCoreApplication.instance() or QCoreApplication([])

    def test_prepare_slot_scans_and_persists_in_isolated_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).absolute()
            config=root/"settings.ini"
            p=gba(root/"roms"/"Pokemon Emerald (USA).gba")
            game={"source":"RomsFun","id":"rf:gba:pokemon-emerald","title":"Pokemon Emerald"}
            with patch("link_v2.rom_workflow.QSettings",side_effect=lambda:QSettings(str(config),QSettings.Format.IniFormat)):
                first=RomWorkflow()
                first.setCollectionFolder(QUrl.fromLocalFile(str(root/"roms")))
                second=RomWorkflow()
                self.assertEqual(second.collectionFolder,str(root/"roms"))
                second.prepare(game,{})
                deadline=time.monotonic()+5
                while second.busy and time.monotonic()<deadline:
                    self.app.processEvents()
                    time.sleep(.01)
                self.app.processEvents()
                self.assertFalse(second.busy)
                self.assertTrue(second.sourceReady)
                self.assertEqual(second.collectionState,"found")
                self.assertEqual(second.filename,p.name)
                second.clearCollectionFolder()
                self.assertFalse(second.sourceReady)
                self.assertEqual(second.collectionState,"unconfigured")


if __name__=="__main__":
    unittest.main()
