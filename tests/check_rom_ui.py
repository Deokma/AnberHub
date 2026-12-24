#!/usr/bin/env python3
"""Offline SDL confirmation and ROM list regression."""
from pathlib import Path
import os, shlex, subprocess, tempfile, sys
root=Path(__file__).resolve().parents[1]
out=root/'build/rom-ui-preview'
out.mkdir(parents=True,exist_ok=True)
cm=root/'build/host/CMakeFiles/anberhub.dir'
libs=[v for v in shlex.split((cm/'link.txt').read_text()) if v.endswith(('.a','.so')) or '.so.' in v]
driver=r'''
#include <SDL2/SDL.h>
#include <chrono>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <string>
#include <thread>
extern "C" int anberhub_fixture_entry(int,char**);
int main(int argc,char** argv){
    if(SDL_Init(SDL_INIT_VIDEO|SDL_INIT_EVENTS)!=0)return 9;
    if(std::getenv("ROM_SCREENSHOT_SELECT")){
        for(int i=0;i<std::atoi(std::getenv("ROM_SCREENSHOT_SELECT"));i++){SDL_Event ev{};ev.type=SDL_CONTROLLERBUTTONDOWN;ev.cbutton.button=SDL_CONTROLLER_BUTTON_DPAD_DOWN;SDL_PushEvent(&ev);}
        return anberhub_fixture_entry(argc,argv);
    }
    bool ok=true;
    std::thread worker([&]{
        auto pause=[](int ms){std::this_thread::sleep_for(std::chrono::milliseconds(ms));};
        auto count=[](const std::string& line){std::ifstream in(std::getenv("ROM_FIXTURE_LOG"));std::string s;int n=0;while(std::getline(in,s))if(s==line)++n;return n;};
        auto wait=[&](const std::string& line,int n){for(int i=0;i<240;i++){if(count(line)>=n){pause(250);return true;}pause(25);}return false;};
        auto key=[](int button){SDL_Event ev{};ev.type=SDL_CONTROLLERBUTTONDOWN;ev.cbutton.button=button;return SDL_PushEvent(&ev)==1;};
        auto text=[](const char* value){SDL_Event ev{};ev.type=SDL_TEXTINPUT;std::strcpy(ev.text.text,value);return SDL_PushEvent(&ev)==1;};
        auto quit=[](){SDL_Event ev{};ev.type=SDL_QUIT;SDL_PushEvent(&ev);};
        const int A=SDL_CONTROLLER_BUTTON_A,B=SDL_CONTROLLER_BUTTON_B,Y=SDL_CONTROLLER_BUTTON_Y,D=SDL_CONTROLLER_BUTTON_DPAD_DOWN,U=SDL_CONTROLLER_BUTTON_DPAD_UP,S=SDL_CONTROLLER_BUTTON_START,X=SDL_CONTROLLER_BUTTON_X;
        ok=wait("rom-list|all|",1)&&key(A)&&wait("rom-list|nes|",1)&&key(S)&&wait("rom-list-refresh|nes|",1);
        // A metadata-only catalog row is never eligible for ROM deletion.
        for(int i=0;i<4;i++)ok=ok&&key(D);
        ok=ok&&key(Y);pause(100);
        ok=ok&&count("rom-delete|nes|Synthetic catalog title")==0;
        for(int i=0;i<4;i++)ok=ok&&key(U);
        // Filter file names locally, then delete only the matching original filename.
        ok=ok&&key(X)&&text("Demo")&&key(S);pause(100);
        // Select an existing synthetic ROM, cancel confirmation, then confirm.
        ok=ok&&key(D)&&key(Y)&&key(B);pause(150);
        ok=ok&&count("rom-delete|nes|Demo.nes")==0&&key(Y)&&key(A)
             &&wait("rom-delete|nes|Demo.nes",1)&&wait("rom-list|nes|",2);
        // Enter the source list and choose a source; first cancel install confirmation.
        ok=ok&&key(A)&&key(D)&&key(A)&&text("example.test/authorized.zip")&&key(S)&&key(B);pause(150);
        ok=ok&&count("rom|nes|parser:demo|https://example.test/authorized.zip")==0&&key(S)&&key(A)
             &&wait("rom|nes|parser:demo|https://example.test/authorized.zip",1)&&wait("rom-list|nes|",3);
        // Open a catalog provider; the A action fetches its own metadata.
        ok=ok&&key(A)&&key(D)&&key(D)&&key(A)&&wait("catalog|nes|catalog-demo",1)
             &&key(S)&&wait("catalog-refresh|nes|catalog-demo",1);
        // Selecting an authorized fixture goes to confirmation, never URL entry.
        ok=ok&&key(A)&&key(B);pause(100);
        ok=ok&&count("catalog-get|nes|catalog-demo|"+std::string(64,'a'))==0
             &&key(A)&&key(A)&&wait("catalog-get|nes|catalog-demo|"+std::string(64,'a'),1)&&wait("rom-list|nes|",4);
        ok=ok&&key(B)&&wait("rom-list|nes|",5)&&key(U)&&key(U)&&key(A)&&key(S)&&wait("rom-config|nes|local",1)&&wait("rom-list|nes|",6);
        // B returns source list -> files -> platforms; GBA has zero eligible sources.
        ok=ok&&key(B)&&key(B)&&wait("rom-list|all|",2)&&key(D)&&key(A)&&wait("rom-list|gba|",1);
        // A opens the import form directly; cancel does not invoke manager.
        ok=ok&&key(A)&&key(B);pause(100);
        ok=ok&&count("rom-config|gba|local")==0&&key(A)&&key(S)&&wait("rom-config|gba|local",1)&&wait("rom-list|gba|",2);
        quit();
    });
    int rc=anberhub_fixture_entry(argc,argv);worker.join();return rc||!ok?11:0;
}
'''
mock=r'''
from pathlib import Path
import os,sys
assert sys.argv[1]=='store',sys.argv
cmd,app,ports,system,*extra=sys.argv[2:]
app=Path(app)
assert system in ('all','nes','gba'),system
arg=extra[0] if extra else ''
log=Path(os.environ['ROM_FIXTURE_LOG'])
if cmd in ('rom-list','rom-list-refresh','catalog','catalog-refresh'):
    rows=['ANBERHUB-ROMS\t1','system\tnes\tNES\tNestopia / FCEUmm','system\tgba\tGame Boy Advance\tmGBA','source\tdemo\tSynthetic authorized files\tnes','scope\tdemo\tnes\t0','source\tcatalog-demo\tSynthetic open games\tnes','scope\tcatalog-demo\tnes\t1']
    if system=='nes':
        rows.append('path\tnes\t'+str(app/'roms/nes')+'\t1')
        if not (app/'deleted.fixture').exists():rows.extend(['rom\tnes\tDifferent.nes\t222','rom\tnes\tDemo.nes\t123'])
        elif (app/'installed.fixture').exists():rows.append('rom\tnes\tAuthorized.nes\t456')
        rows.append('available\tcatalog-demo\tSynthetic catalog title\t0\t'+'a'*64)
    elif system=='gba':rows.append('path\tgba\t'+str(app/'roms/gba')+'\t1')
    (app/'.rom-list.tsv').write_text('\n'.join(rows)+'\n')
elif cmd=='rom-delete':
    assert arg=='Demo.nes';(app/'deleted.fixture').touch()
elif cmd=='rom':
    assert arg=='parser:demo|https://example.test/authorized.zip';(app/'installed.fixture').touch()
elif cmd=='catalog-get':
    assert arg=='catalog-demo|'+'a'*64
elif cmd=='rom-config':
    assert arg=='local';(app/('imported-gba.fixture' if system=='gba' else 'imported.fixture')).touch()
else: raise AssertionError(cmd)
(app/'.store-status').write_text('ANBERHUB-STORE\t1\ncomplete\tSynthetic operation complete\n')
with log.open('a') as f:f.write(cmd+'|'+system+'|'+arg+'\n')
'''
with tempfile.TemporaryDirectory(prefix='anberhub-rom-ui-') as tmp:
    d=Path(tmp);app=d/'anberhub';app.mkdir()
    engine=d/'engine.o';exe=d/'fixture'
    subprocess.run(['objcopy','--redefine-sym','main=anberhub_fixture_entry',cm/'src/main.cpp.o',engine],check=True)
    (d/'driver.cpp').write_text(driver)
    subprocess.run(['c++',d/'driver.cpp',engine,'-o',exe,*libs,'-pthread'],check=True)
    (d/'fixture.py').write_text(mock)
    manager=d/'manage.sh';manager.write_text('#!/bin/sh\nexec python3 '+shlex.quote(str(d/'fixture.py'))+' "$@"\n')
    catalog=app/'catalog.tsv';rows=(root/'docs/catalog.tsv').read_text().splitlines();catalog.write_text('\n'.join(rows[:2])+'\n')
    env={**os.environ,'ROM_FIXTURE_LOG':str(app/'operations.log'),'SDL_VIDEODRIVER':'dummy','SDL_AUDIODRIVER':'dummy'}
    subprocess.run([exe,'--source','ROMs','--catalog',catalog,'--manager',manager,'--windowed'],check=True,timeout=45,env=env)
    assert (app/'deleted.fixture').exists() and (app/'installed.fixture').exists() and (app/'imported.fixture').exists() and (app/'imported-gba.fixture').exists()
    print((app/'operations.log').read_text())
    # Screenshot real UI, static synthetic snapshot. Screenshot flag suppresses network.
    rows=['ANBERHUB-ROMS\t1','system\tnes\tNES\tNestopia / FCEUmm','system\tsnes\tSuper Nintendo\tSnes9x','system\tgba\tGame Boy Advance\tmGBA','system\tpsx\tPlayStation\tPCSX ReARMed','system\tdreamcast\tDreamcast\tFlycast','source\tdemo\tSynthetic authorized files\tnes','scope\tdemo\tnes\t1','path\tnes\t/fixture/anberhub/roms/nes\t1','rom\tnes\tDemo.nes\t123','rom\tnes\tFinal Fantasy VII (USA) (Disc 1).nes\t524288','rom\tnes\t\u0421\u043e\u043d\u0438\u043a - \u0442\u0435\u0441\u0442.nes\t456','available\tdemo\tSynthetic catalog title\t0','available\tdemo\tAnother authorized title\t1']
    (app/'.rom-list.tsv').write_text('\n'.join(rows)+'\n')
    for args,dest in [([],out/'rom-platforms.bmp'),(['--selected-id','nes'],out/'rom-files.bmp')]:
        subprocess.run([root/'build/host/anberhub','--source','ROMs','--catalog',catalog,'--manager',manager,'--screenshot',dest,*args],check=True,timeout=10,env=env)
        assert dest.read_bytes()[:2]==b'BM' and dest.stat().st_size>500_000
    selected=out/'rom-selected-cyrillic.bmp'
    subprocess.run([exe,'--source','ROMs','--catalog',catalog,'--manager',manager,'--screenshot',selected,'--selected-id','nes'],check=True,timeout=10,env={**env,'ROM_SCREENSHOT_SELECT':'3'})
    assert selected.read_bytes()[:2]==b'BM' and selected.stat().st_size>500_000
    selected=out/'rom-source-catalog.bmp'
    subprocess.run([exe,'--source','ROMs','--catalog',catalog,'--manager',manager,'--screenshot',selected,'--selected-id','nes'],check=True,timeout=10,env={**env,'ROM_SCREENSHOT_SELECT':'5'})
    assert selected.read_bytes()[:2]==b'BM' and selected.stat().st_size>500_000
print('SDL ROMs local stub: selected list, delete cancel/confirm, install cancel/confirm, source import, automatic re-list: PASS')
