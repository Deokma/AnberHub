#!/usr/bin/env python3
"""Offline SDL confirmation and ROM list regression."""
from pathlib import Path
import os, shlex, subprocess, tempfile, sys, json, shutil, struct, zlib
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
    if(std::getenv("ROM_SCREENSHOT_SELECT")||std::getenv("ROM_SCREENSHOT_ACTIONS")){
        if(const char* actions=std::getenv("ROM_SCREENSHOT_ACTIONS"))for(const char* c=actions;*c;++c){SDL_Event ev{};ev.type=SDL_CONTROLLERBUTTONDOWN;ev.cbutton.button=*c=='A'?SDL_CONTROLLER_BUTTON_A:*c=='X'?SDL_CONTROLLER_BUTTON_X:*c=='R'?SDL_CONTROLLER_BUTTON_RIGHTSHOULDER:*c=='L'?SDL_CONTROLLER_BUTTON_LEFTSHOULDER:*c=='V'?SDL_CONTROLLER_BUTTON_BACK:SDL_CONTROLLER_BUTTON_DPAD_DOWN;SDL_PushEvent(&ev);}
        for(int i=0;i<(std::getenv("ROM_SCREENSHOT_SELECT")?std::atoi(std::getenv("ROM_SCREENSHOT_SELECT")):0);i++){SDL_Event ev{};ev.type=SDL_CONTROLLERBUTTONDOWN;ev.cbutton.button=SDL_CONTROLLER_BUTTON_DPAD_DOWN;SDL_PushEvent(&ev);}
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
        const int A=SDL_CONTROLLER_BUTTON_A,B=SDL_CONTROLLER_BUTTON_B,Y=SDL_CONTROLLER_BUTTON_Y,D=SDL_CONTROLLER_BUTTON_DPAD_DOWN,U=SDL_CONTROLLER_BUTTON_DPAD_UP,S=SDL_CONTROLLER_BUTTON_START,X=SDL_CONTROLLER_BUTTON_X,R=SDL_CONTROLLER_BUTTON_RIGHTSHOULDER,L=SDL_CONTROLLER_BUTTON_LEFTSHOULDER,RIGHT=SDL_CONTROLLER_BUTTON_DPAD_RIGHT,V=SDL_CONTROLLER_BUTTON_BACK;
        if(std::getenv("ROM_TEST_LAUNCH")){
            if(count("rom-launch|nes|Different.nes")){
                ok=wait("rom-list|nes|",2);
                quit();
            }else{
                ok=wait("rom-list|all|",1)&&key(A)&&wait("rom-list|nes|",1)&&key(A)&&key(A);
                if(!ok)quit();
            }
            return;
        }
        ok=wait("rom-list|all|",1)&&key(A)&&wait("rom-list|nes|",1)&&key(S)&&wait("rom-list|nes|",2)&&key(V);
        // Installed tab contains only local files; the first matching result opens info.
        ok=ok&&key(X)&&text("Demo")&&key(S);pause(100);
        ok=ok&&key(A)&&key(B)&&key(Y)&&key(B);pause(150);
        ok=ok&&count("rom-delete|nes|Demo.nes")==0&&key(Y)&&key(A)
             &&wait("rom-delete|nes|Demo.nes",1)&&wait("rom-list|nes|",3);
        // Right switches directly to Browse, no mixed source actions in Installed.
        ok=ok&&key(R)&&key(A)&&text("example.test/authorized.zip")&&key(S)&&key(B);pause(150);
        ok=ok&&count("rom|nes|parser:demo|https://example.test/authorized.zip")==0&&key(S)&&key(A)
             &&wait("rom|nes|parser:demo|https://example.test/authorized.zip",1)&&wait("rom-list|nes|",4);
        // Browse the second provider and load a second page of its metadata.
        ok=ok&&key(R)&&key(D)&&key(A)&&wait("catalog|nes|catalog-demo",1)
             &&key(S)&&wait("catalog-refresh|nes|catalog-demo",1);
        ok=ok&&key(D)&&key(A)&&wait("catalog-load-more|nes|catalog-demo",1)&&key(U);
        ok=ok&&key(A)&&key(B);pause(100);
        ok=ok&&count("catalog-get|nes|catalog-demo|"+std::string(64,'a'))==0
             &&key(A)&&key(A)&&wait("catalog-get|nes|catalog-demo|"+std::string(64,'a'),1)&&wait("rom-list|nes|",5);
        // Back returns to Browse; Right goes to Sources, separate from game results.
        ok=ok&&key(B)&&wait("rom-list|nes|",6)&&key(R)&&key(A)&&key(S)&&wait("rom-config|nes|local",1)&&wait("rom-list|nes|",7);
        // The platform grid and empty screens are navigable without a source.
        ok=ok&&key(B)&&wait("rom-list|all|",2)&&key(RIGHT)&&key(A)&&wait("rom-list|gba|",1);
        ok=ok&&key(A)&&key(A)&&key(A)&&key(B);pause(100);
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
if cmd in ('rom-list','rom-list-refresh','catalog','catalog-refresh','catalog-load-more'):
    if cmd=='catalog-load-more':(app/'more.fixture').touch()
    if cmd=='catalog-refresh' and (app/'more.fixture').exists():(app/'more.fixture').unlink()
    rows=['ANBERHUB-ROMS\t1','system\tnes\tNES\tNestopia / FCEUmm','system\tgba\tGame Boy Advance\tmGBA','source\tdemo\tSynthetic authorized files\tnes','scope\tdemo\tnes\t0','source\tcatalog-demo\tSynthetic open games\tnes','scope\tcatalog-demo\tnes\t1']
    if system=='nes':
        rows.append('path\tnes\t'+str(app/'roms/nes')+'\t1')
        if not (app/'deleted.fixture').exists():rows.extend(['rom\tnes\tDifferent.nes\t222','rom\tnes\tDemo.nes\t123'])
        elif (app/'installed.fixture').exists():rows.append('rom\tnes\tAuthorized.nes\t456')
        rows.append('available\tcatalog-demo\tSynthetic catalog title\t0\t'+'a'*64)
        if (app/'more.fixture').exists():
            rows.extend(['catalog-state\tcatalog-demo\t4\t0','available\tcatalog-demo\tSecond synthetic title\t1'])
        else:rows.append('catalog-state\tcatalog-demo\t3\t1')
    elif system=='gba':rows.append('path\tgba\t'+str(app/'roms/gba')+'\t1')
    (app/'.rom-list.tsv').write_text('\n'.join(rows)+'\n')
elif cmd=='rom-launch':
    assert arg=='Different.nes'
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
    (app/'deleted.fixture').unlink()
    launchlog=app/'launch.log'
    subprocess.run([exe,'--source','ROMs','--catalog',catalog,'--manager',manager,'--windowed'],
                   env={**env,'ROM_FIXTURE_LOG':str(launchlog),'ROM_TEST_LAUNCH':'1'},check=True,timeout=25)
    assert launchlog.read_text().splitlines()==[
        'rom-list|all|','rom-list|nes|','rom-launch|nes|Different.nes','rom-list|nes|']
    # Screenshot real UI, static synthetic snapshot. Screenshot flag suppresses network.
    registry=json.loads((root/'device/systems.json').read_text(encoding='utf-8'))['systems']
    rows=['ANBERHUB-ROMS\t1']+['system\t'+item['id']+'\t'+item['name']+'\t'+item.get('emulator_hint','') for item in registry]
    rows+=['source\tdemo\tExample catalog\tnes','scope\tdemo\tnes\t1','path\tnes\t/fixture/anberhub/roms/nes\t1','rom\tnes\tPixel Adventure.nes\t123','rom\tnes\tA long homebrew game title - Chapter One.nes\t524288','rom\tnes\tSpace Demo.nes\t456','available\tdemo\tSynthetic catalog title\t0','available\tdemo\tAnother authorized title\t1','catalog-state\tdemo\t3\t1']
    assets=app/'rom-artwork'/'nes';assets.mkdir(parents=True)
    names=['Pixel Adventure','A long homebrew game title - Chapter One','Space Demo','Synthetic catalog title','Another authorized title']
    real=os.getenv('ROM_ART_FIXTURE_DIR')
    if real:
        titles=['Super Mario Bros. (World)','Super Mario Bros. 3 (USA)','Metroid (USA)']
        for i,title in enumerate(titles):
            file=Path(real)/(title+'.png')
            assert file.is_file()
            shutil.copyfile(file,assets/file.name)
            rows=[row.replace(names[i]+'.nes',title+'.nes') for row in rows]
        rows=[row.replace('Synthetic catalog title',titles[0]).replace('Another authorized title',titles[1]) for row in rows]
    else:
        def png(path,index):
            w,h=100,150
            def chunk(kind,data):
                return struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data)&0xffffffff)
            raw=b''.join(b'\0'+bytes(v for x in range(w) for v in ((x*2+index*47)%255,(y*2+index*71)%255,100+index*25)) for y in range(h))
            path.write_bytes(b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(raw))+chunk(b'IEND',b''))
        for i,title in enumerate(names):png(assets/(title+'.png'),i)
    (app/'.rom-list.tsv').write_text('\n'.join(rows)+'\n')
    for args,dest in [([],out/'rom-platforms.bmp'),(['--selected-id','nes'],out/'rom-files.bmp')]:
        subprocess.run([root/'build/host/anberhub','--source','ROMs','--catalog',catalog,'--manager',manager,'--screenshot',dest,'--screenshot-delay','1000',*args],check=True,timeout=10,env=env)
        assert dest.read_bytes()[:2]==b'BM' and dest.stat().st_size>500_000
    for i,actions in enumerate(['R','RR','RRR'],start=2):
        dest=out/f'rom-platforms-page{i}.bmp'
        subprocess.run([exe,'--source','ROMs','--catalog',catalog,'--manager',manager,'--screenshot',dest],check=True,timeout=10,env={**env,'ROM_SCREENSHOT_ACTIONS':actions})
        assert dest.read_bytes()[:2]==b'BM' and dest.stat().st_size>500_000
    selected=out/'rom-selected-cyrillic.bmp'
    subprocess.run([exe,'--source','ROMs','--catalog',catalog,'--manager',manager,'--screenshot',selected,'--screenshot-delay','1000','--selected-id','nes'],check=True,timeout=10,env={**env,'ROM_SCREENSHOT_SELECT':'3'})
    assert selected.read_bytes()[:2]==b'BM' and selected.stat().st_size>500_000
    for actions,name in [('R','rom-browse.bmp'),('RR','rom-sources.bmp'),('RA','rom-catalog.bmp'),('X','rom-search.bmp'),('V','rom-cover-list.bmp'),('A','rom-info.bmp'),('XLA','rom-search-ru.bmp'),('RRDA','rom-to-browse.bmp')]:
        selected=out/name
        subprocess.run([exe,'--source','ROMs','--catalog',catalog,'--manager',manager,'--screenshot',selected,'--screenshot-delay','1000','--selected-id','nes'],check=True,timeout=10,env={**env,'ROM_SCREENSHOT_ACTIONS':actions})
        assert selected.read_bytes()[:2]==b'BM' and selected.stat().st_size>500_000
    assert (out/'rom-to-browse.bmp').read_bytes()==(out/'rom-browse.bmp').read_bytes()
    assert (out/'rom-search-ru.bmp').read_bytes()!=(out/'rom-search.bmp').read_bytes()
print('SDL ROMs local stub: selected list, delete cancel/confirm, install cancel/confirm, source import, automatic re-list: PASS')
