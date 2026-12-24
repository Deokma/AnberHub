#!/usr/bin/env python3
"""Real SDL update offer, postpone and accepted update/restart, using only local fixtures."""
import hashlib,io,os,shlex,subprocess,tarfile,tempfile,zipfile,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.package import build_manager
cm=ROOT/'build/host/CMakeFiles/anberhub.dir'
libs=[v for v in shlex.split((cm/'link.txt').read_text()) if v.endswith(('.a','.so')) or '.so.' in v]
driver=r'''
#include <SDL2/SDL.h>
#include <cstdlib>
#include <fstream>
#include <thread>
#include <chrono>
#include <string>
extern "C" int anberhub_fixture_entry(int,char**);
void key(int b){SDL_Event ev{};ev.type=SDL_CONTROLLERBUTTONDOWN;ev.cbutton.button=b;SDL_PushEvent(&ev);}
int main(int argc,char** argv){
 if(SDL_Init(SDL_INIT_VIDEO|SDL_INIT_EVENTS)!=0)return 9;
 if(const char* keys=getenv("KEYS"))for(;*keys;++keys)key(*keys=='D'?SDL_CONTROLLER_BUTTON_DPAD_DOWN:*keys=='R'?SDL_CONTROLLER_BUTTON_DPAD_RIGHT:SDL_CONTROLLER_BUTTON_A);
 std::thread worker;
 if(const char* choice=getenv("CHOICE"))worker=std::thread([&]{
  for(int i=0;i<200;i++){std::ifstream f(getenv("LOG"));std::string s;bool ok=false;while(std::getline(f,s))if(s.find("release.tsv")!=std::string::npos)ok=true;if(ok)break;std::this_thread::sleep_for(std::chrono::milliseconds(25));}
  std::this_thread::sleep_for(std::chrono::milliseconds(700));key(*choice=='A'?SDL_CONTROLLER_BUTTON_A:SDL_CONTROLLER_BUTTON_B);
  std::this_thread::sleep_for(std::chrono::seconds(2));SDL_Event e{};e.type=SDL_QUIT;SDL_PushEvent(&e);
 });
 int rc=anberhub_fixture_entry(argc,argv);if(worker.joinable())worker.join();return rc;
}
'''
with tempfile.TemporaryDirectory(prefix='anberhub-update-ui-') as name:
 d=Path(name);engine=d/'engine.o';exe=d/'fixture'
 subprocess.run(['objcopy','--redefine-sym','main=anberhub_fixture_entry',cm/'src/main.cpp.o',engine],check=True)
 (d/'driver.cpp').write_text(driver);subprocess.run(['c++',d/'driver.cpp',engine,'-o',exe,*libs,'-pthread'],check=True)
 out=ROOT/'build/update-preview';out.mkdir(parents=True,exist_ok=True)
 for choice in ('settings','preview','B','A'):
  root=d/choice;root.mkdir();app=root/'anberhub';app.mkdir();release=app/'versions/0.2.7';release.mkdir(parents=True)
  (app/'current').write_text('0.2.7\n');(release/'.anberhub-owned').write_text('0.2.7\n')
  catalog=app/'catalog.tsv';catalog.write_bytes((ROOT/'docs/catalog.tsv').read_bytes())
  (app/'saves').mkdir();(app/'saves/keep.sav').write_bytes(b'keep saves')
  manager=release/'manage.sh';manager.write_bytes(build_manager())
  (app/'update.sh').write_bytes((ROOT/'tests/fixtures/update-v1.sh').read_bytes())
  fixtures=root/'fixtures';fixtures.mkdir();(fixtures/'catalog.tsv').write_bytes(catalog.read_bytes())
  archive=fixtures/'anberhub-0.2.8.tar.gz'
  with tarfile.open(archive,'w:gz') as z:
   for n,b in [('anberhub',b'#!/bin/sh\nprintf restarted > "$RESTART_MARKER"\n'),('manage.sh',b'#!/bin/sh\n'),('catalog.tsv',catalog.read_bytes())]:
    t=tarfile.TarInfo(n);t.size=len(b);z.addfile(t,io.BytesIO(b))
  raw=archive.read_bytes();(fixtures/'release.tsv').write_text(f'ANBERHUB-RELEASE\t1\n0.2.8\t{hashlib.sha256(raw).hexdigest()}\t{len(raw)}\n')
  bindir=root/'bin';bindir.mkdir();curl=bindir/'curl'
  curl.write_text('#!/bin/sh\nset -eu\nwhile [ "$#" -gt 0 ]; do case "$1" in -o) out="$2";shift;; https://*) url="$1";; esac;shift;done\nprintf "%s\\n" "$url" >> "$LOG"\ncp "$FIXTURES/$(basename "$url")" "$out"\n');curl.chmod(0o755)
  env={**os.environ,'PATH':str(bindir)+':'+os.environ['PATH'],'LOG':str(root/'curl.log'),'FIXTURES':str(fixtures),'RESTART_MARKER':str(root/'restarted'),'SDL_VIDEODRIVER':'dummy','SDL_AUDIODRIVER':'dummy'}
  args=[exe,'--catalog',catalog,'--manager',manager]
  if choice=='settings':
   (app/'current').write_text('0.2.10\n')
   env['KEYS']='DDRA';args+=['--screenshot',out/'settings-version.bmp']
   subprocess.run(args,env=env,check=True,timeout=15)
   assert (out/'settings-version.bmp').stat().st_size>500000
   assert not (root/'curl.log').exists()
   continue
  if choice=='preview':
   # Settings -> Check for updates. Captures actual asynchronously discovered offer.
   env['KEYS']='DDRADDDDA';args+=['--screenshot',out/'update-offer.bmp','--screenshot-delay','1300']
  else:
   env['CHOICE']=choice;args+=['--windowed','--source','Deokma']
  subprocess.run(args,env=env,check=True,timeout=15)
  logs=(root/'curl.log').read_text()
  assert 'release.tsv' in logs and (app/'saves/keep.sav').read_bytes()==b'keep saves'
  if choice=='A':
   assert (app/'current').read_text()=='0.2.8\n' and (root/'restarted').read_text()=='restarted'
   assert 'anberhub-0.2.8.tar.gz' in logs
  else:
   assert (app/'current').read_text()=='0.2.7\n' and 'anberhub-0.2.8.tar.gz' not in logs
   if choice=='preview':assert (out/'update-offer.bmp').stat().st_size>500000
print('SDL new-version offer, postpone without archive download, consent and verified restart: PASS')
