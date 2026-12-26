#pragma once
#include "appearance.hpp"
#include <algorithm>
#include <array>
#include <cerrno>
#include <cstdlib>
#include <cstdio>
#include <utility>
#include <cstdint>
#include <filesystem>
#include <optional>
#include <string>
#include <string_view>
#include <vector>
#include <fcntl.h>
#include <dirent.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <unistd.h>

// First-run guidance only. The installation/ROM backends remain the authorities
// for deciding whether an actual file operation is permitted. No directory is
// created, chosen as a write destination, moved or modified by detection.
namespace setup_wizard {
namespace fs=std::filesystem;
inline constexpr char MarkerName[]=".setup-v1.done";
inline constexpr char MarkerContents[]="ANBERHUB-SETUP 1\n";

enum class Step { Welcome, Storage, Appearance, RomFolder, Sources, Review };
inline constexpr int StepCount=6;
inline int index(Step step) { return static_cast<int>(step); }
inline const char* title(Step step) {
    constexpr const char* titles[]={"Welcome to AnberHub","Storage","Choose appearance",
                                    "ROM folders","Your download sources","Ready to go"};
    return titles[std::clamp(index(step),0,StepCount-1)];
}

struct Evidence {
    fs::path app,ports,sd,roms;
    bool appDetected=false,portsDetected=false,romsDetected=false,romsFallback=false,romsInvalid=false;
    std::optional<std::uint64_t> availableBytes;
};

namespace detail {
struct Fd {
    int value=-1;
    explicit Fd(int fd=-1):value(fd){}
    ~Fd(){if(value>=0)::close(value);}
    Fd(const Fd&)=delete;
    Fd& operator=(const Fd&)=delete;
    Fd(Fd&& x) noexcept :value(x.value){x.value=-1;}
    Fd& operator=(Fd&& x) noexcept{
        if(this!=&x){if(value>=0)::close(value);value=x.value;x.value=-1;}
        return *this;
    }
    explicit operator bool()const{return value>=0;}
};
inline std::string lower(std::string s){
    for(char& c:s)if(c>='A'&&c<='Z')c=char(c-'A'+'a');
    return s;
}
inline std::optional<fs::path> safeAbsolute(const fs::path& path) {
    std::error_code ec;
    auto p=fs::absolute(path.empty()?fs::path("."):path,ec);
    if(ec)return {};
    for(const auto& part:p)if(part=="..")return {};
    return p.lexically_normal();
}
// Open all components independently without following symlinks, just as
// device/systems.py does. Keep the final descriptor for the read or operation.
inline Fd directory(const fs::path& path){
    auto p=safeAbsolute(path);
    if(!p)return Fd{};
    constexpr int flags=O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC;
    Fd fd(::open("/",flags));
    if(!fd)return fd;
    for(const auto& part:p->relative_path()){
        if(part=="."||part.empty())continue;
        Fd next(::openat(fd.value,part.c_str(),flags));
        if(!next)return next;
        fd=std::move(next);
    }
    return fd;
}
inline bool exists(int dir,const char* name){
    struct stat st{};
    return ::fstatat(dir,name,&st,AT_SYMLINK_NOFOLLOW)==0 || errno!=ENOENT;
}
inline std::optional<std::string> readSmall(int dir,const char* name,size_t limit){
    Fd fd(::openat(dir,name,O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC));
    if(!fd)return {};
    struct stat st{};
    if(::fstat(fd.value,&st)!=0||!S_ISREG(st.st_mode)||st.st_size<0||std::uint64_t(st.st_size)>limit)return {};
    std::string raw(size_t(st.st_size), '\0');
    size_t n=0;
    while(n<raw.size()){
        auto got=::read(fd.value,raw.data()+n,raw.size()-n);
        if(got<0&&errno==EINTR)continue;
        if(got<=0)return {};
        n+=size_t(got);
    }
    char extra;ssize_t r;
    do {r=::read(fd.value,&extra,1);}while(r<0&&errno==EINTR);
    if(r!=0)return {};
    return raw;
}
inline bool regular(int dir,const char* name){
    struct stat st{};
    return ::fstatat(dir,name,&st,AT_SYMLINK_NOFOLLOW)==0&&S_ISREG(st.st_mode);
}
inline bool validVersion(std::string_view s){
    if(!s.empty()&&s.back()=='\n')s.remove_suffix(1);
    int segments=1,digits=0;
    for(char c:s){
        if(c=='.'){if(digits<1||digits>3||segments>=3)return false;++segments;digits=0;}
        else if(c>='0'&&c<='9'){if(++digits>3)return false;}
        else return false;
    }
    return segments==3&&digits>=1;
}
inline fs::path homePath(std::string_view name){
    if(name=="~"||name.substr(0,2)=="~/"){
        const char* h=std::getenv("HOME");
        if(!h||!*h)return {};
        fs::path p(h);return name.size()==1?p:p/std::string(name.substr(2));
    }
    return fs::path(name);
}
inline bool excludedRomComponent(std::string s){
    s=lower(std::move(s));
    constexpr std::string_view excluded[]={"save","saves","savestate","savestates","save states","states",
                                           "bios","ports","system","cache","config"};
    return std::find(std::begin(excluded),std::end(excluded),s)!=std::end(excluded);
}
inline bool explicitRomOk(const fs::path& p,const fs::path& app){
    if(p.empty()||!p.is_absolute()||p==p.root_path()||p==app)return false;
    for(const auto& part:p.relative_path())if(part==".."||excludedRomComponent(part.string()))return false;
    return bool(directory(p));
}
inline std::optional<std::string> caseInsensitiveChild(int fd,std::string_view expected,bool& unsafe){
    // Only used at the app fallback root, with the same bounded scan policy as
    // the ROM backend. Ambiguity is rejected, not resolved by arbitrary order.
    Fd dup(::dup(fd));
    if(!dup){unsafe=true;return {};}
    DIR* d=::fdopendir(dup.value);
    if(!d){unsafe=true;return {};}
    dup.value=-1; // closedir now owns the descriptor
    std::optional<std::string> found;
    size_t count=0;
    for(;;){
        errno=0;auto* entry=::readdir(d);
        if(!entry){if(errno)unsafe=true;break;}
        std::string name=entry->d_name;
        if(name=="."||name=="..")continue;
        if(++count>16384){unsafe=true;break;}
        if(lower(name)==expected){
            if(found){unsafe=true;break;}
            found=std::move(name);
        }
    }
    ::closedir(d);
    return unsafe?std::nullopt:found;
}
} // namespace detail

inline Evidence detect(const fs::path& appDir,const fs::path& portsDir,
                       const std::vector<fs::path>& romCandidates){
    Evidence e;
    e.app=detail::safeAbsolute(appDir).value_or(appDir);
    auto app=detail::directory(e.app);
    e.appDetected=bool(app);
    if(app){
        struct statvfs info{};
        if(::fstatvfs(app.value,&info)==0 && info.f_frsize!=0 &&
           std::uint64_t(info.f_bavail)<=UINT64_MAX/std::uint64_t(info.f_frsize))
            e.availableBytes=std::uint64_t(info.f_bavail)*std::uint64_t(info.f_frsize);
    }
    // Prefer the explicit Ports directory used by the launcher. If absent,
    // accept the app's own parent only if it is named Ports. Do not pretend a
    // generic desktop folder is a console SD-card.
    std::vector<fs::path> portCandidates;
    if(!portsDir.empty())portCandidates.push_back(portsDir);
    if(detail::lower(e.app.parent_path().filename().string())=="ports")portCandidates.push_back(e.app.parent_path());
    for(const auto& p:{fs::path("/mnt/mmc/ports"),fs::path("/mnt/sdcard/ports"),fs::path("/userdata/roms/ports")})portCandidates.push_back(p);
    for(const auto& p:portCandidates){
        auto abs=detail::safeAbsolute(p);
        if(abs&&detail::directory(*abs)){e.ports=*abs;e.portsDetected=true;e.sd=abs->parent_path();break;}
    }
    if(!app){e.romsInvalid=true;return e;}
    if(const char* overridePath=std::getenv("ANBERHUB_ROMS");overridePath&&*overridePath){
        auto path=detail::homePath(overridePath);
        auto normalized=detail::safeAbsolute(path);
        if(!path.is_absolute()||!normalized||!detail::explicitRomOk(*normalized,e.app)){
            e.romsInvalid=true;return e;
        }
        e.roms=*normalized;e.romsDetected=true;return e;
    }
    for(const auto& p:romCandidates){
        auto abs=detail::safeAbsolute(p);
        if(!p.empty()&&abs&&detail::directory(*abs)){
            e.roms=*abs;e.romsDetected=true;return e;
        }
    }
    e.romsFallback=true;
    bool unsafe=false;
    auto found=detail::caseInsensitiveChild(app.value,"roms",unsafe);
    e.roms=e.app/(found?*found:"roms");
    if(unsafe){e.romsInvalid=true;return e;}
    if(found){
        e.romsDetected=bool(detail::directory(e.roms));
        e.romsInvalid=!e.romsDetected;
    }
    return e;
}
inline Evidence detect(const fs::path& appDir,const fs::path& portsDir){
    return detect(appDir,portsDir,{"/mnt/mmc/ROMS","/mnt/mmc/roms","/mnt/sdcard/ROMS","/mnt/sdcard/roms",
        "/roms",detail::homePath("~/roms"),detail::homePath("~/ROMS"),"/userdata/roms"});
}

struct State {
    Step step=Step::Welcome;
    appearance::State appearance{};
    bool layoutFocus=false;
    Evidence evidence{};
    bool last()const{return step==Step::Review;}
    bool move(int delta){
        auto next=static_cast<Step>(std::clamp(index(step)+std::clamp(delta,-StepCount,StepCount),0,StepCount-1));
        const bool moved=next!=step;step=next;return moved;
    }
    bool change(int delta){
        if(step!=Step::Appearance||delta==0)return false;
        int d=delta>0?1:-1;
        if(layoutFocus)appearance.layout=static_cast<appearance::Layout>(appearance::cycle(int(appearance.layout),int(::appearance::layouts.size()),d));
        else appearance.theme=static_cast<appearance::Theme>(appearance::cycle(int(appearance.theme),int(::appearance::themes.size()),d));
        return true;
    }
};
inline State begin(const fs::path& appDir,const fs::path& portsDir,const appearance::State& current){
    State s;s.appearance=current.valid()?current:appearance::State{};s.evidence=detect(appDir,portsDir);return s;
}

inline bool done(const fs::path& appDir){
    auto fd=detail::directory(appDir);if(!fd)return false;
    return detail::readSmall(fd.value,MarkerName,64)==std::optional<std::string>(MarkerContents);
}
inline bool shouldOffer(const fs::path& appDir){
    auto fd=detail::directory(appDir);if(!fd)return false;
    // Existing installation, update/rollback, saved choices or prior activity:
    // leave the user's familiar Home screen in place, offer setup in Settings.
    for(const char* name:{MarkerName,"previous",".appearance.tsv","custom-sources.tsv",
            "custom-parsers.tsv","sources.json","systems.json","link-request.tsv","link-status.tsv",
            ".rom-list.tsv",".store-status",".anberhub-install-state","downloads","roms","artwork-cache"})
        if(detail::exists(fd.value,name))return false;
    // Do not unexpectedly show the first-run page on a source tree or arbitrary
    // local test folder. A genuine package has its versioned executable and
    // update launcher. The runtime catalog is copied by the launcher before
    // first execution, so it cannot distinguish a fresh install.
    auto version=detail::readSmall(fd.value,"current",16);
    if(!version||!detail::validVersion(*version)||!detail::regular(fd.value,"update.sh"))return false;
    if(!version->empty()&&version->back()=='\n')version->pop_back();
    auto release=detail::directory(appDir/"versions"/ *version);
    return release&&detail::regular(release.value,"anberhub");
}
inline bool complete(const fs::path& appDir){
    auto fd=detail::directory(appDir);if(!fd)return false;
    // Already complete is success. Never open/modify a symlink or special file.
    if(detail::readSmall(fd.value,MarkerName,64)==std::optional<std::string>(MarkerContents))return true;
    struct stat st{};
    if(::fstatat(fd.value,MarkerName,&st,AT_SYMLINK_NOFOLLOW)==0){if(!S_ISREG(st.st_mode))return false;}
    else if(errno!=ENOENT)return false;
    std::string temp;
    detail::Fd tmp;
    for(unsigned i=0;i<128;i++){
        temp=".setup-v1.tmp."+std::to_string(::getpid())+"."+std::to_string(i);
        tmp=detail::Fd(::openat(fd.value,temp.c_str(),O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC,0600));
        if(tmp)break;
        if(errno!=EEXIST)return false;
    }
    if(!tmp)return false;
    const std::string data=MarkerContents;
    size_t n=0;bool ok=true;
    while(n<data.size()){
        auto r=::write(tmp.value,data.data()+n,data.size()-n);
        if(r<0&&errno==EINTR)continue;
        if(r<=0){ok=false;break;}
        n+=size_t(r);
    }
    if(ok&&::fsync(tmp.value)!=0)ok=false;
    if(::close(tmp.value)!=0)ok=false;
    tmp.value=-1;
    if(ok&&::renameat(fd.value,temp.c_str(),fd.value,MarkerName)!=0)ok=false;
    if(!ok)::unlinkat(fd.value,temp.c_str(),0);
    else (void)::fsync(fd.value); // directory fsync may be unsupported on FAT
    return ok;
}
} // namespace setup_wizard
