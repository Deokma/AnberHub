#!/usr/bin/env python3
"""Build a fixed-host, offline index of public artwork filenames (not game files)."""
import argparse, concurrent.futures, json, pathlib, re, urllib.request
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument("--refresh",action="store_true",help="Refresh cached GitHub filename listings")
args=parser.parse_args()
root=pathlib.Path(__file__).resolve().parents[1]; text=(root/'src/rom_artwork.hpp').read_text(); p={k:v.replace(' ','_') for k,v in re.findall(r'\{"([^"\n]+)",\{"[^"\n]+","([^"\n]*)"\}\}',text) if v and k not in ('mame','fbneo')}; print('platforms:',p,flush=True)
cache=root/'build/cover-filename-index';cache.mkdir(parents=True,exist_ok=True)
def get(url):
    request=urllib.request.Request(url,headers={'Accept':'application/vnd.github+json','User-Agent':'AnberHub-artwork-index-development'})
    with urllib.request.urlopen(request,timeout=20) as r:
        data=r.read(8*1024*1024+1)
    if len(data)>8*1024*1024: raise ValueError('oversize listing')
    return json.loads(data)
def fetch(kv):
    k,v=kv; path=cache/(k+'.json')
    if path.exists() and not args.refresh:return k,json.loads(path.read_text())
    base='https://api.github.com/repos/libretro-thumbnails/'+v+'/git/trees/'
    try:
        root=get(base+'master'); sha=next(x['sha'] for x in root['tree'] if x['path']=='Named_Boxarts' and x['type']=='tree')
        data=get(base+sha)
        if data.get('truncated'):raise ValueError('truncated')
        names=sorted({x['path'][:-4] for x in data['tree'] if x['type']=='blob' and x['path'].endswith('.png') and len(x['path'].encode())<=244 and not re.search(r'[\x00-\x1f\x7f/\\]',x['path']) and x['path'][0]!='.' and ')AHROMIDX"' not in x['path']})
        out={'repo':v,'tree':sha,'names':names};path.write_text(json.dumps(out,ensure_ascii=False));print(k,len(names),flush=True);return k,out
    except Exception as e: print(k,repr(e),flush=True);return k,None
with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex: result=dict(ex.map(fetch,p.items()))
if any(v is None for v in result.values()):
    raise SystemExit('Incomplete public thumbnail index; previous header preserved')
lines=['#pragma once', '#include <string_view>', '', '// Automatically generated: public Libretro Named_Boxarts filenames only.', '// No game content, URLs from ROM sources, or artwork bytes are embedded.', '// Regenerate with tools/generate_rom_artwork_index.py.', 'namespace rom_artwork_index {']
for system, data in sorted(result.items()):
    lines.extend([f'// https://github.com/libretro-thumbnails/{data["repo"]}/tree/master/Named_Boxarts (tree {data["tree"]})', f'inline constexpr char {system}[] = R"AHROMIDX(' + "\n".join(data['names']) + ')AHROMIDX";'])
lines.append('inline std::string_view names(std::string_view system){')
for system in sorted(result):
    lines.append(f'    if(system=="{system}")return {{{system},sizeof({system})-1}};')
lines.extend(['    return {};','}','}'])
(root/'src/rom_artwork_index.hpp').write_text("\n".join(lines)+"\n",encoding='utf-8')
print('total',sum(len(v['names']) for v in result.values()),flush=True)
