import hashlib
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
CPP = r'''
#include "download_center.hpp"
#include <cassert>
#include <fstream>
#include <thread>
using namespace downloads;
void write(const fs::path& path,const std::string& text){std::ofstream out(path,std::ios::binary);out<<text;}
int main(int argc,char** argv){
    const fs::path dir=argv[1],dest=dir/"dest";
    fs::create_directory(dest);
    History h(dir);
    assert(h.records.empty()&&!h.active());
    assert(retryable({"pm:demo.zip","Demo","port","error"}));
    assert(!retryable({"pm:demo.zip","Demo","store","error"}));
    assert(!retryable({"rom:nes","Demo","rom","interrupted"}));
    assert(!h.enqueue("https://example.test/demo.zip","bad","own"));
    assert(!h.enqueue("pm:demo.zip","bad","own"));
    assert(!h.enqueue("pm:../demo.zip","bad","port"));
    assert(h.enqueue("pm:first.zip","First","port",100));
    assert(h.enqueue("deokma:second","Second","own",120));
    assert(!h.enqueue("pm:first.zip","dup","port",100));
    assert(h.nextQueued()->id=="pm:first.zip");
    History loaded(dir);assert(loaded.nextQueued()->id=="pm:first.zip");
    auto p=dir/".anberhub-download-progress",phase=dir/".anberhub-install-state";
    write(p,"stale");write(phase,"installed\n");
    assert(h.start("pm:first.zip","Fresh title","port",100,dest));
    assert(h.active()&&h.records.size()==2&&h.records.front().title=="Fresh title");
    assert(!fs::exists(p)&&!fs::exists(phase));
    assert(h.nextQueued()->id=="deokma:second");
    assert(h.enqueue("pm:third.zip","Third","port",50)&&h.records.front().id=="pm:first.zip");
    assert(!h.enqueue("pm:first.zip","Dup active","port",100));
    write(phase,"downloading\n");
    write(p,"ANBERHUB-DOWNLOAD\t1\n.anberhub.aBc123\n");
    write(dest/".anberhub.aBc123",std::string(40,'x'));
    std::this_thread::sleep_for(std::chrono::milliseconds(550));h.poll();
    assert(h.records.front().state=="downloading"&&h.records.front().bytes==40&&h.speed()>0&&h.eta()>0);
    write(p,"ANBERHUB-DOWNLOAD\t1\n../private\n");
    assert(!progressBytes(p,dest,100));
    write(p,"ANBERHUB-DOWNLOAD\t1\n.anberhub.aBc123\n");
    fs::remove(dest/".anberhub.aBc123");fs::create_symlink(dir/"outside",dest/".anberhub.aBc123");
    write(dir/"outside",std::string(60,'p'));
    assert(!progressBytes(p,dest,100));
    fs::remove(dest/".anberhub.aBc123");write(dest/".anberhub.aBc123",std::string(101,'x'));
    assert(!progressBytes(p,dest,100));
    write(dest/".anberhub.aBc123",std::string(100,'x'));
    write(phase,"checking\n");std::this_thread::sleep_for(std::chrono::milliseconds(270));h.poll();
    assert(h.records.front().state=="checking"&&h.records.front().bytes==100&&h.speed()==0);
    write(phase,"installing\n");std::this_thread::sleep_for(std::chrono::milliseconds(270));h.poll();
    assert(h.records.front().state=="installing"&&h.speed()==0);
    assert(h.finish("complete","Installed")&&!h.active());
    assert(h.cancelQueued("deokma:second")&&h.nextQueued()->id=="pm:third.zip");
    assert(h.start("pm:third.zip","Third","port",50,dest)&&h.finish("queued","Verified ZIP kept"));
    assert(h.records.front().bytes==50&&!h.nextQueued());
    assert(h.start("auth:id","Test","store")&&h.update("auth","Waiting for authorization"));
    History resumed(dir);assert(!resumed.active()&&resumed.records.front().state=="interrupted");
    assert(h.finish("cancelled","Cancelled"));
    for(int i=0;i<80;++i){assert(h.start("other","Result","store"));assert(h.finish("error","Test"));}
    assert(h.records.size()==MaxRecords);
    for(size_t i=0;i<MaxWaiting;++i)assert(h.enqueue("pm:"+std::to_string(i)+".zip","Pending","port",42));
    assert(!h.enqueue("pm:full.zip","Full","port",1)&&h.records.size()==MaxRecords);
    assert(h.nextQueued()->id=="pm:0.zip");
    History reload(dir);assert(reload.nextQueued()->id=="pm:0.zip");
    auto history=dir/".download-history.tsv";write(dir/"unrelated","protected");
    write(history,"damaged history");
    History damaged(dir);
    assert(!damaged.enqueue("pm:demo.zip","Demo","port",42));
    assert(damaged.start("pm:demo.zip","Demo","port",42)&&damaged.finish("complete","ok"));
    assert(readFile(history,100).value()=="damaged history");
    fs::remove(history);fs::create_symlink(dir/"unrelated",history);
    assert(!save(history,h.records)&&readFile(dir/"unrelated",100).value()=="protected");
    assert(!readFile(history,100));
    assert(!parse("ANBERHUB-DOWNLOADS\t1\nhttps://bad\tx\town\twaiting\tx\t0\t2\t1\n"));
    return 0;
}
'''

