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
    auto await=[&](artwork::Loader& l,const std::string& id){
        l.request(id);
        for(int i=0;i<200;i++){if(auto im=l.take(id))return im->w>0;std::this_thread::sleep_for(std::chrono::milliseconds(20));}
        return false;
    };
    {artwork::Loader l(cache);if(!await(l,"ob:alienhominid")||!await(l,"pm:sprout.zip"))return 13;}
    if(!std::filesystem::is_regular_file(cache/"ob_alienhominid.cover")||!std::filesystem::is_regular_file(cache/"pm_sprout.zip.cover"))return 14;
    // Three simultaneous jobs must all start before release, and keyed results
    // must survive out-of-order completion. Changing the page discards stale queued work.
    {
        std::atomic<int> active{0},started{0},peak{0};
        std::atomic<bool> release{false};
        artwork::BatchLoader<std::string> batch([&](const std::string&,const std::atomic<bool>& stop){
            int n=++active;int prior=peak;
            while(n>prior&&!peak.compare_exchange_weak(prior,n)){}
            ++started;
            while(!stop&&!release)std::this_thread::sleep_for(std::chrono::milliseconds(2));
            --active;return artwork::Image{1,1,{1,2,3,255}};
        });
        batch.request({{"a","a"},{"b","b"},{"c","c"},{"discard","discard"},{"b","b"}});
        for(int i=0;i<500&&started<3;++i)std::this_thread::sleep_for(std::chrono::milliseconds(2));
        if(started!=3||peak!=3)return 33;
        batch.request({{"a","a"},{"b","b"},{"c","c"},{"d","d"},{"e","e"}});
        release=true;
        for(const auto& id:{"e","c","a","d","b"}){
            bool ok=false;
            for(int i=0;i<500;++i){if(auto im=batch.take(id)){ok=im->w==1;break;}std::this_thread::sleep_for(std::chrono::milliseconds(2));}
            if(!ok)return 34;
        }
        if(started!=5||batch.take("discard"))return 35;
    }
    {
        std::atomic<int> busy{0},cancelled{0};
        artwork::BatchLoader<int> batch([&](int n,const std::atomic<bool>& stop){
            if(n==1){
                ++busy;
                while(!stop)std::this_thread::sleep_for(std::chrono::milliseconds(2));
                ++cancelled;
            }
            return artwork::Image{n,n,{}};
        });
        batch.request({{"a",1},{"b",1},{"c",1}});
        for(int i=0;i<500&&busy<3;++i)std::this_thread::sleep_for(std::chrono::milliseconds(2));
        if(busy!=3)return 36;
        batch.request({{"new",2}});
        for(int i=0;i<500&&cancelled<3;++i)std::this_thread::sleep_for(std::chrono::milliseconds(2));
        if(cancelled!=3||batch.take("a"))return 37;
    }
    {
        std::atomic<int> starts{0};
        std::atomic<bool> unblock{false};
        artwork::BatchLoader<int> batch([&](int,const std::atomic<bool>& stop){
            if(++starts==1){
                while(!unblock&&!stop)std::this_thread::sleep_for(std::chrono::milliseconds(1));
                while(!unblock)std::this_thread::sleep_for(std::chrono::milliseconds(1));
                return artwork::Image{};
            }
            return artwork::Image{1,1,{1,2,3,255}};
        });
        batch.request({{"again",0}});
        for(int i=0;i<500&&!starts;++i)std::this_thread::sleep_for(std::chrono::milliseconds(2));
        if(!starts){unblock=true;return 42;}
        batch.request({});
        batch.request({{"again",0}});
        unblock=true;
        std::optional<artwork::Image> im;
        for(int i=0;i<500&&!im;++i){
            im=batch.take("again");
            std::this_thread::sleep_for(std::chrono::milliseconds(2));
        }
        if(!im||!im->w||starts!=2)return 43;
    }
    {
        auto dir=fixture/"budget";std::filesystem::create_directories(dir);
        for(int i=0;i<511;++i)std::ofstream(dir/(std::to_string(i)+".cover"))<<"x";
        artwork::DiskBudget budget;
        auto scratch=dir/"scratch";
        std::ofstream(scratch)<<"ok";
        budget.commit(scratch,dir/"last.cover");
        std::ofstream(scratch)<<"extra";
        budget.commit(scratch,dir/"overflow.cover");
        if(!std::filesystem::exists(dir/"last.cover")||std::filesystem::exists(dir/"overflow.cover"))return 38;
    }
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
    {
        rom_artwork::Gallery retry(fixture,false,fixture/"muos");
        Request missing{"nes","Restored.nes",true};
        for(int i=0;i<200&&!retry.finished(missing);++i){
            retry.update(renderer,{missing},10);
            std::this_thread::sleep_for(std::chrono::milliseconds(5));
        }
        if(!retry.finished(missing))return 39;
        std::filesystem::copy_file(argv[2],file.parent_path()/"Restored.png");
        retry.update(renderer,{missing},50000);
        if(!retry.finished(missing))return 40;
        for(int i=0;i<200;++i){
            retry.update(renderer,{missing},60010);
            if(retry.finished(missing))break;
            std::this_thread::sleep_for(std::chrono::milliseconds(5));
        }
        if(!retry.draw(renderer,missing,0,0,80,80,60010,true))return 41;
    }
    SDL_DestroyRenderer(renderer);SDL_FreeSurface(surface);SDL_Quit();
    // The second load must work with a disabled downloader, from the cached bytes.
    setenv("PATH","/nonexistent",1);
    {artwork::Loader l(cache);if(!await(l,"ob:alienhominid")||!await(l,"pm:sprout.zip"))return 15;}
    std::cout<<"WebP, PNG, invalid input, URL allowlist, asynchronous fetch and offline cache: PASS\n";
}
