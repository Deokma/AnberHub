"""Synthetic removal tests; no physical device writes."""
import hashlib
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch
from link_v2.hub_remove import APP,LAUNCHER,BACKUP_PARENT,inspect_hub_removal,remove_hub_usb
from link_v2.usb_installs import PORTS
from link_v2.test_usb_installs import FakeUSB

DATA={'AnberHub.sh':b'fixture launcher','anberhub/update.sh':b'fixture updater','anberhub/current':b'0.3.1\n','anberhub/THIRD_PARTY_NOTICES.txt':b'fixture',
      **{'anberhub/versions/0.3.1/'+x:b'fixture '+x.encode() for x in ('anberhub','manage.sh','catalog.tsv','.anberhub-owned')}}

class RemovalUSB(FakeUSB):
    def __init__(self,root):
        super().__init__(root)
        self.roots={BACKUP_PARENT:self.identity(BACKUP_PARENT),PORTS:self.identity(PORTS)}
        self.mutations=[]; self.fail_move=False
        for name,value in DATA.items():
            target=self.p(PORTS+'/'+name);target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(value)
        self.p(PORTS+'/Other.sh').write_bytes(b'other game unchanged')
    def identity(self,path):
        p=self.p(path)
        if p.is_symlink() or not p.is_dir():raise ValueError('Unsafe folder')
        return f'1:{p.stat().st_ino}'
    def guard(self,extra=()):
        for path,identity in (*self.roots.items(),*extra):
            if self.identity(path)!=identity:raise ValueError('Identity changed')
        return 'true'
    def mkdir(self,path,extra=()):
        self.mutations.append(('mkdir',path));return super().mkdir(path,extra)
    def shell(self,command,cancel=lambda:False,timeout=120):
        if cancel():raise InterruptedError('Cancelled')
        if ' -iname ' in command:
            parent,name=re.search(r'find (\S+) -mindepth 1 -maxdepth 1 -iname (\S+)',command).groups()
            return b''.join(('/'+p.relative_to(self.root).as_posix()).encode()+b'\0' for p in self.p(parent).iterdir() if p.name.casefold()==name.casefold())
        if command.endswith('-print0'):
            return b''.join(('/'+p.relative_to(self.root).as_posix()).encode()+b'\0' for p in [self.p(APP),*self.p(APP).rglob('*')])
        if 'mv --no-copy -nT' in command:
            self.mutations.append(('move',command))
            # Simulate the two no-clobber moves, including rollback; verify
            # generated command contains all 8 exact hashes and no deletion.
            assert 'rm ' not in command and 'mv --no-copy -nT' in command
            for value in DATA.values():assert hashlib.sha256(value).hexdigest() in command
            backup=re.search(r'(/userdata/\.anberhub-removed-[0-9a-f]{32})/AnberHub.sh',command).group(1)
            self.p(LAUNCHER).rename(self.p(backup+'/AnberHub.sh'))
            if self.fail_move:
                self.p(backup+'/AnberHub.sh').rename(self.p(LAUNCHER));raise RuntimeError('simulated second move failure')
            self.p(APP).rename(self.p(backup+'/anberhub'))
            return b''
        raise AssertionError(command)

class RemovalTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.usb=RemovalUSB(Path(self.tmp.name));self.factory=lambda serial:self.usb
        mocked=patch('link_v2.hub_remove.verify_anberhub_release',return_value=('0.3.1',DATA));mocked.start();self.addCleanup(mocked.stop)
    def inspect(self):return inspect_hub_removal('fixture',device_factory=self.factory)
    def remove(self,**kwargs):return remove_hub_usb('fixture',device_factory=self.factory,**kwargs)
    def test_exact_release_backup(self):
        self.assertTrue(self.inspect().eligible);self.assertEqual(self.usb.mutations,[])
        result=self.remove();self.assertFalse(self.usb.p(APP).exists());self.assertFalse(self.usb.p(LAUNCHER).exists())
        for name,value in DATA.items():self.assertEqual(self.usb.p(result.backup+'/'+name).read_bytes(),value)
        self.assertEqual(self.usb.p(PORTS+'/Other.sh').read_bytes(),b'other game unchanged')
    def test_preserve_extra_user_file(self):
        save=self.usb.p(APP+'/save.data');save.write_bytes(b'user save')
        plan=self.inspect();self.assertFalse(plan.eligible);self.assertIn('extra or missing',plan.reason)
        with self.assertRaises(ValueError):self.remove()
        self.assertEqual(save.read_bytes(),b'user save');self.assertEqual(self.usb.mutations,[])
    def test_hash_mismatch(self):
        self.usb.p(LAUNCHER).write_bytes(b'changed launcher')
        self.assertFalse(self.inspect().eligible)
        with self.assertRaises(ValueError):self.remove()
        self.assertEqual(self.usb.mutations,[])
    def test_cancel_before_publication(self):
        with self.assertRaises(InterruptedError):self.remove(cancel=lambda:True)
        self.assertEqual(self.usb.mutations,[])
    def test_rollback_retains_launcher_on_failed_second_move(self):
        self.usb.fail_move=True
        with self.assertRaisesRegex(RuntimeError,'retained backup'):self.remove()
        for name,value in DATA.items():self.assertEqual(self.usb.p(PORTS+'/'+name).read_bytes(),value)
