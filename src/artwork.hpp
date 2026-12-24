#pragma once
#include <SDL.h>
#include <webp/decode.h>
#define STBI_ONLY_JPEG
#define STBI_ONLY_PNG
#define STBI_NO_STDIO
#define STBI_MAX_DIMENSIONS 2048
#define STB_IMAGE_IMPLEMENTATION
#include "stb_image.h"
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <filesystem>
#include <fstream>
#include <mutex>
#include <memory>
#include <map>
#include <optional>
#include <regex>
#include <spawn.h>
#include <thread>
#include <unistd.h>
#include <sys/wait.h>
#include <signal.h>
#include "artwork_urls.hpp"
extern char **environ;
namespace artwork {
namespace fs=std::filesystem;
constexpr size_t MaxFile=2*1024*1024;
struct Image {int w=0,h=0;std::vector<uint8_t> pixels;};
inline Image decode(const fs::path& path) {
    std::error_code ec; auto n=fs::file_size(path,ec);
    if(ec||n<12||n>MaxFile)return {};
    std::vector<uint8_t> bytes(n);std::ifstream in(path,std::ios::binary);
    if(!in.read(reinterpret_cast<char*>(bytes.data()),n))return {};
    int w=0,h=0,c=0;std::vector<uint8_t> raw;
    bool webp=WebPGetInfo(bytes.data(),bytes.size(),&w,&h)!=0;
    if(!webp&&!stbi_info_from_memory(bytes.data(),int(n),&w,&h,&c))return {};
    if(w<1||h<1||w>2048||h>2048||uint64_t(w)*h>4*1024*1024)return {};
    if(webp){
        raw.resize(size_t(w)*h*4);
        if(!WebPDecodeRGBAInto(bytes.data(),n,raw.data(),raw.size(),w*4))return {};
    }else{
        int dw=0,dh=0;auto *p=stbi_load_from_memory(bytes.data(),int(n),&dw,&dh,&c,4);
        if(!p||dw!=w||dh!=h){stbi_image_free(p);return {};}
        raw.assign(p,p+size_t(w)*h*4);stbi_image_free(p);
    }
    const float scale=std::min(1.0f,256.0f/std::max(w,h));
    Image im;im.w=std::max(1,int(w*scale));im.h=std::max(1,int(h*scale));im.pixels.resize(size_t(im.w)*im.h*4);
    for(int y=0;y<im.h;y++)for(int x=0;x<im.w;x++){
        auto src=(size_t(y)*h/im.h*w+size_t(x)*w/im.w)*4;
        auto dst=(size_t(y)*im.w+x)*4;
        std::copy_n(raw.data()+src,4,im.pixels.data()+dst);
    }
    return im;
}
inline std::string urlFor(const std::string& id){
    static const std::regex ob("ob:[A-Za-z0-9_-]{1,100}");
    if(std::regex_match(id,ob))return "https://oldbits.net/media/covers/"+id.substr(3)+"_lb.webp";
    auto it=std::lower_bound(std::begin(pmArt),std::end(pmArt),id,[](const ArtUrl& a,const std::string& b){return a.id<std::string_view(b);});
    return it!=std::end(pmArt)&&it->id==id?it->url:"";
}
inline bool validId(const std::string& id){
    static const std::regex r("(ob:[A-Za-z0-9_-]{1,100}|pm:[A-Za-z0-9._+-]{1,100}\\.zip)");
    return std::regex_match(id,r);
}
class Loader {
    struct Result {std::string id;Image image;};
    fs::path dir_;std::atomic<bool> stop_{false};std::mutex mutex_;std::condition_variable changed_;
    std::string pending_;std::optional<Result> result_;std::thread thread_;
    bool download(const std::string& url,const fs::path& path){
        std::vector<std::string> args={"curl","--fail","--silent","--show-error","--proto","=https","--proto-redir","=https","--location","--connect-timeout","3","--max-time","8","--max-filesize",std::to_string(MaxFile),"-o",path.string(),url};
        std::vector<char*> argv;for(auto& a:args)argv.push_back(a.data());argv.push_back(nullptr);
        pid_t pid;if(posix_spawnp(&pid,"curl",nullptr,nullptr,argv.data(),environ)!=0)return false;
        int status=0;for(;;){auto r=waitpid(pid,&status,WNOHANG);if(r==pid)return WIFEXITED(status)&&WEXITSTATUS(status)==0;if(r<0&&errno!=EINTR)return false;
            if(stop_){kill(pid,SIGTERM);while(waitpid(pid,&status,0)<0&&errno==EINTR){}return false;}
            std::this_thread::sleep_for(std::chrono::milliseconds(30));}
    }
    Image load(const std::string& id) {
        auto url=urlFor(id);if(url.empty()||!validId(id))return {};
        std::error_code ec;fs::create_directories(dir_,ec);if(ec||fs::is_symlink(dir_,ec)||!fs::is_directory(dir_,ec))return {};
        auto key=id;std::replace(key.begin(),key.end(),':','_');
        auto target=dir_/(key+".cover");
        if(fs::is_regular_file(target,ec)&&!fs::is_symlink(target,ec)){auto im=decode(target);if(im.w)return im;}
        auto tmp=(dir_/".fetch.XXXXXX").string();std::vector<char> pattern(tmp.begin(),tmp.end());pattern.push_back(0);
        int fd=mkstemp(pattern.data());if(fd<0)return {};close(fd);fs::path scratch(pattern.data());
        Image im;if(download(url,scratch))im=decode(scratch);
        // Keep only a finite app-owned cache; no eviction of unrelated files.
        if(im.w){uintmax_t total=0;size_t count=0;for(fs::directory_iterator it(dir_,ec),end;!ec&&it!=end;it.increment(ec)){
            if(it->path().extension()==".cover"&&it->is_regular_file(ec)&&!it->is_symlink(ec)){total+=it->file_size(ec);++count;}}
            if(!ec&&total+fs::file_size(scratch,ec)<=64*1024*1024&&count<512&&!ec)fs::rename(scratch,target,ec);
        }
        fs::remove(scratch,ec);return im;
    }
    void run(){
        while(!stop_){std::string id;{std::unique_lock<std::mutex> l(mutex_);changed_.wait(l,[&]{return stop_||!pending_.empty();});if(stop_)break;id=std::move(pending_);pending_.clear();}
            Image im;try{im=load(id);}catch(...){}std::lock_guard<std::mutex> l(mutex_);result_=Result{id,std::move(im)};
        }
    }
public:
    explicit Loader(fs::path p):dir_(std::move(p)),thread_([this]{run();}){}
    ~Loader(){stop_=true;changed_.notify_all();thread_.join();}
    void request(const std::string& id){std::lock_guard<std::mutex> l(mutex_);pending_=id;changed_.notify_one();}
    std::optional<Image> take(const std::string& id){
        std::lock_guard<std::mutex> l(mutex_);if(!result_)return std::nullopt;
        if(result_->id!=id){result_.reset();return std::nullopt;}
        auto im=std::move(result_->image);result_.reset();return im;
    }
};
class Texture {
    SDL_Texture* p_=nullptr;int w_=0,h_=0; Uint32 since_=0;
public:
    ~Texture(){clear();}
    void clear(){if(p_)SDL_DestroyTexture(p_);p_=nullptr;w_=h_=0;}
    bool ready()const{return p_!=nullptr;}
    void set(SDL_Renderer*r,const Image& im,Uint32 now){clear();if(!im.w)return;
        p_=SDL_CreateTexture(r,SDL_PIXELFORMAT_RGBA32,SDL_TEXTUREACCESS_STATIC,im.w,im.h);
        if(!p_)return;if(SDL_UpdateTexture(p_,nullptr,im.pixels.data(),im.w*4)!=0){clear();return;}
        SDL_SetTextureBlendMode(p_,SDL_BLENDMODE_BLEND);w_=im.w;h_=im.h;since_=now;
    }
    void draw(SDL_Renderer*r,int x,int y,int w,int h,Uint32 now,bool still=false){
        if(!p_)return;float s=std::min(float(w)/w_,float(h)/h_);
        int dw=std::max(1,int(w_*s)),dh=std::max(1,int(h_*s));SDL_Rect dst{x+(w-dw)/2,y+(h-dh)/2,dw,dh};
        SDL_SetTextureAlphaMod(p_,still?255:Uint8(std::min(180u,now-since_)*255u/180u));
        SDL_RenderCopy(r,p_,nullptr,&dst);
    }
};
// At most 12 decoded GPU thumbnails and one asynchronous worker. No synchronous
// disk or network requests in the frame loop, even when browsing a cover grid.
class Gallery {
    struct Tile {std::unique_ptr<Texture> texture;Uint32 touched;};
    Loader loader_;
    std::map<std::string,Tile> tiles_;
    std::string pending_;
    std::vector<std::string> wanted_;
    Uint32 since_=0;
public:
    explicit Gallery(fs::path dir):loader_(std::move(dir)){}
    void update(SDL_Renderer* r,const std::vector<std::string>& wanted,Uint32 now){
        if(wanted!=wanted_){wanted_=wanted;since_=now;}
        if(!pending_.empty()){
            if(auto im=loader_.take(pending_)){
                auto t=std::make_unique<Texture>();if(im->w)t->set(r,*im,now);
                tiles_[pending_]={std::move(t),now};pending_.clear();
                if(tiles_.size()>12){
                    auto it=std::min_element(tiles_.begin(),tiles_.end(),[](const auto&a,const auto&b){return a.second.touched<b.second.touched;});
                    tiles_.erase(it);
                }
            }
        }
        for(const auto& id:wanted_)if(auto it=tiles_.find(id);it!=tiles_.end())it->second.touched=now;
        if(!pending_.empty()||now-since_<150)return;
        for(const auto& id:wanted_)if(validId(id)&&!tiles_.count(id)){pending_=id;loader_.request(id);break;}
    }
    bool draw(SDL_Renderer* r,const std::string& id,int x,int y,int w,int h,Uint32 now,bool still){
        auto it=tiles_.find(id);if(it==tiles_.end()||!it->second.texture->ready())return false;
        it->second.texture->draw(r,x,y,w,h,now,still);return true;
    }
};
} // namespace artwork