class DownloadCenterTest(unittest.TestCase):
    def test_history_progress_and_queue(self):
        if not shutil.which("c++"):
            self.skipTest("C++ compiler unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            source = d / "test.cpp"
            source.write_text(CPP)
            exe = d / "test"
            subprocess.run(["c++","-std=c++17","-pthread","-I",str(ROOT/"src"),str(source),"-o",str(exe)],check=True)
            subprocess.run([str(exe),tmp],check=True)

    def test_real_shell_progress_marker_and_cleanup(self):
        # The existing manager runs its normal authorization, checksum and atomic move
        # logic, but curl is a deterministic, local fixture. No network is contacted.
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            b = d/"bin"; b.mkdir(); dest=d/"download"; dest.mkdir()
            asset=d/"fixture"; payload=b"0123456789abcdef"*8; asset.write_bytes(payload)
            phase=d/".anberhub-install-state"
            gate=d/"gate"; ready=d/"ready"
            curl=b/"curl"
            curl.write_text("""#!/usr/bin/env python3
import os,sys,time
from pathlib import Path
out=Path(sys.argv[sys.argv.index('-o')+1])
data=Path(os.environ['DOWNLOAD_FIXTURE']).read_bytes()
with out.open('wb') as f:
    f.write(data[:len(data)//2]);f.flush()
    Path(os.environ['DOWNLOAD_READY']).touch()
    for _ in range(300):
        if Path(os.environ['DOWNLOAD_GATE']).exists(): break
        time.sleep(0.02)
    else: raise SystemExit(9)
    f.write(data[len(data)//2:])
""")
            curl.chmod(0o755)
            env={**os.environ,"PATH":str(b)+":"+os.environ["PATH"],"DOWNLOAD_FIXTURE":str(asset),
                 "DOWNLOAD_READY":str(ready),"DOWNLOAD_GATE":str(gate)}
            args=["sh",str(ROOT/"device/manage.sh"),"own",str(dest),"everlastingsummer.zip",
                  "https://deokma.github.io/AnberHub/download/ports/everlastingsummer.zip",
                  str(len(payload)),hashlib.sha256(payload).hexdigest(),str(phase)]
            p=subprocess.Popen(args,env=env,start_new_session=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            try:
                for _ in range(200):
                    if ready.exists(): break
                    if p.poll() is not None: self.fail("fixture ended before progress")
                    time.sleep(0.02)
                self.assertTrue(ready.exists())
                marker=d/".anberhub-download-progress"
                rows=marker.read_text().splitlines()
                self.assertEqual(rows[0],"ANBERHUB-DOWNLOAD\t1")
                self.assertRegex(rows[1],r"^\.anberhub\.[A-Za-z0-9]{6}$")
                self.assertEqual((dest/rows[1]).stat().st_size,len(payload)//2)
                self.assertEqual(phase.read_text(),"downloading\n")
                gate.touch()
                out,err=p.communicate(timeout=15)
                self.assertEqual(p.returncode,0,(out,err))
                self.assertEqual((dest/"everlastingsummer.zip").read_bytes(),payload)
                self.assertEqual(phase.read_text(),"downloaded\n")
                self.assertFalse(marker.exists())
                self.assertFalse(list(dest.glob(".anberhub.*")))
            finally:
                if p.poll() is None:
                    os.killpg(p.pid,signal.SIGTERM)
                    p.communicate(timeout=10)
            # Cancel while still in curl, before any verification/install action.
            cancelled=d/"cancelled";cancelled.mkdir()
            args[3]=str(cancelled)
            env["DOWNLOAD_GATE"]=str(d/"never")
            env["DOWNLOAD_READY"]=str(d/"cancel-ready")
            p=subprocess.Popen(args,env=env,start_new_session=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            try:
                for _ in range(200):
                    if (d/"cancel-ready").exists(): break
                    if p.poll() is not None: self.fail("cancel fixture ended before progress")
                    time.sleep(0.02)
                self.assertTrue((d/"cancel-ready").exists())
                os.killpg(p.pid,signal.SIGTERM)
                p.communicate(timeout=10)
                self.assertNotEqual(p.returncode,0)
                self.assertFalse((cancelled/"everlastingsummer.zip").exists())
                self.assertFalse(marker.exists())
                self.assertFalse(list(cancelled.glob(".anberhub.*")))
            finally:
                if p.poll() is None:
                    os.killpg(p.pid,signal.SIGTERM)
                    p.communicate(timeout=10)

if __name__=="__main__":
    unittest.main()
