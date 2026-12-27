import hashlib,tempfile,unittest
from pathlib import Path
from link_v2.anberhub_menu import hide,ident,directory,tree

RAW=b'<?xml version="1.0"?>\n<gameList>\n  <game><path>./Other.sh</path><name>Other &amp; More</name><playcount>42</playcount></game>\n</gameList>\n'
OWN=b'<game>\n\t<path>./AnberHub.sh</path>\n\t<name>AnberHub</name>\n\t<playcount>2</playcount>\n\t<lastplayed>20261227T021358</lastplayed>\n\t<gametime>16</gametime>\n</game>'
class MenuTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.ports=Path(t.name)/'ports';self.recovery=Path(t.name)/'recovery';self.recovery.mkdir()
        (self.ports/'anberhub/versions/0.3.1').mkdir(parents=True)
        for path in ('AnberHub.sh','anberhub/update.sh','anberhub/versions/0.3.1/manage.sh'):(self.ports/path).write_bytes(b'fixture')
        self.file=self.ports/'gamelist.xml';self.file.write_bytes(RAW)
    def call(self,owned=False):
        return hide(self.ports,self.recovery,directory(self.ports),ident(self.file.stat()),hashlib.sha256(self.file.read_bytes()).hexdigest(),owned)
    def pending(self):
        p=self.recovery/'AnberHub.xml';p.write_bytes(f'<gameList parentHash="{len(RAW)}">'.encode()+OWN+b'</gameList>');return p
    def test_exact_addition(self):
        self.assertTrue(self.call()['hidden']); raw=self.file.read_bytes()
        self.assertTrue(raw.startswith(RAW.split(b'</gameList>')[0]));self.assertTrue(raw.endswith(b'</gameList>\n'))
        self.assertEqual(len([g for g in tree(raw) if g.findtext('hidden')=='true']),3)
        self.assertFalse(any(g.findtext('path')=='./AnberHub.sh' for g in tree(raw)))
        self.assertEqual(self.call()['reason'],'already_hidden')
    def test_recovery_block(self):
        p=self.pending(); old=p.read_bytes();self.assertEqual(self.call()['reason'],'pending_es_recovery');self.assertEqual(self.file.read_bytes(),RAW);self.assertEqual(p.read_bytes(),old)
    def test_exact_owned_pending_merge(self):
        p=self.pending();old=p.read_bytes();self.assertTrue(self.call(True)['hidden']);raw=self.file.read_bytes();self.assertIn(OWN,raw);self.assertEqual(p.read_bytes(),old);self.assertTrue(raw.startswith(RAW.split(b'</gameList>')[0]));self.assertEqual(tree(raw)[-1].findtext('playcount'),'2');self.assertIsNone(tree(raw)[-1].findtext('hidden'))
    def test_other_pending_block(self):
        self.pending();(self.recovery/'Other.xml').write_bytes(b'fixture');self.assertFalse(self.call(True)['hidden']);self.assertEqual(self.file.read_bytes(),RAW)
    def test_conflict_block(self):
        modified=RAW.replace(b'</gameList>',b'<folder><path>./anberhub</path><hidden>false</hidden></folder></gameList>');self.file.write_bytes(modified);self.assertFalse(self.call()['hidden']);self.assertEqual(self.file.read_bytes(),modified)
    def test_wrong_parent_hash_block(self):
        p=self.pending();p.write_bytes(p.read_bytes().replace(str(len(RAW)).encode(),b'0'));self.assertFalse(self.call(True)['hidden']);self.assertEqual(self.file.read_bytes(),RAW)
