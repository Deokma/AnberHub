#!/usr/bin/env python3
'''Render the real ARM64 SDL ROM tabs under QEMU with a synthetic local snapshot.'''
import argparse
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser()
parser.add_argument('--out',type=Path,default=ROOT/'build/rom-arm64-preview')
args=parser.parse_args();args.out.mkdir(parents=True,exist_ok=True)
gfx=Path(os.environ.get('ANBERHUB_GRAPHICS_ROOT',Path.home()/'.cache/sonic-arm64-jammy/sysroot'))
lib=gfx/'usr/lib/aarch64-linux-gnu'
guest_lib=':'.join(map(str,[lib,lib/'pulseaudio',gfx/'lib/aarch64-linux-gnu']))
env={**os.environ,'SDL_VIDEODRIVER':'dummy','SDL_AUDIODRIVER':'dummy'}
with tempfile.TemporaryDirectory(prefix='anberhub-arm64-rom-') as name:
    d=Path(name);app=d/'anberhub';app.mkdir();roms=d/'roms';roms.mkdir()
    target=roms/'psx';target.mkdir();(target/'Example fixture.chd').write_bytes(b'synthetic data only')
    shutil.copyfile(ROOT/'docs/catalog.tsv',app/'catalog.tsv')
    env['ANBERHUB_ROMS']=str(roms)
    import tarfile
    manager=d/'manage.sh'
    with tarfile.open(ROOT/'build/local-release-0.2.2/anberhub-0.2.2.tar.gz') as z:
        manager.write_bytes(z.extractfile('manage.sh').read())
    for selected,out in [('all','arm64-rom-platforms.bmp'),('psx','arm64-rom-files.bmp')]:
        subprocess.run(['sh',manager,'store','rom-list',app,d/'no-ports',selected],env=env,check=True,timeout=15)
        command=['qemu-aarch64','-L',str(gfx),'-E','LD_LIBRARY_PATH='+guest_lib,
                 str(ROOT/'build/arm64/anberhub'),'--source','ROMs','--catalog',str(app/'catalog.tsv'),
                 '--manager',str(manager),'--screenshot',str(args.out/out)]
        if selected!='all':command+=['--selected-id',selected]
        subprocess.run(command,env=env,check=True,timeout=40)
        assert (args.out/out).read_bytes()[:2]==b'BM' and (args.out/out).stat().st_size>500000
        print(args.out/out)
print('ARM64 QEMU: ROM platforms and selected folder rendered offline: PASS')
