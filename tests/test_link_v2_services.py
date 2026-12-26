"""New Link adapters: fixtures only; no physical console or commercial game data."""
import hashlib
import io
import json
from pathlib import Path
import socket
import sys
import tempfile
import threading
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/"tests"))

try:
    import PySide6
except ImportError:
    raise unittest.SkipTest("New Link tests require the link_v2 environment")
from link_v2.services import cover_url, sd_inventory, remote_inventory, bridge_scan
from link_v2.packages import package_from, download
from link_v2.romsfun import get_platforms, get_games
from link import transport
from check_link_sftp import Auth, FixtureSFTP
import paramiko

CAT = json.loads((ROOT/"docs/catalog.json").read_text(encoding="utf-8"))["entries"]
ENTRY = next(e for e in CAT if e["id"]=="pm:fallout2.zip")

class ServicesTest(unittest.TestCase):
    def test_artwork_and_package_allowlists(self):
        self.assertGreater(sum(bool(cover_url(e)) for e in CAT),1500)
        self.assertFalse(cover_url(dict(ENTRY,cover="https://evil.example/cover.png")))
        self.assertGreater(sum(package_from(e) is not None for e in CAT),1500)
        self.assertIsNone(package_from(dict(ENTRY,url="https://evil.example/fallout2.zip")))
        self.assertIsNone(package_from(dict(ENTRY,package="../fallout2.zip")))

    def test_oldbits_cover_and_romsfun_metadata(self):
        oldbits=[e for e in CAT if e["source"]=="OldBits"]
        self.assertEqual(len(oldbits),184)
        self.assertTrue(all(cover_url(e).startswith("https://oldbits.net/media/covers/") for e in oldbits))
        self.assertFalse(cover_url(dict(oldbits[0],info="https://evil.example/")))
        platforms='<a class="border rounded-xl" href="https://romsfun.com/roms/gba/"><img src="https://romsfun.com/wp-content/uploads/2021/04/gba.png" alt="GBA"></a>'
        self.assertEqual(get_platforms(lambda _:platforms)[0]["slug"],"gba")
        html='<a class="rf-li-th" href="https://romsfun.com/roms/gba/fixture.html"><img src="https://romsfun.com/wp-content/uploads/2021/04/art.webp" alt="Fixture"></a><a aria-label="Next" href="https://romsfun.com/roms/gba/page/2/#roms">Next</a><a class="rf-li-th" href="https://romsfunXcom/roms/gba/fake.html"><img alt="Fake" src="https://evil.example/fake.png"></a>'
        entries,has_next=get_games("gba","GBA",loader=lambda _:html)
        self.assertEqual(len(entries),1)
        self.assertEqual(entries[0]["title"],"Fixture")
        self.assertTrue(has_next)
        self.assertFalse(entries[0]["downloadable"])
        self.assertEqual(entries[0]["package"],"")
        with self.assertRaises(ValueError):get_games("../bad","bad",loader=lambda _:html)

    def test_sd_only_launchers_and_catalog_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); ports=root/"ROMS"/"Ports";ports.mkdir(parents=True)
            for name in ("Fallout 2.sh","Unknown Game.sh","AnberHub.sh","PortMaster.sh"):
                (ports/name).write_bytes(b"#!/bin/bash\n# fixture only\n")
            (ports/"bad.sh").write_bytes(b"not executable")
            (ports/"download.zip").write_bytes(b"zip")
            results=sd_inventory(root,[ENTRY])
            self.assertEqual(len(results),2)
            self.assertEqual(results[0]["catalogId"],ENTRY["id"])
            self.assertEqual(results[1]["title"],"Unknown Game")
            self.assertFalse(results[0]["updateAvailable"])

    def test_bridge_mapping(self):
        matches=bridge_scan(lambda recipe: [("Steam",Path("fixture"))] if recipe.catalog_id==ENTRY["id"] else [])
        self.assertEqual(len(matches),7)
        self.assertEqual(matches[ENTRY["id"]][0]["store"],"Steam")

    def test_download_integrity_cache_cancel_and_reject(self):
        output=io.BytesIO()
        with zipfile.ZipFile(output,"w") as z:z.writestr("fixture.txt","fake")
        payload=output.getvalue()
        e=dict(ENTRY,size=len(payload),checksum=hashlib.md5(payload,usedforsecurity=False).hexdigest())
        pkg=package_from(e)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);steps=[]
            file=download(pkg,root,progress=steps.append,opener=lambda _:io.BytesIO(payload))
            self.assertEqual(file.read_bytes(),payload)
            self.assertEqual(steps[-1],100)
            self.assertEqual(download(pkg,root,opener=lambda _:self.fail("cache missed")),file)
            with self.assertRaises(InterruptedError):download(pkg,root,cancel=lambda:True)
            file.unlink()
            with self.assertRaises(ValueError):download(pkg,root,opener=lambda _:io.BytesIO(payload[:-1]+b"x"))
            self.assertEqual(list(root.iterdir()),[])

    def test_real_encrypted_sftp_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);ports=root/"Primary Storage"/"ROMS"/"Ports";ports.mkdir(parents=True)
            launcher=ports/"Fallout 2.sh";original=b"#!/bin/sh\n# fixture only\n";launcher.write_bytes(original)
            server_key=paramiko.RSAKey.generate(2048)
            sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(1)
            port=sock.getsockname()[1];closed=threading.Event()
            def server():
                t=None
                try:
                    c,_=sock.accept();t=paramiko.Transport(c);t.add_server_key(server_key)
                    t.set_subsystem_handler("sftp",paramiko.SFTPServer,FixtureSFTP,root=root)
                    t.start_server(server=Auth());closed.wait(15)
                finally:
                    if t:t.close()
                    sock.close()
            th=threading.Thread(target=server,daemon=True);th.start()
            t=client=None
            try:
                seen=[]
                t,client=transport.connect("127.0.0.1",port,"fixture-only",lambda addr,fp: seen.append(fp) or True)
                games=remote_inventory(client,"Primary Storage",[ENTRY])
                self.assertEqual(len(games),1)
                self.assertEqual(games[0]["catalogId"],ENTRY["id"])
                self.assertTrue(seen[0].startswith("SHA256:"))
                self.assertEqual(launcher.read_bytes(),original)
                self.assertEqual(list(ports.iterdir()),[launcher])
            finally:
                if client:client.close()
                if t:t.close()
                closed.set();th.join(5)

if __name__=="__main__":unittest.main()