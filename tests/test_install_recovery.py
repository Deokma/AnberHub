"""Offline recovery tests. Every download uses local synthetic data."""
import errno
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "device"))
import rom_install
import rom_sources
import store_install as store


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = Path(tmp.name)
        self.roms = self.app / "library"
        self.roms.mkdir()
        self.status = store.Status(self.app / ".store-status")
        env = patch.dict(os.environ, ANBERHUB_ROMS=str(self.roms))
        env.start()
        self.addCleanup(env.stop)

    def test_partial_http_responses_do_not_reach_installer(self):
        for i, headers in enumerate((
            {"Content-Length": "0"}, {"Content-Length": "bad"},
            {"Content-Length": "1"}, {"Content-Length": "90"},
            {"Content-Range": "bytes 0-3/10"}
        )):
            with self.subTest(headers=headers):
                source = io.BytesIO(b"demo")
                source.headers = headers
                with self.assertRaises(ValueError):
                    store.stream_source(source, self.app / str(i), self.status)

    def test_interrupted_custom_download_retry_keeps_save(self):
        ports = self.app / "ports"
        dest = ports / "sonicmania"
        dest.mkdir(parents=True)
        save = dest / "game.sav"
        save.write_bytes(b"saved game")
        blob = io.BytesIO()
        with zipfile.ZipFile(blob, "w") as archive:
            archive.writestr("Data.rsdk", b"fixture data")
        url = "https://example.test/owned.zip"

        class Response(io.BytesIO):
            headers = {"Content-Length": str(len(blob.getvalue()))}

            def geturl(self):
                return url

        class Interrupted(Response):
            def read1(self, size):
                if self.tell():
                    raise ConnectionResetError("private details")
                return self.read(12)

        args = ["custom", str(self.app), str(ports), "pm:sonic.mania.zip", url]
        with patch.object(store.urllib.request, "build_opener") as opener:
            opener.return_value.open.side_effect = [
                Interrupted(blob.getvalue()), Response(blob.getvalue())]
            self.assertEqual(store.main(args), 1)
            self.assertIn("Download interrupted", self.status.path.read_text())
            self.assertNotIn("private details", self.status.path.read_text())
            self.assertEqual(list(dest.iterdir()), [save])
            self.assertEqual(list((self.app / "custom-cache").iterdir()), [])
            self.assertEqual(store.main(args), 0)
        self.assertEqual((dest / "Data.rsdk").read_bytes(), b"fixture data")
        self.assertEqual(save.read_bytes(), b"saved game")

    def test_legacy_copy_fat_failure_and_retry(self):
        legacy = self.app / "legacy"
        (legacy / "nes").mkdir(parents=True)
        original = legacy / "nes" / "game.nes"
        original.write_bytes(b"fixture")
        target = self.roms / "nes"
        copy = rom_install._copy_verified
        calls = []

        def no_space(*args):
            calls.append(args[1])
            if len(calls) == 2:
                raise OSError(errno.ENOSPC, "full")
            return copy(*args)

        with patch.object(rom_install, "_LEGACY_ROOT", legacy), \
             patch.object(os, "link", side_effect=OSError(errno.EPERM, "FAT")):
            rom_sources.write_list(self.app, "nes", self.status)
            self.assertFalse(target.exists())
            self.assertEqual(rom_install.list_roms(self.app, "nes"), [])
            with patch.object(rom_install, "_copy_verified", no_space):
                self.assertEqual(rom_install.migrate_legacy_roms(self.app, "nes"), [])
            self.assertEqual(len(calls), 2)
            self.assertEqual(list(target.iterdir()), [])
            self.assertEqual(rom_install.migrate_legacy_roms(self.app, "nes"), ["game.nes"])
            self.assertEqual((target / "game.nes").read_bytes(), b"fixture")
            self.assertEqual(original.read_bytes(), b"fixture")

    def test_descriptor_exhaustion_after_link_rolls_back_rom(self):
        source = self.app / "demo.nes"
        source.write_bytes(b"fixture")
        with patch.object(os, "dup", side_effect=OSError(errno.EMFILE, "busy")):
            with self.assertRaises(OSError):
                rom_install.rom_install(source, self.app, "nes", self.status)
        self.assertEqual(list((self.roms / "nes").iterdir()), [])
        self.assertEqual(source.read_bytes(), b"fixture")

    def test_rom_launch_reaches_dispatch_without_ports(self):
        args = ["rom-launch", str(self.app), str(self.app / "missing"), "nes", "demo.nes"]
        with patch.object(rom_sources, "dispatch") as dispatch:
            self.assertEqual(store.main(args[:-1]), 2)
            dispatch.assert_not_called()
            self.assertEqual(store.main(args), 0)
            self.assertEqual(dispatch.call_args.args[4], "demo.nes")

    def test_interrupted_catalog_refresh_keeps_both_files(self):
        curl = self.app / "curl"
        curl.write_text('#!/bin/sh\nwhile [ "$1" != -o ]; do shift; done\nprintf partial > "$2"\nexit 18\n')
        curl.chmod(0o755)
        catalog = self.app / "catalog.tsv"
        pending = self.app / "catalog.tsv.next"
        catalog.write_bytes(b"live")
        pending.write_bytes(b"previous")
        env = dict(os.environ, PATH=str(self.app) + ":" + os.environ["PATH"])
        result = subprocess.run(["sh", ROOT / "device/manage.sh", "refresh", catalog], env=env)
        self.assertEqual(result.returncode, 10)
        self.assertEqual(catalog.read_bytes(), b"live")
        self.assertEqual(pending.read_bytes(), b"previous")
        self.assertEqual(list(self.app.glob(".anberhub-catalog.*")), [])


if __name__ == "__main__":
    unittest.main()
