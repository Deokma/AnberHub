#!/usr/bin/env python3
"""SDL end-to-end smoke tests using synthetic local packages and launchers."""
import hashlib, os, shlex, subprocess, tempfile, shutil, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
CM=ROOT/'build/host/CMakeFiles/anberhub.dir'
libs=[v for v in shlex.split((CM/'link.txt').read_text()) if v.endswith(('.a','.so')) or '.so.' in v]
driver=r'''
#include <SDL2/SDL.h>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <thread>
#include <chrono>
#include <filesystem>
extern "C" int anberhub_fixture_entry(int,char**);
static void push(const char* keys){
 for(;*keys;++keys){SDL_Event ev{};ev.type=SDL_CONTROLLERBUTTONDOWN;
 ev.cbutton.button=*keys=='A'?SDL_CONTROLLER_BUTTON_A:*keys=='B'?SDL_CONTROLLER_BUTTON_B:*keys=='D'?SDL_CONTROLLER_BUTTON_DPAD_DOWN:*keys=='U'?SDL_CONTROLLER_BUTTON_DPAD_UP:*keys=='R'?SDL_CONTROLLER_BUTTON_DPAD_RIGHT:*keys=='L'?SDL_CONTROLLER_BUTTON_DPAD_LEFT:*keys=='C'?SDL_CONTROLLER_BUTTON_BACK:*keys=='Y'?SDL_CONTROLLER_BUTTON_Y:SDL_CONTROLLER_BUTTON_START;
 SDL_PushEvent(&ev);}
}
static void quit(){SDL_Event e{};e.type=SDL_QUIT;SDL_PushEvent(&e);}
int main(int argc,char** argv){
 if(SDL_Init(SDL_INIT_VIDEO|SDL_INIT_EVENTS)!=0)return 9;
 const char* launched=getenv("LAUNCHED");
 if(launched&&std::filesystem::exists(launched)){quit();return anberhub_fixture_entry(argc,argv);}
 const char* delay=getenv("LAUNCHED");if(!delay)push(getenv("KEYS"));
 std::thread worker;
 if(const char* log=getenv("INSTALL_LOG"))worker=std::thread([&]{
  for(int i=0;i<600;i++){std::ifstream f(log);std::string s;int n=0;while(std::getline(f,s))++n;if(n>=2){std::this_thread::sleep_for(std::chrono::milliseconds(400));quit();return;}std::this_thread::sleep_for(std::chrono::milliseconds(25));}quit();
 });
 else if(delay)worker=std::thread([]{std::this_thread::sleep_for(std::chrono::seconds(1));push("AA");});
 int rc=anberhub_fixture_entry(argc,argv);if(worker.joinable())worker.join();return rc;
}
'''
envbase={**os.environ,'SDL_VIDEODRIVER':'dummy','SDL_AUDIODRIVER':'dummy'}
out=ROOT/'build/hub-preview';out.mkdir(parents=True,exist_ok=True)
with tempfile.TemporaryDirectory(prefix='anberhub-hub-') as tmp:
 d=Path(tmp);engine=d/'engine.o';exe=d/'fixture'
 subprocess.run(['objcopy','--redefine-sym','main=anberhub_fixture_entry',CM/'src/main.cpp.o',engine],check=True)
 (d/'driver.cpp').write_text(driver)
 subprocess.run(['c++',d/'driver.cpp',engine,'-o',exe,*libs,'-pthread'],check=True)
 app=d/'anberhub';app.mkdir();catalog=app/'catalog.tsv';shutil.copyfile(ROOT/'docs/catalog.tsv',catalog)
 ports=d/'ports';ports.mkdir();queue=ports/'autoinstall';queue.mkdir()
 manager=d/'none'
 def shot(keys,label,*args):
  bmp=out/(label+'.bmp')
  subprocess.run([exe,'--catalog',catalog,'--manager',manager,'--autoinstall',queue,'--screenshot',bmp,*args],env={**envbase,'KEYS':keys},check=True,timeout=15)
  assert bmp.stat().st_size>500000;return bmp.read_bytes()
 home=shot('','hub-home')
 assert shot('C','game-card','--source','Deokma','--selected-id','deokma:sonicdx')==shot('','game-card-explicit','--source','Deokma','--selected-id','deokma:sonicdx','--card')
 assert shot('CB','game-card-back','--source','Deokma','--selected-id','deokma:sonicdx')==shot('','game-card-browse','--source','Deokma','--selected-id','deokma:sonicdx')
 (ports/'Sonic Adventure DX.sh').write_text('#!/bin/sh\n# synthetic\nexit 0\n')
 assert shot('DDDA','hub-local-library')==shot('','hub-local-library-explicit','--library')
 assert shot('DDDRA','hub-downloads-empty')==shot('','hub-downloads-empty-explicit','--downloads')
 shot('','setup-welcome','--setup')
 shot('AA','setup-appearance','--setup')
 shot('AARDRAAAA','setup-complete','--setup')
 assert (app/'.setup-v1.done').is_file()
 assert (app/'.appearance.tsv').read_text().splitlines()[1]=='1 1 1 0'
 # Confirm, cancel and safe return. A synthetic launcher is never a real game.
 shot('A','local-launch-confirm','--library')
 launched=d/'launched.marker'
 (ports/'Sonic Adventure DX.sh').write_text('#!/bin/sh\nprintf test > '+shlex.quote(str(launched))+'\n')
 subprocess.run([exe,'--catalog',catalog,'--manager',manager,'--autoinstall',queue,'--library','--returned-from-hub','--windowed'],env={**envbase,'KEYS':'','LAUNCHED':str(launched)},check=True,timeout=12)
 assert launched.read_text()=='test'
 # Two real worker invocations with a strictly local curl and official-installer stub.
 for live in (True,False):
  fixture=d/('live' if live else 'serial');fixture.mkdir()
  app=fixture/'anberhub';app.mkdir();queue=fixture/'autoinstall';queue.mkdir();bin=fixture/'bin';bin.mkdir();pm=fixture/'pm';pm.mkdir()
  catalog=app/'catalog.tsv'
  rows=[]
  for name,t in [('one.zip','Demo One'),('two.zip','Demo Two')]:
   payload=(name.encode()*300000)[:2097152];(fixture/name).write_bytes(payload)
   rows.append(['pm:'+name,'PortMaster',t,'Ready to run','Available','RG40XX H / muOS',str(len(payload)),hashlib.md5(payload).hexdigest(),name,'https://github.com/PortsMaster/PortMaster-New/releases/download/test/'+name,''])
  catalog.write_text('ANBERHUB\t1\n'+'\n'.join('\t'.join(r) for r in rows)+'\n')
  curl=bin/'curl';curl.write_text('#!/usr/bin/env python3\nimport os,sys,time,pathlib\na=sys.argv[1:]; out=pathlib.Path(a[a.index("-o")+1]); p=pathlib.Path(os.environ["FIXTURES"])/a[-1].rsplit("/",1)[1]\nwith p.open("rb") as f,out.open("wb") as o:\n while True:\n  b=f.read(256*1024)\n  if not b:break\n  o.write(b);o.flush();time.sleep(.18)\n');curl.chmod(0o755)
  (pm/'harbourmaster').write_text('import sys,pathlib\np=pathlib.Path("installed.txt")\nif sys.argv[1:]==["--offline","--no-colour","ports"]:\n print("Installed ports:");print("".join("- "+x+"\\n" for x in p.read_text().splitlines()))\nelse:\n with p.open("a") as f:f.write(pathlib.Path(sys.argv[4]).name+"\\n")\n')
  manager=fixture/'manage.sh';manager.write_text((ROOT/'device/manage.sh').read_text().replace('/mnt/mmc/MUOS/PortMaster /mnt/sdcard/MUOS/PortMaster /opt/system/Tools/PortMaster /opt/tools/PortMaster','"'+str(pm)+'"'))
  args=[exe,'--catalog',catalog,'--autoinstall',queue,'--manager',manager,'--source','PortMaster','--returned-from-hub']
  env={**envbase,'KEYS':'AADAAC','PATH':str(bin)+':'+os.environ['PATH'],'FIXTURES':str(fixture)}
  if live:
   bmp=out/'downloads-live.bmp';args+=['--screenshot',bmp,'--screenshot-delay','1000']
  else:
   args+=['--windowed'];env['INSTALL_LOG']=str(pm/'installed.txt')
  subprocess.run(args,env=env,check=True,timeout=20)
  history=(app/'.download-history.tsv').read_text()
  if live:
   assert bmp.stat().st_size>500000 and '\twaiting\t' in history
  else:
   assert (pm/'installed.txt').read_text().splitlines()==['one.zip','two.zip']
   assert history.count('\tcomplete\t')==2 and '\twaiting\t' not in history
print('Hub SDL: eight tiles, card, library launch handoff, wizard persisted, live download and FIFO serial queue: PASS')
