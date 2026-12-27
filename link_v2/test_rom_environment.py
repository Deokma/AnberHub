"""Only synthetic local ROM bytes and local encrypted SFTP fixture."""
from dataclasses import replace
import hashlib
from pathlib import Path
import socket
import sys
import tempfile
import threading
import unittest

from link import transport
from link_v2.rom_environment import plan, inspect_sd, inspect_sftp, stage_sd, stage_sftp

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tests"))
from check_link_sftp import Auth, FixtureSFTP
import paramiko


class RomEnvironmentTest(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name)
        self.card=self.root/"card"
        self.roms=self.card/"ROMS"
        self.roms.mkdir(parents=True)
        self.source=self.root/"My legal fixture.gba"
        self.data=b"Synthetic test ROM bytes, never executed."*18000
        self.source.write_bytes(self.data)
        self.spec=plan("game-boy-advance")
        self.sha=hashlib.sha256(self.data).hexdigest()

    def test_platform_aliases_and_raw_only(self):
        for alias,system in (
            ("game-boy-advance","gba"),("gba","gba"),("game-boy-color","gbc"),
            ("game-boy","gb"),("super-nintendo","snes"),("sega-genesis","megadrive"),
            ("nintendo-64","n64"),("nintendo-ds","nds"),("32x","sega32x"),
            ("turbografx","pcengine"),("snk-neo-geo-pocket-color","ngpc"),
            ("nintendo-virtual-boy","vb"),("nes","nes"),
        ):
            with self.subTest(alias=alias):
                self.assertEqual(plan(alias).id,system)
        for unsupported in ("ps3","playstation-3","xbox","playstation-2","psp","playstation-portable","gamecube","sega-cd","mame","windows","unknown","../gba"):
            self.assertIsNone(plan(unsupported))
        self.assertNotIn(".fds",plan("nes").extensions)
        self.assertNotIn(".zip",self.spec.extensions)
        self.assertEqual(self.spec.max_size,64*1024**2)
        with self.assertRaises(ValueError):
            inspect_sd(replace(self.spec,folder_candidates=("..",)),self.card)

    def test_inspection_is_read_only_and_exposes_only_selected_storage(self):
        target=self.roms/"Nintendo Game Boy Advance"
        target.mkdir()
        core=self.card/"MUOS"/"core"/"mgba_libretro.so"
        core.parent.mkdir(parents=True)
        core.write_bytes(b"synthetic core presence fixture")
        bios=self.roms/"BIOS"/"gba_bios.bin"
        bios.parent.mkdir()
        bios.write_bytes(b"synthetic BIOS presence fixture")
        emulator=self.roms/"Ports"/"retroarch"/"retroarch"
        emulator.parent.mkdir(parents=True)
        emulator.write_bytes(b"synthetic executable presence fixture")
        before=sorted(p.relative_to(self.card).as_posix() for p in self.card.rglob("*"))
        env=inspect_sd(self.spec,self.card)
        self.assertEqual(env.firmware,"muos_layout")
        self.assertEqual(env.rom_directory,str(target))
        self.assertTrue(env.directory_exists)
        self.assertEqual((env.core_state,env.core_path),("present",str(core)))
        self.assertEqual((env.emulator_state,env.emulator_path),("present",str(emulator)))
        self.assertEqual((env.bios_state,env.bios_paths),("files_present",(str(bios),)))
        # Explicit ROMS selection does not inspect its parent/sibling MUOS.
        scoped=inspect_sd(self.spec,self.roms)
        self.assertEqual(scoped.firmware,"unknown")
        self.assertEqual(scoped.core_state,"not_found_on_visible_storage")
        self.assertEqual(scoped.core_path,"")
        self.assertEqual(before,sorted(p.relative_to(self.card).as_posix() for p in self.card.rglob("*")))

    def test_sd_unknown_environment_creates_only_registry_child_and_stages(self):
        env=inspect_sd(self.spec,self.card)
        self.assertEqual(env.core_state,"unknown")
        self.assertEqual(env.emulator_state,"unknown")
        self.assertFalse(env.directory_exists)
        self.assertFalse(list(self.roms.iterdir()))
        progress=[]
        result=stage_sd(self.spec,self.source,self.card,progress=lambda *v:progress.append(v))
        target=self.roms/"gba"/self.source.name
        self.assertEqual(result.destination,str(target))
        self.assertEqual(result.sha256,self.sha)
        self.assertFalse(result.already_present)
        self.assertTrue(result.environment.directory_exists)
        self.assertEqual(result.environment.core_state,"unknown")
        self.assertEqual(target.read_bytes(),self.data)
        self.assertEqual(list(self.roms.iterdir()),[target.parent])
        self.assertEqual(list(target.parent.iterdir()),[target])
        self.assertEqual([x[0] for x in progress],sorted(x[0] for x in progress))
        self.assertEqual(progress[-1],(len(self.data)*3,len(self.data)*3,"staged"))
        self.assertTrue(stage_sd(self.spec,self.source,self.roms).already_present)

    def test_existing_named_system_and_conflicts(self):
        target=self.roms/"Nintendo Game Boy Advance"
        target.mkdir()
        result=stage_sd(self.spec,self.source,self.card)
        self.assertEqual(Path(result.destination).parent,target)
        destination=Path(result.destination)
        destination.write_bytes(b"do not replace")
        with self.assertRaises(FileExistsError):
            stage_sd(self.spec,self.source,self.card)
        self.assertEqual(destination.read_bytes(),b"do not replace")
        self.assertEqual(list(target.iterdir()),[destination])
        (self.roms/"gba").mkdir()
        with self.assertRaisesRegex(ValueError,"More than one"):
            inspect_sd(self.spec,self.card)

    def test_bad_source_extension_signature_and_empty_size(self):
        for name,data in (
            ("bad.zip",b"fixture"),("bad.gba",b"PK\x03\x04fakezip"),
            ("empty.gba",b""),("web.gba",b"<!doctype html>fixture"),
            ("code.gba",b"\x7fELFfake"),("bad.exe",b"fixture"),
        ):
            path=self.root/name
            path.write_bytes(data)
            with self.subTest(name=name),self.assertRaises(ValueError):
                stage_sd(self.spec,path,self.card)
            self.assertFalse(list(self.roms.iterdir()))
        huge=self.root/"huge.gba"
        with huge.open("wb") as stream:
            stream.truncate(self.spec.max_size+1)
        with self.assertRaises(ValueError):
            stage_sd(self.spec,huge,self.card)
        self.assertFalse(list(self.roms.iterdir()))

    def test_missing_rom_root_and_selected_ports_never_writes(self):
        self.roms.rmdir()
        with self.assertRaisesRegex(ValueError,"No existing ROMS"):
            stage_sd(self.spec,self.source,self.card)
        self.assertFalse(list(self.card.iterdir()))
        ports=self.card/"Ports"
        ports.mkdir()
        with self.assertRaisesRegex(ValueError,"No existing ROMS"):
            stage_sd(self.spec,self.source,ports)
        self.assertFalse(list(ports.iterdir()))

    def test_cancel_and_readback_mutation_leave_no_final(self):
        target=self.roms/"gba"
        target.mkdir()
        for phase in ("copy","verify_readback"):
            stopped=[]
            def notify(n,total,current):
                if current==phase:stopped.append(True)
            with self.subTest(phase=phase),self.assertRaises(InterruptedError):
                stage_sd(self.spec,self.source,self.card,lambda:bool(stopped),notify)
            self.assertFalse(list(target.iterdir()))
        def corrupt(done,total,phase):
            if phase=="verify_readback" and done<total:
                partial=next(target.glob("*.part"))
                with partial.open("r+b") as f:
                    f.seek(-4,2)
                    f.write(b"bad!")
        with self.assertRaises((ValueError,PermissionError)):
            stage_sd(self.spec,self.source,self.card,progress=corrupt)
        self.assertFalse(list(target.iterdir()))

    def test_late_conflict_does_not_overwrite(self):
        target=self.roms/"gba"
        target.mkdir()
        final=target/self.source.name
        def conflict(done,total,phase):
            if phase=="verify_readback" and done==total:
                final.write_bytes(b"late conflict")
        with self.assertRaises(FileExistsError):
            stage_sd(self.spec,self.source,self.card,progress=conflict)
        self.assertEqual(final.read_bytes(),b"late conflict")
        self.assertEqual(list(target.iterdir()),[final])

    def test_sftp_real_encrypted_fixture(self):
        device=self.root/"device"
        storage=device/"Primary Storage"
        roms=storage/"ROMS"
        roms.mkdir(parents=True)
        core=storage/"MUOS"/"core"/"mgba_libretro.so"
        core.parent.mkdir(parents=True)
        core.write_bytes(b"synthetic fixture")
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
            env=inspect_sftp(self.spec,client,transport.STORAGE[0])
            self.assertEqual(env.firmware,"muos_alias")
            self.assertEqual(env.core_path,"/Primary Storage/MUOS/core/mgba_libretro.so")
            self.assertEqual(env.core_state,"present")
            self.assertEqual(env.emulator_state,"unknown")
            self.assertFalse(env.directory_exists)
            self.assertFalse(list(roms.iterdir()))
            with self.assertRaises(ValueError):
                inspect_sftp(self.spec,client,"Boot")
            result=stage_sftp(self.spec,self.source,client,transport.STORAGE[0])
            final=roms/"gba"/self.source.name
            self.assertEqual(result.destination,"/Primary Storage/ROMS/gba/"+self.source.name)
            self.assertEqual(result.sha256,self.sha)
            self.assertEqual(final.read_bytes(),self.data)
            self.assertTrue(stage_sftp(self.spec,self.source,client,transport.STORAGE[0]).already_present)
            final.write_bytes(b"existing")
            with self.assertRaises(FileExistsError):
                stage_sftp(self.spec,self.source,client,transport.STORAGE[0])
            self.assertEqual(final.read_bytes(),b"existing")
            final.unlink()
            stopped=[]
            def notify(n,total,phase):
                if phase=="copy":stopped.append(True)
            with self.assertRaises(InterruptedError):
                stage_sftp(self.spec,self.source,client,transport.STORAGE[0],lambda:bool(stopped),notify)
            self.assertFalse(list(final.parent.iterdir()))
            (roms/"Nintendo Game Boy Advance").mkdir()
            with self.assertRaisesRegex(ValueError,"More than one"):
                inspect_sftp(self.spec,client,transport.STORAGE[0])
        finally:
            if client:client.close()
            if connection:connection.close()
            closed.set();thread.join(5)
        self.assertFalse(errors,errors)


if __name__=="__main__":
    unittest.main()