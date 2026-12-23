#!/usr/bin/env python3
"""Normalize public catalog metadata; never fetch game binaries or ROMs."""
import argparse, json, re, urllib.request
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

PM = "https://raw.githubusercontent.com/PortsMaster/PortMaster-Info/main/ports.json"
OB = "https://oldbits.net/catalog"
FIELDS = ("id","source","title","kind","status","compatible","size","checksum","package","url","info")
SAFE_PACKAGE = re.compile(r"[A-Za-z0-9._+-]+\.zip\Z", re.I)
SAFE_ART = re.compile(r"[A-Za-z0-9._+-]+\.(?:png|jpe?g|webp)\Z", re.I)

def port_art(name, url, attr):
    # The source repo comes from the validated official package URL.
    if not url: return ""
    repo = urlparse(url).path.split("/")[2]
    image = attr.get("image") or {}
    if not isinstance(image, dict): return ""
    covers = image.get("covers") or []
    candidates = (covers if isinstance(covers,list) else []) + [image.get("thumbnail"),image.get("screenshot")]
    for item in candidates:
        if isinstance(item,str) and SAFE_ART.fullmatch(item):
            return f"https://raw.githubusercontent.com/PortsMaster/{repo}/refs/heads/main/ports/{name[:-4].lower()}/{item}"
    return ""

def fetch(url):
    with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"AnberHub-catalog/0.1"}),timeout=30) as r:
        if urlparse(r.geturl()).scheme != "https": raise ValueError("Non-HTTPS metadata response")
        raw=r.read(12*1024*1024+1)
        if len(raw)>12*1024*1024: raise ValueError("Metadata limit exceeded")
        return raw

def text(v, maxlen=200):
    return re.sub(r"\s+", " ", str(v if v is not None else "")).strip()[:maxlen]

def package_url(value,name):
    if not isinstance(value,str) or not SAFE_PACKAGE.fullmatch(name): return ""
    p=urlparse(value)
    if p.scheme!="https" or p.netloc!="github.com" or p.params or p.query or p.fragment: return ""
    if not re.fullmatch(r"/PortsMaster/PortMaster-(?:New|Releases)/releases/download/[A-Za-z0-9._-]+/[A-Za-z0-9._+-]+\.zip",p.path,re.I): return ""
    return value if p.path.rsplit("/",1)[-1].lower()==name.lower() else ""

def portmaster(raw):
    ports=json.loads(raw)["ports"]
    if not isinstance(ports,dict): raise ValueError("Expected ports object")
    out=[]
    for key,entry in ports.items():
        attr=entry.get("attr") or {}; src=entry.get("source") or {}; name=entry.get("name",key)
        if not isinstance(name,str) or not SAFE_PACKAGE.fullmatch(name): continue
        title=text(attr.get("title"))
        if not title: continue
        compatible=any(x in ("rg40xx-h:ALL","rg40xx-h:muos") for x in attr.get("avail") or [])
        size=src.get("size",0); check=src.get("md5") or ""; url=package_url(src.get("url"),name)
        yes=compatible and url and isinstance(size,int) and 0<size<=4*1024**3 and isinstance(check,str) and re.fullmatch(r"[a-fA-F0-9]{32}",check)
        out.append(dict(id="pm:"+name.lower(),source="PortMaster",title=title,kind="Ready to run" if attr.get("rtr") is True else "Game files required",status="Available",compatible="RG40XX H / muOS" if compatible else "Not verified",size=size if yes else 0,checksum=check.lower() if yes else "",package=url.rsplit("/",1)[-1] if yes else "",url=url if yes else "",info="https://portmaster.games/port/?name="+name[:-4].lower(),cover=port_art(name,url,attr)))
    return out

class OldBitsCatalog(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_item=False; self.href=""; self.in_link=False; self.title=[]; self.after=[]; self.items={}
    def handle_starttag(self,tag,attrs):
        if tag=="li": self.in_item=True; self.href=""; self.title=[]; self.after=[]
        if tag=="a" and self.in_item:
            h=dict(attrs).get("href","")
            if re.fullmatch(r"/games/[A-Za-z0-9_-]+",h): self.href=h; self.in_link=True
    def handle_data(self,data):
        if self.in_item and self.href: (self.title if self.in_link else self.after).append(data)
    def handle_endtag(self,tag):
        if tag=="a": self.in_link=False
        if tag=="li":
            if self.href:
                title=text("".join(self.title)); fields=[x.strip() for x in text("".join(self.after)).strip("()").split(",")]
                if title and title!="???" and fields[0]:
                    self.items[self.href]=dict(id="ob:"+self.href.rsplit("/",1)[-1],source="OldBits",title=title,kind=fields[0],status=fields[1] if len(fields)>1 else "Available",compatible="Check device support",size=0,checksum="",package="",url="",info="https://oldbits.net"+self.href)
            self.in_item=False; self.in_link=False

def oldbits(raw):
    p=OldBitsCatalog(); p.feed(raw.decode("utf-8")); return list(p.items.values())

def write_catalog(entries,out):
    out.mkdir(parents=True,exist_ok=True)
    entries=sorted(entries,key=lambda x:(x["title"].casefold(),x["id"]))
    if len({x["id"] for x in entries})!=len(entries): raise ValueError("Duplicate IDs")
    (out/"catalog.json").write_text(json.dumps({"schema":1,"entries":entries},ensure_ascii=False,separators=(",",":"))+"\n",encoding="utf-8",newline="\n")
    (out/"catalog.tsv").write_text("ANBERHUB\t1\n"+"\n".join("\t".join(text(x[f],4096) for f in FIELDS) for x in entries)+"\n",encoding="utf-8",newline="\n")
    print(f"Catalog: {len(entries)} entries; {sum(e['source']=='PortMaster' for e in entries)} PortMaster, {sum(e['source']=='OldBits' for e in entries)} OldBits")


def deokma_ports():
    path=Path(__file__).resolve().parents[1]/"data/deokma_ports.json"
    entries=json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(entries,list): raise ValueError("Invalid Deokma catalogue")
    for e in entries:
        if e.get("source")!="Deokma" or not all(f in e for f in FIELDS): raise ValueError("Invalid Deokma entry")
    return entries

def main():
    p=argparse.ArgumentParser();p.add_argument("--out",type=Path,default=Path("docs"));p.add_argument("--portmaster",type=Path);p.add_argument("--oldbits",type=Path);a=p.parse_args()
    pm=portmaster(a.portmaster.read_bytes() if a.portmaster else fetch(PM));ob=oldbits(a.oldbits.read_bytes() if a.oldbits else fetch(OB))
    if (len(pm)<100 and not a.portmaster) or (len(ob)<5 and not a.oldbits): raise ValueError("Unexpected empty upstream catalog")
    write_catalog(pm+ob+deokma_ports(),a.out)

if __name__=="__main__": main()
