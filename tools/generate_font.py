#!/usr/bin/env python3
"""Build a tiny antialiased ASCII and Russian Cyrillic atlas from DejaVu Sans (see THIRD_PARTY_NOTICES)."""
from PIL import Image,ImageDraw,ImageFont
from pathlib import Path
import sys
regular,bold,out=map(Path,sys.argv[1:])
chunks=["#pragma once\n#include <SDL.h>\n#include <array>\n#include <algorithm>\n#include <string>\n#include <vector>\nnamespace hubfont {\n"]
cps=[*range(32,127),0x401,*range(0x410,0x450),0x451]
for ix,(px,fp) in enumerate([(14,regular),(17,regular),(23,bold)]):
    font=ImageFont.truetype(str(fp),px)
    ascent,descent=font.getmetrics()
    cw=max(int(font.getlength(chr(c))+2) for c in cps)
    ch=ascent+descent+2
    im=Image.new("L",(cw*16,ch*11)); d=ImageDraw.Draw(im); adv=[]
    for i,c in enumerate(cps):
        char=chr(c)
        d.text(((i%16)*cw+1,(i//16)*ch+ascent),char,font=font,fill=255,anchor="ls")
        adv.append(max(1,round(font.getlength(char))))
    raw=im.tobytes()
    chunks.append(f"inline constexpr int W{ix}={im.width},H{ix}={im.height},CW{ix}={cw},CH{ix}={ch};\ninline constexpr unsigned char A{ix}[]={{")
    chunks.extend(",".join(str(v) for v in raw[i:i+48])+"," for i in range(0,len(raw),48))
    chunks.append("};\ninline constexpr unsigned char ADV"+str(ix)+"[]={"+",".join(map(str,adv))+"};\n")
chunks.append("""
struct Atlas {int w,h,cw,ch;const unsigned char*alpha;const unsigned char*adv;SDL_Texture*tex=nullptr;};
inline Atlas fonts[]={{W0,H0,CW0,CH0,A0,ADV0},{W1,H1,CW1,CH1,A1,ADV1},{W2,H2,CW2,CH2,A2,ADV2}};
inline int glyph(Uint32 c){if(c>=32&&c<127)return c-32;if(c==0x401)return 95;if(c>=0x410&&c<0x450)return 96+c-0x410;if(c==0x451)return 160;return '?'-32;}
inline Uint32 next(const std::string&s,size_t&i){unsigned char c=s[i++];if(c<128)return c;int n=(c&0xE0)==0xC0?1:(c&0xF0)==0xE0?2:(c&0xF8)==0xF0?3:0;if(!n)return '?';Uint32 v=c&(0x3F>>n);while(n--){if(i>=s.size()||(s[i]&0xC0)!=0x80)return '?';v=(v<<6)|(s[i++]&0x3F);}return v;}
inline void draw(SDL_Renderer*r,int x,int y,const std::string&s,int scale,Uint8 red,Uint8 green,Uint8 blue){
  auto&f=fonts[std::max(0,std::min(2,scale-1))];
  if(!f.tex){
    f.tex=SDL_CreateTexture(r,SDL_PIXELFORMAT_RGBA32,SDL_TEXTUREACCESS_STATIC,f.w,f.h);
    if(!f.tex)return;std::vector<unsigned char> pixels(f.w*f.h*4);
    for(int i=0;i<f.w*f.h;i++){pixels[4*i]=pixels[4*i+1]=pixels[4*i+2]=255;pixels[4*i+3]=f.alpha[i];}
    SDL_UpdateTexture(f.tex,nullptr,pixels.data(),f.w*4);SDL_SetTextureBlendMode(f.tex,SDL_BLENDMODE_BLEND);
  }
  SDL_SetTextureColorMod(f.tex,red,green,blue);
  for(size_t p=0;p<s.size();){int i=glyph(next(s,p));SDL_Rect src{(i%16)*f.cw,(i/16)*f.ch,f.cw,f.ch},dst{x-1,y,f.cw,f.ch};SDL_RenderCopy(r,f.tex,&src,&dst);x+=f.adv[i];}
}
inline void release(){for(auto&f:fonts){if(f.tex)SDL_DestroyTexture(f.tex);f.tex=nullptr;}}
}
""")
out.write_text("\n".join(chunks),encoding="utf-8",newline="\n")
