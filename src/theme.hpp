#pragma once
#include <SDL.h>
#include <algorithm>
#include <cmath>

namespace aero {

// SDL2-only rendering: no fonts, textures, shaders, allocations or external assets.
// Low-resolution translucent gradient surfaces and two-tone borders work with
// both GLES and SDL's software renderer at 640x480.
struct Rgba { Uint8 r,g,b,a; };
inline constexpr Rgba white{237,250,255,255};
struct Palette { Rgba bgTop,bgBottom,wave,borderTop,borderBottom,panelTop,panelBottom,barTop,barBottom,selectBorder,selectTop,selectBottom,glassTop,glassBottom; int radius; };
inline constexpr Palette palettes[]={
 {{65,132,174,255},{13,50,91,255},{177,229,255,255},{224,248,255,236},{119,170,201,245},{249,253,255,248},{218,234,244,249},{245,252,255,243},{166,207,230,242},{122,191,225,230},{237,251,255,255},{155,217,243,255},{26,65,101,232},{9,29,56,238},5},
 {{92,130,57,255},{25,52,33,255},{176,238,108,255},{227,245,201,255},{103,151,70,255},{250,252,242,255},{224,233,206,255},{248,251,236,255},{182,214,147,255},{93,159,36,255},{242,255,218,255},{166,222,105,255},{56,99,48,255},{21,46,27,255},5},
 {{27,31,48,255},{9,11,22,255},{124,115,226,255},{72,79,112,255},{40,44,71,255},{43,48,70,255},{30,34,54,255},{48,55,81,255},{31,38,60,255},{130,119,239,255},{81,71,153,255},{50,47,103,255},{51,49,88,255},{20,20,40,255},6},
 {{114,118,130,255},{65,70,85,255},{224,227,234,255},{240,241,242,255},{99,104,115,255},{248,248,247,255},{235,236,235,255},{252,252,251,255},{211,215,220,255},{91,106,132,255},{230,238,255,255},{174,191,221,255},{73,80,96,255},{36,41,53,255},0}
};
inline int themeIndex=0;
inline bool animated=true;
inline const Palette& palette(){return palettes[themeIndex];}
inline void setTheme(int index,bool motion){themeIndex=std::clamp(index,0,3);animated=motion;}

inline Rgba lerp(Rgba a,Rgba b,float t) {
    t=std::clamp(t,0.0f,1.0f);
    auto c=[t](Uint8 x,Uint8 y){return static_cast<Uint8>(x+(y-x)*t+0.5f);};
    return {c(a.r,b.r),c(a.g,b.g),c(a.b,b.b),c(a.a,b.a)};
}
inline void fill(SDL_Renderer* r,int x,int y,int w,int h,Rgba c) {
    if(w<=0||h<=0)return;
    SDL_SetRenderDrawColor(r,c.r,c.g,c.b,c.a);
    SDL_Rect q{x,y,w,h}; SDL_RenderFillRect(r,&q);
}
inline void outline(SDL_Renderer* r,int x,int y,int w,int h,Rgba c) {
    SDL_SetRenderDrawColor(r,c.r,c.g,c.b,c.a);
    SDL_Rect q{x,y,w,h};SDL_RenderDrawRect(r,&q);
}
// Four-pixel stepped rounded corners look smooth at handheld scale.
// Interior bands are <= 8 pixels high, bounding draw calls on software fallback.
inline int inset(int localY,int h,int radius) {
    int edge=std::min(localY,h-1-localY);
    if(edge>=radius)return 0;
    float dy=static_cast<float>(radius-edge)-0.5f;
    return std::max(0,radius-static_cast<int>(std::sqrt(radius*radius-dy*dy)));
}
inline void gradient(SDL_Renderer* r,int x,int y,int w,int h,Rgba a,Rgba b,int radius=0,int step=8) {
    if(w<=0||h<=0)return;
    radius=std::clamp(radius,0,std::min(w,h)/2);
    step=std::max(1,step);
    for(int row=0;row<h;) {
        int band=std::min(step,h-row);
        if(radius&&(row<radius||row>=h-radius))band=1;
        else if(radius)band=std::min(band,h-radius-row);
        int off=radius?inset(row,h,radius):0;
        fill(r,x+off,y+row,w-off*2,band,lerp(a,b,(row+band*0.5f)/h));
        row+=band;
    }
}
inline void background(SDL_Renderer* r,Uint32 now=0) {
    SDL_SetRenderDrawBlendMode(r,SDL_BLENDMODE_NONE);
    gradient(r,0,0,640,480,palette().bgTop,palette().bgBottom,0,12);
    SDL_SetRenderDrawBlendMode(r,SDL_BLENDMODE_BLEND);
    // Four low-cost, independent flowing light bands, time based (not frame based).
    if(animated&&themeIndex!=3)for(int band=0;band<4;band++){
        float phase=float(now%24000)/24000.0f*6.283185f+band*1.35f;
        SDL_Point points[33];
        for(int n=0;n<33;n++){
            int x=n*20;
            float wave=std::sin(x*.005f+phase)*38;
            points[n]={x,95+band*92+int(wave)-x/5};
        }
        for(int d=0;d<7;d++){
            if(d)for(auto& point:points)point.y+=2;
            SDL_SetRenderDrawColor(r,palette().wave.r,palette().wave.g,palette().wave.b,Uint8(15+(6-d)*2));
            SDL_RenderDrawLines(r,points,33);
        }
    }
    SDL_SetRenderDrawBlendMode(r,SDL_BLENDMODE_NONE);
}
inline void windowPanel(SDL_Renderer*r,int x,int y,int w,int h,bool bar=false){
    SDL_SetRenderDrawBlendMode(r,SDL_BLENDMODE_BLEND);
    gradient(r,x+2,y+3,w,h,{0,20,45,95},{0,16,40,130},palette().radius);
    gradient(r,x,y,w,h,palette().borderTop,palette().borderBottom,palette().radius);
    gradient(r,x+2,y+2,w-4,h-4,bar?palette().barTop:palette().panelTop,bar?palette().barBottom:palette().panelBottom,std::max(0,palette().radius-1),8);
    fill(r,x+6,y+1,w-12,1,themeIndex==2?Rgba{110,116,166,200}:Rgba{251,255,255,245});
    SDL_SetRenderDrawBlendMode(r,SDL_BLENDMODE_NONE);
}
inline void explorerSelection(SDL_Renderer*r,int x,int y,int w,int h,float activity){
    SDL_SetRenderDrawBlendMode(r,SDL_BLENDMODE_BLEND);
    gradient(r,x,y,w,h,palette().selectBorder,palette().selectBorder,std::max(0,palette().radius-1),3);
    gradient(r,x+1,y+1,w-2,h-2,palette().selectTop,palette().selectBottom,std::max(0,palette().radius-2),3);
    fill(r,x+3,y+1,w-6,1,{255,255,255,Uint8(160+90*std::clamp(activity,0.0f,1.0f))});
    SDL_SetRenderDrawBlendMode(r,SDL_BLENDMODE_NONE);
}
inline void glass(SDL_Renderer* r,int x,int y,int w,int h,bool raised=false,bool dark=false) {
    SDL_SetRenderDrawBlendMode(r,SDL_BLENDMODE_BLEND);
    gradient(r,x+2,y+4,w,h,{0,6,20,75},{1,6,14,125},7);
    gradient(r,x,y,w,h,raised?Rgba{144,206,246,218}:Rgba{99,167,220,192},
             {22,62,107,223},7);
    gradient(r,x+1,y+1,w-2,h-2,palette().glassTop,palette().glassBottom,themeIndex==3?0:6,7);
    // Classic glossy upper-edge sheen, intentionally shallow so text stays readable.
    gradient(r,x+3,y+3,w-6,std::min(17,h/3),{195,234,255,32},{187,229,255,0},4,3);
    fill(r,x+7,y+1,w-14,1,{213,244,255,125});
    fill(r,x+6,y+h-2,w-12,1,{3,13,39,200});
    SDL_SetRenderDrawBlendMode(r,SDL_BLENDMODE_NONE);
}
inline void header(SDL_Renderer* r) {
    glass(r,10,7,620,53,true,false);
    SDL_SetRenderDrawBlendMode(r,SDL_BLENDMODE_BLEND);
    gradient(r,396,8,232,51,{115,197,245,30},{9,34,72,8},5);
    fill(r,400,17,1,29,{191,229,250,70});
    SDL_SetRenderDrawBlendMode(r,SDL_BLENDMODE_NONE);
}
inline void selection(SDL_Renderer* r,int x,int y,int w,int h,float activity=1.0f) {
    activity=std::clamp(activity,0.0f,1.0f);
    SDL_SetRenderDrawBlendMode(r,SDL_BLENDMODE_BLEND);
    auto glow=static_cast<Uint8>(70+55*activity);
    gradient(r,x,y,w,h,{89,197,255,glow},{19,91,161,glow},5,4);
    gradient(r,x+1,y+1,w-2,h-2,{54,133,204,238},{19,75,128,245},4,3);
    gradient(r,x+3,y+3,w-6,std::min(11,h/2),{207,245,255,85},{164,225,255,0},3,2);
    fill(r,x+6,y+1,w-12,1,{214,248,255,220});
    fill(r,x+1,y+4,2,h-8,{157,234,255,255});
    fill(r,x+5,y+h-2,w-10,1,{123,214,255,150});
    SDL_SetRenderDrawBlendMode(r,SDL_BLENDMODE_NONE);
}
inline void divider(SDL_Renderer* r,int x,int y,int w) {
    fill(r,x,y,w,1,{77,130,183,255});
    fill(r,x,y+1,w,1,{6,25,48,255});
}
inline void modal(SDL_Renderer* r,int x,int y,int w,int h) {
    SDL_SetRenderDrawBlendMode(r,SDL_BLENDMODE_BLEND);
    fill(r,0,0,640,480,{3,10,24,170});
    SDL_SetRenderDrawBlendMode(r,SDL_BLENDMODE_NONE);
    glass(r,x,y,w,h,true,true);
    SDL_SetRenderDrawBlendMode(r,SDL_BLENDMODE_BLEND);
    gradient(r,x+2,y+2,w-4,38,{71,155,212,105},{38,78,129,20},5,4);
    SDL_SetRenderDrawBlendMode(r,SDL_BLENDMODE_NONE);
}
// Ease the selected-row highlight to its target. When scroll/filter jumps,
// reset() keeps the highlight inside the new list. Unsigned time differences
// also handle SDL_GetTicks wraparound.
class SelectionMotion {
    float from_=108,to_=108;
    Uint32 start_=0;
    bool started_=false;
public:
    void reset(float y,Uint32 now){from_=to_=y;start_=now;started_=true;}
    float position(Uint32 now) const {
        if(!started_)return to_;
        float t=animated?std::min(1.0f,static_cast<float>(now-start_)/145.0f):1.0f;
        float eased=1.0f-(1.0f-t)*(1.0f-t)*(1.0f-t);
        return from_+(to_-from_)*eased;
    }
    void target(float y,Uint32 now){
        if(!started_){reset(y,now);return;}
        if(y==to_)return;
        from_=position(now);to_=y;start_=now;
    }
    int pixel(Uint32 now) const {return static_cast<int>(std::lround(position(now)));}
    float activity(Uint32 now) const {
        if(from_==to_)return .55f;
        float t=animated?std::min(1.0f,static_cast<float>(now-start_)/145.0f):1.0f;
        return .55f+.45f*(1.0f-t);
    }
};
} // namespace aero
