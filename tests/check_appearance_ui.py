#!/usr/bin/env python3
"""Offline SDL UI navigation and persistence for appearance and layouts."""
import os, shlex, subprocess, tempfile, shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
cm=ROOT/'build/host/CMakeFiles/anberhub.dir'
libs=[v for v in shlex.split((cm/'link.txt').read_text()) if v.endswith(('.a','.so')) or '.so.' in v]
driver=r'''
#include <SDL2/SDL.h>
#include <cstdlib>
extern "C" int anberhub_fixture_entry(int,char**);
int main(int argc,char** argv){
 if(SDL_Init(SDL_INIT_VIDEO|SDL_INIT_EVENTS)!=0)return 9;
 for(const char* k=getenv("KEYS");*k;++k){
 SDL_Event e{};e.type=SDL_CONTROLLERBUTTONDOWN;
 e.cbutton.button=*k=='A'?SDL_CONTROLLER_BUTTON_A:*k=='B'?SDL_CONTROLLER_BUTTON_B:*k=='D'?SDL_CONTROLLER_BUTTON_DPAD_DOWN:*k=='U'?SDL_CONTROLLER_BUTTON_DPAD_UP:*k=='R'?SDL_CONTROLLER_BUTTON_DPAD_RIGHT:*k=='L'?SDL_CONTROLLER_BUTTON_DPAD_LEFT:*k=='P'?SDL_CONTROLLER_BUTTON_LEFTSHOULDER:*k=='N'?SDL_CONTROLLER_BUTTON_RIGHTSHOULDER:SDL_CONTROLLER_BUTTON_START;
 if(SDL_PushEvent(&e)!=1)return 10;}
 return anberhub_fixture_entry(argc,argv);
}
'''
with tempfile.TemporaryDirectory(prefix='anberhub-appearance-') as name:
 d=Path(name);engine=d/'engine.o';exe=d/'fixture'
 subprocess.run(['objcopy','--redefine-sym','main=anberhub_fixture_entry',cm/'src/main.cpp.o',engine],check=True)
 (d/'driver.cpp').write_text(driver)
 subprocess.run(['c++',d/'driver.cpp',engine,'-o',exe,*libs,'-pthread'],check=True)
 out=ROOT/'build/appearance-preview';out.mkdir(parents=True,exist_ok=True)
 catalog=d/'catalog.tsv';shutil.copyfile(ROOT/'docs/catalog.tsv',catalog)
 prefs=d/'.appearance.tsv'
 def render(keys,label,section=None,selected=None):
  bmp=out/(label+'.bmp')
  args=[exe,'--catalog',catalog,'--manager',d/'none','--screenshot',bmp]
  if section:args+=['--source',section]
  if selected:args+=['--selected-id',selected]
  subprocess.run(args,check=True,timeout=15,env={**os.environ,'KEYS':keys,'SDL_VIDEODRIVER':'dummy','SDL_AUDIODRIVER':'dummy'})
  data=bmp.read_bytes();assert data[:2]==b'BM' and len(data)>500000
  return data
 def config(theme,layout,motion=1,large=0,order='0 1 2 3 4 5',shown='1 1 1 1 1 1'):
  prefs.write_text(f'ANBERHUB-APPEARANCE 1\n{theme} {layout} {motion} {large}\n{order}\n{shown}\n')
 aero=render('','home-aero')
 render('DDRAA','appearance-aero')
 render('DDRAARDR','appearance-nxe-grid')
 assert not prefs.exists(), 'preview must not save'
 # Apply via Start, exit settings to home. On relaunch the exact choices persist.
 render('DDRAARDRSB','home-nxe')
 assert prefs.read_text().splitlines()[1]=='1 1 1 0'
 assert render('','home-nxe-relaunch')==render('','home-nxe-relaunch2')
 for theme,name in enumerate(['aero','nxe','midnight','classic']):
  config(theme,0)
  render('','home-'+name)
  render('','list-'+name,'Deokma')
 config(1,1)
 render('','grid-nxe','Deokma')
 assert render('R','grid-nxe-right','Deokma')!=render('','grid-nxe','Deokma')
 assert render('D','grid-nxe-down','Deokma')==render('','grid-nxe-selected','Deokma','deokma:sonicdx')
 assert render('A','grid-confirm','Deokma')!=render('','grid-nxe','Deokma')
 assert render('AB','grid-cancel','Deokma')==render('','grid-nxe','Deokma')
 config(2,2)
 render('','carousel-midnight','Deokma','deokma:sonicdx')
 assert render('L','carousel-left','Deokma','deokma:sonicdx')!=render('','carousel-midnight','Deokma','deokma:sonicdx')
 config(0,0,large=1)
 render('','list-large','Deokma')
 config(0,0)
 render('DDRAADDDDA','tile-editor')
 # Move first tile below the second, and hide it. Settings is always accessible.
 render('DDRAADDDDANASSB','home-custom')
 assert prefs.read_text().splitlines()[2].strip()=='1 0 2 3 4 5 6 7'
 assert prefs.read_text().splitlines()[3].strip()=='0 1 1 1 1 1 1 1'
 # Invalid or corrupt files fall back to defaults; no write is attempted by rendering.
 prefs.write_text('invalid')
 assert render('','invalid-fallback')==aero
 assert prefs.read_text()=='invalid'
 config(0,0,shown='1 1 1 1 1 0')
 assert render('','locked-settings-fallback')==aero
print('Appearance preview, all 4 themes, 3 layouts, persistence, navigation, reorder/hide and corrupt-config fallback: PASS')
