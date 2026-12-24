#pragma once
#include <algorithm>
#include <array>
#include <cerrno>
#include <cstdint>
#include <dirent.h>
#include <filesystem>
#include <fcntl.h>
#include <map>
#include <set>
#include <sstream>
#include <string>
#include <sys/stat.h>
#include <unistd.h>
#include <vector>

// Read-only local library. A launcher is evidence of local presence, not proof
// that a commercial game has its required data, is compatible, or is playable.
namespace my_library {
namespace fs=std::filesystem;
enum class Kind { Launcher, PendingPackage, DownloadedPackage };
struct Record {
    std::string title,detail;
    fs::path path;
    Kind kind=Kind::Launcher;
    std::uintmax_t bytes=0;
    bool verified=false; // ZIP SHA-256 matched existing Deokma catalog on this scan
    std::string id,source;
};
inline constexpr std::size_t MaxEntries=4096, MaxCatalog=1024*1024;
inline constexpr std::uintmax_t MaxHashBytes=100u*1024*1024;
inline constexpr std::size_t MaxRecords=1024;

// Open every component rather than following a symlink in the provided root.
// Paths below are fixed directories or direct entries of the opened directory.
class Fd {
    int n_=-1;
public:
    explicit Fd(int n=-1):n_(n){}
    ~Fd(){if(n_>=0)close(n_);}
    Fd(const Fd&)=delete;Fd& operator=(const Fd&)=delete;
    Fd(Fd&& o)noexcept:n_(o.n_){o.n_=-1;}
    Fd& operator=(Fd&& o)noexcept{if(this!=&o){if(n_>=0)close(n_);n_=o.n_;o.n_=-1;}return *this;}
    int get()const{return n_;}
    explicit operator bool()const{return n_>=0;}
};
inline fs::path normalized(const fs::path& p) {
    if(p.empty())return {};
    std::error_code ec;
    auto absolute=fs::absolute(p,ec);
    return ec?fs::path{}:absolute.lexically_normal();
}
inline Fd directory(const fs::path& p){
    auto absolute=normalized(p);
    if(absolute.empty()||!absolute.is_absolute())return Fd{};
    Fd current(open("/",O_RDONLY|O_DIRECTORY|O_CLOEXEC));
    if(!current)return Fd{};
    for(const auto& part:absolute.relative_path()){
        if(part.empty()||part==".")continue;
        if(part=="..")return Fd{};
        Fd next(openat(current.get(),part.c_str(),O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC));
        if(!next)return Fd{};
        current=std::move(next);
    }
    return current;
}
inline bool name_ok(const std::string& n) {
    return !n.empty()&&n.size()<=255&&n.front()!='.'&&n.back()!=' '&&
        n.find_first_of("/\\:")==std::string::npos&&
        std::none_of(n.begin(),n.end(),[](unsigned char c){return c<32||c==127;});
}
inline std::string lower(std::string s){
    for(char& c:s)if(c>='A'&&c<='Z')c=char(c-'A'+'a');
    return s;
}
inline std::string key(const std::string& s) {
    std::string out;
    for(char c:lower(s))if((c>='a'&&c<='z')||(c>='0'&&c<='9'))out+=c;
    return out;
}
inline bool suffix(const std::string& s,const char* ext){
    auto n=std::string(ext);
    return s.size()>n.size()&&lower(s.substr(s.size()-n.size()))==n;
}
inline bool is_internal_launcher(const std::string& basename) {
    auto n=key(fs::path(basename).stem().string());
    return n=="anberhub"||n=="portmaster"||n=="oldbitshub"||n=="gptokeyb"||n=="control";
}
inline Fd regular_at(int dir,const std::string& name,struct stat& st) {
    if(!name_ok(name))return Fd{};
    struct stat before{};
    if(fstatat(dir,name.c_str(),&before,AT_SYMLINK_NOFOLLOW)!=0||!S_ISREG(before.st_mode))return Fd{};
    Fd f(openat(dir,name.c_str(),O_RDONLY|O_NOFOLLOW|O_CLOEXEC|O_NONBLOCK));
    if(!f||fstat(f.get(),&st)!=0||!S_ISREG(st.st_mode)||st.st_size<=0||
        st.st_dev!=before.st_dev||st.st_ino!=before.st_ino)return Fd{};
    return f;
}
inline bool shell_header(int fd){
    char bytes[192]{};ssize_t n;
    do{n=pread(fd,bytes,sizeof(bytes),0);}while(n<0&&errno==EINTR);
    if(n<4||bytes[0]!='#'||bytes[1]!='!')return false;
    std::string first(bytes+2,static_cast<size_t>(n)-2);
    auto eol=first.find_first_of("\n\r");
    if(eol==std::string::npos&&n==static_cast<ssize_t>(sizeof(bytes)))return false;
    if(eol!=std::string::npos)first.resize(eol);
    if(std::any_of(first.begin(),first.end(),[](unsigned char c){return c<32&&c!='\t';}))return false;
    std::istringstream in(first);
    std::string interpreter,arg;in>>interpreter;
    if(interpreter=="/bin/bash"||interpreter=="/bin/sh"||interpreter=="/bin/ash"||
        interpreter=="/usr/bin/bash"||interpreter=="/usr/bin/sh"||interpreter=="/usr/bin/ash")return true;
    if(interpreter=="/usr/bin/env"||interpreter=="/bin/env"){
        in>>arg;return arg=="bash"||arg=="sh"||arg=="ash";
    }
    return false;
}
// Revalidate after selecting a real local launcher. This does not execute it;
// UI should request confirmation before handoff, and never execute a ZIP.
inline bool isLauncher(const Record& record,const fs::path& portsDir){
    auto root=normalized(portsDir),path=normalized(record.path);
    const auto name=record.path.filename().string();
    if(record.kind!=Kind::Launcher||root.empty()||path.empty()||path.parent_path()!=root||
        !suffix(name,".sh")||is_internal_launcher(name))return false;
    auto dir=directory(root);if(!dir)return false;
    struct stat st{};auto file=regular_at(dir.get(),name,st);
    return file&&shell_header(file.get());
}
// When the launched app lives in ROMS/Ports but the autoinstall folder is
// /ports, the launcher may legitimately live in either explicit local root.
inline bool isLauncher(const Record& record,const fs::path& appDir,const fs::path& portsDir){
    return isLauncher(record,portsDir)||(!appDir.empty()&&isLauncher(record,normalized(appDir).parent_path()));
}
inline std::vector<std::string> fields(const std::string& row){
    std::vector<std::string> out;std::size_t pos=0;
    for(;;){auto end=row.find('\t',pos);out.push_back(row.substr(pos,end-pos));if(end==std::string::npos)return out;pos=end+1;}
}
struct Metadata {
    std::string title,id,source,package,checksum;
    std::uintmax_t bytes=0;
};
inline std::vector<Metadata> read_catalog(const fs::path& app){
    auto d=directory(app);if(!d)return {};
    struct stat st{};auto f=regular_at(d.get(),"catalog.tsv",st);
    if(!f||static_cast<std::uintmax_t>(st.st_size)>MaxCatalog)return {};
    std::string bytes(static_cast<std::size_t>(st.st_size),'\0');std::size_t pos=0;
    while(pos<bytes.size()){
        auto n=read(f.get(),bytes.data()+pos,bytes.size()-pos);
        if(n>0)pos+=std::size_t(n);else if(n<0&&errno==EINTR)continue;else return {};
    }
    char extra;ssize_t n;
    do{n=read(f.get(),&extra,1);}while(n<0&&errno==EINTR);
    if(n!=0)return {};
    std::istringstream in(bytes);std::string line;
    if(!std::getline(in,line)||line!="ANBERHUB\t1")return {};
    std::vector<Metadata> out;
    for(std::size_t rows=0;rows<MaxEntries&&std::getline(in,line);++rows){
        if(line.size()>4096)continue;
        auto v=fields(line);if(v.size()!=11||(v[1]!="PortMaster"&&v[1]!="Deokma")||v[0].empty()||
            v[0].size()>256||v[2].empty()||v[2].size()>256||!name_ok(v[8])||!suffix(v[8],".zip")||
            v[6].empty()||v[6].size()>10||v[6].find_first_not_of("0123456789")!=std::string::npos||
            std::any_of(v[2].begin(),v[2].end(),[](unsigned char c){return c<32||c==127;}))continue;
        try{out.push_back({v[2],v[0],v[1],v[8],v[7],std::stoull(v[6])});}catch(...){}
    }
    return out;
}

// Streaming SHA-256 for the bounded, already-local preview ZIPs. No external
// helper, process shell, or OpenSSL dependency; reads exactly the known length.
class Sha256{
    std::array<std::uint32_t,8> h_{0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19};
    std::array<unsigned char,64> block_{};
    std::uint64_t total_=0;std::size_t used_=0;
    static std::uint32_t r(std::uint32_t x,unsigned n){return (x>>n)|(x<<(32-n));}
    void transform(){
        static constexpr std::uint32_t k[]={
          0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
          0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
          0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
          0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
          0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
          0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
          0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
          0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2};
        std::uint32_t w[64]{};
        for(unsigned i=0;i<16;++i)for(unsigned j=0;j<4;++j)w[i]=(w[i]<<8)|block_[i*4+j];
        for(unsigned i=16;i<64;++i){
            auto a=w[i-15],b=w[i-2];
            w[i]=w[i-16]+(r(a,7)^r(a,18)^(a>>3))+w[i-7]+(r(b,17)^r(b,19)^(b>>10));
        }
        auto a=h_[0],b=h_[1],c=h_[2],d=h_[3],e=h_[4],f=h_[5],g=h_[6],h=h_[7];
        for(unsigned i=0;i<64;++i){
            auto t1=h+(r(e,6)^r(e,11)^r(e,25))+((e&f)^((~e)&g))+k[i]+w[i];
            auto t2=(r(a,2)^r(a,13)^r(a,22))+((a&b)^(a&c)^(b&c));
            h=g;g=f;f=e;e=d+t1;d=c;c=b;b=a;a=t1+t2;
        }
        h_[0]+=a;h_[1]+=b;h_[2]+=c;h_[3]+=d;h_[4]+=e;h_[5]+=f;h_[6]+=g;h_[7]+=h;
    }
public:
    void add(const unsigned char* bytes,std::size_t n){
        total_+=n;
        while(n){auto take=std::min(n,64-used_);std::copy_n(bytes,take,block_.data()+used_);bytes+=take;n-=take;used_+=take;if(used_==64){transform();used_=0;}}
    }
    std::string finish(){
        auto bits=total_*8;unsigned char pad[128]{};pad[0]=0x80;
        auto n=used_<56?56-used_:120-used_;
        for(unsigned i=0;i<8;++i)pad[n+i]=static_cast<unsigned char>(bits>>(56-i*8));
        add(pad,n+8);constexpr char hex[]="0123456789abcdef";
        std::string result;for(auto x:h_)for(int i=28;i>=0;i-=4)result+=hex[(x>>i)&15];return result;
    }
};
inline bool sha_verified(int fd,const struct stat& snapshot,const std::string& hash){
    if(hash.size()!=64||hash.find_first_not_of("0123456789abcdef")!=std::string::npos||
        snapshot.st_size<=0||static_cast<std::uintmax_t>(snapshot.st_size)>MaxHashBytes)return false;
    Sha256 digest;std::array<unsigned char,32768> block{};off_t pos=0;
    while(pos<snapshot.st_size){
        auto want=std::min<std::uintmax_t>(block.size(),snapshot.st_size-pos);
        auto n=pread(fd,block.data(),std::size_t(want),pos);
        if(n>0){digest.add(block.data(),std::size_t(n));pos+=n;}else if(n<0&&errno==EINTR)continue;else return false;
    }
    struct stat after{};
    if(fstat(fd,&after)!=0||after.st_size!=snapshot.st_size||after.st_mtime!=snapshot.st_mtime||
        after.st_ctime!=snapshot.st_ctime)return false;
    return digest.finish()==hash;
}
inline const Metadata* match_package(const std::vector<Metadata>& catalog,const std::string& name,const std::string& source){
    const Metadata* found=nullptr;
    for(const auto& m:catalog)if(m.source==source&&m.package==name){
        if(found)return nullptr;found=&m;
    }
    return found;
}
inline std::vector<std::string> list_names(int fd){
    std::vector<std::string> names;
    int dupfd=dup(fd);if(dupfd<0)return names;
    DIR* d=fdopendir(dupfd);if(!d){close(dupfd);return names;}
    for(std::size_t n=0;n<MaxEntries;++n){
        auto entry=readdir(d);if(!entry)break;
        std::string name(entry->d_name);
        if(name_ok(name))names.push_back(std::move(name));
    }
    closedir(d);std::sort(names.begin(),names.end());return names;
}
inline std::vector<Record> scan(const fs::path& appDir,const fs::path& portsDir){
    const auto app=normalized(appDir),ports=normalized(portsDir);
    const auto catalog=read_catalog(app);
    // Ambiguous normalized names never claim a catalog association. Build
    // indexes once so a thousand launchers do not each normalize all titles.
    std::map<std::string,const Metadata*> launcherIndex;
    for(const auto& m:catalog){
        for(const auto& k : {key(m.title),key(fs::path(m.package).stem().string())}){
            if(k.empty())continue;
            auto [it,inserted]=launcherIndex.emplace(k,&m);
            if(!inserted&&it->second!=&m)it->second=nullptr;
        }
    }
    std::vector<Record> records;
    std::vector<fs::path> roots;
    if(!ports.empty())roots.push_back(ports);
    auto appParent=app.parent_path();
    if(!app.empty()&&!appParent.empty()&&appParent!=ports)roots.push_back(appParent);
    std::set<std::pair<dev_t,ino_t>> scanned;
    for(const auto& path:roots){
      auto root=directory(path);struct stat rootStat{};
      if(!root||fstat(root.get(),&rootStat)!=0||!scanned.emplace(rootStat.st_dev,rootStat.st_ino).second)continue;
      for(const auto& name:list_names(root.get())){
        if(records.size()>=MaxRecords)break;
        if(!suffix(name,".sh")||is_internal_launcher(name))continue;
        struct stat st{};auto file=regular_at(root.get(),name,st);
        if(!file||!shell_header(file.get()))continue;
        const auto title=fs::path(name).stem().string();
        auto it=launcherIndex.find(key(title));
        auto m=it==launcherIndex.end()?nullptr:it->second;
        Record record{m?m->title:title,"Local launcher found; game files may be required.",path/name,Kind::Launcher,
                      static_cast<std::uintmax_t>(st.st_size),false,m?m->id:"",m?m->source:"Local"};
        records.push_back(std::move(record));
      }
    }
    std::uintmax_t budget=MaxHashBytes;
    std::vector<std::pair<Kind,fs::path>> packages;
    for(const auto& root:roots)packages.emplace_back(Kind::PendingPackage,root/"autoinstall");
    if(!app.empty())packages.emplace_back(Kind::DownloadedPackage,app/"downloads");
    scanned.clear();
    for(const auto& [kind,path]:packages){
        auto dir=directory(path);struct stat dirStat{};
        if(!dir||fstat(dir.get(),&dirStat)!=0||!scanned.emplace(dirStat.st_dev,dirStat.st_ino).second)continue;
        for(const auto& name:list_names(dir.get())){
            if(records.size()>=MaxRecords)break;
            if(!suffix(name,".zip"))continue;
            struct stat st{};auto file=regular_at(dir.get(),name,st);
            if(!file)continue;
            const auto bytes=static_cast<std::uintmax_t>(st.st_size);
            const auto m=match_package(catalog,name,kind==Kind::PendingPackage?"PortMaster":"Deokma");
            bool verified=false;
            std::string detail=kind==Kind::PendingPackage?"Pending install; ZIP not verified here.":"Downloaded ZIP; not installed.";
            if(kind==Kind::DownloadedPackage&&m&&m->bytes==bytes&&bytes<=budget){
                budget-=bytes;
                verified=sha_verified(file.get(),st,m->checksum);
                detail=verified?"SHA-256 matched catalog; not installed.":"Checksum not verified; not installed.";
            }
            records.push_back({m?m->title:fs::path(name).stem().string(),detail,path/name,kind,bytes,verified,
                               m?m->id:"",m?m->source:"Local"});
        }
    }
    std::stable_sort(records.begin(),records.end(),[](const auto& a,const auto& b){
        if(a.kind!=b.kind)return static_cast<int>(a.kind)<static_cast<int>(b.kind);
        auto x=lower(a.title),y=lower(b.title);return x!=y?x<y:a.path.string()<b.path.string();
    });
    return records;
}
} // namespace my_library
