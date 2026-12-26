#pragma once
#include "theme.hpp"
#include "rom_device_photos.hpp"
#include <webp/decode.h>
#include <vector>
#include <map>
#include <string>
#include <memory>

namespace rom_visuals {
using C=aero::Rgba;
constexpr C white{236,246,252,255},dark{31,42,58,255},shadow{14,23,36,255};
constexpr C grey{156,166,174,255},greyDark{91,104,121,255},black{25,29,39,255};
constexpr C red{211,58,62,255},purple{116,88,183,255},blue{53,142,211,255},gold{238,172,46,255};
constexpr C mint{102,185,158,255};
inline C shade(C c,float n){return aero::lerp(c,n<0?shadow:white,std::abs(n));}
struct Painter{
    SDL_Renderer* r;
    void box(int x,int y,int w,int h,C c){aero::fill(r,x,y,w,h,c);}
    void round(int x,int y,int w,int h,int radius,C a,C b){aero::gradient(r,x,y,w,h,a,b,radius,3);}
    void caseBody(int x,int y,int w,int h,C c,int radius=6){
        round(x+1,y+4,w,h,radius,shadow,black);
        round(x,y,w,h,radius,shade(c,.32f),shade(c,-.25f));
        round(x+2,y+2,w-4,h-4,std::max(1,radius-2),shade(c,.14f),c);
        box(x+radius,y+2,w-2*radius,1,shade(c,.58f));
    }
    void oval(int cx,int cy,int rx,int ry,C color){
        for(int y=-ry;y<=ry;++y){
            auto x=int(float(rx)*std::sqrt(std::max(0.f,1.f-float(y*y)/float(ry*ry))));
            box(cx-x,cy+y,2*x+1,1,color);
        }
    }
    void disc(int cx,int cy,int rx,int ry,C color){
        oval(cx,cy+2,rx,ry,shadow);oval(cx,cy,rx,ry,shade(color,-.25f));oval(cx,cy,rx-2,ry-2,color);
        oval(cx,cy,rx/3,ry/3,shade(color,.23f));oval(cx,cy,std::max(2,rx/9),std::max(2,ry/9),shadow);
    }
    void cross(int x,int y,int s,C color){
        int q=std::max(2,s/3);round(x+q,y,q,s,1,color,shade(color,-.16f));round(x,y+q,s,q,1,color,shade(color,-.16f));
    }
    void button(int cx,int cy,int rad,C col){oval(cx,cy+1,rad,rad,shadow);oval(cx,cy,rad,rad,col);box(cx-rad/2,cy-rad/2,std::max(1,rad),1,shade(col,.4f));}
    void screen(int x,int y,int w,int h,C tint){
        round(x,y,w,h,4,black,shadow);round(x+3,y+3,w-6,h-6,2,shade(tint,.25f),shade(tint,-.2f));
        box(x+5,y+5,w-10,1,shade(tint,.5f));box(x+7,y+h-5,w/2,1,shade(tint,-.3f));
        // A tiny original abstract pixel scene: no game imagery is embedded.
        box(x+9,y+h-9,6,3,shade(tint,-.45f));box(x+w-16,y+h-13,5,7,shade(tint,-.25f));
    }
    void vents(int x,int y,int n,int w,int gap,C c){for(int i=0;i<n;++i)box(x+i*gap,y,w,2,c);}
    void pad(int x,int y,C body,C accent){
        caseBody(x,y,48,20,body,5);cross(x+6,y+5,10,dark);
        button(x+32,y+10,3,accent);button(x+40,y+8,3,accent);
        box(x+19,y+13,5,2,greyDark);box(x+25,y+13,4,2,greyDark);
    }
};
inline C accent(const std::string& id){
    if(id=="nes"||id=="vb")return red;
    if(id=="snes"||id=="gbc"||id=="gba")return purple;
    if(id=="gb"||id=="ngpc")return mint;
    if(id=="megadrive"||id=="segacd"||id=="sega32x"||id=="psp")return blue;
    if(id=="dreamcast"||id=="pcengine"||id=="mame")return gold;
    if(id=="psx"||id=="n64"||id=="nds")return greyDark;
    return blue;
}
// Original vector illustrations, drawn from simple geometry. They deliberately
// avoid logos, game screenshots and external artwork. Rasterized once per device
// type into small SDL textures rather than drawn anew on every frame.
inline void paint(SDL_Renderer* r,const std::string& id){
    Painter p{r};
    if(id=="nes"){
        p.caseBody(11,19,104,53,{202,203,196,255},4);p.round(13,21,100,29,3,{230,229,219,255},{172,174,171,255});
        p.box(18,28,69,18,greyDark);p.box(21,30,63,14,{66,74,85,255});p.box(25,33,55,2,{141,148,153,255});
        p.box(94,24,12,43,black);p.box(94,33,12,3,red);p.box(20,59,15,7,greyDark);p.button(48,63,3,red);
        p.pad(68,72,{196,197,191,255},red);
    }else if(id=="snes"){
        p.caseBody(14,18,101,58,{190,190,199,255},11);p.round(30,26,69,20,6,{146,148,160,255},{101,103,116,255});
        p.box(40,34,49,5,black);p.round(28,52,22,10,3,purple,shade(purple,-.3f));p.round(77,52,22,10,3,purple,shade(purple,-.3f));
        p.pad(73,72,{211,210,217,255},purple);
    }else if(id=="gb"||id=="gbc"||id=="wonderswan"){
        C body=id=="gb"?C{205,206,190,255}:id=="gbc"?C{130,96,185,255}:C{172,180,185,255};
        p.caseBody(38,5,52,85,body,8);p.screen(44,13,40,35,id=="gb"?C{119,150,78,255}:C{92,145,141,255});
        p.cross(46,57,15,dark);p.button(75,58,5,id=="gb"?C{135,55,86,255}:red);p.button(80,68,5,id=="gb"?C{135,55,86,255}:red);
        p.box(57,78,6,2,greyDark);p.box(65,78,6,2,greyDark);p.vents(72,83,4,2,3,dark);
    }else if(id=="gba"||id=="psp"||id=="ngpc"){
        C body=id=="gba"?C{124,94,174,255}:id=="psp"?C{41,47,62,255}:C{160,183,206,255};
        p.caseBody(8,24,112,51,body,13);p.screen(34,30,60,37,{77,141,157,255});
        p.cross(15,41,15,dark);p.button(106,45,5,id=="gba"?white:blue);p.button(112,56,5,id=="gba"?white:red);
        p.box(54,70,6,2,shade(body,-.45f));p.box(63,70,6,2,shade(body,-.45f));p.vents(19,63,3,3,4,dark);
    }else if(id=="nds"){
        p.caseBody(29,3,70,42,{153,171,194,255},5);p.screen(37,8,54,30,{89,157,170,255});
        p.caseBody(24,43,80,47,{170,186,202,255},6);p.screen(40,50,48,31,{92,151,162,255});
        p.cross(29,60,10,dark);p.button(95,58,3,blue);p.button(95,68,3,red);p.box(39,44,50,3,dark);
    }else if(id=="psx"||id=="dreamcast"||id=="pcengine"){
        C body=id=="dreamcast"?C{224,222,210,255}:id=="pcengine"?C{236,233,218,255}:C{176,185,194,255};
        p.caseBody(16,18,96,60,body,id=="psx"?7:10);p.disc(64,43,32,20,shade(body,-.12f));p.button(29,65,6,greyDark);p.button(100,65,6,greyDark);
        if(id=="dreamcast"){p.oval(64,43,8,7,gold);p.oval(65,42,4,3,shade(body,.1f));}
        if(id=="pcengine")p.box(34,40,60,5,red);
        p.box(44,72,16,3,black);p.box(69,72,16,3,black);p.pad(75,72,body,id=="dreamcast"?gold:blue);
    }else if(id=="megadrive"||id=="segacd"||id=="sega32x"){
        if(id=="segacd"){p.caseBody(10,48,108,33,{48,58,72,255},7);p.disc(94,60,16,10,greyDark);}
        p.caseBody(12,21,104,51,{48,53,64,255},8);p.oval(64,44,37,22,{83,91,104,255});p.oval(64,44,33,19,black);
        p.round(40,37,48,11,3,greyDark,dark);p.box(45,40,38,4,black);p.box(22,31,9,13,blue);p.button(95,61,4,red);p.vents(31,61,5,3,5,greyDark);
        if(id=="sega32x"){p.caseBody(42,9,44,31,{53,61,74,255},5);p.box(46,14,36,5,black);p.box(48,25,32,2,greyDark);}
        p.pad(76,72,{58,66,79,255},red);
    }else if(id=="n64"){
        p.caseBody(12,28,104,46,{52,63,78,255},14);p.round(24,14,80,39,11,{88,99,112,255},{56,66,81,255});p.box(43,26,42,8,black);
        for(int i=0;i<4;i++){p.round(29+i*20,60,13,9,2,greyDark,black);p.box(32+i*20,63,7,3,black);}
        p.button(64,47,4,red);p.pad(74,72,{159,167,174,255},blue);
    }else if(id=="vb"){
        p.caseBody(18,12,92,42,{197,45,56,255},11);p.round(27,20,74,28,7,black,{74,28,33,255});p.oval(47,34,15,10,red);p.oval(81,34,15,10,red);
        p.oval(47,34,9,6,black);p.oval(81,34,9,6,black);p.box(60,55,8,15,dark);
        p.round(39,69,10,18,3,dark,black);p.round(79,69,10,18,3,dark,black);p.box(44,67,40,5,dark);
    }else if(id=="mame"||id=="fbneo"){
        C body=id=="mame"?C{56,103,157,255}:C{149,60,63,255};
        p.caseBody(34,3,60,86,body,6);p.round(40,8,48,11,2,shade(body,.45f),gold);
        p.screen(40,23,48,33,{134,176,112,255});p.round(38,58,52,15,3,greyDark,dark);
        p.box(47,58,3,8,shadow);p.button(48,57,4,red);p.button(70,65,4,gold);p.button(82,65,4,blue);p.round(46,75,36,10,2,black,dark);
    }else if(id=="pico8"||id=="scummvm"||id=="doom"){
        p.caseBody(17,11,94,61,{91,112,131,255},9);p.screen(23,16,82,49,id=="doom"?C{159,67,53,255}:C{78,140,159,255});
        p.box(59,73,10,8,greyDark);p.caseBody(36,81,56,8,greyDark,3);
        if(id=="pico8")for(int i=0;i<6;i++)p.box(42+i*8,33+(i%2)*8,6,13,i%2?purple:gold);
        else if(id=="scummvm"){p.box(39,38,48,3,mint);p.box(43,45,32,3,mint);p.box(43,52,19,3,mint);}
        else {p.round(43,30,42,22,4,shade(red,-.2f),black);p.box(48,34,32,4,gold);}
    }else{
        p.caseBody(17,24,94,48,greyDark,8);p.box(28,35,72,11,black);p.cross(29,53,13,white);p.button(91,59,5,red);
    }
}
class DeviceAtlas{
    std::map<std::string,SDL_Texture*> images_;
public:
    ~DeviceAtlas(){clear();}
    void clear(){for(auto& it:images_)if(it.second)SDL_DestroyTexture(it.second);images_.clear();}
    bool draw(SDL_Renderer* r,const std::string& id,int x,int y,int w,int h){
        auto it=images_.find(id);
        if(it==images_.end()){
            SDL_Texture* texture=nullptr;
            // Photos are tiny, licensed WebP assets embedded in the binary.
            // Decode once on the render thread; the original vectors remain
            // available for software-only platforms and decode failures.
            for(const auto& photo:rom_device_photos::photos)if(photo.id==id){
                int pw=0,ph=0;
                if(WebPGetInfo(photo.bytes,photo.size,&pw,&ph)&&pw>0&&ph>0&&pw<=300&&ph<=216){
                    std::vector<unsigned char> rgba(size_t(pw)*ph*4);
                    if(WebPDecodeRGBAInto(photo.bytes,photo.size,rgba.data(),rgba.size(),pw*4)){
                        texture=SDL_CreateTexture(r,SDL_PIXELFORMAT_RGBA32,SDL_TEXTUREACCESS_STATIC,pw,ph);
                        if(texture&&SDL_UpdateTexture(texture,nullptr,rgba.data(),pw*4)!=0){SDL_DestroyTexture(texture);texture=nullptr;}
                    }
                }
                break;
            }
            if(!texture){
                SDL_Surface* surface=SDL_CreateRGBSurfaceWithFormat(0,128,96,32,SDL_PIXELFORMAT_RGBA32);
                if(surface){
                    if(SDL_Renderer* sw=SDL_CreateSoftwareRenderer(surface)){
                        SDL_SetRenderDrawColor(sw,0,0,0,0);SDL_RenderClear(sw);paint(sw,id);SDL_RenderPresent(sw);
                        texture=SDL_CreateTextureFromSurface(r,surface);SDL_DestroyRenderer(sw);
                    }
                    SDL_FreeSurface(surface);
                }
            }
            if(texture)SDL_SetTextureBlendMode(texture,SDL_BLENDMODE_BLEND);
            it=images_.emplace(id,texture).first;
        }
        if(!it->second)return false;
        int pw=0,ph=0;if(SDL_QueryTexture(it->second,nullptr,nullptr,&pw,&ph)!=0||pw<=0||ph<=0)return false;
        int dw=std::min(w,h*pw/ph),dh=std::max(1,dw*ph/pw);
        SDL_Rect dst{x+(w-dw)/2,y+(h-dh)/2,std::max(1,dw),dh};
        SDL_RenderCopy(r,it->second,nullptr,&dst);return true;
    }
};
inline void focusFrame(SDL_Renderer* r,int x,int y,int w,int h,float activity){
    const C colors[]={{20,111,172,255},{48,117,26,255},{174,161,255,255},{40,76,126,255}};
    auto edge=aero::lerp(colors[aero::themeIndex],aero::palette().selectBorder,(1.f-activity)*.4f);
    aero::outline(r,x+1,y+1,w-2,h-2,edge);
    aero::outline(r,x+2,y+2,w-4,h-4,edge);
    aero::fill(r,x+3,y+h-4,w-6,2,edge);
}
inline void tile(SDL_Renderer* r,int x,int y,int w,int h,C tint,bool selected,float activity=1.f){
    auto p=aero::palette();
    if(selected)aero::explorerSelection(r,x,y,w,h,activity);
    else aero::windowPanel(r,x,y,w,h);
    // A restrained tinted stage, separate from the readable caption.
    aero::gradient(r,x+3,y+3,w-6,h-54,aero::lerp(p.panelTop,tint,.025f),aero::lerp(p.panelBottom,tint,.08f),4,7);
    if(selected)focusFrame(r,x,y,w,h,activity);
}
}
