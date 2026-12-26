"""Exercise the packaged launcher in synthetic firmware directory layouts."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from tools.package import VERSION, build_manager


ROOT = Path(__file__).resolve().parents[1]


class LauncherTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.app = self.root / "Test Ports/anberhub"
        self.launcher = self.app.parent / "AnberHub.sh"
        self.release = self.app / "versions" / VERSION
        self.release.mkdir(parents=True)
        self.catalog = self.app / "catalog.tsv"
        (self.release / "catalog.tsv").write_bytes(b"packaged")
        (self.release / "manage.sh").write_bytes(b"#!/bin/sh\n")
        binary = self.release / "anberhub"
        binary.write_text('#!/bin/sh\nprintf "%s\\n" "$PWD" "$@"\n')
        binary.chmod(0o755)
        (self.app / "current").write_text(VERSION + "\n")
        script = (ROOT / "device/AnberHub.sh").read_text()
        for prefix in ("/mnt/", "/userdata/"):
            script = script.replace(prefix, str(self.root) + prefix)
        self.launcher.write_text(script)

    def invoke(self, **env):
        return subprocess.run(["sh", self.launcher], cwd=self.root, timeout=5,
                              env={**os.environ, **env}, text=True, capture_output=True)

    def test_existing_autoinstall_only(self):
        for folder in ("mnt/mmc/ports", "mnt/sdcard/ports", "userdata/roms/ports"):
            with self.subTest(folder=folder):
                queue = self.root / folder / "autoinstall"
                queue.mkdir(parents=True)
                result = self.invoke()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.splitlines(), [
                    str(self.app), "--catalog", str(self.catalog), "--manager",
                    str(self.release / "manage.sh"), "--autoinstall", str(queue)])
                queue.rmdir()
        self.assertEqual(self.invoke().stdout.splitlines()[-1], "")
        self.assertEqual(self.catalog.read_bytes(), b"packaged")
        self.catalog.write_bytes(b"existing")
        self.assertEqual(self.invoke().returncode, 0)
        self.assertEqual(self.catalog.read_bytes(), b"existing")

    def test_incomplete_first_copy_retries_without_partial_file(self):
        cp = self.root / "cp"
        cp.write_text('#!/bin/sh\nprintf partial > "$2"\nexit 1\n')
        cp.chmod(0o755)
        self.assertNotEqual(self.invoke(PATH=str(self.root) + ":" + os.environ["PATH"]).returncode, 0)
        self.assertFalse(self.catalog.exists())
        self.assertEqual(list(self.app.glob(".first-catalog.*")), [])
        self.assertEqual(self.invoke().returncode, 0)
        self.assertEqual(self.catalog.read_bytes(), b"packaged")

    def test_incomplete_release_and_invalid_version(self):
        (self.release / "manage.sh").write_bytes(b"")
        self.assertNotEqual(self.invoke().returncode, 0)
        (self.app / "current").write_text(VERSION + "\nother\n")
        self.assertNotEqual(self.invoke().returncode, 0)
        self.assertFalse(self.catalog.exists())

    def test_manager_reproducibility(self):
        # A retry checks the entire embedded manager byte-for-byte.
        from unittest.mock import patch
        first = build_manager()
        with patch("time.time", return_value=1900000000):
            self.assertEqual(first, build_manager())
