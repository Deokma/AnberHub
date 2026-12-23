"""Profile store tests using an isolated temp folder, never LOCALAPPDATA."""
import json, tempfile, unittest, sys
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'link'))
from AnberHubLink import PairStore

class PairTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'settings.json'
        self.store=PairStore(self.path)
        self.record={'host':'muos.local','port':2022,'storage':'Primary Storage','fingerprint':'SHA256:'+'A'*43}
    def test_roundtrip_only_fields(self):
        self.assertIsNone(self.store.load())
        self.store.save(self.record)
        self.assertEqual(self.store.load(),self.record)
        self.assertEqual(set(json.loads(self.path.read_text())),PairStore.fields)
        self.store.forget();self.assertFalse(self.path.exists())
    def test_secret_does_not_save(self):
        self.store.save(self.record)
        for k in ('password','source','token'):
            with self.assertRaises(ValueError):self.store.save({**self.record,k:'secret'})
        self.assertEqual(self.store.load(),self.record)
    def test_corrupt_profile_rejected(self):
        for raw in ('{}','{"host":"a","host":"b"}','x'*2049):
            self.path.write_text(raw)
            with self.assertRaises(ValueError):self.store.load()
    def test_failed_replace_retains_previous(self):
        self.store.save(self.record)
        with patch('AnberHubLink.os.replace',side_effect=OSError('fixture write failed')):
            with self.assertRaises(OSError):self.store.save({**self.record,'port':2023})
        self.assertEqual(self.store.load(),self.record)
        self.assertEqual([p.name for p in self.path.parent.iterdir()],['settings.json'])
if __name__=='__main__':unittest.main(verbosity=2)
