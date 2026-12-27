"""Local synthetic filesystem and fake official CLI tests; never touch a console."""
import hashlib
from pathlib import Path
import tempfile
import unittest
import zipfile

from link_v2.usb_installs import (AUTO,PORTS,ROOT,stage_usb,remove_staged_usb,
    verify_anberhub_release,install_anberhub_usb,install_test_usb,uninstall_test_usb,
    _members,_pm_groups)


class FakeUSB:
    def __init__(self,root,serial="fixture"):
        self.root=Path(root)
        self.serial=serial
        self.fail_readback=False
        self.fail_publish=None
        self.installed=False
        self.calls=[]
        self.p(AUTO).mkdir(parents=True,exist_ok=True)

    def p(self,path):
        return self.root.joinpath(*path.strip("/").split("/"))

    def alias_exists(self,path):
        p=self.p(path)
        return p.parent.exists() and any(x.name.casefold()==p.name.casefold() for x in p.parent.iterdir())

    def exists(self,path,kind=None):
        p=self.p(path)
        if kind=="f":
            return p.is_file()
        if kind=="d":
            return p.is_dir()
        return p.exists()

    def mkdir(self,path,extra=()):
        p=self.p(path);p.mkdir()
        return f"1:{p.stat().st_ino}"

    def push(self,source,path,cancel,extra=()):
        if cancel():raise InterruptedError("Cancelled")
        self.p(path).write_bytes(Path(source).read_bytes())

    def readback(self,path,size,sha=None,cancel=lambda:False,extra=()):
        if cancel():raise InterruptedError("Cancelled")
        data=self.p(path).read_bytes()
        digest=hashlib.sha256(data).hexdigest()
        if self.fail_readback or len(data)!=size or (sha is not None and digest!=sha):
            raise ValueError("Readback mismatch")
        return digest

    def chmod(self,path,mode,extra=()):
        pass

    def publish(self,source,destination,extra=()):
        if self.alias_exists(destination) or self.fail_publish==destination:
            raise FileExistsError(destination)
        self.p(source).rename(self.p(destination))

    def unlink_temp(self,path,extra=()):
        self.p(path).unlink()

    def rmdir_temp(self,path,extra=()):
        self.p(path).rmdir()

    def file_identity(self,path):
        p=self.p(path);s=p.stat()
        return f"1:{s.st_ino}:{s.st_size}:{s.st_mtime_ns}"

    def remove_verified(self,path,size,sha,identity):
        if self.file_identity(path)!=identity:raise ValueError("Identity changed")
        self.readback(path,size,sha)
        self.p(path).unlink()

    def pm(self,action,arg=""):
        self.calls.append((action,arg))
        if action=="ports":
            return "Installed Ports:\n- 2048.zip\n" if self.installed else "No ports found."
        if action=="install":
            assert arg==AUTO+"/2048.zip"
            with zipfile.ZipFile(self.p(arg)) as z:
                # The only fixture archive is synthetic safe files.
                for name in z.namelist():
                    p=self.p(PORTS+"/"+name)
                    p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(z.read(name))
            self.installed=True
        elif action=="uninstall":
            assert arg=="2048.zip"
            self.p(PORTS+"/2048.sh").unlink()
            self.p(PORTS+"/2048/gamefile").unlink()
            self.p(PORTS+"/2048").rmdir()
            self.installed=False
        return ""

    def snapshot_test(self,tops):
        files=[self.p(PORTS+"/2048.sh"),*self.p(PORTS+"/2048").rglob("*")]
        result=[]
        for p in sorted(x for x in files if x.is_file()):
            name="/"+p.relative_to(self.root).as_posix()
            result.append((name,self.file_identity(name),self.readback(name,p.stat().st_size)))
        return tuple(result)


class USBInstallTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name)
        self.remote=FakeUSB(self.base/"device")
        self.source=self.base/"2048.zip"
        with zipfile.ZipFile(self.source,"w") as z:
            z.writestr("2048.sh",b"fixture launcher, never run")
            z.writestr("2048/gamefile",b"fixture data")
        payload=self.source.read_bytes()
        self.entry={"source":"PortMaster","compatible":"RG40XX H / muOS",
                    "id":"pm:2048.zip","package":"2048.zip","kind":"Ready to run",
                    "url":"https://github.com/PortsMaster/PortMaster-New/releases/download/test/2048.zip",
                    "size":len(payload),"checksum":hashlib.md5(payload,usedforsecurity=False).hexdigest()}
        self.factory=lambda serial:self.remote

    def stage(self,**kwargs):
        return stage_usb(self.entry,self.source,"fixture",device_factory=self.factory,**kwargs)

    def assert_clean(self):
        self.assertFalse(any(x.name.startswith(".anberhub-usb-") for x in self.remote.p(PORTS).iterdir()))

    def test_verified_stage_and_owned_undo(self):
        result=self.stage()
        self.assertFalse(result.already_present)
        self.assertEqual(self.remote.p(result.destination).read_bytes(),self.source.read_bytes())
        self.assert_clean()
        remove_staged_usb(result,"fixture",device_factory=self.factory)
        self.assertFalse(self.remote.exists(result.destination))
        with self.assertRaises(ValueError):
            remove_staged_usb(result,"fixture",device_factory=self.factory)

    def test_readback_failure_cleanup(self):
        self.remote.fail_readback=True
        with self.assertRaises(ValueError):self.stage()
        self.assertFalse(self.remote.exists(AUTO+"/2048.zip"))
        self.assert_clean()

    def test_existing_game_refused(self):
        self.remote.p(PORTS+"/2048.sh").write_bytes(b"existing")
        with self.assertRaises(FileExistsError):self.stage()
        self.assertEqual(self.remote.p(PORTS+"/2048.sh").read_bytes(),b"existing")
        self.assert_clean()

    def test_existing_different_archive(self):
        self.remote.p(AUTO+"/2048.zip").write_bytes(b"existing")
        with self.assertRaises(ValueError):self.stage()
        self.assertEqual(self.remote.p(AUTO+"/2048.zip").read_bytes(),b"existing")

    def test_identical_existing_is_not_owned(self):
        self.remote.p(AUTO+"/2048.zip").write_bytes(self.source.read_bytes())
        result=self.stage()
        self.assertTrue(result.already_present)
        with self.assertRaises(ValueError):remove_staged_usb(result,"fixture",device_factory=self.factory)

    def test_cancel_before_write(self):
        with self.assertRaises(InterruptedError):self.stage(cancel=lambda:True)
        self.assert_clean()

    def test_legacy_ssh_pty_list_crcrlf(self):
        text="\x1b[32mDEBUG\x1b[0m\r\r\nInstalled Ports:\r\r\n- 2048.zip\r\r\n- celeste.zip\r\r\n\r\r\nBroken Ports:\r\r\n- another.zip\r\r\n"
        self.assertEqual(_pm_groups(text),{"installed":{"2048.zip","celeste.zip"},"broken":{"another.zip"},"unknown":set()})

    def test_bad_zip_path(self):
        temp=self.base/"bad.zip"
        with zipfile.ZipFile(temp,"w") as z:z.writestr("../bad",b"x")
        with zipfile.ZipFile(temp) as z:
            with self.assertRaises(ValueError):_members(z)

    def test_released_anberhub_fresh_install_fixture(self):
        version,data=verify_anberhub_release(ROOT)
        result=install_anberhub_usb("fixture",device_factory=self.factory)
        self.assertEqual(result.version,version)
        for name,value in data.items():self.assertEqual(self.remote.p(PORTS+"/"+name).read_bytes(),value)
        self.assert_clean()
        with self.assertRaises(FileExistsError):
            install_anberhub_usb("fixture",device_factory=self.factory)

    def test_launcher_publication_conflict_retains_verified_directory(self):
        self.remote.fail_publish=PORTS+"/AnberHub.sh"
        with self.assertRaisesRegex(RuntimeError,"launcher publication failed"):
            install_anberhub_usb("fixture",device_factory=self.factory)
        self.assertTrue(self.remote.exists(PORTS+"/anberhub","d"))
        self.assertFalse(self.remote.exists(PORTS+"/AnberHub.sh"))
        self.assert_clean()

    def test_controlled_install_uninstall(self):
        result=self.stage()
        installed=install_test_usb(result,"fixture",device_factory=self.factory)
        self.assertTrue(self.remote.installed)
        self.assertFalse(self.remote.exists(AUTO+"/2048.zip"))
        uninstall_test_usb(installed,"fixture",device_factory=self.factory)
        self.assertFalse(self.remote.installed)
        self.assertFalse(self.remote.exists(PORTS+"/2048"))
        self.assertIn(("uninstall","2048.zip"),self.remote.calls)

    def test_changed_game_files_prevent_uninstall(self):
        result=self.stage()
        installed=install_test_usb(result,"fixture",device_factory=self.factory)
        self.remote.p(PORTS+"/2048/new-save").write_bytes(b"my save")
        with self.assertRaisesRegex(ValueError,"changed"):
            uninstall_test_usb(installed,"fixture",device_factory=self.factory)
        self.assertTrue(self.remote.installed)
        self.assertTrue(self.remote.p(PORTS+"/2048/new-save").is_file())


if __name__=="__main__":
    unittest.main()
