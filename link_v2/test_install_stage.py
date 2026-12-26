"""SD and genuine loopback SFTP staging tests. Uses synthetic ZIPs only."""
import hashlib
from pathlib import Path
import socket
import sys
import tempfile
import threading
import unittest
import zipfile

from link import transport
from link_v2.install_stage import discover_sd, discover_sftp, installable, stage_sd, stage_sftp

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tests"))
from check_link_sftp import Auth, FixtureSFTP
import paramiko


class InstallStageTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.source=self.root/"fixture-source.zip"
        with zipfile.ZipFile(self.source,"w",compression=zipfile.ZIP_STORED) as z:
            z.writestr("fixture.sh",b"fixture only, never executed")
            z.writestr("payload.bin",b"fixture"*70000)
        self.data=self.source.read_bytes()
        self.entry={
            "id":"pm:fixture.zip","source":"PortMaster","compatible":"RG40XX H / muOS",
            "package":"fixture.zip","url":"https://github.com/PortsMaster/PortMaster-New/releases/download/fixture/fixture.zip",
            "size":len(self.data),"checksum":hashlib.md5(self.data,usedforsecurity=False).hexdigest(),
        }
        self.card=self.root/"card"
        self.auto=self.card/"ports"/"autoinstall"
        self.auto.mkdir(parents=True)

    def test_explicit_sd_discovery_staging_and_identical_retry(self):
        self.assertTrue(installable(self.entry))
        for selection in (self.card,self.auto.parent,self.auto):
            self.assertEqual(discover_sd(selection),self.auto)
        progress=[]
        result=stage_sd(self.entry,self.source,self.card,progress=lambda *v:progress.append(v))
        self.assertFalse(result.already_present)
        target=self.auto/"fixture.zip"
        self.assertEqual(Path(result.destination),target)
        self.assertEqual(target.read_bytes(),self.data)
        self.assertEqual(list(self.auto.iterdir()),[target])
        self.assertEqual(progress[-1],(len(self.data)*3,len(self.data)*3,"staged"))
        self.assertEqual([x[0] for x in progress],sorted(x[0] for x in progress))
        again=stage_sd(self.entry,self.source,self.auto)
        self.assertTrue(again.already_present)
        self.assertEqual(target.read_bytes(),self.data)

    def test_sd_other_layout_and_ambiguity_refused(self):
        nested=self.card/"ROMS"/"Ports"/"autoinstall"
        nested.mkdir(parents=True)
        with self.assertRaisesRegex(ValueError,"Ambiguous"):
            discover_sd(self.card)
        self.assertEqual(discover_sd(nested),nested)
        self.assertEqual(discover_sd(nested.parent),nested)
        self.auto.rmdir()
        self.assertEqual(discover_sd(self.card),nested)

    def test_sd_missing_and_invalid_catalog_refused_without_writes(self):
        self.auto.rmdir()
        with self.assertRaisesRegex(ValueError,"No existing"):
            stage_sd(self.entry,self.source,self.card)
        self.assertFalse(self.auto.exists())
        self.auto.mkdir()
        for change in (
            {"source":"OldBits"},{"source":"RomsFun"},{"source":"Deokma"},
            {"compatible":"Unknown"},{"package":"../fixture.zip"},{"id":"rf:fixture"},
            {"url":"https://example.com/fixture.zip"},{"size":2**32+1},
            {"checksum":"x"*32},
        ):
            with self.subTest(change=change):
                self.assertFalse(installable(dict(self.entry,**change)))
                with self.assertRaises(ValueError):
                    stage_sd(dict(self.entry,**change),self.source,self.card)
                self.assertFalse(list(self.auto.iterdir()))

    def test_sd_source_corruption_no_final(self):
        for changed in (dict(self.entry,size=self.entry["size"]-1),dict(self.entry,checksum="f"*32)):
            with self.subTest(changed=changed):
                with self.assertRaises(ValueError):
                    stage_sd(changed,self.source,self.card)
                self.assertFalse(list(self.auto.iterdir()))
        corrupt=self.root/"bad.zip"
        corrupt.write_bytes(b"not a zip")
        fake=dict(self.entry,size=corrupt.stat().st_size,checksum=hashlib.md5(corrupt.read_bytes(),usedforsecurity=False).hexdigest())
        with self.assertRaises(ValueError):
            stage_sd(fake,corrupt,self.card)
        self.assertFalse(list(self.auto.iterdir()))

    def test_sd_existing_conflict_and_late_conflict_preserved(self):
        target=self.auto/"fixture.zip"
        target.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            stage_sd(self.entry,self.source,self.card)
        self.assertEqual(target.read_bytes(),b"keep")
        target.unlink()
        def conflict(done,total,phase):
            if phase=="verify_readback" and done==total:
                target.write_bytes(b"concurrent")
        with self.assertRaises(FileExistsError):
            stage_sd(self.entry,self.source,self.card,progress=conflict)
        self.assertEqual(target.read_bytes(),b"concurrent")
        self.assertEqual(list(self.auto.iterdir()),[target])

    def test_sd_cancel_copy_and_readback_cleanup(self):
        for stop in ("copy","verify_readback"):
            stopped=[]
            def cancel():return bool(stopped)
            def on_progress(n,total,phase):
                if phase==stop:stopped.append(True)
            with self.subTest(stop=stop):
                with self.assertRaises(InterruptedError):
                    stage_sd(self.entry,self.source,self.card,cancel,on_progress)
                self.assertFalse(list(self.auto.iterdir()))

    def test_sd_readback_mutation_is_rejected(self):
        def corrupt(done,total,phase):
            if phase=="copy" and done==2*len(self.data):
                # Defer corruption to the first readback block, after copy flush.
                return
            if phase=="verify_readback" and done<total:
                partial=next(self.auto.glob("*.part"))
                # Modify a block not read yet.
                with partial.open("r+b") as f:
                    f.seek(-4,2)
                    f.write(b"bad!")
        with self.assertRaises((ValueError,PermissionError)):
            stage_sd(self.entry,self.source,self.card,progress=corrupt)
        self.assertFalse(list(self.auto.iterdir()))

    def test_real_sftp_stage_and_conflict(self):
        device=self.root/"fixture-device"
        auto=device/"Primary Storage"/"ports"/"autoinstall"
        auto.mkdir(parents=True)
        key=paramiko.RSAKey.generate(2048)
        sock=socket.socket()
        sock.bind(("127.0.0.1",0));sock.listen(1)
        port=sock.getsockname()[1]
        closed=threading.Event()
        errors=[]
        def server():
            channel=None
            try:
                accepted,_=sock.accept()
                channel=paramiko.Transport(accepted)
                channel.add_server_key(key)
                channel.set_subsystem_handler("sftp",paramiko.SFTPServer,FixtureSFTP,root=device)
                channel.start_server(server=Auth())
                closed.wait(20)
            except Exception as exc:
                errors.append(str(exc))
            finally:
                if channel:channel.close()
                sock.close()
        thread=threading.Thread(target=server,daemon=True);thread.start()
        connection=client=None
        try:
            fingerprint=[]
            connection,client=transport.connect("127.0.0.1",port,"fixture-only",lambda ip,fp:(fingerprint.append(fp) or True))
            self.assertTrue(fingerprint[0].startswith("SHA256:"))
            self.assertEqual(discover_sftp(client,transport.STORAGE[0]),"/Primary Storage/ports/autoinstall")
            result=stage_sftp(self.entry,self.source,client,transport.STORAGE[0])
            self.assertFalse(result.already_present)
            target=auto/"fixture.zip"
            self.assertEqual(target.read_bytes(),self.data)
            self.assertTrue(stage_sftp(self.entry,self.source,client,transport.STORAGE[0]).already_present)
            target.write_bytes(b"keep")
            with self.assertRaises(FileExistsError):
                stage_sftp(self.entry,self.source,client,transport.STORAGE[0])
            self.assertEqual(target.read_bytes(),b"keep")
            target.unlink()
            stopped=[]
            def notify(n,total,phase):
                if phase=="copy":stopped.append(True)
            with self.assertRaises(InterruptedError):
                stage_sftp(self.entry,self.source,client,transport.STORAGE[0],lambda:bool(stopped),notify)
            self.assertFalse(list(auto.iterdir()))
            nested=device/"Primary Storage"/"ROMS"/"Ports"/"autoinstall"
            nested.mkdir(parents=True)
            with self.assertRaisesRegex(ValueError,"Ambiguous"):
                discover_sftp(client,transport.STORAGE[0])
        finally:
            if client:client.close()
            if connection:connection.close()
            closed.set();thread.join(5)
        self.assertFalse(errors,errors)


if __name__=="__main__":
    unittest.main()