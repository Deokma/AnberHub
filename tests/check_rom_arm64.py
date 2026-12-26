#!/usr/bin/env python3
'''Render the real ARM64 SDL ROM tabs under QEMU with a synthetic local snapshot.'''
import argparse
import json
import os
import zipfile
import struct
import tarfile
import sys
import subprocess
import tempfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from package import VERSION
parser=argparse.ArgumentParser()
parser.add_argument('--out',type=Path,default=ROOT/'build/rom-arm64-preview')
parser.add_argument('--archive',type=Path,default=ROOT/f'build/test-{VERSION}/anberhub-{VERSION}.tar.gz')
args=parser.parse_args();args.out.mkdir(parents=True,exist_ok=True)
gfx=Path(os.environ.get('ANBERHUB_GRAPHICS_ROOT',Path.home()/'.cache/sonic-arm64-jammy/sysroot'))
lib=gfx/'usr/lib/aarch64-linux-gnu'
guest_lib=':'.join(map(str,[lib,lib/'pulseaudio',gfx/'lib/aarch64-linux-gnu']))
env={**os.environ,'SDL_VIDEODRIVER':'dummy','SDL_AUDIODRIVER':'dummy'}
with tempfile.TemporaryDirectory(prefix='anberhub-arm64-rom-') as name:
    d=Path(name);app=d/'anberhub';app.mkdir();roms=d/'roms';roms.mkdir()
    target=roms/'psx';target.mkdir();(target/'Sample homebrew game (USA) (Disc 1).chd').write_bytes(b'synthetic data only')
    env['ANBERHUB_ROMS']=str(roms)
    manager=d/'manage.sh'
    binary=d/'anberhub-arm64'
    with tarfile.open(args.archive) as z:
        for path,member in ((manager,'manage.sh'),(binary,'anberhub'),(app/'catalog.tsv','catalog.tsv')):
            path.write_bytes(z.extractfile(member).read())
    binary.chmod(0o755)
    assert binary.read_bytes()==(ROOT/'build/arm64/anberhub').read_bytes()
    zip_path=args.archive.parent/'AnberHub-muOS-preview.zip'
    with zipfile.ZipFile(zip_path) as bundle:
        assert bundle.testzip() is None
        version=bundle.read('anberhub/current').decode().strip()
        assert version==VERSION
        prefix=f'anberhub/versions/{version}/'
        for path,member in ((manager,'manage.sh'),(binary,'anberhub'),(app/'catalog.tsv','catalog.tsv')):
            assert bundle.read(prefix+member)==path.read_bytes()
        for member in ('AnberHub.sh','anberhub/update.sh',prefix+'manage.sh',prefix+'anberhub'):
            assert (bundle.getinfo(member).external_attr>>16)&0o111
        assert bundle.read(prefix+'.anberhub-owned')==bundle.read('anberhub/current')
        assert len(bundle.namelist())==8
    (app/'current').write_text(version+'\n')
    base=['qemu-aarch64','-cpu','cortex-a53','-L',str(gfx),'-E','LD_LIBRARY_PATH='+guest_lib,
          str(binary),'--catalog',str(app/'catalog.tsv'),'--manager',str(manager)]
    subprocess.run(base+['--check-catalog'],env=env,check=True,timeout=40)
    def render(label,*extra):
        output=args.out/f'arm64-{label}.bmp'
        subprocess.run(base+['--screenshot',str(output),*extra],env=env,check=True,timeout=40)
        data=output.read_bytes()
        assert data[:2]==b'BM' and struct.unpack_from('<ii',data,18)==(640,480) and len(data)>500000
        print(output)
    render('home')
    render('setup','--setup')
    render('library','--library')
    render('downloads','--downloads')
    for section in ('PortMaster','OldBits','OldBitsEarly','OldBitsUpcoming','Deokma'):
        render(section.lower(),'--source',section)
    render('game-card','--source','Deokma','--card')
    for selected in ('all','psx'):
        subprocess.run(['sh',manager,'store','rom-list',app,d/'no-ports',selected],env=env,check=True,timeout=15)
        render('rom-platforms' if selected=='all' else 'rom-files','--source','ROMs','--selected-id',selected)
    # Confirm the other visible action after importing an authorized local fixture.
    (app/'sources.import.json').write_text(json.dumps({'sources':[{
        'id':'demo','name':'Synthetic authorized source','base_url':'https://example.test',
        'license_note':'Offline fixture only','system':'psx'}]}))
    subprocess.run(['sh',manager,'store','rom-config',app,d/'no-ports','psx','local'],env=env,check=True,timeout=15)
    subprocess.run(['sh',manager,'store','rom-list',app,d/'no-ports','psx'],env=env,check=True,timeout=15)
    render('rom-with-source','--source','ROMs','--selected-id','psx')
print('ARM64 Cortex-A53 QEMU: ZIP and update match, 13 offline SDL screens at 640x480 PASS')
