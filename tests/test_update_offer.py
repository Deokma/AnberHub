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
            with zipfile.ZipFile(ROOT/'docs/download/AnberHub-muOS-preview.zip') as z:old=z.read('anberhub/update.sh')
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
}
''')
            subprocess.run(['c++','-std=c++17','-I',str(ROOT/'src'),str(p),'-o',str(d/'check')],check=True)
            subprocess.run([d/'check'],check=True)
if __name__=='__main__':unittest.main()
