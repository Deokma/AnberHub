#!/usr/bin/env python3
"""Offline Linux tests of the exact native request/status protocol with a temporary SD folder."""
from pathlib import Path
import os, subprocess, tempfile
ROOT=Path(__file__).resolve().parents[1]
DRIVER=r'''
#include "link_request.hpp"
#include <iostream>
using namespace handheld_link;
int main(int argc,char** argv){
    if(argc!=4)return 2;
    fs::path d=argv[1];string operation=argv[2],arg=argv[3];
    if(operation=="new"||operation=="read"){
        auto r=operation=="new"?create(d,arg):request(d);
        if(!r)return 3;
        std::cout<<r->nonce<<"\t"<<r->id;return 0;
    }
    auto s=status(d,Request{arg,"pm:fallout2.zip"});
    if(!s)return 3;
    std::cout<<s->state<<"\t"<<s->done<<"\t"<<s->total;return 0;
}
'''
def check():
    with tempfile.TemporaryDirectory(prefix='anberhub-link-native-') as tmp:
        base=Path(tmp);d=base/'SD card'/'anberhub';d.mkdir(parents=True)
        exe=base/'driver'
        subprocess.run(['c++','-std=c++17','-Wall','-Wextra','-Werror','-I',str(ROOT/'src'),'-x','c++','-','-o',str(exe)],input=DRIVER,text=True,check=True)
        def run(op,arg='',valid=True):
            r=subprocess.run([exe,d,op,arg],capture_output=True,text=True,timeout=3)
            assert r.returncode==(0 if valid else 3),(op,r.returncode,r.stderr)
            return r.stdout
        valid_ids=['pm:fallout1.zip','pm:fallout2.zip','pm:sonic.mania.zip','pm:devilutionx.zip','pm:stardewvalleymainline.zip','pm:duke.nukem.3d.zip','pm:riddledcorpses.zip']
        f=d/'link-request.tsv';sf=d/'link-status.tsv';prev=''
        for cid in valid_ids:
            nonce,c=run('new',cid).split('\t')
            assert c==cid and len(nonce)==32 and all(ch in '0123456789abcdef' for ch in nonce)
            assert nonce!=prev and f.read_bytes()==f'ANBERHUB-LINK\t1\n{nonce}\t{cid}\n'.encode()
            assert run('read')==f'{nonce}\t{cid}'
            prev=nonce
        orig=f.read_bytes();run('new','pm:../oops.zip',False);assert f.read_bytes()==orig
        assert list(d.iterdir())==[f]
        def st(data):
            sf.write_bytes(data.encode())
        def status(state,done,total,n=nonce):
            st(f'ANBERHUB-LINK-STATUS\t1\n{n}\t{state}\t{done}\t{total}\n')
        for state,done,total in [('awaiting',0,0),('working',256,1024),('complete',1024,1024),('cancelled',0,1),('error',100,512)]:
            status(state,done,total);assert run('status',nonce)==f'{state}\t{done}\t{total}'
        for state,done,total in [('other',0,0),('working',10,3),('complete',0,4),('working','-1',4),('working','01a',4),('working',0,2**64),('working',0,2**63),('working',0,'')]:
            status(state,done,total);run('status',nonce,False)
        status('complete',1,1,'f'*32 if nonce!='f'*32 else '0'*32);run('status',nonce,False)
        for text in ['x'*513,'',f'ANBERHUB-LINK-STATUS\t1\n{nonce}\tawaiting\t0\t0\nmore\n',f'ANBERHUB-LINK-STATUS\t1\n{nonce}\tawaiting\t0\t0']:
            st(text);run('status',nonce,False)
        sf.unlink();guard=base/'keep';guard.write_text('private')
        sf.symlink_to(guard);run('status',nonce,False);sf.unlink()
        os.mkfifo(sf);run('status',nonce,False);sf.unlink()
        f.unlink();f.symlink_to(guard);run('read','',False);run('new',valid_ids[0],False)
        assert guard.read_text()=='private' and f.is_symlink()
        f.unlink();f.write_text('unrelated');run('new',valid_ids[0],False);assert f.read_text()=='unrelated'
    print('Native Link mailbox: 7 recipes, exact format, replacement, stale/invalid status, special files: OK')

