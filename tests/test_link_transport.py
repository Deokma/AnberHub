"""Synthetic transfer tests only. No real console or commercial game data."""
import hashlib
import pathlib
import socket
import stat
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'link'))
import transport as t


class Device:
    def __init__(self, path):
        self.root = path
        self.links = set()  # lstat reports symlinks even when Windows denies creation locally
        self.renames = []
        self.after_rename = None

    def p(self, name):
        return self.root.joinpath(*name.strip('/').split('/'))

    def listdir(self, name):
        return [p.name for p in self.p(name).iterdir()]

    def lstat(self, name):
        if name in self.links:
            return SimpleNamespace(st_mode=stat.S_IFLNK, st_size=2)
        return self.p(name).lstat()

    def mkdir(self, name):
        self.p(name).mkdir()

    def open(self, name, mode):
        return self.p(name).open('xb' if mode == 'wxb' else mode)

    def remove(self, name):
        self.p(name).unlink()

    def rename(self, old, new):
        if self.p(new).exists():
            raise FileExistsError(new)
        self.p(old).rename(self.p(new))
        self.renames.append((old, new))
        if self.after_rename is not None:
            self.after_rename(old, new)


class Transfers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.dev = Device(self.root / 'device')
        self.card = t.STORAGE[0]
        self.base = '/Primary Storage/ports/fallout2'
        self.dev.p(self.base).mkdir(parents=True)
        self.src = self.root / 'source'
        self.src.mkdir()

    def item(self, name, value):
        source = self.src / str(len(list(self.src.iterdir())))
        source.write_bytes(value)
        return SimpleNamespace(source=source, name=name, size=len(value), sha256=hashlib.sha256(value).hexdigest())

    def test_all_three_storage_aliases_both_layouts_suffix_only_for_installed_port(self):
        recipe = SimpleNamespace(port_dir='portB', destination_suffix=('game', 'data'))
        for index, storage in enumerate(t.STORAGE):
            port = '/' + storage + ('/ROMS/Ports/PortB' if index % 2 else '/ports/PortB')
            self.dev.p(port).mkdir(parents=True)
            dest = t.device_folder(self.dev, storage, recipe)
            self.assertEqual(dest, port + '/game/data')
            self.assertFalse(self.dev.p(dest).exists())  # preview never writes
            item = self.item('map/one', b'fake')
            self.assertEqual(t.transfer(self.dev, storage, [item], recipe=recipe), dest)
            self.assertEqual(self.dev.p(dest + '/map/one').read_bytes(), b'fake')
        with self.assertRaises(ValueError):
            t.device_folder(self.dev, 'sdcard', recipe)
        with self.assertRaisesRegex(ValueError, 'Install the port first'):
            t.device_folder(self.dev, self.card, SimpleNamespace(port_dir='missing', destination_suffix=()))

    def test_ambiguous_installed_port_stops(self):
        self.dev.p('/Primary Storage/ROMS/Ports/FALLOUT2').mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, 'Ambiguous installation'):
            t.transfer(self.dev, self.card, [self.item('leaf', b'x')])
        self.assertEqual(self.dev.renames, [])

    def test_conflict_detected_before_any_writes(self):
        self.dev.p(self.base + '/Old.dat').write_bytes(b'old')
        items = [self.item('fresh', b'fresh'), self.item('old.dat', b'new')]
        with self.assertRaisesRegex(ValueError, 'nothing overwritten'):
            t.transfer(self.dev, self.card, items)
        self.assertEqual(self.dev.listdir(self.base), ['Old.dat'])
        self.assertEqual(self.dev.renames, [])

    def test_refuse_symlinks_for_alias_port_parent_and_existing_file(self):
        self.dev.p(self.base + '/a').mkdir()
        self.dev.p(self.base + '/a/b').write_bytes(b'asset')
        item = self.item('a/b', b'asset')
        for path in ('/Primary Storage', self.base, self.base + '/a', self.base + '/a/b'):
            with self.subTest(path=path):
                self.dev.links = {path}
                with self.assertRaises(ValueError):
                    t.transfer(self.dev, self.card, [item])

    def test_reject_unsafe_manifest_before_writes(self):
        for name in ('../outside', '/absolute', 'x//y', 'x\\bad', 'NUL', '.anberhub-link-owned', 'file.'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                t.transfer(self.dev, self.card, [self.item(name, b'x')])
        for a, b in [('files', 'files/map'), ('DATA/x', 'data/y'), ('x', 'X')]:
            with self.assertRaises(ValueError):
                t.transfer(self.dev, self.card, [self.item(a, b'1'), self.item(b, b'2')])
        self.assertFalse(self.dev.listdir(self.base))

    def test_cancel_during_staging_no_finals_then_resume_completed_parts(self):
        items = [self.item('one', b'first'), self.item('two', b'second')]
        cancelled = []
        progress = []
        def notify(n, total, message):
            progress.append((n, total, message))
            if message == 'Sending two':
                cancelled.append(True)
        with self.assertRaises(InterruptedError):
            t.transfer(self.dev, self.card, items, lambda: bool(cancelled), notify)
        self.assertEqual(len([s for s in self.dev.listdir(self.base) if s.endswith('.pending')]), 1)
        self.assertFalse(any(s.endswith('.part') for s in self.dev.listdir(self.base)))
        self.assertFalse(self.dev.p(self.base + '/one').exists())
        self.assertFalse(self.dev.p(self.base + '/two').exists())
        items[0].source.unlink()  # completed stage used only after full hash verification
        t.transfer(self.dev, self.card, items, progress=lambda n, total, msg: progress.append((n, total, msg)))
        self.assertIn((5, 11, 'Recovered: one'), progress)
        self.assertEqual(sorted(self.dev.listdir(self.base)), ['data', 'one', 'two'])
        self.assertEqual(self.dev.p(self.base + '/one').read_bytes(), b'first')

    def test_retry_after_disconnect_between_final_renames(self):
        items = [self.item('one', b'first'), self.item('two', b'second')]
        def disconnect(_old, new):
            if new.endswith('/one'):
                raise ConnectionResetError('synthetic disconnect')
        self.dev.after_rename = disconnect
        with self.assertRaises(ConnectionResetError):
            t.transfer(self.dev, self.card, items)
        self.dev.after_rename = None
        self.assertTrue(self.dev.p(self.base + '/one').exists())
        t.transfer(self.dev, self.card, items)
        self.assertEqual(sorted(self.dev.listdir(self.base)), ['data', 'one', 'two'])

    def test_corruption_and_wrong_local_plan_never_published(self):
        i = self.item('one', b'test')
        with patch.object(t, 'remote_sha', return_value='0' * 64):
            with self.assertRaisesRegex(ValueError, 'Verification failed'):
                t.transfer(self.dev, self.card, [i])
        i.source.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'Source changed'):
            t.transfer(self.dev, self.card, [i])
        self.assertFalse(self.dev.listdir(self.base))

    def test_conflicting_pending_file_untouched(self):
        item = self.item('one', b'transfer')
        token = hashlib.sha256((item.name + '\0' + item.sha256).encode()).hexdigest()
        pending = self.dev.p(self.base) / ('.anberhub-link-' + token + '.pending')
        pending.write_bytes(b'abandoned or foreign')
        with self.assertRaisesRegex(ValueError, 'Conflicting pending'):
            t.transfer(self.dev, self.card, [item])
        self.assertEqual(pending.read_bytes(), b'abandoned or foreign')

    def test_late_conflict_does_not_replace_data(self):
        item = self.item('one', b'new')
        def race(old, new):
            if new.endswith('.pending'):
                self.dev.p(self.base + '/one').write_bytes(b'user')
        self.dev.after_rename = race
        with self.assertRaisesRegex(ValueError, 'Destination changed'):
            t.transfer(self.dev, self.card, [item])
        self.assertEqual(self.dev.p(self.base + '/one').read_bytes(), b'user')

    def test_required_empty_dirs_and_case_conflicts(self):
        item = self.item('one', b'bytes')
        recipe = SimpleNamespace(port_dir='fallout2', destination_suffix=(), required_dirs=('data',))
        bad = self.dev.p(self.base + '/Data')
        bad.mkdir()
        with self.assertRaisesRegex(ValueError, 'different spelling'):
            t.transfer(self.dev, self.card, [item], recipe=recipe)
        bad.rmdir()
        t.transfer(self.dev, self.card, [item], recipe=recipe)
        self.assertTrue(self.dev.p(self.base + '/data').is_dir())

    def test_pending_modified_before_publish(self):
        items = [self.item('one', b'first'), self.item('two', b'second')]
        def change_when_second_is_ready(old, new):
            if new.endswith('.pending') and len(self.dev.renames) == 2:
                self.dev.p(self.dev.renames[0][1]).write_bytes(b'wrong')
        self.dev.after_rename = change_when_second_is_ready
        with self.assertRaisesRegex(ValueError, 'Pending file changed'):
            t.transfer(self.dev, self.card, items)
        self.assertFalse(self.dev.p(self.base + '/one').exists())
        self.assertFalse(self.dev.p(self.base + '/two').exists())

    def test_host_key_rejected_before_password(self):
        try:
            import paramiko
        except ImportError:
            self.skipTest('Paramiko not installed')
        with patch.object(t.socket, 'create_connection') as sock, patch.object(paramiko, 'Transport') as make:
            instance = make.return_value
            instance.get_remote_server_key.return_value.asbytes.return_value = b'synthetic fixture key'
            with self.assertRaises(InterruptedError):
                t.connect('127.0.0.1', 2022, 'unused fixture', lambda ip, fp: False)
            instance.auth_password.assert_not_called()
            self.assertTrue(instance.close.called)
            self.assertTrue(sock.return_value.close.called)

    def test_real_loopback_sftp(self):
        try:
            import check_link_sftp as fixture
        except ImportError as err:
            if err.name != 'paramiko':
                raise
            self.skipTest('Paramiko not installed')
        with patch.object(fixture.core, 'connect', t.connect), patch.object(fixture.core, 'transfer', t.transfer):
            fixture.main()

    def test_lan_ipv4_only_including_mixed_results(self):
        def answer(ip):
            return (socket.AF_INET, socket.SOCK_STREAM, 0, '', (ip, 2022))
        with patch.object(t.socket, 'getaddrinfo', return_value=[answer('127.0.0.1')]):
            self.assertEqual(t.private_address('localhost', 2022), '127.0.0.1')
        with patch.object(t.socket, 'getaddrinfo', return_value=[answer('10.0.0.1'), answer('8.8.8.8')]):
            with self.assertRaises(ValueError):
                t.private_address('mixed.local', 2022)
        for port in (False, 0, -1, 65536):
            with self.assertRaises(ValueError):
                t.private_address('127.0.0.1', port)


if __name__ == '__main__':
    unittest.main()
