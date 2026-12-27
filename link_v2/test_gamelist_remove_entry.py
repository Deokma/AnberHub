import json,tempfile,unittest
from pathlib import Path
from link_v2.gamelist_remove_entry import remove,ident,directory,hashbytes,span

XML=b'<?xml version="1.0"?>\r\n<gameList>\r\n  <!-- preserved comment -->\r\n  <game><path>./Other.gba</path><name>Other</name></game>\r\n  <game>\r\n    <path>./A &amp; B.gba</path><name>A &amp; B</name><playcount>2</playcount>\r\n  </game>\r\n  <game><path>./A &amp; B.gba.bak</path><name>Similar</name></game>\r\n</gameList>\r\n'

class GamelistRemoveTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.parent=self.root/'roms'/'gba';self.parent.mkdir(parents=True)
        self.backup=self.root/('.anberhub-game-removed-'+'1'*32);self.backup.mkdir()
        self.game=self.backup/'A & B.gba';self.game.write_bytes(b'fixture game')
        self.xml=self.parent/'gamelist.xml';self.xml.write_bytes(XML)
    def params(self):
        return {'system':'gba','name':self.game.name,'backup':self.backup.name,'backupId':directory(self.backup),'parentId':directory(self.parent),'moved':[[self.game.name,ident(self.game.lstat()),False]],'xmlId':ident(self.xml.lstat()),'sha':hashbytes(self.xml.read_bytes()),'pending':''}
    def test_exact_byte_range_and_original_recovery(self):
        start,end=span(XML,'./A & B.gba');result=remove(self.root,self.params())
        self.assertEqual(result['state'],'removed');self.assertEqual(self.xml.read_bytes(),XML[:start]+XML[end:]);self.assertEqual((self.backup/'gamelist.xml.original').read_bytes(),XML)
        self.assertEqual(self.game.read_bytes(),b'fixture game')
    def test_concurrent_xml_change_refused(self):
        params=self.params();self.xml.write_bytes(XML.replace(b'Other</name>',b'Alter</name>'))
        with self.assertRaisesRegex(ValueError,'changed'):remove(self.root,params)
        self.assertFalse((self.backup/'gamelist.xml.original').exists());self.assertIn(b'Alter</name>',self.xml.read_bytes())
    def test_duplicate_path_no_mutation(self):
        self.xml.write_bytes(XML.replace(b'</gameList>',b'<game><path>./A &amp; B.gba</path></game></gameList>'))
        before=self.xml.read_bytes()
        with self.assertRaisesRegex(ValueError,'Duplicate'):remove(self.root,self.params())
        self.assertEqual(self.xml.read_bytes(),before)
    def test_pending_package_or_restored_original_refused(self):
        auto=self.parent/'autoinstall';auto.mkdir();(auto/'Fixture.ZIP').write_bytes(b'pending')
        p=self.params();p['pending']='fixture.zip'
        with self.assertRaisesRegex(ValueError,'Pending'):remove(self.root,p)
        (self.parent/self.game.name).write_bytes(b'restored')
        with self.assertRaisesRegex(ValueError,'Original game'):remove(self.root,self.params())
        self.assertEqual(self.xml.read_bytes(),XML)
    def test_record_absent_and_bad_xml(self):
        self.xml.write_bytes(b'<gameList><game><path>./Other.gba</path></game></gameList>')
        self.assertEqual(remove(self.root,self.params())['state'],'record_absent')
        self.xml.write_bytes(b'<!DOCTYPE gameList><gameList/>')
        with self.assertRaisesRegex(ValueError,'Unsupported'):remove(self.root,self.params())
    def test_recovery_identity_mismatch(self):
        p=self.params();self.game.write_bytes(b'changed recovery file')
        with self.assertRaisesRegex(ValueError,'Recovery identity'):remove(self.root,p)
        self.assertEqual(self.xml.read_bytes(),XML)
