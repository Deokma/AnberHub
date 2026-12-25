#include <algorithm>
#include <array>
#include <cerrno>
#include <cstdint>
#include <string>
#include <vector>
#include <iostream>
#include "../src/artwork.hpp"
#include "../src/rom_artwork.hpp"
#include "../src/rom_device_photos.hpp"
int main(int argc,char**argv){
    if(sizeof(rom_device_photos::photos)/sizeof(rom_device_photos::photos[0])!=17)return 30;
    for(const auto& photo:rom_device_photos::photos){
        int w=0,h=0;
        if(!WebPGetInfo(photo.bytes,photo.size,&w,&h)||w<=0||h<=0||w>300||h>216)return 31;
        std::vector<unsigned char> bytes(size_t(w)*h*4);
        if(!WebPDecodeRGBAInto(photo.bytes,photo.size,bytes.data(),bytes.size(),w*4))return 32;
    }
    if(argc!=4)return 10;
    auto webp=artwork::decode(argv[1]);auto png=artwork::decode(argv[2]);
    if(webp.w<=0||png.w<=0||artwork::decode(argv[3]).w!=0)return 11;
    if(artwork::urlFor("ob:alienhominid")!="https://oldbits.net/media/covers/alienhominid_lb.webp"||!artwork::urlFor("ob:../../bad").empty()||artwork::urlFor("pm:sprout.zip").empty())return 12;
    using rom_artwork::Request;
    const auto req=Request{"nes","Super Mario Bros. (World).nes",true};
    const auto urls=rom_artwork::urls(req);
    if(urls.size()!=1||urls.front()!="https://raw.githubusercontent.com/libretro-thumbnails/Nintendo_-_Nintendo_Entertainment_System/master/Named_Boxarts/Super%20Mario%20Bros.%20%28World%29.png")return 20;
    if(rom_artwork::name("A & B.nes",true)!="A _ B"||!rom_artwork::urls({"../escape","title",false}).empty()||
        !rom_artwork::urls({"nes","../../escape",false}).empty())return 21;
    auto fixture=std::filesystem::path(argv[3]).parent_path()/"rom-local";
    auto file=fixture/"rom-artwork"/"nes"/"Super Mario Bros. (World).png";
    std::filesystem::create_directories(file.parent_path());std::filesystem::copy_file(argv[2],file,std::filesystem::copy_options::overwrite_existing);
    if(!rom_artwork::local(fixture,fixture/"muos",req).w)return 22;
    if(!rom_artwork::local(fixture,fixture/"muos",{"nes","Super Mario Bros. (World)",false}).w)return 23;
    if(rom_artwork::local(fixture,fixture/"muos",{"gba","Super Mario Bros. (World)",false}).w)return 24;
    auto cache=std::filesystem::path(argv[3]).parent_path()/"cache";
    auto await=[&](artwork::Loader& l){
        l.request("ob:alienhominid");
        for(int i=0;i<200;i++){if(auto im=l.take("ob:alienhominid"))return im->w>0;std::this_thread::sleep_for(std::chrono::milliseconds(20));}
        return false;
    };
    {artwork::Loader l(cache);if(!await(l))return 13;}
    if(!std::filesystem::is_regular_file(cache/"ob_alienhominid.cover"))return 14;
    if(SDL_Init(0)!=0)return 25;
    auto* surface=SDL_CreateRGBSurfaceWithFormat(0,320,240,32,SDL_PIXELFORMAT_RGBA32);
    auto* renderer=surface?SDL_CreateSoftwareRenderer(surface):nullptr;
    if(!renderer)return 26;
    Request onlineReq{"nes","Metroid (USA)",false};
    auto remote=fixture/"remote";
    auto awaitRom=[&](bool online){
        rom_artwork::Gallery gallery(remote,online,fixture/"muos");
        for(unsigned i=0;i<200;++i){
            gallery.update(renderer,{onlineReq},i*20);
            if(gallery.finished(onlineReq))return gallery.draw(renderer,onlineReq,0,0,120,180,i*20,true);
            std::this_thread::sleep_for(std::chrono::milliseconds(20));
        }return false;
    };
    if(!awaitRom(true)||!std::filesystem::is_regular_file(remote/"rom-artwork-cache"/rom_artwork::cacheKey(onlineReq)))return 27;
    if(!awaitRom(false))return 28;
    SDL_DestroyRenderer(renderer);SDL_FreeSurface(surface);SDL_Quit();
    // The second load must work with a disabled downloader, from the cached bytes.
    setenv("PATH","/nonexistent",1);
    {artwork::Loader l(cache);if(!await(l))return 15;}
    std::cout<<"WebP, PNG, invalid input, URL allowlist, asynchronous fetch and offline cache: PASS\n";
}
