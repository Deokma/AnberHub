"""Read-only, bounded My Library scan fixtures; no game data or launching."""
import hashlib
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SOURCE = r"""
#include "my_library.hpp"
#include <cassert>
#include <iostream>
#include <fstream>
int main(int argc,char** argv){
    namespace ml=my_library; namespace fs=std::filesystem;
    if(argc==3&&std::string(argv[1])=="hash"){
        std::ifstream in(argv[2],std::ios::binary);
        ml::Sha256 hash; unsigned char chunk[113];
        while(in){in.read(reinterpret_cast<char*>(chunk),sizeof(chunk));hash.add(chunk,static_cast<std::size_t>(in.gcount()));}
        std::cout<<hash.finish()<<"\n";return 0;
    }
    auto app=fs::path(argv[1]), ports=fs::path(argv[2]);
    auto records=ml::scan(app,ports);
    for(const auto& rec:records){
        std::cout<<int(rec.kind)<<"\t"<<rec.title<<"\t"<<rec.path.filename().string()<<"\t"<<rec.verified<<"\t"
            <<rec.id<<"\t"<<rec.source<<"\t"<<rec.detail<<"\t"<<ml::isLauncher(rec,app,ports)<<"\n";
    }
}
"""

@unittest.skipUnless(shutil.which("c++"), "C++17 compiler unavailable")
class MyLibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.compiler_tmp = tempfile.TemporaryDirectory()
        d = pathlib.Path(cls.compiler_tmp.name)
        cpp = d / "check.cpp"
        cpp.write_text(SOURCE)
        cls.exe = d / "check"
        subprocess.run(["c++", "-std=c++17", "-O2", "-I", str(ROOT / "src"),
                        str(cpp), "-o", str(cls.exe)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.compiler_tmp.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.ports = self.root / "Ports"
        self.ports.mkdir()
        self.app = self.ports / "anberhub"
        self.app.mkdir()
        self.queue = self.ports / "autoinstall"
        self.queue.mkdir()
        self.downloads = self.app / "downloads"
        self.downloads.mkdir()
        self.rows = []

    def tearDown(self):
        self.tmp.cleanup()

    def catalog(self, *, id, source, title, name, payload, digest=None):
        checksum = digest if digest is not None else hashlib.sha256(payload).hexdigest()
        self.rows.append("\t".join([id, source, title, "Fixture", "Available",
                                    "muOS", str(len(payload)), checksum, name,
                                    "https://example.invalid/fixture", "https://example.invalid/fixture"]))
        (self.app / "catalog.tsv").write_text("ANBERHUB\t1\n" + "\n".join(self.rows) + "\n")

    def scan(self, app=None, ports=None):
        out = subprocess.check_output([self.exe, app or self.app, ports or self.ports],
                                      text=True, timeout=10)
        rows = [row.split("\t") for row in out.splitlines()]
        return {row[2]: row for row in rows}

    def test_three_distinct_local_statuses_and_metadata(self):
        payload = bytes(range(256)) * 129 + b"not a game"
        self.catalog(id="pm:demo.zip", source="PortMaster", title="Demo Port",
                     name="demo.zip", payload=b"synthetic package")
        self.catalog(id="deokma:test", source="Deokma", title="Own Test",
                     name="own.zip", payload=payload)
        launcher = self.ports / "Demo Port.sh"
        sentinel = "#!/bin/bash\n# NEVER execute this synthetic script\n"
        launcher.write_text(sentinel)
        (self.queue / "demo.zip").write_bytes(b"synthetic package")
        (self.downloads / "own.zip").write_bytes(payload)
        records = self.scan()
        self.assertEqual(set(records), {"Demo Port.sh", "demo.zip", "own.zip"})
        self.assertEqual(records["Demo Port.sh"][:6], ["0", "Demo Port", "Demo Port.sh", "0", "pm:demo.zip", "PortMaster"])
        self.assertEqual(records["Demo Port.sh"][7], "1")
        self.assertIn("game files may be required", records["Demo Port.sh"][6])
        self.assertEqual(records["demo.zip"][0], "1")
        self.assertEqual(records["demo.zip"][3], "0")
        self.assertEqual(records["demo.zip"][7], "0")
        self.assertEqual(records["own.zip"][:6], ["2", "Own Test", "own.zip", "1", "deokma:test", "Deokma"])
        self.assertIn("not installed", records["own.zip"][6])
        self.assertEqual(records["own.zip"][7], "0")
        self.assertEqual(launcher.read_text(), sentinel)
        self.assertEqual((self.downloads / "own.zip").read_bytes(), payload)

    def test_reject_symlinks_special_files_and_internal_launchers(self):
        valid = self.ports / "real.sh"
        valid.write_text("#!/usr/bin/env bash\n")
        for filename in ["AnberHub.sh", "OldBits Hub.sh", "PortMaster.sh", ".hidden.sh"]:
            (self.ports / filename).write_text("#!/bin/bash\n")
        (self.ports / "wrong.sh").write_text("#!/usr/bin/python3\n")
        (self.ports / "empty.sh").touch()
        (self.ports / "dir.sh").mkdir()
        (self.ports / "alias.sh").symlink_to(valid)
        os.mkfifo(self.ports / "pipe.sh")
        (self.downloads / "alias.zip").symlink_to(valid)
        os.mkfifo(self.queue / "fifo.zip")
        self.assertEqual(set(self.scan()), {"real.sh"})

    def test_pending_and_downloaded_unknown_or_corrupt_are_never_installed(self):
        self.catalog(id="deokma:same", source="Deokma", title="Expected",
                     name="own.zip", payload=b"expected")
        (self.downloads / "own.zip").write_bytes(b"tampered")
        (self.downloads / "unknown.zip").write_bytes(b"fixture")
        rows = self.scan()
        self.assertEqual(rows["own.zip"][0], "2")
        self.assertEqual(rows["own.zip"][3], "0")
        self.assertIn("not verified", rows["own.zip"][6])
        self.assertEqual(rows["unknown.zip"][0], "2")
        self.assertIn("not installed", rows["unknown.zip"][6])
        self.assertEqual(rows["unknown.zip"][4], "")

    def test_root_and_nested_symlinks_are_not_followed(self):
        (self.ports / "valid.sh").write_text("#!/bin/bash\n")
        alias = self.root / "alias"
        alias.symlink_to(self.ports, target_is_directory=True)
        self.assertEqual(self.scan(app=alias / "anberhub", ports=alias), {})
        self.queue.rmdir()
        self.queue.symlink_to(self.downloads, target_is_directory=True)
        (self.downloads / "own.zip").write_bytes(b"fixture")
        self.assertEqual(self.scan()["own.zip"][0], "2")

    def test_both_local_ports_roots_are_scanned(self):
        separate = self.root / "firmware_ports"
        separate.mkdir()
        (separate / "fw.sh").write_text("#!/bin/sh\n")
        (self.ports / "roms.sh").write_text("#!/bin/bash\n")
        rows = self.scan(ports=separate)
        self.assertEqual(set(rows), {"fw.sh", "roms.sh"})
        self.assertEqual(rows["fw.sh"][7], "1")
        self.assertEqual(rows["roms.sh"][7], "1")

    def test_hash_streaming_boundaries_against_hashlib(self):
        file = self.root / "blob"
        for n in [0, 1, 55, 56, 63, 64, 65, 111, 112, 113, 4096, 32769]:
            value = bytes((i * 31) % 256 for i in range(n))
            file.write_bytes(value)
            got = subprocess.check_output([self.exe, "hash", file], text=True, timeout=5).strip()
            self.assertEqual(got, hashlib.sha256(value).hexdigest())

if __name__ == "__main__":
    unittest.main()
