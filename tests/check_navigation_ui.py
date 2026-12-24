#!/usr/bin/env python3
"""Offline production SDL navigation regression."""
import os, shlex, subprocess, tempfile, struct
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
cm=ROOT/'build/host/CMakeFiles/anberhub.dir'
libs=[v for v in shlex.split((cm/'link.txt').read_text()) if v.endswith(('.a','.so')) or '.so.' in v]
driver=r"""
#include <SDL2/SDL.h>
#include <cstdlib>
#include <cstring>
extern "C" int anberhub_fixture_entry(int,char**);
int main(int argc,char** argv){
 if(SDL_Init(SDL_INIT_VIDEO|SDL_INIT_EVENTS)!=0)return 9;
 for(const char* k=getenv("KEYS");*k;++k){
 SDL_Event e{};e.type=SDL_CONTROLLERBUTTONDOWN;
 if(*k=='T'){e.type=SDL_TEXTINPUT;std::strcpy(e.text.text,"Sonic");}
 else e.cbutton.button=*k=='A'?SDL_CONTROLLER_BUTTON_A:*k=='B'?SDL_CONTROLLER_BUTTON_B:*k=='D'?SDL_CONTROLLER_BUTTON_DPAD_DOWN:*k=='U'?SDL_CONTROLLER_BUTTON_DPAD_UP:*k=='R'?SDL_CONTROLLER_BUTTON_DPAD_RIGHT:*k=='L'?SDL_CONTROLLER_BUTTON_DPAD_LEFT:*k=='X'?SDL_CONTROLLER_BUTTON_X:SDL_CONTROLLER_BUTTON_START;
 if(SDL_PushEvent(&e)!=1)return 10;}
 return anberhub_fixture_entry(argc,argv);
}
"""
with tempfile.TemporaryDirectory(prefix='anberhub-nav-') as name:
 d=Path(name);engine=d/'engine.o';exe=d/'fixture'
 subprocess.run(['objcopy','--redefine-sym','main=anberhub_fixture_entry',cm/'src/main.cpp.o',engine],check=True)
 (d/'driver.cpp').write_text(driver)
 subprocess.run(['c++',d/'driver.cpp',engine,'-o',exe,*libs,'-pthread'],check=True)
 out=ROOT/'build/navigation-preview';out.mkdir(parents=True,exist_ok=True)
 def render(keys,label,section=None):
  bmp=out/(label+'.bmp')
  args=[exe,'--catalog',ROOT/'docs/catalog.tsv','--manager',d/'none','--screenshot',bmp]
  if section:args+=['--source',section]
  subprocess.run(args,check=True,timeout=10,env={**os.environ,'KEYS':keys,'SDL_VIDEODRIVER':'dummy','SDL_AUDIODRIVER':'dummy'})
  data=bmp.read_bytes();assert data[:2]==b'BM' and len(data)>500000
  return data
 def rgb(buf,x,y):
  offset=struct.unpack_from('<I',buf,10)[0]
  width,height=struct.unpack_from('<ii',buf,18)
  bpp=struct.unpack_from('<H',buf,28)[0]
  assert (width,abs(height),bpp)==(640,480,32)
  i=offset+((height-1-y) if height>0 else y)*width*4+x*4
  b,g,r=buf[i:i+3]
  return r,g,b
 def edge(buf,x,y):
  return rgb(buf,x,y)[0]>120
 home=render('','home')
 # Eight tiles must share identical outside edges, column widths and gutters.
 for y in (120,200,280,360):
  assert all(edge(home,x,y) for x in (16,313,326,623))
  assert not any(edge(home,x,y) for x in (15,314,325,624))
 assert all(edge(home,x,40) and edge(home,x,454) for x in (16,623))
 assert render('A','all')==render('','all-explicit','Library')
 assert render('AB','back-home')==home
 pm=render('RA','portmaster')
 assert pm==render('','portmaster-explicit','PortMaster')
 assert all(edge(pm,x,180) for x in (16,335,348,623))
 assert all(not edge(pm,x,180) for x in (15,336,347,624))
 assert render('DAA','oldbits')==render('','oldbits-explicit','OldBits')
 assert render('DADA','oldbits-early')==render('','oldbits-early-explicit','OldBitsEarly')
 assert render('DADDA','oldbits-upcoming')==render('','oldbits-upcoming-explicit','OldBitsUpcoming')
 assert render('DRA','deokma')==render('','deokma-explicit','Deokma')
 assert render('DDRA','settings')!=home
 assert render('AX','options')!=render('A','all2')
 assert render('AXA','search-keyboard')!=render('AX','options2')
 assert render('AXATS','search-results')!=render('A','all3')
 assert render('AXAB','search-back')==render('AX','options3')
print('Home, categories, settings, search and back: PASS')
