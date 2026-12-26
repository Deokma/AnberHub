#pragma once
#include "artwork.hpp"
#include "rom_title_match.hpp"
#include <iomanip>
#include <sstream>
#include <string_view>

namespace rom_artwork {
namespace fs=std::filesystem;
struct Platform {const char* muos;const char* libretro;};
inline std::optional<Platform> platform(const std::string& id){
    static const std::map<std::string,Platform> all={
        {"nes",{"Nintendo NES - Famicom","Nintendo - Nintendo Entertainment System"}},
        {"snes",{"Nintendo SNES - SFC","Nintendo - Super Nintendo Entertainment System"}},
        {"gb",{"Nintendo Game Boy","Nintendo - Game Boy"}},
        {"gbc",{"Nintendo Game Boy Color","Nintendo - Game Boy Color"}},
        {"gba",{"Nintendo Game Boy Advance","Nintendo - Game Boy Advance"}},
        {"megadrive",{"Sega Mega Drive - Genesis","Sega - Mega Drive - Genesis"}},
        {"segacd",{"Sega Mega CD - Sega CD","Sega - Mega-CD - Sega CD"}},
        {"sega32x",{"Sega 32X","Sega - 32X"}},
        {"psx",{"Sony PlayStation","Sony - PlayStation"}},
        {"nds",{"Nintendo DS","Nintendo - Nintendo DS"}},
        {"psp",{"Sony PlayStation Portable","Sony - PlayStation Portable"}},
        {"n64",{"Nintendo N64","Nintendo - Nintendo 64"}},
        {"dreamcast",{"Sega Dreamcast","Sega - Dreamcast"}},
        {"mame",{"Arcade","MAME"}},
        {"fbneo",{"Arcade","FBNeo - Arcade Games"}},
        {"pico8",{"PICO-8",""}},{"scummvm",{"ScummVM","ScummVM"}},
        {"doom",{"Doom",""}},{"pcengine",{"NEC PC Engine","NEC - PC Engine - TurboGrafx 16"}},
        {"ngpc",{"SNK Neo Geo Pocket - Color","SNK - Neo Geo Pocket Color"}},
        {"wonderswan",{"Bandai WonderSwan Color","Bandai - WonderSwan"}},
        {"vb",{"Nintendo Virtual Boy","Nintendo - Virtual Boy"}}
    };
    auto it=all.find(id);return it==all.end()?std::nullopt:std::optional<Platform>(it->second);
}
inline std::string name(std::string value,bool installed){
    if(value.empty()||value.size()>240||std::any_of(value.begin(),value.end(),[](unsigned char c){return c<32||c==127;}))return {};
    // Never use an untrusted title as a path. RetroArch's public naming convention
    // replaces the same reserved characters with underscores.
    for(char& c:value)if(std::string_view("&*/:\x60<>?\\|").find(c)!=std::string_view::npos)c='_';
    if(installed){auto p=value.rfind('.');if(p!=std::string::npos&&p>0)value.resize(p);}
    if(value.empty()||value=="."||value==".."||value.front()=='.'||value.back()=='.')return {};
    return value;
}
struct Request {
    std::string system,title;bool installed=false;
    std::string key()const {auto n=name(title,installed);return platform(system)&&!n.empty()?system+"\n"+n:"";}
    bool operator==(const Request& o)const {return key()==o.key();}
};
inline std::string escape(std::string_view v){
    static constexpr char hex[]="0123456789ABCDEF";
    std::string out;
    for(unsigned char c:v){
        if((c>='a'&&c<='z')||(c>='A'&&c<='Z')||(c>='0'&&c<='9')||c=='-'||c=='_'||c=='.'||c=='~')out+=char(c);
        else{out+='%';out+=hex[c>>4];out+=hex[c&15];}
    }return out;
}
inline std::vector<std::string> urls(const Request& req){
    auto p=platform(req.system);auto n=name(req.title,req.installed);
    if(!p||!p->libretro[0]||n.empty())return {};
    std::string repo=p->libretro;std::replace(repo.begin(),repo.end(),' ','_');
    auto root="https://raw.githubusercontent.com/libretro-thumbnails/"+escape(repo)+"/master/Named_Boxarts/";
    std::vector<std::string> out;
    auto append=[&](const std::string& title){auto u=root+escape(title)+".png";if(std::find(out.begin(),out.end(),u)==out.end())out.push_back(std::move(u));};
    // Match canonical public filenames by title and region before making any
    // network request. This is separate from the user's ROM source entirely.
    for(const auto& match:rom_title_match::candidates(req.system,n))append(match);
    if(!out.empty())return out;
    // Deterministic fallback for new/unindexed titles, never fuzzy matching.
    append(n);
    if(n.find('(')==std::string::npos&&n.find('[')==std::string::npos){
        append(n+" (USA)");append(n+" (World)");
    }
    return out;
}
inline std::string cacheKey(const Request& req){
    std::uint64_t h=14695981039346656037ull;
    for(unsigned char c:req.key()){h^=c;h*=1099511628211ull;}
    std::ostringstream s;s<<std::hex<<std::setw(16)<<std::setfill('0')<<h;return req.system+"-"+s.str()+".cover";
}
inline bool within(const fs::path& root,const fs::path& p){
    std::error_code ec;
    auto r=fs::canonical(root,ec);if(ec)return false;
    auto f=fs::canonical(p,ec);if(ec)return false;
    auto rel=f.lexically_relative(r);
    return !rel.empty()&&!rel.is_absolute()&&*rel.begin()!="..";
}
inline artwork::Image readImage(const fs::path& root,const fs::path& p){
    std::error_code ec;
    auto st=fs::symlink_status(p,ec);
    return !ec&&fs::is_regular_file(st)&&within(root,p)?artwork::decode(p):artwork::Image{};
}
inline artwork::Image local(const fs::path& app,const fs::path& muos,const Request& req){
    auto p=platform(req.system);auto n=name(req.title,req.installed);
    if(!p||n.empty())return {};
    std::vector<std::string> names={n};
    // muOS uses the real base filename; it may contain '&' on exFAT.
    auto raw=req.title;
    if(req.installed){auto dot=raw.rfind('.');if(dot!=std::string::npos&&dot>0)raw.resize(dot);}
    if(raw!=n&&!raw.empty()&&raw.size()<=240&&raw.find_first_of("/\\:") == std::string::npos&&raw.front()!='.'&&raw!=".."&&
       std::none_of(raw.begin(),raw.end(),[](unsigned char c){return c<32||c==127;}))names.insert(names.begin(),raw);
    auto own=app/"rom-artwork",box=muos/p->muos/"box";
    for(auto root:{own/req.system,box/"640x480",box}){
        for(const auto& title:names)for(auto ext:{".png",".jpg",".jpeg",".webp"}){
            auto im=readImage(root,root/(title+ext));if(im.w)return im;
        }
    }
    return {};
}
class Gallery {
    struct Tile {std::unique_ptr<artwork::Texture> texture;Uint32 touched,attempted;};
    fs::path app_,muos_,dir_;bool network_;
    artwork::DiskBudget budget_;
    std::map<std::string,Tile> tiles_;
    artwork::Image load(const Request& req,const std::atomic<bool>& stop){
        auto im=local(app_,muos_,req);if(im.w)return im;
        if(req.key().empty())return {};
        const auto target=dir_/cacheKey(req);
        im=readImage(dir_,target);if(im.w||!network_||stop)return im;
        auto candidates=urls(req);if(candidates.empty())return {};
        std::error_code ec;fs::create_directories(dir_,ec);
        if(ec||fs::is_symlink(dir_,ec)||!fs::is_directory(dir_,ec))return {};
        artwork::Scratch tmp(dir_);if(tmp.path().empty())return {};
        const fs::path scratch=tmp.path();
        for(const auto& url:candidates){
            if(stop)break;
            if(artwork::downloadPublicImage(url,scratch,stop)&&!stop){
                im=artwork::decode(scratch);
                if(im.w)break;
            }
        }
        if(im.w&&!stop)budget_.commit(scratch,target);
        return im;
    }
    artwork::BatchLoader<Request> jobs_;
public:
    explicit Gallery(fs::path app,bool network=true,fs::path muos="/run/muos/storage/info/catalogue"):
        app_(std::move(app)),muos_(std::move(muos)),dir_(app_/"rom-artwork-cache"),network_(network),
        jobs_([this](const Request& req,const std::atomic<bool>& stop){return load(req,stop);}){}
    void update(SDL_Renderer* r,const std::vector<Request>& wanted,Uint32 now){
        std::vector<std::pair<std::string,Request>> missing;
        std::set<std::string> protect;
        for(const auto& req:wanted){
            const auto key=req.key();
            if(key.empty()||protect.size()>=artwork::BatchLoader<Request>::BatchLimit||!protect.insert(key).second)continue;
            if(auto it=tiles_.find(key);it!=tiles_.end()){
                auto& tile=it->second;
                tile.touched=now;
                if(tile.texture->ready()||Uint32(now-tile.attempted)<60000)continue;
                tiles_.erase(it);
            }
            if(auto im=jobs_.take(key)){
                auto t=std::make_unique<artwork::Texture>();if(im->w)t->set(r,*im,now);
                tiles_[key]={std::move(t),now,now};
            }else missing.emplace_back(key,req);
        }
        while(tiles_.size()>24){
            auto victim=tiles_.end();
            for(auto it=tiles_.begin();it!=tiles_.end();++it)
                if(!protect.count(it->first)&&(victim==tiles_.end()||Uint32(now-it->second.touched)>Uint32(now-victim->second.touched)))victim=it;
            if(victim==tiles_.end())break;tiles_.erase(victim);
        }
        jobs_.request(missing);
    }
    bool draw(SDL_Renderer* r,const Request& req,int x,int y,int w,int h,Uint32 now,bool still){
        auto it=tiles_.find(req.key());if(it==tiles_.end()||!it->second.texture->ready())return false;
        it->second.texture->draw(r,x,y,w,h,now,still);return true;
    }
    bool finished(const Request& req)const{return tiles_.count(req.key())!=0;}
};
}
