#!/usr/bin/env python3
"""Offline ROM-manager tests: all file contents are synthetic fixture bytes."""
import contextlib
import copy
import ctypes as C
import ctypes.util
import errno
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'device'))
import archive_reader
import providers as p
import rom_install as r
import store_install as s
import systems

SYSTEM_IDS = {
    'nes', 'snes', 'gb', 'gbc', 'gba', 'megadrive', 'segacd', 'sega32x',
    'psx', 'nds', 'psp', 'n64', 'dreamcast', 'mame', 'fbneo', 'pico8',
    'scummvm', 'doom', 'pcengine', 'ngpc', 'wonderswan', 'vb'
}
BASE = {
    'id': 'fixture', 'name': 'My synthetic files', 'license_note': 'Synthetic fixture only',
    'base_url': 'https://example.test', 'allowed_hosts': ['example.test', 'cdn.example.test'],
    'archive_selectors': [{'css': 'a.download', 'attr': 'href'}],
    'max_hops': 6, 'timeout': 10, 'follow_redirects': True
}
FIXTURE = b'synthetic data only; not a game'


class RomTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.app = self.root / 'anberhub'
        self.ports = self.root / 'ports'
        self.roms = self.root / 'roms'
        self.downloads = self.root / 'download-fixtures'
        for directory in (self.app, self.ports, self.roms, self.downloads):
            directory.mkdir()
        roots = patch.object(systems, 'ROOT_CANDIDATES', ())
        roots.start()
        self.addCleanup(roots.stop)
        env = patch.dict(os.environ, {'ANBERHUB_ROMS': str(self.roms)})
        env.start()
        self.addCleanup(env.stop)
        self.status = s.Status(self.app / '.store-status')
        self.save = self.root / 'saves' / 'gba' / 'mine.sav'
        self.save.parent.mkdir(parents=True)
        self.save.write_bytes(b'preserve my save')
        self.port_file = self.ports / 'existing.sh'
        self.port_file.write_bytes(b'preserve port')

    def assert_untouched(self):
        self.assertEqual(self.save.read_bytes(), b'preserve my save')
        self.assertEqual(self.port_file.read_bytes(), b'preserve port')

    def target(self, system='gba', create=False):
        result, fallback = systems.rom_target(self.app, system, create=create)
        self.assertFalse(fallback)
        return Path(result)

    def archive(self, files, filename='fixture.zip'):
        path = self.downloads / filename
        with zipfile.ZipFile(path, 'w') as archive:
            for name, data in files:
                archive.writestr(name, data)
        return path

    def direct(self, filename, data=FIXTURE):
        path = self.downloads / filename
        path.write_bytes(data)
        return path

    def override(self, system, **changes):
        config = copy.deepcopy(systems.SYSTEMS[system])
        config.update(changes)
        (self.app / 'systems.json').write_text(json.dumps({'systems': [config]}), encoding='utf-8')

    def test_registry_and_casefold_existing_folder(self):
        registry = systems.load_systems(self.app)
        self.assertEqual(set(registry), SYSTEM_IDS)
        for key, entry in registry.items():
            self.assertEqual(entry['id'], key)
            self.assertTrue(entry['name'])
            self.assertTrue(entry['emulator_hint'])
            self.assertTrue(entry['folder_candidates'])
            self.assertTrue(entry['extensions'])
            self.assertTrue(set(entry['archive_extensions']) <= set(entry['extensions']))
        self.override('gba', folder_candidates=['first', 'Second'])
        (self.roms / 'second').mkdir()
        self.assertEqual(self.target(), self.roms / 'second')
        self.assertFalse((self.roms / 'first').exists())
        self.override('gba', folder_candidates=['new-folder'])
        self.assertEqual(self.target(), self.roms / 'new-folder')
        self.assertFalse((self.roms / 'new-folder').exists())
        self.assertEqual(self.target(create=True), self.roms / 'new-folder')
        self.assertTrue((self.roms / 'new-folder').is_dir())

    def test_app_fallback_is_read_only_until_creation(self):
        os.environ.pop('ANBERHUB_ROMS', None)
        target, fallback = systems.rom_target(self.app, 'gba', create=False)
        self.assertTrue(fallback)
        self.assertEqual(Path(target).parent, self.app / 'roms')
        self.assertFalse((self.app / 'roms').exists())
        self.assertEqual(r.list_roms(self.app, 'gba'), [])
        self.assertFalse((self.app / 'roms').exists())
        created, fallback = systems.rom_target(self.app, 'gba', create=True)
        self.assertTrue(fallback)
        self.assertEqual(created, target)
        self.assertTrue(Path(created).is_dir())

    def test_registry_refuses_unsafe_paths_and_unknown_system(self):
        for folder in ('..', '../escape', '/absolute', 'foo/bar', 'foo\\\\bar'):
            with self.subTest(folder=folder):
                self.override('gba', folder_candidates=[folder])
                with self.assertRaises(ValueError):
                    systems.load_systems(self.app)
        (self.app / 'systems.json').unlink()
        with self.assertRaisesRegex(ValueError, 'Unknown system'):
            systems.rom_target(self.app, 'unregistered', create=True)
        self.assertEqual(list(self.roms.iterdir()), [])

    @unittest.skipUnless(os.name == 'posix', 'POSIX symlink behavior')
    def test_symlink_folder_is_not_used(self):
        outside = self.root / 'unrelated'
        outside.mkdir()
        self.override('gba', folder_candidates=['linked'])
        (self.roms / 'linked').symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ValueError):
            r.rom_install(self.direct('fixture.gba'), self.app, 'gba', self.status)
        self.assertEqual(list(outside.iterdir()), [])
        self.assert_untouched()

    def test_direct_rom_idempotent_conflict_and_delete(self):
        tmp = self.direct('fixture.gba')
        self.assertEqual(r.rom_install(tmp, self.app, 'gba', self.status), ['fixture.gba'])
        target = self.target()
        installed = target / 'fixture.gba'
        self.assertEqual(installed.read_bytes(), FIXTURE)
        r.rom_install(tmp, self.app, 'gba', self.status)
        tmp.write_bytes(b'different fixture')
        with self.assertRaises(ValueError):
            r.rom_install(tmp, self.app, 'gba', self.status)
        self.assertEqual(installed.read_bytes(), FIXTURE)
        self.assertIn(('fixture.gba', len(FIXTURE), str(target)), r.list_roms(self.app, 'gba'))
        (target / 'fixture.sav').write_bytes(b'local save')
        with self.assertRaises(ValueError):
            r.delete_rom(self.app, 'gba', 'fixture.sav')
        with self.assertRaises(ValueError):
            r.delete_rom(self.app, 'gba', '../fixture.gba')
        r.delete_rom(self.app, 'gba', 'fixture.gba')
        self.assertFalse(installed.exists())
        self.assertEqual((target / 'fixture.sav').read_bytes(), b'local save')
        self.assert_untouched()

    def test_fat_fallback_still_refuses_replace(self):
        tmp = self.direct('fixture.gba')
        with patch.object(r.os, 'link', side_effect=OSError(errno.EOPNOTSUPP, 'synthetic FAT filesystem')):
            self.assertEqual(r.rom_install(tmp, self.app, 'gba', self.status), ['fixture.gba'])
        self.assertEqual((self.target() / 'fixture.gba').read_bytes(), FIXTURE)
        self.assertEqual([x.name for x in self.target().iterdir()], ['fixture.gba'])

    def test_zip_single_and_multiple_allowed_only(self):
        one = self.archive([('nested/fixture.gba', FIXTURE), ('readme.txt', b'ignore')])
        self.assertEqual(r.rom_install(one, self.app, 'gba', self.status), ['fixture.gba'])
        two = self.archive([
            ('alpha.gba', b'a'), ('nested/beta.GBA', b'b'),
            ('readme.txt', b'ignore'), ('fixture.sav', b'ignore')
        ], 'multiple.zip')
        files = r.rom_install(two, self.app, 'gba', self.status)
        self.assertEqual(set(files), {'alpha.gba', 'beta.GBA'})
        self.assertEqual({x.name for x in self.target().iterdir()}, {'fixture.gba', 'alpha.gba', 'beta.GBA'})
        self.assertEqual((self.target() / 'alpha.gba').read_bytes(), b'a')
        self.assertEqual((self.target() / 'beta.GBA').read_bytes(), b'b')
        self.assert_untouched()

    def test_zip_conflict_rejects_before_publishing_other_files(self):
        r.rom_install(self.direct('z.gba', b'original'), self.app, 'gba', self.status)
        conflict = self.archive([('a.gba', b'new'), ('z.gba', b'conflict')])
        with self.assertRaises(ValueError):
            r.rom_install(conflict, self.app, 'gba', self.status)
        self.assertEqual((self.target() / 'z.gba').read_bytes(), b'original')
        self.assertFalse((self.target() / 'a.gba').exists())

    def test_rom_count_zip_slip_and_no_matches(self):
        cases = [
            [(f'fixture{i}.gba', b'x') for i in range(9)],
            [('nested/../../escape.gba', b'x')],
            [('nested/fixture.txt', b'ignore')],
            [('folder/fixture.gba', b'x'), ('other/FIXTURE.gba', b'y')]
        ]
        for n, items in enumerate(cases):
            with self.subTest(items=items):
                archive = self.archive(items, f'bad{n}.zip')
                with self.assertRaises(ValueError):
                    r.rom_install(archive, self.app, 'gba', self.status)
                target = self.target()
                self.assertEqual(list(target.iterdir()) if target.exists() else [], [])
        self.assertFalse((self.root / 'escape.gba').exists())
        self.assert_untouched()

    def test_unsupported_extension_and_size(self):
        with self.assertRaisesRegex(ValueError, 'Unsupported ROM extension'):
            r.rom_install(self.direct('fixture.txt'), self.app, 'gba', self.status)
        self.override('gba', max_size_mb=1)
        large = self.direct('large.gba', b'x' * (1024*1024+1))
        with self.assertRaisesRegex(ValueError, 'ROM file too large for system'):
            r.rom_install(large, self.app, 'gba', self.status)
        packed = self.archive([('large.gba', b'x' * (1024*1024+1))])
        with self.assertRaisesRegex(ValueError, 'ROM file too large for system'):
            r.rom_install(packed, self.app, 'gba', self.status)
        target = self.target()
        self.assertEqual(list(target.iterdir()) if target.exists() else [], [])

    def test_cue_batch_and_unsafe_descriptor(self):
        safe=self.archive([('disc/track.bin',FIXTURE),('disc/example.cue',b'FILE "track.bin" BINARY\n  TRACK 01 MODE1/2352\n')], 'disc.zip')
        self.assertEqual(set(r.rom_install(safe,self.app,'psx',self.status)),{'track.bin','example.cue'})
        bad=self.archive([('second.bin',FIXTURE),('unsafe.cue',b'FILE "../second.bin" BINARY\n')], 'unsafe.zip')
        with self.assertRaisesRegex(ValueError,'Unsafe ROM descriptor'):
            r.rom_install(bad,self.app,'psx',self.status)
        self.assertFalse((self.target('psx')/'second.bin').exists())
        self.assert_untouched()

    def test_doom_pk3_validated_preserved_no_nested_archive(self):
        pk3=self.archive([('maps/fixture.wad',FIXTURE)], 'fixture.pk3')
        self.assertEqual(r.rom_install(pk3,self.app,'doom',self.status),['fixture.pk3'])
        self.assertEqual((self.target('doom')/'fixture.pk3').read_bytes(),pk3.read_bytes())
        unsafe=self.archive([('../outside.wad',FIXTURE)],'unsafe.pk3')
        with self.assertRaises(ValueError):
            r.rom_install(unsafe,self.app,'doom',self.status)
        nested=self.archive([('nested.pk3',pk3.read_bytes())],'nested.zip')
        with self.assertRaisesRegex(ValueError,'No matching ROM files in archive'):
            r.rom_install(nested,self.app,'doom',self.status)
        self.assertEqual([x.name for x in self.target('doom').iterdir()],['fixture.pk3'])

    def test_reserved_root_and_idempotent_low_space(self):
        source=self.direct('fixture.gba')
        r.rom_install(source,self.app,'gba',self.status)
        with patch.object(r.shutil,'disk_usage',return_value=r.shutil._ntuple_diskusage(0,0,0)):
            self.assertEqual(r.rom_install(source,self.app,'gba',self.status),['fixture.gba'])
        with patch.dict(os.environ,{'ANBERHUB_ROMS':str(self.save.parent.parent)}):
            with self.assertRaises(ValueError):
                systems.rom_target(self.app,'gba',create=True)
        self.assert_untouched()

    def test_arcade_archive_preserved(self):
        archive = self.archive([('member.bin', b'synthetic members')], 'arcade-set.zip')
        self.assertEqual(r.rom_install(archive, self.app, 'mame', self.status), ['arcade-set.zip'])
        target = self.target('mame')
        self.assertEqual((target / 'arcade-set.zip').read_bytes(), archive.read_bytes())
        self.assertFalse((target / 'member.bin').exists())

    @unittest.skipUnless(os.name == 'posix' and ctypes.util.find_library('archive'),
                         'native libarchive unavailable')
    def test_real_synthetic_7z(self):
        lib = C.CDLL(ctypes.util.find_library('archive'))
        P = C.c_void_p
        I = C.c_int
        S = C.c_char_p
        def f(n, result, *args):
            sym = getattr(lib, n)
            sym.restype = result
            sym.argtypes = args
            return sym
        path = self.downloads / 'fixture.7z'
        a = f('archive_write_new', P)()
        e = f('archive_entry_new', P)()
        try:
            self.assertEqual(f('archive_write_set_format_7zip', I, P)(a), 0)
            self.assertEqual(f('archive_write_open_filename', I, P, S)(a, os.fsencode(path)), 0)
            f('archive_entry_set_pathname', None, P, S)(e, b'folder/test.gba')
            f('archive_entry_set_size', None, P, C.c_int64)(e, len(FIXTURE))
            f('archive_entry_set_filetype', None, P, C.c_uint)(e, 0o100000)
            f('archive_entry_set_perm', None, P, I)(e, 0o644)
            self.assertEqual(f('archive_write_header', I, P, P)(a,e), 0)
            self.assertEqual(f('archive_write_data', C.c_ssize_t, P, S, C.c_size_t)(
                a, FIXTURE, len(FIXTURE)), len(FIXTURE))
            self.assertEqual(f('archive_write_close', I, P)(a), 0)
        finally:
            f('archive_entry_free', None, P)(e)
            f('archive_write_free', I, P)(a)
        self.assertEqual(r.rom_install(path, self.app, 'gba', self.status), ['test.gba'])
        self.assertEqual((self.target() / 'test.gba').read_bytes(), FIXTURE)

    @unittest.skipUnless(os.name == 'posix', 'native worker uses POSIX fork')
    def test_7z_when_libarchive_missing(self):
        path = self.direct('fixture.7z', b'7z\xbc\xaf\x27\x1c' + b'fixture')
        with patch.object(archive_reader.ctypes.util, 'find_library', return_value=None), \
             patch.object(archive_reader.C, 'CDLL', side_effect=OSError('synthetic lack of library')):
            with self.assertRaisesRegex(ValueError, '7z or RAR requires libarchive'):
                r.rom_install(path, self.app, 'gba', self.status)


