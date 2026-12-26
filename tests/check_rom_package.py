#!/usr/bin/env python3
'''Offline check of the actual three-file update archive and embedded ROM CLI.'''
import argparse
import sys
import json
import os
import subprocess
import tarfile
import tempfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from package import VERSION
parser=argparse.ArgumentParser()
parser.add_argument('--archive',type=Path,default=ROOT/f'build/test-{VERSION}/anberhub-{VERSION}.tar.gz')
args=parser.parse_args()

with tempfile.TemporaryDirectory(prefix='anberhub-rom-package-') as name:
    d=Path(name);app=d/'anberhub';app.mkdir();roms=d/'roms';roms.mkdir()
    target=roms/'nes';target.mkdir();rom=target/'fixture.nes';rom.write_bytes(b'local synthetic fixture')
    saves=d/'saves';saves.mkdir();save=saves/'fixture.sav';save.write_bytes(b'keep')
    manager=d/'manage.sh'
    with tarfile.open(args.archive) as archive:
        assert sorted(archive.getnames())==['anberhub','catalog.tsv','manage.sh']
        manager.write_bytes(archive.extractfile('manage.sh').read())
    subprocess.run(['sh','-n',manager],check=True)
    env={**os.environ,'ANBERHUB_ROMS':str(roms)}
    def invoke(action,system,*extra):
        subprocess.run(['sh',manager,'store',action,app,d/'absent-ports',system,*extra],
                       check=True,timeout=15,env=env)
    invoke('rom-list','all')
    lines=(app/'.rom-list.tsv').read_text().splitlines()
    assert lines[0]=='ANBERHUB-ROMS\t1'
    assert len([line for line in lines if line.startswith('system\t')])==22
    (app/'sources.import.json').write_text(json.dumps({'sources':[{
        'id':'demo','name':'Synthetic local example','base_url':'https://example.test',
        'license_note':'Offline fixture only','system':'nes'}]}))
    invoke('rom-config','nes','local')
    invoke('rom-list','nes')
    listing=(app/'.rom-list.tsv').read_text()
    assert 'source\tdemo\tSynthetic local example\tnes' in listing
    assert f'path\tnes\t{target}\t0' in listing
    assert 'rom\tnes\tfixture.nes\t23' in listing
    assert 'https://' not in listing
    assert rom.read_bytes()==b'local synthetic fixture'
    invoke('rom-delete','nes','fixture.nes')
    assert not rom.exists() and save.read_bytes()==b'keep'
print('Embedded ROM CLI, platform registry, import, listing, exact deletion and unchanged update archive: PASS')
