#!/usr/bin/env python3
"""Build a small RGB565 atlas from the public port-cover illustrations."""
from PIL import Image,ImageOps
from pathlib import Path
import sys
src,out=map(Path,sys.argv[1:])
games=["everlastingsummer","graveyardkeeper","harrypotter","sonicdx","tinybunny"]
W,H=232,108
lines=["#pragma once\n#include <SDL.h>\n#include <array>\n#include <string>\nnamespace coverart {",f"inline constexpr int W={W},H={H};"]
for i,name in enumerate(games):
    im=Image.open(src/f"port-{name}-cover.webp").convert("RGB")
    thumb=ImageOps.contain(im,(W,H),Image.Resampling.LANCZOS)
    canvas=Image.new("RGB",(W,H),(9,27,48));canvas.paste(thumb,((W-thumb.width)//2,(H-thumb.height)//2))
    raw=[(r>>3)<<11|(g>>2)<<5|(b>>3) for r,g,b in canvas.getdata()]
    lines.append(f"inline constexpr Uint16 A{i}[]={{")
    lines.extend(",".join(str(v) for v in raw[j:j+28])+"," for j in range(0,len(raw),28))
    lines.append("};")
lines.append("inline const std::string keys[]={"+",".join('"deokma:'+g+'"' for g in games)+"};")
lines.append("inline const Uint16 *data[]={"+",".join('A'+str(i) for i in range(len(games)))+"};")
lines.append("""
inline SDL_Texture* textures[5]{};
inline bool draw(SDL_Renderer*r,const std::string&id,int x,int y,int w=W,int h=H){
 for(int i=0;i<5;i++)if(keys[i]==id){
   if(!textures[i]){textures[i]=SDL_CreateTexture(r,SDL_PIXELFORMAT_RGB565,SDL_TEXTUREACCESS_STATIC,W,H);if(!textures[i])return false;SDL_UpdateTexture(textures[i],nullptr,data[i],W*2);}
   SDL_Rect dst{x,y,w,h};SDL_RenderCopy(r,textures[i],nullptr,&dst);return true;
 }return false;
}
inline void release(){for(auto&t:textures){if(t)SDL_DestroyTexture(t);t=nullptr;}}
}
""")
out.write_text("\n".join(lines),encoding="utf-8",newline="\n")