class Response(io.BytesIO):
    def __init__(self, data, mime):
        super().__init__(data)
        self.headers = {'Content-Type': mime, 'Content-Length': str(len(data))}

    def getheader(self, name, default=None):
        return self.headers.get(name, default)


class FakeClient:
    """No external IO, even if a resolver accidentally requests an unknown URL."""
    def __init__(self, config, entries, replies=()):
        self.config = config
        self.entries = entries
        self.replies = iter(replies)
        self.calls = []
        self.posts = []

    @contextlib.contextmanager
    def get(self, url):
        p.exact_url(url, self.config)
        self.calls.append(url)
        yield url, Response(*self.entries[url])

    @contextlib.contextmanager
    def post(self, url, form, extra_headers):
        p.exact_url(url, self.config)
        self.posts.append((url, form, dict(extra_headers)))
        yield url, Response(next(self.replies), 'application/json')


class RomSourcesTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.app = self.root / 'anberhub'
        self.ports = self.root / 'ports'
        self.roms = self.root / 'roms'
        for directory in (self.app, self.ports, self.roms):
            directory.mkdir()
        roots = patch.object(systems, 'ROOT_CANDIDATES', ())
        roots.start()
        self.addCleanup(roots.stop)
        env = patch.dict(os.environ, {'ANBERHUB_ROMS': str(self.roms)})
        env.start()
        self.addCleanup(env.stop)
        self.save = self.root / 'saves' / 'gba' / 'fixture.sav'
        self.save.parent.mkdir(parents=True)
        self.save.write_bytes(b'preserve')
        self.status = self.app / '.store-status'

    def args(self, command, system, *extra):
        return [command, str(self.app), str(self.ports), system, *extra]

    def write_config(self, *configs):
        (self.app / 'sources.json').write_text(json.dumps({'sources': list(configs)}), encoding='utf-8')

    def target(self, system='gba'):
        return Path(systems.rom_target(self.app, system, False)[0])

    def test_provider_system_validation_and_legacy(self):
        self.assertNotIn('system', p.validate(BASE))
        config = p.validate({**BASE, 'system': 'psx'})
        self.assertEqual(config['system'], 'psx')
        for bad in ('unknown', 123, [], '../gba'):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(p.ProviderError, 'Invalid system'):
                    p.validate({**BASE, 'system': bad})
        cfg = p.parse_configs(json.dumps({'sources':[BASE,{**BASE,'id':'psx','system':'psx'}]}).encode())
        self.assertEqual(cfg['psx']['system'], 'psx')

    def test_import_rom_config_and_snapshot_with_no_secrets(self):
        configs = [
            {**BASE, 'system': 'gba', 'headers': {'Cookie': 'private-fixture-token'}},
            {**BASE, 'id': 'universal'},
            {**BASE, 'id': 'other', 'system': 'psx'}
        ]
        (self.app / 'sources.import.json').write_text(json.dumps({'sources': configs}), encoding='utf-8')
        self.assertEqual(s.main(self.args('rom-config', 'all', 'local')), 0)
        self.assertEqual(p.load_configs(self.app / 'sources.json')['fixture']['system'], 'gba')
        self.assertEqual(s.main(self.args('rom-list', 'all')), 0)
        snapshot = self.app / '.rom-list.tsv'
        self.assertTrue(snapshot.read_text().startswith('ANBERHUB-ROMS\t1\n'))
        self.assertIn('system\tgba\t', snapshot.read_text())
        self.assertIn('source\tfixture\t', snapshot.read_text())
        self.assertNotIn('https://', snapshot.read_text())
        self.assertNotIn('private-fixture-token', snapshot.read_text())
        self.assertEqual(list(self.roms.iterdir()), [])
        self.assertEqual(s.main(self.args('rom-list', 'gba')), 0)
        self.assertIn('path\tgba\t', snapshot.read_text())
        self.assertIn('source\tuniversal\t', snapshot.read_text())
        self.assertNotIn('source\tother\t', snapshot.read_text())

    def test_direct_rom_download_and_list_delete_via_cli(self):
        cfg = {**BASE, 'system': 'gba'}
        self.write_config(cfg)
        url = 'https://cdn.example.test/synthetic.gba'
        client = FakeClient(p.validate(cfg), {url:(FIXTURE,'application/octet-stream')})
        with patch.object(p, 'Client', return_value=client):
            self.assertEqual(s.main(self.args('rom', 'gba', 'parser:fixture|'+url)), 0)
        installed = self.target() / 'synthetic.gba'
        self.assertEqual(installed.read_bytes(), FIXTURE)
        self.assertIn('complete', self.status.read_text())
        self.assertNotIn('private=fixture', self.status.read_text())
        self.assertEqual(s.main(self.args('rom-list', 'gba')), 0)
        self.assertIn(f'rom\tgba\tsynthetic.gba\t{len(FIXTURE)}', (self.app/ '.rom-list.tsv').read_text())
        self.assertEqual(s.main(self.args('rom-delete', 'gba', 'synthetic.gba')), 0)
        self.assertFalse(installed.exists())
        self.assertNotEqual(s.main(self.args('rom-delete', 'gba', '../fixture.sav')), 0)
        self.assertEqual(self.save.read_bytes(), b'preserve')

    def test_catalog_selection_installs_synthetic_license_checked_file(self):
        import rom_sources
        license_url='https://creativecommons.org/publicdomain/zero/1.0/'
        mark=('<a rel="license" href="'+license_url+'">CC0</a>').encode()
        list_url='https://example.test/library/gba/'
        game='https://example.test/title/demo'
        file='https://cdn.example.test/synthetic.gba'
        cfg={**BASE,'platform_map':{'gba':'gba'},
             'required_license':{'css':'a[rel="license"]','attr':'href','values':[license_url]},
             'archive_selectors':[{'css':'a.download','attr':'href'}],
             'catalog':{'list_url':'{base_url}/library/{system_slug}/',
                        'item_regex':r'<a class="item" href="([^"]+)">([^<]+)</a>',
                        'item_url_group':1,'item_title_group':2,'max_pages':1}}
        self.write_config(cfg)
        validated=p.validate(cfg)
        client=FakeClient(validated,{
            list_url:(mark+b'<a class="item" href="/title/demo">Synthetic demo</a>','text/html'),
            game:(mark+('<a class="download" href="'+file+'">Download</a>').encode(),'text/html'),
            file:(FIXTURE,'application/octet-stream')})
        with patch.object(p,'Client',return_value=client):
            self.assertEqual(s.main(self.args('catalog','gba','fixture')),0)
            cached=p.read_catalog_cache(self.app,validated,'gba')
            token=rom_sources.catalog_item_token(validated,'gba',cached['items'][0])
            self.assertIn(token,(self.app/'.rom-list.tsv').read_text())
            self.assertEqual(s.main(self.args('catalog-get','gba','fixture|'+token)),0)
        self.assertEqual(client.calls,[list_url,game,file])
        self.assertEqual(client.posts,[])
        self.assertEqual((self.target()/'synthetic.gba').read_bytes(),FIXTURE)
        self.assertEqual(self.save.read_bytes(),b'preserve')

    def test_ajax_archive_chain_real_resolver_with_fake_transport(self):
        start = 'https://example.test/library/item'
        final = 'https://cdn.example.test/fixture.zip?signature=synthetic'
        cfg = {
            **BASE, 'system': 'gba',
            'required_license': {
                'css':'a[rel="license"]', 'attr':'href',
                'values':['https://creativecommons.org/publicdomain/zero/1.0/']
            },
            'ajax_steps': [
                {'url':'{base_url}/api/reserve', 'method':'POST', 'form':'operation=reserve',
                 'response_json':True, 'capture_regex':r'"nonce"\s*:\s*"([^"]+)"',
                 'capture_name':'nonce', 'delay_default':1},
                {'url':'{base_url}/api/retrieve', 'method':'POST', 'form':'nonce={nonce}',
                 'response_json':True, 'extract_regex':r'"archive"\s*:\s*"([^"]+)"'}
            ]
        }
        self.write_config(cfg)
        raw = io.BytesIO()
        with zipfile.ZipFile(raw, 'w') as archive:
            archive.writestr('folder/synthetic.gba', FIXTURE)
            archive.writestr('folder/readme.txt', b'ignore')
        entries = {
            start:(b'<a rel="license" href="https://creativecommons.org/publicdomain/zero/1.0/">CC0</a>',
                   'text/html'),
            final:(raw.getvalue(),'application/zip')
        }
        replies = [b'{"nonce":"fixture&sample=yes"}', json.dumps({'archive':final}).encode()]
        client = FakeClient(p.validate(cfg), entries, replies)
        with patch.object(p, 'Client', return_value=client), patch.object(p.time, 'sleep') as sleep:
            self.assertEqual(s.main(self.args('rom', 'gba', 'parser:fixture|'+start)), 0)
        sleep.assert_called_once_with(1)
        self.assertEqual(client.calls, [start, final])
        self.assertEqual(len(client.posts), 2)
        self.assertIn('fixture%26sample%3Dyes', client.posts[1][1])
        self.assertEqual((self.target() / 'synthetic.gba').read_bytes(), FIXTURE)
        self.assertFalse((self.target() / 'readme.txt').exists())
        self.assertEqual(self.save.read_bytes(), b'preserve')
        self.assertIn('complete', self.status.read_text())
        self.assertNotIn('signature=synthetic', self.status.read_text())

    def test_rom_list_warns_on_fallback_without_creating_directory(self):
        os.environ.pop('ANBERHUB_ROMS', None)
        self.write_config(BASE)
        self.assertEqual(s.main(self.args('rom-list', 'gba')), 0)
        lines=(self.app / '.rom-list.tsv').read_text().splitlines()
        paths=[line.split('\t') for line in lines if line.startswith('path\tgba\t')]
        self.assertEqual(len(paths), 1)
        self.assertEqual(paths[0][3], '1')
        self.assertEqual(Path(paths[0][2]).parent, self.app / 'roms')
        self.assertFalse((self.app / 'roms').exists())

    def test_download_html_and_user_supplied_query_rejected(self):
        cfg={**BASE,'system':'gba'}
        self.write_config(cfg)
        url='https://cdn.example.test/synthetic.gba'
        with patch.object(p,'Client') as client:
            self.assertEqual(s.main(self.args('rom','gba','parser:fixture|'+url+'?token=private-fixture')),1)
            client.assert_not_called()
        self.assertNotIn('private-fixture',self.status.read_text())
        fake=FakeClient(p.validate(cfg),{url:(b'<html>not a ROM</html>','text/html')})
        with patch.object(p,'Client',return_value=fake):
            self.assertEqual(s.main(self.args('rom','gba','parser:fixture|'+url)),1)
        self.assertFalse(self.target().exists())
        self.assertEqual(self.save.read_bytes(),b'preserve')


    def test_cross_system_rejected_before_network(self):
        cfg = {**BASE, 'system': 'psx'}
        self.write_config(cfg)
        with patch.object(p, 'Client') as client:
            self.assertEqual(s.main(self.args('rom', 'gba', 'parser:fixture|https://example.test/file.gba')), 1)
            client.assert_not_called()
        self.assertEqual(list(self.roms.iterdir()), [])
        self.assertEqual(self.save.read_bytes(), b'preserve')


if __name__ == '__main__':
    unittest.main()
