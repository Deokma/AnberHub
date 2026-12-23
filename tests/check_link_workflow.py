"""Headless end-to-end checks for the real Windows Link session. No sockets or games."""
import io
import json
import posixpath
import stat
import tempfile
import threading
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from test_link_mailbox import BASE, CARD, IDS, NONCE, REQ, STATUS, MemorySFTP, request, status
import AnberHubLink as gui


class Device(MemorySFTP):
    def __init__(self):
        super().__init__()
        self.closed = False

    def close(self):
        self.closed = True

    def mkdir(self, p):
        if p in self.nodes:
            raise FileExistsError(p)
        if not stat.S_ISDIR(self.lstat(posixpath.dirname(p)).st_mode):
            raise NotADirectoryError(p)
        self.mutations.append(("mkdir", p))
        self.seed(p, mode=stat.S_IFDIR)


class LinkSessionSmoke(unittest.TestCase):
    def fixture(self, recipe_id):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.recipe = gui.core.RECIPES[recipe_id]
        self.remote = posixpath.join(posixpath.dirname(BASE), self.recipe.port_dir,
                                     *self.recipe.destination_suffix)
        self.fs = Device()
        self.fs.seed(BASE + "/catalog.tsv", b"fixture catalog\n")
        self.fs.seed(BASE + "/" + REQ, request(catalog_id=recipe_id))
        self.fs.seed(self.remote, mode=stat.S_IFDIR)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.cancel = threading.Event()
        self.known = {recipe_id: str(self.root)}
        self.prompts, self.events = [], []
        self.payloads = {}
        # Discovery never scans the real PC. Known source is our temporary folder.
        self.stack.enter_context(patch.object(gui.core, "discover", side_effect=AssertionError("unexpected discovery")))
        for f in self.recipe.required_files:
            data = ("synthetic " + f).encode("ascii")
            if f=="Stardew Valley.runtimeconfig.json":data=json.dumps({"runtimeOptions":{"tfm":"net6.0"}}).encode()
            if f=="Stardew Valley.exe":data=b"MZfixture"
            (self.root / f).write_bytes(data)
            self.payloads[f] = data
        for d in self.recipe.required_dirs:
            folder = self.root / d
            folder.mkdir(parents=True)
            (folder / "test.dat").write_bytes(b"fixture")
            self.payloads[d + "/test.dat"] = b"fixture"
            (folder / "SAVEGAME").mkdir()
            (folder / "SAVEGAME" / "slot.sav").write_bytes(b"must remain local")
        if recipe_id=="pm:riddledcorpses.zip":
            (self.root/"track.ogg").write_bytes(b"fixture audio");self.payloads["track.ogg"]=b"fixture audio"
        if recipe_id=="pm:stardewvalleymainline.zip":
            (self.root/"System.Runtime.dll").write_bytes(b"fixture");self.payloads["System.Runtime.dll"]=b"fixture"
            (self.root/"Mods").mkdir();(self.root/"Mods"/"private.txt").write_bytes(b"never transfer")
        (self.root / "user-note.txt").write_bytes(b"unrelated user file")

    def execute(self, answer=lambda kind: True):
        handle = io.BytesIO()
        def fake_connect(host, port, password, approve):
            self.assertEqual((host, port, password), ("fixture.invalid", 2022, "not-a-password"))
            if not approve(host, "SHA256:fixture"):
                raise InterruptedError("unapproved fixture identity")
            return handle, self.fs

        def ask(kind, *args):
            self.prompts.append(kind)
            return answer(kind)

        def emit(*evt):
            self.events.append(evt)
        # A previous GUI selection must not override the handheld's recipe.
        session = gui.Session(self.cancel, emit, ask, set())
        with patch.object(gui.core, "connect", side_effect=fake_connect):
            session.run("wait", IDS[0], self.known, "fixture.invalid", 2022, "not-a-password", CARD)
        self.assertTrue(self.fs.closed)
        self.assertTrue(handle.closed)

    def test_receive_and_verify_all_games_with_explicit_approval(self):
        for rid in IDS:
            with self.subTest(recipe=rid):
                self.fixture(rid)
                self.execute()
                self.assertEqual(self.prompts, ["fingerprint", "request", "transfer"])
                self.assertTrue(any(event[0] == "complete" for event in self.events), self.events)
                self.assertFalse(any(event[0] == "error" for event in self.events), self.events)
                actual_files = {p[len(self.remote) + 1:]: data for p, (mode, data) in self.fs.nodes.items()
                                if p.startswith(self.remote + "/") and stat.S_ISREG(mode)}
                self.assertEqual(actual_files, self.payloads)
                total = sum(map(len, self.payloads.values()))
                self.assertEqual(self.fs.read(BASE + "/" + STATUS), status("complete", total, total))
                self.assertEqual(self.fs.read(BASE + "/" + REQ), request(catalog_id=rid))
                self.stack.close()

    def test_declined_copy_does_not_send_assets(self):
        self.fixture(IDS[2])
        self.execute(lambda kind: kind != "transfer")
        self.assertEqual(self.prompts, ["fingerprint", "request", "transfer"])
        self.assertEqual(self.fs.listdir(self.remote), [])
        self.assertEqual(self.fs.read(BASE + "/" + STATUS), status("cancelled", 0, sum(map(len, self.payloads.values()))))

    def test_new_request_during_confirmation_aborts_old_send(self):
        self.fixture(IDS[2])
        def replace_at_approval(kind):
            if kind == "transfer":
                self.fs.seed(BASE + "/" + REQ, request("b" * 32, IDS[3]))
            return True

        self.execute(replace_at_approval)
        self.assertEqual(self.fs.listdir(self.remote), [])
        self.assertEqual(self.fs.read(BASE + "/" + REQ), request("b" * 32, IDS[3]))
        self.assertEqual(self.fs.read(BASE + "/" + STATUS), status("awaiting", 0, 0))

    def test_existing_different_data_is_preserved_and_reported(self):
        self.fixture(IDS[2])
        dest = self.remote + "/" + self.recipe.required_files[0]
        self.fs.seed(dest, b"existing different bytes")
        self.execute()
        self.assertEqual(self.fs.read(dest), b"existing different bytes")
        self.assertTrue(any(event[0] == "error" for event in self.events), self.events)
        self.assertEqual(self.fs.read(BASE + "/" + STATUS), status("error", 0, sum(map(len, self.payloads.values()))))

    def test_completed_request_is_not_recopied_by_fresh_session(self):
        self.fixture(IDS[2])
        self.fs.seed(BASE + "/" + STATUS, status("complete", 5, 5))
        with patch.object(self.cancel, "wait", side_effect=lambda *args: self.cancel.set()):
            self.execute()
        self.assertEqual(self.prompts, ["fingerprint"])
        self.assertFalse(self.fs.mutations)
        self.assertEqual(self.fs.listdir(self.remote), [])
        self.assertEqual(self.fs.read(BASE + "/" + STATUS), status("complete", 5, 5))


if __name__ == "__main__":
    unittest.main(verbosity=2)
