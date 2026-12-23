#!/usr/bin/env python3
"""Build a tiny antialiased ASCII atlas from DejaVu Sans (see THIRD_PARTY_NOTICES)."""
from PIL import Image,ImageDraw,ImageFont
from pathlib import Path
import sys
regular,bold,out=map(Path,sys.argv[1:])
chunks=["#pragma once\n#include <SDL.h>\n#include <array>\n#include <vector>\nnamespace hubfont {\n"]
for ix,(px,fp) in enumerate([(11,regular),(16,regular),(23,bold)]):
    font=ImageFont.truetype(str(fp),px)
    ascent,descent=font.getmetrics()
    cw=max(int(font.getlength(chr(c))+2) for c in range(32,128))
    ch=ascent+descent+2
    im=Image.new("L",(cw*16,ch*6)); d=ImageDraw.Draw(im); adv=[]
    for i,c in enumerate(range(32,128)):
        char=chr(c) if c<127 else "?"
        d.text(((i%16)*cw+1,(i//16)*ch+ascent),char,font=font,fill=255,anchor="ls")
        adv.append(max(1,round(font.getlength(char))))
    raw=im.tobytes()
    chunks.append(f"inline constexpr int W{ix}={im.width},H{ix}={im.height},CW{ix}={cw},CH{ix}={ch};\ninline constexpr unsigned char A{ix}[]={{")
    chunks.extend(",".join(str(v) for v in raw[i:i+48])+"," for i in range(0,len(raw),48))
    chunks.append("};\ninline constexpr unsigned char ADV"+str(ix)+"[]={"+",".join(map(str,adv))+"};\n")
chunks.append("""
struct Atlas {int w,h,cw,ch;const unsigned char*alpha;const unsigned char*adv;SDL_Texture*tex=nullptr;};
inline Atlas fonts[]={{W0,H0,CW0,CH0,A0,ADV0},{W1,H1,CW1,CH1,A1,ADV1},{W2,H2,CW2,CH2,A2,ADV2}};
inline void draw(SDL_Renderer*r,int x,int y,const std::string&s,int scale,Uint8 red,Uint8 green,Uint8 blue){
  auto&f=fonts[std::max(0,std::min(2,scale-1))];
  if(!f.tex){
    f.tex=SDL_CreateTexture(r,SDL_PIXELFORMAT_RGBA32,SDL_TEXTUREACCESS_STATIC,f.w,f.h);
    if(!f.tex)return;std::vector<unsigned char> pixels(f.w*f.h*4);
    for(int i=0;i<f.w*f.h;i++){pixels[4*i]=pixels[4*i+1]=pixels[4*i+2]=255;pixels[4*i+3]=f.alpha[i];}
    SDL_UpdateTexture(f.tex,nullptr,pixels.data(),f.w*4);SDL_SetTextureBlendMode(f.tex,SDL_BLENDMODE_BLEND);
  }
  SDL_SetTextureColorMod(f.tex,red,green,blue);
  for(unsigned char c:s){int i=(c>=32&&c<=126)?c-32:('?' -32);SDL_Rect src{(i%16)*f.cw,(i/16)*f.ch,f.cw,f.ch},dst{x-1,y,f.cw,f.ch};SDL_RenderCopy(r,f.tex,&src,&dst);x+=f.adv[i];}
}
inline void release(){for(auto&f:fonts){if(f.tex)SDL_DestroyTexture(f.tex);f.tex=nullptr;}}
}
""")
out.write_text("\n".join(chunks),encoding="utf-8",newline="\n")
