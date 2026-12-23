"""Offline contract tests for the SD-card request/status handoff (no sockets)."""
import errno
import io
import posixpath as path
import stat
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "link"))
import link_mailbox as mb

CARD = "Primary Storage"
BASE = f"/{CARD}/ROMS/Ports/anberhub"
ALT = f"/{CARD}/ports/anberhub"
NONCE = "0123456789abcdef" * 2
OTHER = "fedcba9876543210" * 2
from recipes import RECIPES
IDS = tuple(RECIPES)
REQ = "link-request.tsv"
STATUS = "link-status.tsv"


def request(nonce=NONCE, catalog_id=IDS[0]):
    return f"ANBERHUB-LINK\t1\n{nonce}\t{catalog_id}\n".encode("ascii")


def status(state, done, total, nonce=NONCE):
    return f"ANBERHUB-LINK-STATUS\t1\n{nonce}\t{state}\t{done}\t{total}\n".encode("ascii")


class MemorySFTP:
    """Small POSIX filesystem: log mutations and distinguish standard vs replacing rename."""
    def __init__(self):
        self.nodes = {"/": (stat.S_IFDIR, b"")}
        self.mutations = []
        self.before_publish = None
        self.no_replace_extension = False

    def seed(self, p, data=b"", mode=stat.S_IFREG):
        parent = path.dirname(p)
        if parent not in self.nodes:
            self.seed(parent, mode=stat.S_IFDIR)
        self.nodes[p] = mode, data

    def read(self, p):
        return self.nodes[p][1]

    def lstat(self, p):
        if p not in self.nodes:
            raise FileNotFoundError(errno.ENOENT, "absent", p)
        mode, data = self.nodes[p]
        return SimpleNamespace(st_mode=mode | 0o700, st_size=len(data))

    def listdir(self, p):
        if not stat.S_ISDIR(self.lstat(p).st_mode):
            raise NotADirectoryError(p)
        return sorted(path.basename(n) for n in self.nodes if n != p and path.dirname(n) == p)

    def open(self, p, mode="r", bufsize=-1):
        if not set(mode) & set("wax+"):
            if not stat.S_ISREG(self.lstat(p).st_mode):
                raise OSError("not a file")
            return io.BytesIO(self.read(p))
        if "x" in mode and p in self.nodes:
            raise FileExistsError(errno.EEXIST, "exists", p)
        if not stat.S_ISDIR(self.lstat(path.dirname(p)).st_mode):
            raise NotADirectoryError(path.dirname(p))
        self.mutations.append(("write", p))
        self.nodes[p] = stat.S_IFREG, b""
        fs = self

        class Writer(io.BytesIO):
            def close(stream):
                if not stream.closed:
                    fs.nodes[p] = stat.S_IFREG, stream.getvalue()
                super().close()

        return Writer()

    file = open

    def remove(self, p):
        self.lstat(p)
        self.mutations.append(("remove", p))
        del self.nodes[p]

    def _publish(self, op, old, new):
        if self.before_publish:
            self.before_publish(old, new)
        self.mutations.append((op, old, new))
        self.nodes[new] = self.nodes.pop(old)

    def rename(self, old, new):
        if new in self.nodes:
            raise FileExistsError(errno.EEXIST, "exists", new)
        self._publish("rename", old, new)

    def posix_rename(self, old, new):
        if self.no_replace_extension:
            raise OSError(errno.EOPNOTSUPP, "Operation unsupported")
        self._publish("replace", old, new)


