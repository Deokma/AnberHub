import tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import QCoreApplication,QSettings,QUrl
from link_v2.rom_workflow import RomWorkflow
from link_v2.test_rom_collection import gba

class LastFolderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QCoreApplication.instance() or QCoreApplication([])
    def wait(self,w):
        end=time.monotonic()+3
        while w.busy and time.monotonic()<end:
            self.app.processEvents();time.sleep(.005)
        self.app.processEvents();self.assertFalse(w.busy)
    def game(self,title):
        return {"source":"RomsFun","id":"rf:gba:"+title.lower().replace(" ","-"),"title":title}
    def test_remember_manual_parent_and_only_search_it(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).absolute();cfg=root/"settings.ini"
            a=gba(root/"roms"/"Fixture First.gba")
            b=gba(root/"roms"/"Fixture Second.gba")
            gba(root/"roms"/"private-subfolder"/"Fixture Third.gba")
            with patch("link_v2.rom_workflow.QSettings",side_effect=lambda:QSettings(str(cfg),QSettings.Format.IniFormat)):
                w=RomWorkflow();w.prepare(self.game("Fixture First"),{})
                w.selectFile(QUrl.fromLocalFile(str(a)))
                self.assertEqual(w.collectionFolder,str(a.parent))
                self.assertEqual(Path(w.collectionFolderUrl.toLocalFile()),a.parent)
                w2=RomWorkflow();w2.prepare(self.game("Fixture Second"),{});self.wait(w2)
                self.assertTrue(w2.sourceReady);self.assertEqual(w2.filename,b.name);self.assertEqual(w2.collectionState,"found")
                w2.prepare(self.game("Fixture Third"),{});self.wait(w2)
                self.assertFalse(w2.sourceReady);self.assertEqual(w2.collectionState,"not-found")
                w2.selectFile(QUrl.fromLocalFile(str(root/"roms"/"private-subfolder"/"Fixture Third.gba")))
                self.assertEqual(w2.collectionFolder,str(root/"roms"/"private-subfolder"))
if __name__=="__main__":unittest.main()
