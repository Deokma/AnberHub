"""Offline update protocol and migration tests."""
import hashlib, os, pathlib, shutil, subprocess, tempfile, unittest, zipfile
from tools.package import build_manager
ROOT=pathlib.Path(__file__).resolve().parents[1]
class UpdateOfferTest(unittest.TestCase):
    def test_packed_manager_migrates_only_known_legacy_updater(self):
        with tempfile.TemporaryDirectory() as name:
            d=pathlib.Path(name);app=d/'anberhub';app.mkdir();(app/'versions').mkdir()
            (app/'current').write_text('0.2.7\n')
            updater=app/'update.sh'
            old=(ROOT/'tests/fixtures/update-v1.sh').read_bytes()
            updater.write_bytes(old)
            manager=d/'manage.sh';manager.write_bytes(build_manager())
            bindir=d/'bin';bindir.mkdir();curl=bindir/'curl'
            curl.write_text('#!/bin/sh\nset -eu\nwhile [ "$#" -gt 0 ]; do case "$1" in -o) out="$2";shift;; https://*) url="$1";; esac;shift;done\nprintf "%s\\n" "$url" >> "$LOG"\ncp "$MANIFEST" "$out"\n');curl.chmod(0o755)
            m=d/'release.tsv';m.write_text('ANBERHUB-RELEASE\t1\n0.2.8\t'+'0'*64+'\t200\n')
            log=d/'log';env={**os.environ,'PATH':str(bindir)+':'+os.environ['PATH'],'LOG':str(log),'MANIFEST':str(m)}
            r=subprocess.run(['sh',manager,'update-check',app],env=env,check=True,capture_output=True,text=True)
            self.assertIn('0.2.7\t0.2.8',r.stdout)
            self.assertEqual(updater.read_bytes(),(ROOT/'device/update.sh').read_bytes())
            self.assertEqual((app/'update.sh.before-prompt').read_bytes(),old)
            self.assertEqual((app/'current').read_text(),'0.2.7\n')
            before=log.read_bytes();subprocess.run(['sh',updater],env=env,check=True);self.assertEqual(log.read_bytes(),before)
            custom=b'#!/bin/sh\n# user modified script\nexit 0\n';updater.write_bytes(custom)
            r=subprocess.run(['sh',manager,'update-check',app],env=env,capture_output=True)
            self.assertNotEqual(r.returncode,0);self.assertEqual(updater.read_bytes(),custom);self.assertEqual(log.read_bytes(),before)
    def test_ipv4_fallback_tls_and_previous_prompt_migration(self):
        with tempfile.TemporaryDirectory() as name:
            d=pathlib.Path(name);app=d/'anberhub';app.mkdir();(app/'versions').mkdir()
            (app/'current').write_text('0.2.8\n')
            updater=app/'update.sh'
            fixed=(ROOT/'device/update.sh').read_bytes()
            old=(ROOT/'tests/fixtures/update-v2.sh').read_bytes()
            self.assertEqual(hashlib.sha256(old).hexdigest(),'968edda6907ff6fe45acfbde172ba40e7d32de98d33ec759a6e928c2573f76cf')
            updater.write_bytes(old)
            manager=d/'manage.sh';manager.write_bytes(build_manager())
            bindir=d/'bin';bindir.mkdir();curl=bindir/'curl'
            curl.write_text(r'''#!/bin/sh
set -eu
family=normal
while [ "$#" -gt 0 ]; do
 case "$1" in -4) family=ipv4;; -o) out="$2";shift;; esac
 shift
done
printf '%s\n' "$family" >> "$LOG"
if [ "$family" = ipv4 ] && [ "$FAIL_CODE" -ne 0 ]; then exit "$FAIL_CODE"; fi
cp "$MANIFEST" "$out"
''');curl.chmod(0o755)
            m=d/'release.tsv';m.write_text('ANBERHUB-RELEASE\t1\n0.1.8\t'+'0'*64+'\t200\n')
            log=d/'log';env={**os.environ,'PATH':str(bindir)+':'+os.environ['PATH'],'LOG':str(log),'MANIFEST':str(m),'FAIL_CODE':'28'}
            r=subprocess.run(['sh',manager,'update-check-manual',app],env=env,check=True,capture_output=True,text=True)
            self.assertEqual(r.stdout,'')
            self.assertEqual(log.read_text().splitlines(),['ipv4','normal'])
            self.assertEqual(updater.read_bytes(),fixed)
            self.assertEqual((app/'update.sh.before-network').read_bytes(),old)
            self.assertEqual((app/'current').read_text(),'0.2.8\n')
            log.write_text('');env['FAIL_CODE']='60'
            r=subprocess.run(['sh',manager,'update-check-manual',app],env=env,capture_output=True,text=True)
            self.assertEqual(r.returncode,60);self.assertEqual(log.read_text().splitlines(),['ipv4'])
            log.write_text('');env['FAIL_CODE']='0'
            r=subprocess.run(['sh',manager,'update-check-manual',app],env=env,check=True,capture_output=True,text=True)
            self.assertEqual(log.read_text().splitlines(),['ipv4'])
            old_dir=app/'versions/0.2.8';old_dir.mkdir();(old_dir/'.anberhub-owned').write_text('0.2.8\n')
            (old_dir/'anberhub').write_bytes(b'old binary');(old_dir/'catalog.tsv').write_text('ANBERHUB\t1\n')
            (old_dir/'manage.sh').write_text('  wanted='+hashlib.sha256(old).hexdigest()+'\n')
            (app/'previous').write_text('0.2.8\n');(app/'current').write_text('0.2.10\n')
            subprocess.run(['sh',updater,'--rollback'],env=env,check=True,capture_output=True)
            self.assertEqual(updater.read_bytes(),old);self.assertEqual((app/'current').read_text(),'0.2.8\n')
            # Hardware hotfix is independently accepted and backed up.
            hotfix=(ROOT/'tests/fixtures/update-v2-ipv4.sh').read_bytes()
            updater.write_bytes(hotfix)
            subprocess.run(['sh',manager,'update-check-manual',app],env=env,check=True,capture_output=True)
            self.assertEqual(updater.read_bytes(),fixed)
            self.assertEqual((app/'update.sh.before-network-hotfix').read_bytes(),hotfix)
            (old_dir/'manage.sh').write_text('  wanted='+hashlib.sha256(hotfix).hexdigest()+'\n')
            (app/'previous').write_text('0.2.8\n');(app/'current').write_text('0.2.10\n')
            subprocess.run(['sh',updater,'--rollback'],env=env,check=True,capture_output=True)
            self.assertEqual(updater.read_bytes(),hotfix)
    def test_busybox_tar_without_compression_option(self):
        from tools.package import write_update_archive
        with tempfile.TemporaryDirectory() as name:
            d=pathlib.Path(name);app=d/'anberhub';app.mkdir();old_dir=app/'versions/0.2.8';old_dir.mkdir(parents=True)
            (app/'current').write_text('0.2.8\n');(old_dir/'.anberhub-owned').write_text('0.2.8\n')
            (old_dir/'anberhub').write_bytes(b'old binary');(old_dir/'catalog.tsv').write_text('ANBERHUB\t1\n')
            updater=app/'update.sh';old=(ROOT/'tests/fixtures/update-v2-ipv4-tar.sh').read_bytes();updater.write_bytes(old)
            old_manager=old_dir/'manage.sh';old_manager.write_text('  wanted='+hashlib.sha256(old).hexdigest()+'\n')
            manager=d/'manage.sh';manager.write_bytes(build_manager())
            bindir=d/'bin';bindir.mkdir();curl=bindir/'curl'
            curl.write_text(r'''#!/bin/sh
set -eu
while [ "$#" -gt 0 ]; do case "$1" in -o) out="$2";shift;; https://*) url="$1";; esac;shift;done
cp "$FIXTURES/$(basename "$url")" "$out"
''');curl.chmod(0o755)
            tar=bindir/'tar'
            tar.write_text(r'''#!/bin/sh
for arg in "$@"; do case "$arg" in -[tx]*z*) exit 42;; esac; done
exec /bin/tar "$@"
''');tar.chmod(0o755)
            archive=d/'anberhub-0.2.11.tar.gz'
            write_update_archive(archive,{'anberhub':b'fixture binary','catalog.tsv':b'ANBERHUB\t1\n','manage.sh':b'#!/bin/sh\n'})
            raw=archive.read_bytes();sha=hashlib.sha256(raw).hexdigest();size=str(len(raw))
            (d/'release.tsv').write_text(f'ANBERHUB-RELEASE\t1\n0.2.11\t{sha}\t{size}\n')
            env={**os.environ,'PATH':str(bindir)+':'+os.environ['PATH'],'FIXTURES':str(d)}
            # Previous actual on-device hotfix may apply the new archive.
            subprocess.run(['sh',updater,'--apply','0.2.11',sha,size],env=env,check=True)
            self.assertEqual((app/'current').read_text(),'0.2.11\n')
            self.assertEqual((app/'versions/0.2.11/anberhub').read_bytes(),b'fixture binary')
            subprocess.run(['sh',manager,'update-check-manual',app],env=env,check=True)
            self.assertEqual(updater.read_bytes(),(ROOT/'device/update.sh').read_bytes())
            self.assertEqual((app/'update.sh.before-tar-hotfix').read_bytes(),old)
            subprocess.run(['sh',updater,'--rollback'],env=env,check=True)
            self.assertEqual((app/'current').read_text(),'0.2.8\n')
            self.assertEqual(updater.read_bytes(),old)
            # New packaged updater also works with a tar that cannot open gzip.
            subprocess.run(['sh',manager,'update-check-manual',app],env=env,check=True)
            subprocess.run(['sh',manager,'update-apply',app,'0.2.11',sha,size],env=env,check=True)
            self.assertEqual((app/'current').read_text(),'0.2.11\n')
            self.assertFalse(any(app.glob('.archive-tar.*')))
    @unittest.skipUnless(shutil.which('c++'),'compiler unavailable')
    def test_cpp_strict_offer_parser(self):
        with tempfile.TemporaryDirectory() as name:
            d=pathlib.Path(name)
            p=d/'check.cpp';p.write_text(r'''
#include "update_offer.hpp"
#include <cassert>
int main(){
 const std::string h="ANBERHUB-UPDATE\t1\n",hash(64,'a');
 auto good=h+"0.2.7\t0.2.8\t"+hash+"\t1000\n";
 assert(app_update::parse(good));
 assert(!app_update::parse(h+"0.2.8\t0.2.7\t"+hash+"\t1000\n"));
 assert(!app_update::parse(h+"0.2.7\t0.2.8\t"+hash+"\t0\n"));
 assert(!app_update::parse(good+"extra\n"));
 assert(!app_update::parse(h+"0.2.7\t../bad\t"+hash+"\t1000\n"));
 assert(!app_update::parse(h+"0.2.7\t0.2.8\t"+hash+"\t20971521\n"));
 assert(app_update::errorMessage(28).find("timeout")!=std::string::npos);
}
''')
            subprocess.run(['c++','-std=c++17','-I',str(ROOT/'src'),str(p),'-o',str(d/'check')],check=True)
            subprocess.run([d/'check'],check=True)
if __name__=='__main__':unittest.main()