def check_ui(previews=None):
    """Drive the real SDL program using in-process SDL_PushEvent; no virtual device needed.
    Uses the existing CMake host build; private test executable lives only in a temp dir.
    The screenshot flag disables all network/artwork refresh jobs in the production UI.
    """
    import re, shlex
    rows=(ROOT/'docs/catalog.tsv').read_text(encoding='utf-8').splitlines()
    ids=['pm:fallout2.zip','pm:fallout1.zip','pm:sonic.mania.zip','pm:devilutionx.zip']
    # Use the host target's real library paths instead of assuming a fixed rescue distro.
    cm=ROOT/'build/host/CMakeFiles/anberhub.dir'
    libs=[v for v in shlex.split((cm/'link.txt').read_text()) if v.endswith(('.a','.so')) or '.so.' in v]
    ui_driver=r'''
#include <SDL2/SDL.h>
#include <cstdlib>
#include <cstring>
#include <string>
extern "C" int anberhub_fixture_entry(int,char**);
int main(int argc,char** argv){
    if(SDL_Init(SDL_INIT_VIDEO|SDL_INIT_EVENTS)!=0)return 9;
    for(const char* k=getenv("FIXTURE_KEYS");*k;++k){SDL_Event ev{};ev.type=SDL_CONTROLLERBUTTONDOWN;
       if(*k=='Z'||*k=='Q'){
           std::string value=*k=='Z'?"example.test/"+std::string(600,'x'):"example.test/path?query=1#fragment";
           for(size_t p=0;p<value.size();p+=30){ev.type=SDL_TEXTINPUT;std::strcpy(ev.text.text,value.substr(p,30).c_str());if(SDL_PushEvent(&ev)!=1)return 10;}
           continue;
       }
       if(*k=='T'||*k=='P'||*k=='G'){ev.type=SDL_TEXTINPUT;std::strcpy(ev.text.text,*k=='T'?"example.test/owned.zip":*k=='P'?"demo":"example.test/game");if(SDL_PushEvent(&ev)!=1)return 10;continue;}
       ev.cbutton.button=*k=='Y'?SDL_CONTROLLER_BUTTON_Y:*k=='A'?SDL_CONTROLLER_BUTTON_A:*k=='R'?SDL_CONTROLLER_BUTTON_DPAD_RIGHT:*k=='L'?SDL_CONTROLLER_BUTTON_DPAD_LEFT:*k=='S'?SDL_CONTROLLER_BUTTON_START:*k=='D'?SDL_CONTROLLER_BUTTON_DPAD_DOWN:SDL_CONTROLLER_BUTTON_B;
       if(SDL_PushEvent(&ev)!=1)return 10;}
    return anberhub_fixture_entry(argc,argv);
}
'''
    with tempfile.TemporaryDirectory(prefix='anberhub-sdl-mailbox-') as name:
        d=Path(name);engine=d/'engine.o';exe=d/'fixture'
        subprocess.run(['objcopy','--redefine-sym','main=anberhub_fixture_entry',cm/'src/main.cpp.o',engine],check=True)
        (d/'driver.cpp').write_text(ui_driver)
        subprocess.run(['c++',d/'driver.cpp',engine,'-o',exe,*libs,'-pthread'],check=True)
        catalog=d/'catalog.tsv'
        catalog.write_text('\n'.join([rows[0],*[next(r for r in rows if r.startswith(cid+'\t')) for cid in ids]])+'\n')
        def render(keys,out):
            subprocess.run([exe,'--source','PortMaster','--catalog',catalog,'--autoinstall',str(d),'--manager',str(d/'no-manager'),'--screenshot',out],
                check=True,timeout=10,env={**os.environ,'FIXTURE_KEYS':keys,'SDL_VIDEODRIVER':'dummy','SDL_AUDIODRIVER':'dummy'})
            assert out.read_bytes()[:2]==b'BM' and out.stat().st_size>500_000
        def read_nonce():
            text=(d/'link-request.tsv').read_text()
            return re.fullmatch(r'ANBERHUB-LINK\t1\n([a-f0-9]{32})\tpm:fallout2.zip\n',text)[1]
        images=previews or d;images.mkdir(exist_ok=True,parents=True)
        render('Y',images/'store-handheld-select.bmp')
        render('YLAA',images/'custom-source-keyboard.bmp')
        render('YLAATS',images/'custom-source-saved.bmp')
        assert (d/'custom-sources.tsv').read_text()=='ANBERHUB-SOURCES\t1\npm:fallout2.zip\thttps://example.test/owned.zip\n'
        render('YLA',images/'custom-source-list.bmp')
        render('YLADDA',images/'parser-id-entry.bmp')
        render('YLADDAPSGS',images/'parser-source-saved.bmp')
        assert 'parser:demo|https://example.test/game' in (d/'custom-parsers.tsv').read_text()
        assert (d/'custom-sources.tsv').read_text()=='ANBERHUB-SOURCES\t1\npm:fallout2.zip\thttps://example.test/owned.zip\n'
        render('YLADDDDA',images/'parser-import-json.bmp')
        render('YRRA',images/'link-handheld-confirm.bmp')
        render('YRRAB',d/'discard.bmp');assert not (d/'link-request.tsv').exists()
        render('YRRAA',d/'accept.bmp');nonce=read_nonce()
        (d/'link-status.tsv').write_text(f'ANBERHUB-LINK-STATUS\t1\n{nonce}\tworking\t420\t1000\n')
        render('',images/'link-handheld-progress.bmp')
        # Interrupted PC while status still says working: no new request until user confirms.
        render('YRRA',images/'link-handheld-replace.bmp');assert read_nonce()==nonce
        render('YRRAB',d/'discard.bmp');assert read_nonce()==nonce
        render('YRRAA',d/'retry.bmp');assert read_nonce()!=nonce
        # Input accepts all visible characters, but forbidden query/fragment URLs
        # are not saved. Long URLs are capped at 512, with actual SDL rendering.
        previous=(d/'custom-sources.tsv').read_bytes()
        render('YLADDAQS',images/'url-rejected.bmp')
        assert (d/'custom-sources.tsv').read_bytes()==previous
        render('YLADDAZ',images/'url-512-editor.bmp')
        render('YLADDAZS',images/'url-512-saved.bmp')
        accepted=(d/'custom-sources.tsv').read_text().splitlines()[-1].split('\t')[-1]
        assert len(accepted)==512 and accepted.startswith('https://example.test/') and accepted.endswith('x')

    print('SDL: Y prompt, B cancel, A request, progress, explicit retry of stuck transfer: OK')

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ui',action='store_true',help='also run SDL using a current CMake build/host')
    parser.add_argument('--previews',type=Path,help='save optional BMP previews from --ui')
    args=parser.parse_args();check()
    if args.ui:check_ui(args.previews)