class MailboxTest(unittest.TestCase):
    def setUp(self):
        self.fs = MemorySFTP()
        self.install(BASE)

    def install(self, base, payload=None):
        self.fs.seed(base + "/catalog.tsv", b"fixture catalog\n")
        if payload is not None:
            self.fs.seed(base + "/" + REQ, payload)

    def put(self, payload):
        self.fs.seed(BASE + "/" + REQ, payload)

    def valid(self):
        self.put(request())
        return mb.find_request(self.fs, CARD)

    def test_absent_request_neither_creates_nor_changes_files(self):
        original = self.fs.nodes.copy()
        self.assertIsNone(mb.find_request(self.fs, CARD))
        self.assertEqual(self.fs.nodes, original)
        self.assertFalse(self.fs.mutations)

    def test_all_known_catalog_ids(self):
        for name in IDS:
            with self.subTest(name=name):
                self.put(request(catalog_id=name))
                req = mb.find_request(self.fs, CARD)
                self.assertEqual((req.base, req.nonce, req.catalog_id), (BASE, NONCE, name))
                self.assertTrue(mb.same_request(self.fs, req))
        self.assertFalse(self.fs.mutations)

    def test_other_selected_card_and_legacy_ports_folder(self):
        secondary = "Secondary Storage"
        alt = f"/{secondary}/ports/anberhub"
        self.install(alt, request(OTHER, IDS[2]))
        self.assertIsNone(mb.find_request(self.fs, CARD))
        req = mb.find_request(self.fs, secondary)
        self.assertEqual((req.base, req.nonce, req.catalog_id), (alt, OTHER, IDS[2]))

    def test_invalid_storage_rejected(self):
        for name in ("", "SD1", "/Primary Storage", "Primary Storage/ROMS", "../Primary Storage"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                mb.find_request(self.fs, name)
        self.assertFalse(self.fs.mutations)

    def test_duplicate_roots_are_not_guessed(self):
        self.put(request())
        self.install(ALT, request(OTHER))
        with self.assertRaises(ValueError):
            mb.find_request(self.fs, CARD)
        self.assertFalse(self.fs.mutations)

    def test_malformed_and_unsupported_requests(self):
        for payload in (
            b"", request().replace(b"LINK\t1", b"LINK\t2"), request()[:-1],
            request() + b"\n", request().replace(b"\n", b"\r\n"),
            request(NONCE.upper()), request(NONCE[:-1]), request("x" * 32),
            request(catalog_id="pm:missing.zip"), request(catalog_id="other:fallout2.zip"),
            request().replace(b"pm:", b"\xff:"), request().replace(b".zip\n", b".zip\t0\n"),
            b" " * 513,
        ):
            with self.subTest(payload=payload[:96]):
                self.put(payload)
                with self.assertRaises(ValueError):
                    mb.find_request(self.fs, CARD)
        self.assertFalse(self.fs.mutations)

    def test_linked_components_not_used(self):
        for target in (f"/{CARD}/ROMS", BASE, BASE + "/" + REQ):
            with self.subTest(target=target):
                self.fs = MemorySFTP()
                self.install(BASE, request())
                self.fs.seed(target, b"/elsewhere", stat.S_IFLNK)
                with self.assertRaises(ValueError):
                    mb.find_request(self.fs, CARD)
                self.assertFalse(self.fs.mutations)

    def test_superseded_request_cannot_publish(self):
        for changed in (request(OTHER), request(catalog_id=IDS[1]), None):
            with self.subTest(changed=changed):
                req = self.valid()
                self.fs.seed(BASE + "/" + STATUS, b"previous status")
                if changed is None:
                    del self.fs.nodes[BASE + "/" + REQ]
                else:
                    self.put(changed)
                before = self.fs.nodes.copy()
                self.assertFalse(mb.same_request(self.fs, req))
                with self.assertRaises((ValueError, InterruptedError)):
                    mb.write_status(self.fs, req, "working", 3, 10)
                self.assertEqual(self.fs.nodes, before)

    def test_status_is_atomic_and_writes_only_in_app_directory(self):
        req = self.valid()
        dest = BASE + "/" + STATUS
        old = None
        for state, done, total in (("awaiting", 0, 0), ("working", 2, 20),
                                   ("working", 19, 20), ("complete", 20, 20),
                                   ("complete", 20, 20), ("cancelled", 0, 20), ("error", 0, 0)):
            snapshots = []
            self.fs.before_publish = lambda src, dst: snapshots.append(
                (None if dst not in self.fs.nodes else self.fs.read(dst), self.fs.read(src), dst))
            mb.write_status(self.fs, req, state, done, total)
            current = status(state, done, total)
            self.assertEqual(self.fs.read(dest), current)
            if old != current:
                self.assertEqual(snapshots, [(old, current, dest)])
            old = current
        for operation, *paths in self.fs.mutations:
            self.assertTrue(all(path.dirname(p) == BASE for p in paths))
            if operation in ("write", "remove"):
                self.assertNotEqual(paths[0], dest)
        self.assertEqual(sorted(self.fs.listdir(BASE)), sorted((REQ, STATUS, "catalog.tsv")))
        self.assertEqual(self.fs.read(BASE + "/" + REQ), request())

    def test_invalid_status_never_replaces_previous_status(self):
        req = self.valid()
        dest = BASE + "/" + STATUS
        self.fs.seed(dest, status("awaiting", 0, 0))
        initial = self.fs.nodes.copy()
        for state, done, total in (("unknown", 0, 1), ("working", -1, 1), ("working", 2, 1),
                                   ("working", 1, -2), ("complete", 1, 2),
                                   ("working", 1 << 64, 1 << 64)):
            with self.subTest(state=state, done=done, total=total), self.assertRaises(ValueError):
                mb.write_status(self.fs, req, state, done, total)
        self.assertEqual(self.fs.nodes, initial)

    def test_preexisting_symlink_status_refused(self):
        req = self.valid()
        self.fs.seed(BASE + "/" + STATUS, b"/elsewhere", stat.S_IFLNK)
        before = self.fs.nodes.copy()
        with self.assertRaises(ValueError):
            mb.write_status(self.fs, req, "working", 1, 2)
        self.assertEqual(self.fs.nodes, before)

    def test_server_without_replacing_rename_preserves_existing_status(self):
        req = self.valid()
        self.fs.no_replace_extension = True
        dest = BASE + "/" + STATUS
        mb.write_status(self.fs, req, "working", 0, 100)
        self.assertEqual(self.fs.read(dest), status("working", 0, 100))
        with self.assertRaises((ValueError, OSError)):
            mb.write_status(self.fs, req, "working", 75, 100)
        self.assertEqual(self.fs.read(dest), status("working", 0, 100))
        self.assertEqual(sorted(self.fs.listdir(BASE)), sorted((REQ, STATUS, "catalog.tsv")))

    def test_failed_publication_does_not_destroy_old_status(self):
        req = self.valid()
        dest = BASE + "/" + STATUS
        self.fs.seed(dest, status("working", 1, 2))
        before = self.fs.nodes.copy()

        def reject(*_):
            raise OSError(errno.EIO, "simulated interrupted publication")

        self.fs.before_publish = reject
        with self.assertRaises((OSError, ValueError)):
            mb.write_status(self.fs, req, "complete", 2, 2)
        self.assertEqual(self.fs.nodes, before)


    def test_request_replaced_during_staging_is_not_published(self):
        req = self.valid()
        dest = BASE + "/" + STATUS
        self.fs.seed(dest, status("awaiting", 0, 0))
        original_open = self.fs.open

        def open_and_change_request(p, mode):
            stream = original_open(p, mode)
            if set(mode) & set("wax+"):
                self.put(request(OTHER))
            return stream

        self.fs.open = open_and_change_request
        with self.assertRaises((ValueError, InterruptedError)):
            mb.write_status(self.fs, req, "working", 6, 12)
        self.assertEqual(self.fs.read(dest), status("awaiting", 0, 0))
        self.assertEqual(sorted(self.fs.listdir(BASE)), sorted((REQ, STATUS, "catalog.tsv")))

    def test_read_status_only_for_matching_request(self):
        req = self.valid()
        self.assertIsNone(mb.read_status(self.fs, req))
        dest = BASE + "/" + STATUS
        self.fs.seed(dest, status("working", 4, 12))
        self.assertEqual(mb.read_status(self.fs, req), ("working", 4, 12))
        self.fs.seed(dest, status("complete", 12, 12, OTHER))
        self.assertIsNone(mb.read_status(self.fs, req))
        self.fs.seed(dest, status("complete", 12, 12))
        self.put(request(OTHER))
        self.assertIsNone(mb.read_status(self.fs, req))
        self.assertFalse(self.fs.mutations)

    def test_invalid_status_data_not_displayed(self):
        req = self.valid()
        for payload in (b" " * 513, status("missing", 0, 1),
                        status("complete", 3, 5), status("working", 5, 3),
                        status("working", -1, 3), status("working", 1, 1)[:-1],
                        status("working", 0, 1 << 64), status("working", "x", 3),
                        status("working", 0, 0).replace(b"STATUS\t1", b"STATUS\t5")):
            with self.subTest(payload=payload[:96]):
                self.fs.seed(BASE + "/" + STATUS, payload)
                with self.assertRaises(ValueError):
                    mb.read_status(self.fs, req)
        self.assertFalse(self.fs.mutations)


if __name__ == "__main__":
    unittest.main()
