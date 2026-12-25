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
    struct Result {std::string key;artwork::Image image;};
    struct Tile {std::unique_ptr<artwork::Texture> texture;Uint32 touched;};
    fs::path app_,muos_,dir_;bool network_;
    std::atomic<bool> stop_{false};std::mutex mutex_;std::condition_variable changed_;
    std::optional<Request> request_;std::optional<Result> result_;std::thread thread_;
    std::map<std::string,Tile> tiles_;std::string pending_;std::vector<Request> wanted_;Uint32 since_=0;
    int fetchAttempt(const std::string& url,const fs::path& file,bool ipv4){
        // Fixed public thumbnail service only, never provider-supplied URLs,
        // cookies, AJAX steps, redirects, or ROM data.
        std::vector<std::string> args={"curl","--disable","--fail","--silent","--proto","=https",
            "--connect-timeout","4","--max-time","8","--max-filesize",std::to_string(artwork::MaxFile),
            "-o",file.string(),url};
        if(ipv4)args.insert(args.begin()+2,"-4");
        std::vector<char*> argv;for(auto& x:args)argv.push_back(x.data());argv.push_back(nullptr);
        pid_t pid;if(posix_spawnp(&pid,"curl",nullptr,nullptr,argv.data(),environ)!=0)return -1;
        int status=0;
        for(;;){
            auto r=waitpid(pid,&status,WNOHANG);
            if(r==pid)return WIFEXITED(status)?WEXITSTATUS(status):-1;
            if(r<0&&errno!=EINTR)return -1;
            if(stop_){kill(pid,SIGTERM);while(waitpid(pid,&status,0)<0&&errno==EINTR){}return -1;}
            std::this_thread::sleep_for(std::chrono::milliseconds(30));
        }
    }
    bool fetch(const std::string& url,const fs::path& file){
        // muOS networks with broken IPv6/DNS can time out before fetching art.
        // Prefer IPv4; only retry address/connect/timeouts without forcing IPv4.
        const int rc=fetchAttempt(url,file,true);
        if(rc==0)return true;
        return !stop_&&(rc==6||rc==7||rc==28)&&fetchAttempt(url,file,false)==0;
    }
    artwork::Image load(const Request& req){
        auto im=local(app_,muos_,req);if(im.w)return im;
        if(req.key().empty())return {};
        const auto target=dir_/cacheKey(req);
        im=readImage(dir_,target);if(im.w||!network_||stop_)return im;
        auto candidates=urls(req);if(candidates.empty())return {};
        std::error_code ec;fs::create_directories(dir_,ec);
        if(ec||fs::is_symlink(dir_,ec)||!fs::is_directory(dir_,ec))return {};
        auto tmp=(dir_/".fetch.XXXXXX").string();std::vector<char> p(tmp.begin(),tmp.end());p.push_back(0);
        int fd=mkstemp(p.data());if(fd<0)return {};close(fd);fs::path scratch(p.data());
        for(const auto& url:candidates){if(stop_)break;if(fetch(url,scratch)){im=artwork::decode(scratch);if(im.w)break;}}
        if(im.w){
            uintmax_t total=0;size_t count=0;
            for(fs::directory_iterator it(dir_,ec),end;!ec&&it!=end;it.increment(ec)){
                if(it->path().extension()==".cover"&&it->is_regular_file(ec)&&!it->is_symlink(ec)){total+=it->file_size(ec);++count;}
            }
            if(!ec&&total+fs::file_size(scratch,ec)<=64*1024*1024&&count<512&&!ec)fs::rename(scratch,target,ec);
        }
        fs::remove(scratch,ec);return im;
    }
    void run(){
        while(!stop_){
            Request req;
            {std::unique_lock<std::mutex> l(mutex_);changed_.wait(l,[&]{return stop_||request_.has_value();});if(stop_)break;req=std::move(*request_);request_.reset();}
            artwork::Image im;try{im=load(req);}catch(...){}
            std::lock_guard<std::mutex> l(mutex_);result_=Result{req.key(),std::move(im)};
        }
    }
public:
    explicit Gallery(fs::path app,bool network=true,fs::path muos="/run/muos/storage/info/catalogue"):
        app_(std::move(app)),muos_(std::move(muos)),dir_(app_/"rom-artwork-cache"),network_(network),thread_([this]{run();}){}
    ~Gallery(){stop_=true;changed_.notify_all();thread_.join();}
    void update(SDL_Renderer* r,const std::vector<Request>& wanted,Uint32 now){
        if(wanted!=wanted_){wanted_=wanted;since_=now;}
        if(!pending_.empty()){
            std::optional<Result> result;
            {std::lock_guard<std::mutex> l(mutex_);if(result_)result=std::move(result_);result_.reset();}
            if(result){
                auto t=std::make_unique<artwork::Texture>();
                if(result->image.w)t->set(r,result->image,now);
                tiles_[result->key]={std::move(t),now};pending_.clear();
                if(tiles_.size()>12){
                    auto it=std::min_element(tiles_.begin(),tiles_.end(),[](const auto&a,const auto&b){return a.second.touched<b.second.touched;});tiles_.erase(it);
                }
            }
        }
        for(const auto& req:wanted_)if(auto it=tiles_.find(req.key());it!=tiles_.end())it->second.touched=now;
        if(!pending_.empty()||now-since_<120)return;
        for(const auto& req:wanted_)if(!req.key().empty()&&!tiles_.count(req.key())){
            std::lock_guard<std::mutex> l(mutex_);pending_=req.key();request_=req;changed_.notify_one();break;
        }
    }
    bool draw(SDL_Renderer* r,const Request& req,int x,int y,int w,int h,Uint32 now,bool still){
        auto it=tiles_.find(req.key());if(it==tiles_.end()||!it->second.texture->ready())return false;
        it->second.texture->draw(r,x,y,w,h,now,still);return true;
    }
    bool finished(const Request& req)const{return tiles_.count(req.key())!=0;}
};
}
