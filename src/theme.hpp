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
inline void background(SDL_Renderer* r) {
    SDL_SetRenderDrawBlendMode(r,SDL_BLENDMODE_NONE);
    gradient(r,0,0,640,480,{10,29,60,255},{3,14,31,255},0,12);
    SDL_SetRenderDrawBlendMode(r,SDL_BLENDMODE_BLEND);
    // Faint diagonal light-ribbons; static so selection is the only moving effect.
    for(int i=0;i<5;i++){
        SDL_SetRenderDrawColor(r,70,158,228,static_cast<Uint8>(7+i*2));
        SDL_Point points[17];
        for(int n=0;n<17;n++){int x=n*40;points[n]={x,315-i*6-(x*x)/1100};}
        SDL_RenderDrawLines(r,points,17);
    }
    SDL_SetRenderDrawBlendMode(r,SDL_BLENDMODE_NONE);
}
inline void glass(SDL_Renderer* r,int x,int y,int w,int h,bool raised=false,bool dark=false) {
    SDL_SetRenderDrawBlendMode(r,SDL_BLENDMODE_BLEND);
    gradient(r,x+2,y+4,w,h,{0,6,20,75},{1,6,14,125},7);
    gradient(r,x,y,w,h,raised?Rgba{144,206,246,218}:Rgba{99,167,220,192},
             {22,62,107,223},7);
    gradient(r,x+1,y+1,w-2,h-2,dark?Rgba{13,40,67,238}:Rgba{26,65,101,232},
             {9,29,56,238},6,7);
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
        float t=std::min(1.0f,static_cast<float>(now-start_)/145.0f);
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
        float t=std::min(1.0f,static_cast<float>(now-start_)/145.0f);
        return .55f+.45f*(1.0f-t);
    }
};
} // namespace aero
