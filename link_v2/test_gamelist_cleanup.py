import hashlib
from pathlib import Path
import tempfile
import unittest

from link_v2.gamelist_cleanup import remove_exact_2048_record,_ident,_dir_ident

PREFIX=b"<?xml version='1.0' encoding='utf-8'?>\n<gameList>\n  <game>\n    <path>./Other.sh</path><name>Other &amp; Game</name>\n    <playcount>42</playcount>\n  </game>\n"
TARGET=b"  <game>\n    <path>./2048.sh</path>\n    <name>2048</name>\n    <image>./2048/screenshot.jpg</image>\n  </game>\n"
SUFFIX=b"  <game>\n    <path>./2048plus.sh</path>\n    <name>Other similar title</name>\n  </game>\n</gameList>\n"


class GamelistTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.ports=Path(self.temp.name)/"ports"
        (self.ports/"autoinstall").mkdir(parents=True)
        self.path=self.ports/"gamelist.xml"
        self.path.write_bytes(PREFIX+TARGET+SUFFIX)

    def call(self,sha=None):
        info=self.path.stat()
        return remove_exact_2048_record(self.ports,_dir_ident(self.ports.stat()),_ident(info),
                                        sha or hashlib.sha256(self.path.read_bytes()).hexdigest())

    def test_exact_byte_removal_only(self):
        out=self.call()
        self.assertTrue(out["removed"])
        self.assertEqual(self.path.read_bytes(),PREFIX+SUFFIX)
        self.assertEqual(out["removed_bytes"],len(TARGET))
        self.assertEqual(out["other_records"],2)
        self.assertFalse(any(self.ports.glob(".anberhub-gamelist-*")))

    def test_absent_record_no_write(self):
        self.path.write_bytes(PREFIX+SUFFIX)
        out=self.call()
        self.assertFalse(out["removed"])
        self.assertEqual(self.path.read_bytes(),PREFIX+SUFFIX)

    def test_duplicate_refused(self):
        raw=PREFIX+TARGET+TARGET+SUFFIX
        self.path.write_bytes(raw)
        with self.assertRaises(ValueError):self.call()
        self.assertEqual(self.path.read_bytes(),raw)

    def test_existing_game_refused(self):
        (self.ports/"2048.sh").write_bytes(b"fixture")
        with self.assertRaises(ValueError):self.call()
        self.assertEqual(self.path.read_bytes(),PREFIX+TARGET+SUFFIX)

    def test_hash_change_refused(self):
        with self.assertRaises(ValueError):self.call("0"*64)
        self.assertEqual(self.path.read_bytes(),PREFIX+TARGET+SUFFIX)

    def test_nonfixture_metadata_refused(self):
        altered=TARGET.replace(b"  </game>",b"    <playcount>1</playcount>\n  </game>")
        raw=PREFIX+altered+SUFFIX
        self.path.write_bytes(raw)
        with self.assertRaises(ValueError):self.call()
        self.assertEqual(self.path.read_bytes(),raw)

    def test_crlf_bytes_preserved(self):
        raw=(PREFIX+TARGET+SUFFIX).replace(b"\n",b"\r\n")
        self.path.write_bytes(raw)
        self.assertTrue(self.call()["removed"])
        self.assertEqual(self.path.read_bytes(),(PREFIX+SUFFIX).replace(b"\n",b"\r\n"))


if __name__=="__main__":
    unittest.main()
