"""SD/ADB metadata fixtures and actual encrypted read-only KNULLI SFTP loopback."""
import json
from pathlib import Path
import socket
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from link_v2.adb_device import ADB, network_host
from link_v2.services import sd_inventory, catalog_index, record, knulli_inventory
from link_v2.rom_inventory import record_rom, SYSTEMS
from link_v2.sftp_device import connect, knulli_identity

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tests"))
from check_link_sftp import FixtureSFTP
import paramiko

CAT=json.loads((ROOT/"docs/catalog.json").read_text(encoding="utf-8"))["entries"]
STARD=[x for x in CAT if x["id"] in {"pm:stardewvalley.zip","pm:stardewvalleymainline.zip"}]
for e in STARD:
    e["art"]=e["cover"]


class DeviceInventoryTest(unittest.TestCase):
    def test_exact_portmaster_marker_disambiguates_without_title_guess(self):
        index=catalog_index(STARD)
        location="/userdata/roms/ports/StardewValley.sh"
        ambiguous=record("StardewValley.sh",location,index)
        self.assertEqual(ambiguous["catalogId"],"")
        matched=record("StardewValley.sh",location,index,b"#!/bin/bash\n# PORTMASTER: stardewvalley.zip, StardewValley.sh\n")
        self.assertEqual(matched["catalogId"],"pm:stardewvalley.zip")
        self.assertTrue(matched["art"].endswith("/stardewvalley/cover.png"))
        self.assertEqual(matched["recordType"],"port")
        self.assertEqual(matched["status"],"Launcher found")
        self.assertEqual(matched["size"],"-")
        unknown=record("StardewValley.sh",location,index,b"#!/bin/bash\n# PORTMASTER: other.zip, StardewValley.sh\n")
        self.assertEqual(unknown["catalogId"],"")
        self.assertFalse(matched["updateAvailable"])

    def test_sd_only_metadata_and_stable_ids(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            roms=root/"ROMS"
            gba=roms/"gba";gba.mkdir(parents=True)
            file=gba/"Fixture (USA).gba";file.write_bytes(b"synthetic bytes")
            (gba/"unrelated.txt").write_text("skip")
            (gba/"saves").mkdir();(gba/"saves"/"hidden.gba").write_bytes(b"skip")
            bios=roms/"BIOS";bios.mkdir();(bios/"not-a-game.gba").write_bytes(b"skip")
            misc=roms/"unknown";misc.mkdir();(misc/"not-a-game.gba").write_bytes(b"skip")
            # Deliberately ensure ROM inventory never opens the file contents.
            original=Path.open
            def reject_rom(self,*args,**kwargs):
                if self.suffix.casefold()==".gba":raise AssertionError("ROM content opened")
                return original(self,*args,**kwargs)
            with patch.object(Path,"open",reject_rom):
                first=sd_inventory(root,[])
                second=sd_inventory(roms,[])
            self.assertEqual(first,second)
            self.assertEqual(len(first),1)
            row=first[0]
            self.assertTrue(row["romFile"])
            self.assertEqual(row["kind"],"ROM")
            self.assertEqual(row["systemId"],"gba")
            self.assertEqual(row["platform"],"Game Boy Advance")
            self.assertEqual(row["sizeBytes"],len(b"synthetic bytes"))
            self.assertEqual(row["catalogId"],"")
            self.assertFalse(row["ready"])
            self.assertFalse(row["updateAvailable"])
            same=record_rom(SYSTEMS["gba"],file.name,str(file),1000)
            self.assertEqual(row["id"],same["id"])

    def test_direct_roms_root_does_not_duplicate_port_scan(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/"ROMS";ports=root/"Ports";ports.mkdir(parents=True)
            (ports/"StardewValley.sh").write_bytes(b"#!/bin/sh\n# PORTMASTER: stardewvalley.zip, StardewValley.sh\n")
            rows=sd_inventory(root,STARD)
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0]["catalogId"],"pm:stardewvalley.zip")

    def test_adb_bounded_metadata_and_host_detection(self):
        dev=object.__new__(ADB)
        commands=[]
        dev.exists=lambda path,kind="f":True
        def shell(command):
            commands.append(command)
            if command.startswith("ip "):
                return b"9: wlan1 inet 10.77.0.9/24 scope global wlan1\r\n"
            return b"16777216\0/userdata/roms/gba/Fixture.gba\0"
        dev.shell=shell
        self.assertEqual(dev.file_metadata("/userdata/roms/gba",(".gba",)),[("Fixture.gba",16777216)])
        self.assertIn("stat -c %s",commands[0])
        self.assertNotIn("head -c",commands[0])
        self.assertEqual(network_host(dev),"10.77.0.9")
        dev.shell=lambda _:b"9: wlan0 inet 192.168.1.2/24\n10: wlan1 inet 192.168.1.3/24\n"
        self.assertEqual(network_host(dev),"")
        with self.assertRaises(ValueError):dev.file_metadata("/userdata/roms/gba",("*.bad;command",))

    def test_real_encrypted_knulli_sftp_and_fingerprint_gate(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            osfile=root/"usr"/"lib"/"os-release";osfile.parent.mkdir(parents=True)
            osfile.write_text('OS_NAME=knulli\nVERSION=gladiator-ii\n')
            roms=root/"userdata"/"roms";gba=roms/"gba";gba.mkdir(parents=True)
            rom=gba/"Fixture.gba";rom.write_bytes(b"synthetic ROM")
            ports=roms/"ports";ports.mkdir()
            launcher=ports/"StardewValley.sh"
            launcher.write_bytes(b"#!/bin/sh\n# PORTMASTER: stardewvalley.zip, StardewValley.sh\n")
            calls=[]
            class Auth(paramiko.ServerInterface):
                def check_auth_password(self,user,password):
                    calls.append(user)
                    return paramiko.AUTH_SUCCESSFUL if (user,password)==("root","fixture-only") else paramiko.AUTH_FAILED
                def get_allowed_auths(self,user):return "password"
                def check_channel_request(self,kind,chanid):
                    return paramiko.OPEN_SUCCEEDED if kind=="session" else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED
            for allow in (False,True):
                sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(1)
                port=sock.getsockname()[1];closed=threading.Event()
                key=paramiko.RSAKey.generate(2048)
                server_errors=[]
                def server():
                    t=None
                    try:
                        s,_=sock.accept();t=paramiko.Transport(s);t.add_server_key(key)
                        t.set_subsystem_handler("sftp",paramiko.SFTPServer,FixtureSFTP,root=root)
                        t.start_server(server=Auth());closed.wait(10)
                    except EOFError as exc:
                        if allow:server_errors.append(str(exc))
                    except Exception as exc:
                        server_errors.append(str(exc))
                    finally:
                        if t:t.close()
                        sock.close()
                th=threading.Thread(target=server,daemon=True);th.start()
                connection=client=None
                fingerprints=[]
                try:
                    if not allow:
                        with self.assertRaises(InterruptedError):
                            connect("127.0.0.1",port,"fixture-only",lambda ip,fp:(fingerprints.append(fp) or False),"knulli","root")
                        self.assertEqual(calls,[])
                    else:
                        connection,client=connect("127.0.0.1",port,"fixture-only",lambda ip,fp:(fingerprints.append(fp) or True),"knulli","root")
                        self.assertEqual(calls,["root"])
                        self.assertEqual(knulli_identity(client),"gladiator-ii")
                        rows=knulli_inventory(client,STARD)
                        self.assertEqual(len(rows),2)
                        self.assertEqual(next(r for r in rows if r["romFile"])["sizeBytes"],len(b"synthetic ROM"))
                        self.assertEqual(next(r for r in rows if r["recordType"]=="port")["catalogId"],"pm:stardewvalley.zip")
                    self.assertTrue(fingerprints[0].startswith("SHA256:"))
                finally:
                    if client:client.close()
                    if connection:connection.close()
                    closed.set();th.join(3)
                self.assertFalse(server_errors,server_errors)
            self.assertEqual(rom.read_bytes(),b"synthetic ROM")
            self.assertEqual(list(gba.iterdir()),[rom])


if __name__=="__main__":
    unittest.main()
