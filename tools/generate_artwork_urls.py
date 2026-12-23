#!/usr/bin/env python3
"""Generate a small, validated URL map for native artwork from the public metadata."""
import json,re
from pathlib import Path
root=Path(__file__).resolve().parents[1]
entries=json.loads((root/"docs/catalog.json").read_text(encoding="utf-8"))["entries"]
valid=re.compile(r"https://raw\.githubusercontent\.com/PortsMaster/PortMaster-(?:New|Releases)/refs/heads/main/ports/[A-Za-z0-9._+-]+/[A-Za-z0-9._+-]+\.(?:png|jpe?g|webp)",re.I)
items=sorted((e["id"],e["cover"]) for e in entries if e.get("source")=="PortMaster" and re.fullmatch(r"pm:[A-Za-z0-9._+-]{1,100}\.zip",e["id"]) and valid.fullmatch(e.get("cover","")))
s=["#pragma once","#include <string_view>","namespace artwork {","struct ArtUrl {std::string_view id;const char* url;};","inline constexpr ArtUrl pmArt[]={"]
s.extend("{"+json.dumps(k)+","+json.dumps(v)+"}," for k,v in items)
s+=["};","}"]
(root/"src/artwork_urls.hpp").write_text("\n".join(s)+"\n",encoding="utf-8",newline="\n")
print(len(items),"artwork URLs")
