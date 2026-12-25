#!/usr/bin/env python3
"""Developer tool: fetch explicitly licensed Commons hardware photographs.
Normal builds use the checked-in generated header and do not request the network."""
import argparse, html, io, json, re, time, urllib.parse, urllib.request
from pathlib import Path
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
ASSETS=ROOT/'assets'/'rom-platform-photos'
SOURCES={
    'nes':'NES-Console-Set.png','snes':'SNES-Mod1-Console-Set.png',
    'gb':'Game-Boy-Original.png','gbc':'Game-Boy-Color-Purple.png',
    'gba':'Nintendo-Game-Boy-Advance-Purple-FL.png','megadrive':'Sega-Genesis-Mod1-Set.png',
    'segacd':'Sega-CD-Model2-Set.png','sega32x':'Sega-Genesis-Model2-32X.png',
    'psx':'PSX-Console-wController.png','nds':'Nintendo-DS-Lite-Black-Open.png',
    'psp':'Sony-PSP-1000-Body.png','n64':'N64-Console-Set.png',
    'dreamcast':'Dreamcast-Console-Set.png','pcengine':'PC-Engine-Console-Set.png',
    'ngpc':'Neo-Geo-Pocket-Color-Blue-Left.png','wonderswan':'WonderSwan-Black-Left.png',
    'vb':'Virtual-Boy-Set.png'
}
REVISIONS={'nes':'2010-09-08T00:00:00Z'}
UA='AnberHub/0.2 (hardware artwork catalog development; https://github.com/Deokma/AnberHub)'
LICENSES={'Public domain','CC0','CC BY-SA 3.0','CC BY-SA 4.0','CC BY 3.0','CC BY 4.0'}
def get(url,limit):
    with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':UA}),timeout=25) as f:
        if urllib.parse.urlsplit(f.geturl()).hostname not in {'commons.wikimedia.org','thumb.wikimedia.org','upload.wikimedia.org'}:
            raise ValueError('Unexpected source host')
        data=f.read(limit+1)
    if len(data)>limit:raise ValueError('Response too large')
    return data

def fetch():
    query={'action':'query','format':'json','formatversion':'2','prop':'imageinfo',
           'iiprop':'url|extmetadata|size|timestamp','iiurlwidth':'330','titles':'|'.join('File:'+n for n in SOURCES.values())}
    pages=json.loads(get('https://commons.wikimedia.org/w/api.php?'+urllib.parse.urlencode(query),4*1024*1024))['query']['pages']
    by_title={p['title'].removeprefix('File:'):p['imageinfo'][0] for p in pages if p.get('imageinfo')}
    for id,stamp in REVISIONS.items():
        revision_query=dict(query,titles='File:'+SOURCES[id],iistart=stamp,iilimit=1)
        revision=json.loads(get('https://commons.wikimedia.org/w/api.php?'+urllib.parse.urlencode(revision_query),4*1024*1024))['query']['pages'][0]['imageinfo'][0]
        by_title[SOURCES[id]]=revision
    ASSETS.mkdir(parents=True,exist_ok=True)
    prior=json.loads((ASSETS/'credits.json').read_text(encoding='utf-8')) if (ASSETS/'credits.json').is_file() else {}
    records={}
    for id,title in SOURCES.items():
        info=by_title[title];meta=info['extmetadata']
        license=meta['LicenseShortName']['value']
        if license not in LICENSES:raise ValueError(f'{id}: unsupported license {license}')
        artist=html.unescape(re.sub('<[^>]+>','',meta['Artist']['value'])).strip()
        page='https://commons.wikimedia.org/wiki/File:'+urllib.parse.quote(title)
        url=info['thumburl'].split('?',1)[0]
        if urllib.parse.urlsplit(url).hostname not in {'thumb.wikimedia.org','upload.wikimedia.org'}:
            raise ValueError('Untrusted thumbnail URL')
        target=ASSETS/(id+'.webp')
        if not target.is_file() or (id in REVISIONS and prior.get(id,{}).get('revision')!=info.get('timestamp')):
            time.sleep(.35)
            downloaded=get(url,2*1024*1024)
            with Image.open(io.BytesIO(downloaded)) as source:
                im=source.convert('RGBA')
                if max(im.size)>1024:raise ValueError('Unexpected thumbnail dimensions')
                bbox=im.getchannel('A').getbbox()
                if bbox:im=im.crop(bbox)
                im.thumbnail((300,216),Image.Resampling.LANCZOS)
                im.save(target,'WEBP',quality=84,method=6)
        with Image.open(target) as im: width,height=im.size
        if id in REVISIONS:page+='#filehistory'
        records[id]={'file':title,'source':page,'artist':artist,'license':license,
                     'license_url':meta.get('LicenseUrl',{}).get('value',''),
                     'width':width,'height':height,'bytes':target.stat().st_size}
        if id in REVISIONS:records[id]['revision']=info['timestamp']
        print(id,license,artist,target.stat().st_size,flush=True)
    (ASSETS/'credits.json').write_text(json.dumps(records,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')

def embed():
    records=json.loads((ASSETS/'credits.json').read_text(encoding='utf-8'))
    lines=['#pragma once','#include <cstddef>','#include <string_view>',
           '// Generated from assets/rom-platform-photos. See credits.json and THIRD_PARTY_NOTICES.txt.',
           'namespace rom_device_photos {',
           'struct Photo {std::string_view id;const unsigned char* bytes;std::size_t size;};']
    for id in SOURCES:
        record=records[id];data=(ASSETS/(id+'.webp')).read_bytes()
        if record['bytes']!=len(data):raise ValueError('Photo manifest mismatch')
        lines.append('inline constexpr unsigned char photo_'+id+'[]={')
        for n in range(0,len(data),24):lines.append('    '+','.join('0x%02x'%x for x in data[n:n+24])+',')
        lines.append('};')
    lines.append('inline constexpr Photo photos[]={')
    lines += ['    {"'+id+'",photo_'+id+',sizeof(photo_'+id+')},' for id in SOURCES]
    lines+=['};','} // namespace rom_device_photos','']
    (ROOT/'src'/'rom_device_photos.hpp').write_text('\n'.join(lines),encoding='utf-8')
    notes=['ROM platform photographs (resized, cropped to existing transparency, WebP encoded).',
           'Original hardware photographs are from Wikimedia Commons; names/logos identify the hardware.',
           'CC BY-SA images and their resized versions retain the indicated license.']
    for id,r in records.items():
        notes.append(f"{id}: {r['artist']} — {r['license']} — {r['source']}")
        if r.get('revision'):notes.append('  Photo revision: '+r['revision'])
        if r['license_url']:notes.append('  License: '+r['license_url'])
    (ASSETS/'CREDITS.txt').write_text('\n'.join(notes)+'\n',encoding='utf-8')
    notices=ROOT/'THIRD_PARTY_NOTICES.txt'
    old=notices.read_text(encoding='utf-8')
    marker='\nROM PLATFORM PHOTOGRAPHS\n'
    if marker in old:old=old.split(marker,1)[0].rstrip()+'\n'
    notices.write_text(old.rstrip()+'\n'+marker+'\n'.join(notes)+'\n',encoding='utf-8')
    print('Embedded',len(records),'photographs at',sum(r['bytes'] for r in records.values()),'bytes')

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--fetch',action='store_true',help='Fetch public licensed source photos')
    args=parser.parse_args()
    if args.fetch:fetch()
    embed()
