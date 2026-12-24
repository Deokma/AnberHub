#!/usr/bin/env python3
"""Exercise the real SDL A+A confirmation and verified official installer boundary."""
from pathlib import Path
import hashlib, os, shlex, subprocess, tempfile
ROOT=Path(__file__).resolve().parents[1]
CM=ROOT/'build/host/CMakeFiles/anberhub.dir'
libs=[x for x in shlex.split((CM/'link.txt').read_text()) if x.endswith(('.a','.so')) or '.so.' in x]
with tempfile.TemporaryDirectory(prefix='anberhub-install-ui-') as name:
    d=Path(name);app=d/'anberhub';app.mkdir();queue=d/'autoinstall';queue.mkdir();pm=d/'PortMaster';pm.mkdir();bin=d/'bin';bin.mkdir()
    payload=b'fixture port package';asset=d/'demo.zip';asset.write_bytes(payload)
    row=['pm:demo.zip','PortMaster','Demo','Ready to run','Available','RG40XX H / muOS',str(len(payload)),hashlib.md5(payload).hexdigest(),'demo.zip','https://github.com/PortsMaster/PortMaster-New/releases/download/ver/demo.zip','']
    catalog=app/'catalog.tsv';catalog.write_text('ANBERHUB\t1\n'+'\t'.join(row)+'\n')
    c=bin/'curl';c.write_text('#!/bin/sh\nwhile [ "$#" -gt 0 ]; do case "$1" in -o) out="$2";shift;; esac;shift;done\ncp "$FIXTURE" "$out"\n');c.chmod(0o755)
    (pm/'harbourmaster').write_text("import sys,pathlib\nif sys.argv[1:] == ['--offline','--no-colour','ports']:\n print('Installed Ports:');print('- demo.zip')\nelse:\n assert sys.argv[1:4] == ['--no-check','--no-colour','install']\n assert pathlib.Path(sys.argv[4]).read_bytes()==b'fixture port package'\n (pathlib.Path.cwd()/'installed.fixture').write_bytes(b'ok')\n")
    manager=d/'manage.sh';manager.write_text((ROOT/'device/manage.sh').read_text().replace('/mnt/mmc/MUOS/PortMaster /mnt/sdcard/MUOS/PortMaster /opt/system/Tools/PortMaster /opt/tools/PortMaster','"'+str(pm)+'"'))
    driver=d/'driver.cpp';driver.write_text(r'''#include <SDL2/SDL.h>
#include <fstream>
#include <thread>
#include <chrono>
#include <cstdlib>
extern "C" int anberhub_fixture_entry(int,char**);
int main(int argc,char** argv){
    if(SDL_Init(SDL_INIT_VIDEO|SDL_INIT_EVENTS)!=0)return 9;
    for(int i=0;i<2;++i){SDL_Event ev{};ev.type=SDL_CONTROLLERBUTTONDOWN;ev.cbutton.button=SDL_CONTROLLER_BUTTON_A;if(SDL_PushEvent(&ev)!=1)return 10;}
    std::thread watcher([]{for(int i=0;i<400;++i){std::ifstream f(std::getenv("PHASE"));std::string a;if(std::getline(f,a)&&a=="installed"){std::this_thread::sleep_for(std::chrono::milliseconds(200));break;}std::this_thread::sleep_for(std::chrono::milliseconds(20));}SDL_Event e{};e.type=SDL_QUIT;SDL_PushEvent(&e);});
    int rc=anberhub_fixture_entry(argc,argv);watcher.join();return rc;
}''')
    engine=d/'engine.o';exe=d/'fixture'
    subprocess.run(['objcopy','--redefine-sym','main=anberhub_fixture_entry',CM/'src/main.cpp.o',engine],check=True)
    subprocess.run(['c++',driver,engine,'-o',exe,*libs,'-pthread'],check=True)
    env={**os.environ,'PATH':str(bin)+':'+os.environ['PATH'],'FIXTURE':str(asset),'PHASE':str(app/'.anberhub-install-state'),'SDL_VIDEODRIVER':'dummy','SDL_AUDIODRIVER':'dummy'}
    subprocess.run([exe,'--catalog',catalog,'--manager',manager,'--autoinstall',queue,'--source','PortMaster','--returned-from-hub','--windowed'],env=env,check=True,timeout=15)
    assert (pm/'installed.fixture').read_bytes()==b'ok'
    assert (app/'.anberhub-install-state').read_text().strip()=='installed'
    assert not (queue/'demo.zip').exists()
print('Real SDL A+A -> verified download -> official installer stub -> confirmed installed: PASS')
