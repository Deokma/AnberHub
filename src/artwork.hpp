#pragma once
#include <SDL.h>
#include <webp/decode.h>
#define STBI_ONLY_JPEG
#define STBI_ONLY_PNG
#define STBI_NO_STDIO
#define STBI_MAX_DIMENSIONS 2048
#define STB_IMAGE_IMPLEMENTATION
#include "stb_image.h"
#include <algorithm>
#include <cerrno>
#include <atomic>
#include <vector>
#include <chrono>
#include <condition_variable>
#include <filesystem>
#include <fstream>
#include <mutex>
#include <memory>
#include <map>
#include <set>
#include <functional>
#include <deque>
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
    std::unique_ptr<stbi_uc,decltype(&stbi_image_free)> decoded(nullptr,stbi_image_free);
    bool webp=WebPGetInfo(bytes.data(),bytes.size(),&w,&h)!=0;
    if(!webp&&!stbi_info_from_memory(bytes.data(),int(n),&w,&h,&c))return {};
    if(w<1||h<1||w>2048||h>2048||uint64_t(w)*h>4*1024*1024)return {};
    if(webp){
        raw.resize(size_t(w)*h*4);
        if(!WebPDecodeRGBAInto(bytes.data(),n,raw.data(),raw.size(),w*4))return {};
    }else{
        int dw=0,dh=0;auto *p=stbi_load_from_memory(bytes.data(),int(n),&dw,&dh,&c,4);
        if(!p||dw!=w||dh!=h){stbi_image_free(p);return {};}
        decoded.reset(p);
    }
    const auto* pixels=webp?raw.data():decoded.get();
    const float scale=std::min(1.0f,256.0f/std::max(w,h));
    Image im;im.w=std::max(1,int(w*scale));im.h=std::max(1,int(h*scale));im.pixels.resize(size_t(im.w)*im.h*4);
    for(int y=0;y<im.h;y++)for(int x=0;x<im.w;x++){
        auto src=(size_t(y)*h/im.h*w+size_t(x)*w/im.w)*4;
        auto dst=(size_t(y)*im.w+x)*4;
        std::copy_n(pixels+src,4,im.pixels.data()+dst);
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
// Only callers with public artwork URLs use this helper. Keep the two
// catalogues and ROM artwork on the same bounded network policy.
inline int downloadAttempt(const std::string& url,const fs::path& path,const std::atomic<bool>& stop,bool ipv4,bool redirects){
    std::vector<std::string> args={"curl","--disable","--fail","--silent","--proto","=https",
        "--connect-timeout","4","--max-time","8","--max-filesize",std::to_string(MaxFile)};
    if(ipv4)args.insert(args.begin()+2,"-4");
    if(redirects)args.insert(args.end(),{"--proto-redir","=https","--location","--max-redirs","3"});
    args.insert(args.end(),{"-o",path.string(),url});
    std::vector<char*> argv;for(auto& a:args)argv.push_back(a.data());argv.push_back(nullptr);
    pid_t pid;if(posix_spawnp(&pid,"curl",nullptr,nullptr,argv.data(),environ)!=0)return -1;
    int status=0;
    const auto deadline=std::chrono::steady_clock::now()+std::chrono::seconds(10);
    for(;;){
        auto r=waitpid(pid,&status,WNOHANG);
        if(r==pid)return WIFEXITED(status)?WEXITSTATUS(status):-1;
        if(r<0&&errno!=EINTR)return -1;
        // This child can only write the disposable image scratch file.
        if(stop||std::chrono::steady_clock::now()>=deadline){
            kill(pid,SIGKILL);
            while(waitpid(pid,&status,0)<0&&errno==EINTR){}
            return -1;
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(30));
    }
}
inline bool downloadPublicImage(const std::string& url,const fs::path& path,const std::atomic<bool>& stop,bool redirects=false){
    if(stop)return false;
    // Handheld DNS can stall without -4. Retry normally only on network errors;
    // never retry HTTP refusals or change TLS verification.
    const int rc=downloadAttempt(url,path,stop,true,redirects);
    if(rc==0)return true;
    return !stop&&(rc==6||rc==7||rc==28)&&downloadAttempt(url,path,stop,false,redirects)==0;
}
// A small priority batch, not a thread per game. Results are keyed and retained
// until consumed; changing pages drops queued work which is no longer visible.
template<class Request>
class BatchLoader {
    using Job=std::pair<std::string,Request>;
    std::function<Image(const Request&,const std::atomic<bool>&)> load_;
    std::atomic<bool> stop_{false};
    std::mutex mutex_;
    std::condition_variable changed_;
    std::deque<Job> pending_;
    std::set<std::string> wanted_;
    std::map<std::string,std::atomic<bool>> active_;
    std::vector<std::string> order_;
    void shutdown(){
        {
            std::lock_guard<std::mutex> l(mutex_);
            stop_=true;
            for(auto& job:active_)job.second=true;
        }
        changed_.notify_all();
        for(auto& t:threads_)t.join();
    }
    std::map<std::string,Image> results_;
    std::vector<std::thread> threads_;
    void run(){
        for(;;){
            Job job;std::atomic<bool>* cancelled;
            {std::unique_lock<std::mutex> l(mutex_);
                changed_.wait(l,[&]{return stop_||!pending_.empty();});
                if(stop_)return;
                job=std::move(pending_.front());pending_.pop_front();
                // Only this worker erases the node, so it remains stable while loading.
                cancelled=&active_.try_emplace(job.first,false).first->second;
            }
            Image im;try{im=load_(job.second,*cancelled);}catch(...){}
            std::lock_guard<std::mutex> l(mutex_);
            const bool interrupted=*cancelled;
            active_.erase(job.first);
            if(stop_||!wanted_.count(job.first))continue;
            // A fast A -> B -> A page change may re-request a cancelled job
            // before curl exits. Retry it once, without caching an empty result.
            if(interrupted)pending_.push_front(std::move(job));
            else results_.emplace(job.first,std::move(im));
        }
    }
public:
    static constexpr size_t Workers=3, BatchLimit=16;
    explicit BatchLoader(decltype(load_) load):load_(std::move(load)){
        try{for(size_t i=0;i<Workers;++i)threads_.emplace_back([this]{run();});}
        catch(const std::system_error&){/* Use the workers that could start. */}
        catch(...){shutdown();throw;}
    }
    ~BatchLoader(){shutdown();}
    void request(const std::vector<Job>& jobs){
        std::lock_guard<std::mutex> l(mutex_);
        if(threads_.empty()||(jobs.empty()&&wanted_.empty()))return;
        if(!jobs.empty()&&jobs.size()==order_.size()&&
           std::equal(jobs.begin(),jobs.end(),order_.begin(),[](const auto& job,const auto& id){return job.first==id;}))return;
        order_.clear();wanted_.clear();pending_.clear();
        for(const auto& job:jobs){
            if(wanted_.size()>=BatchLimit)break;
            if(job.first.empty()||!wanted_.insert(job.first).second)continue;
            order_.push_back(job.first);
            if(!active_.count(job.first)&&!results_.count(job.first))pending_.push_back(job);
        }
        for(auto& job:active_)if(!wanted_.count(job.first))job.second=true;
        for(auto it=results_.begin();it!=results_.end();){
            if(!wanted_.count(it->first))it=results_.erase(it);else ++it;
        }
        if(!pending_.empty())changed_.notify_all();
    }
    std::optional<Image> take(const std::string& key){
        std::lock_guard<std::mutex> l(mutex_);
        if(threads_.empty())return Image{};
        auto it=results_.find(key);if(it==results_.end())return {};
        order_.clear();
        auto im=std::move(it->second);results_.erase(it);return im;
    }
};
// One scan on the first write per gallery. Only account for successful renames.
// A full cache still permits in-memory artwork. Never delete unrelated files.
class DiskBudget {
    std::mutex mutex_;
    bool initialized_=false;
    uintmax_t bytes_=0;
    size_t count_=0;
public:
    void commit(const fs::path& scratch,const fs::path& target){
        std::lock_guard<std::mutex> lock(mutex_);
        std::error_code ec;
        constexpr uintmax_t limit=64*1024*1024;
        if(!initialized_){
            bytes_=count_=0;
            for(fs::directory_iterator it(target.parent_path(),ec),end;!ec&&it!=end;it.increment(ec)){
                if(it->path().extension()!=".cover")continue;
                auto st=it->symlink_status(ec);
                if(ec)return;
                if(!fs::is_regular_file(st))continue;
                auto size=it->file_size(ec);
                if(ec||size>limit-bytes_||count_>=512)return;
                bytes_+=size;++count_;
            }
            if(ec)return;
            initialized_=true;
        }
        auto size=fs::file_size(scratch,ec);
        if(ec)return;
        auto st=fs::symlink_status(target,ec);
        bool replace=fs::is_regular_file(st);
        if(!replace&&(st.type()!=fs::file_type::not_found||count_>=512))return;
        auto old=replace?fs::file_size(target,ec):0;
        if((replace&&ec)||old>bytes_||size>limit-bytes_+old)return;
        fs::rename(scratch,target,ec);
        if(!ec){bytes_=bytes_-old+size;if(!replace)++count_;}
    }
};
class Scratch {
    std::string path_;
public:
    explicit Scratch(const fs::path& dir):path_((dir/".fetch.XXXXXX").string()){
        int fd=mkstemp(path_.data());
        if(fd<0)path_.clear();
        else close(fd);
    }
    Scratch(const Scratch&)=delete;
    Scratch& operator=(const Scratch&)=delete;
    ~Scratch(){if(!path_.empty())unlink(path_.c_str());}
    const std::string& path()const{return path_;}
};
class Loader {
    fs::path dir_;DiskBudget budget_;
    Image load(const std::string& id,const std::atomic<bool>& stop) {
        auto url=urlFor(id);if(url.empty()||!validId(id))return {};
        std::error_code ec;fs::create_directories(dir_,ec);if(ec||fs::is_symlink(dir_,ec)||!fs::is_directory(dir_,ec))return {};
        auto key=id;std::replace(key.begin(),key.end(),':','_');
        auto target=dir_/(key+".cover");
        if(fs::is_regular_file(target,ec)&&!fs::is_symlink(target,ec)){auto im=decode(target);if(im.w)return im;}
        Scratch tmp(dir_);if(tmp.path().empty())return {};
        const fs::path scratch=tmp.path();
        Image im;if(downloadPublicImage(url,scratch,stop,true)&&!stop)im=decode(scratch);
        if(im.w&&!stop)budget_.commit(scratch,target);
        return im;
    }
    BatchLoader<std::string> jobs_;
public:
    explicit Loader(fs::path p):dir_(std::move(p)),jobs_([this](const std::string& id,const std::atomic<bool>& stop){return load(id,stop);}){}
    void request(const std::vector<std::string>& ids){
        std::vector<std::pair<std::string,std::string>> jobs;
        for(const auto& id:ids)if(validId(id))jobs.emplace_back(id,id);
        jobs_.request(jobs);
    }
    void request(const std::string& id){request(std::vector<std::string>{id});}
    std::optional<Image> take(const std::string& id){return jobs_.take(id);}
};
class Texture {
    SDL_Texture* p_=nullptr;int w_=0,h_=0; Uint32 since_=0;
public:
    Texture()=default;
    Texture(const Texture&)=delete;
    Texture& operator=(const Texture&)=delete;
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
// Visible and adjacent covers share a bounded asynchronous pool. SDL textures
// are uploaded only on the rendering thread; decoded results never overwrite one another.
class Gallery {
    struct Tile {std::unique_ptr<Texture> texture;Uint32 touched,attempted;};
    Loader loader_;
    std::map<std::string,Tile> tiles_;
public:
    explicit Gallery(fs::path dir):loader_(std::move(dir)){}
    void update(SDL_Renderer* r,const std::vector<std::string>& wanted,Uint32 now){
        std::vector<std::string> missing;
        std::set<std::string> protect;
        for(const auto& id:wanted){
            if(!validId(id)||protect.size()>=BatchLoader<std::string>::BatchLimit||!protect.insert(id).second)continue;
            if(auto it=tiles_.find(id);it!=tiles_.end()){
                auto& tile=it->second;
                tile.touched=now;
                if(tile.texture->ready()||Uint32(now-tile.attempted)<60000)continue;
                tiles_.erase(it);
            }
            if(auto im=loader_.take(id)){
                auto t=std::make_unique<Texture>();if(im->w)t->set(r,*im,now);
                tiles_[id]={std::move(t),now,now};
            }else missing.push_back(id);
        }
        while(tiles_.size()>24){
            auto victim=tiles_.end();
            for(auto it=tiles_.begin();it!=tiles_.end();++it)
                if(!protect.count(it->first)&&(victim==tiles_.end()||Uint32(now-it->second.touched)>Uint32(now-victim->second.touched)))victim=it;
            if(victim==tiles_.end())break;tiles_.erase(victim);
        }
        loader_.request(missing);
    }
    bool finished(const std::string& id)const{return tiles_.count(id)!=0;}
    bool draw(SDL_Renderer* r,const std::string& id,int x,int y,int w,int h,Uint32 now,bool still){
        auto it=tiles_.find(id);if(it==tiles_.end()||!it->second.texture->ready())return false;
        it->second.texture->draw(r,x,y,w,h,now,still);return true;
    }
};
} // namespace artwork
