"""Offline update failures, retry and migration from the shipped 0.2.14 manager."""
import hashlib
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest

from tools.package import build_manager, write_update_archive

ROOT = Path(__file__).resolve().parents[1]


class UpdateRecovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.app = base / "anberhub"
        self.old = self.app / "versions/0.2.14"
        self.old.mkdir(parents=True)
        self.script = self.app / "update.sh"
        self.script.write_bytes((ROOT / "device/update.sh").read_bytes())
        (self.app / "current").write_text("0.2.14\n")
        (self.app / "previous").write_text("0.2.13\n")
        (self.old / ".anberhub-owned").write_text("0.2.14\n")
        (self.old / "anberhub").write_bytes(b"old")
        (self.old / "catalog.tsv").write_bytes(b"ANBERHUB\t1\n")
        (self.old / "manage.sh").write_bytes(b"#!/bin/sh\n")
        (self.app / "custom-sources.tsv").write_bytes(b"personal")
        self.bin = base / "bin"
        self.bin.mkdir()
        self.env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}", FIXTURES=str(base))
        curl = self.bin / "curl"
        curl.write_text(r"""#!/bin/sh
set -eu
while [ "$#" -gt 0 ]; do
  case "$1" in -o) out=$2; shift;; https://*) url=$1;; esac
  shift
done
if [ "${CUT:-}" = yes ] && [ "$(basename "$url")" != release.tsv ]; then
  printf partial > "$out"
  exit 28
fi
cp "$FIXTURES/$(basename "$url")" "$out"
""")
        curl.chmod(0o755)
        archive = base / "anberhub-0.3.0.tar.gz"
        write_update_archive(archive, {"anberhub": b"new", "catalog.tsv": b"ANBERHUB\t1\n",
                                       "manage.sh": build_manager()})
        raw = archive.read_bytes()
        self.offer = ["0.3.0", hashlib.sha256(raw).hexdigest(), str(len(raw))]
        (base / "release.tsv").write_text("ANBERHUB-RELEASE\t1\n" + "\t".join(self.offer) + "\n")

    def invoke(self, *args, fail=False, **env):
        result = subprocess.run(["sh", self.script, *args], env={**self.env, **env},
                                capture_output=True, timeout=15)
        self.assertEqual(result.returncode != 0, fail, result.stderr)
        self.assertEqual((self.app / "custom-sources.tsv").read_bytes(), b"personal")
        self.assertFalse(list(self.app.glob(".*")))
        self.assertFalse(list((self.app / "versions").glob(".stage.*")))

    def pointers(self, current, previous):
        self.assertEqual((self.app / "current").read_text(), current + "\n")
        self.assertEqual((self.app / "previous").read_text(), previous + "\n")

    def test_interrupted_download_then_retry(self):
        self.invoke("--apply", *self.offer, CUT="yes", fail=True)
        self.pointers("0.2.14", "0.2.13")
        self.assertFalse((self.app / "versions/0.3.0").exists())
        self.invoke("--apply", *self.offer)
        self.pointers("0.3.0", "0.2.14")

    def test_pointer_write_failure_does_not_lose_rollback(self):
        mv = self.bin / "mv"
        mv.write_text('#!/bin/sh\nfor arg do case "$arg" in */current) exit 1;; esac; done\n'
                      'exec /bin/mv "$@"\n')
        mv.chmod(0o755)
        self.invoke("--apply", *self.offer, fail=True)
        self.pointers("0.2.14", "0.2.13")
        mv.unlink()
        self.invoke("--apply", *self.offer)
        self.pointers("0.3.0", "0.2.14")

    def test_incomplete_or_unowned_rollback(self):
        self.invoke("--apply", *self.offer)
        for name in ("anberhub", "catalog.tsv", "manage.sh", ".anberhub-owned"):
            with self.subTest(name=name):
                path = self.old / name
                original = path.read_bytes()
                path.write_bytes(b"0.1.0\n" if name == ".anberhub-owned" else b"")
                self.invoke("--rollback", fail=True)
                self.pointers("0.3.0", "0.2.14")
                self.assertFalse((self.app / "auto-update.disabled").exists())
                path.write_bytes(original)

    def test_shipped_manager_migration_and_rollback(self):
        with tarfile.open(ROOT / "docs/download/anberhub-0.2.14.tar.gz") as release:
            manager = release.extractfile("manage.sh").read()
        updater = manager.split(b"ANBERHUB_UPDATER_V2'\n", 1)[1].split(b"ANBERHUB_UPDATER_V2\n", 1)[0]
        (self.old / "manage.sh").write_bytes(manager)
        self.script.write_bytes(updater)
        self.invoke("--apply", *self.offer)
        new = self.app / "versions/0.3.0/manage.sh"
        subprocess.run(["sh", new, "update-check-manual", self.app], env=self.env, check=True, timeout=15)
        self.assertEqual(self.script.read_bytes(), (ROOT / "device/update.sh").read_bytes())
        self.invoke("--rollback")
        self.assertEqual(self.script.read_bytes(), updater)
        self.pointers("0.2.14", "0.3.0")
