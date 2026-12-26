#pragma once
#include <algorithm>
#include <cerrno>
#include <cstdint>
#include <filesystem>
#include <fcntl.h>
#include <optional>
#include <set>
#include <sstream>
#include <string>
#include <sys/stat.h>
#include <unistd.h>
#include <vector>
#include "custom_sources.hpp"

namespace rom_ui {
namespace fs=std::filesystem;
struct System {std::string id,name,hint;};
struct Source {std::string id,name,system;std::vector<std::string> scope;bool scoped=false,catalog=false;};
struct CatalogState {std::string source;int pages;bool more;};
struct Available {std::string source,title,token;};
struct Rom {std::string system,name;std::uint64_t size;};
struct Folder {std::string system,path;bool fallback;};
struct Snapshot {
    std::vector<System> systems;
    std::vector<Source> sources;
    std::vector<Rom> roms;
    std::vector<Available> available;
    std::vector<CatalogState> catalogs;
    const CatalogState* catalogState(const std::string& id)const {
        auto it=std::find_if(catalogs.begin(),catalogs.end(),[&](const auto& c){return c.source==id;});
        return it==catalogs.end()?nullptr:&*it;
    }
    std::vector<Folder> paths;
    const System* system(const std::string& id) const {
        auto it=std::find_if(systems.begin(),systems.end(),[&](const auto& s){return s.id==id;});
        return it==systems.end()?nullptr:&*it;
    }
    const Folder* folder(const std::string& id) const {
        auto it=std::find_if(paths.begin(),paths.end(),[&](const auto& s){return s.system==id;});
        return it==paths.end()?nullptr:&*it;
    }
    std::vector<Source> eligible(const std::string& id) const {
        std::vector<Source> out;
        for(const auto& s:sources)if(s.scoped?std::find(s.scope.begin(),s.scope.end(),id)!=s.scope.end():s.system.empty()||s.system==id)out.push_back(s);
        return out;
    }
    const std::vector<Rom>& files(const std::string& id)const {
        static const std::vector<Rom> empty;
        return folder(id)?roms:empty;
    }
};
inline bool plain_text(const std::string& s,size_t max,bool empty=false){
    return (empty||!s.empty())&&s.size()<=max&&std::none_of(s.begin(),s.end(),[](unsigned char c){return c<32||c==127;});
}
inline bool basename_ok(const std::string& s){
    return plain_text(s,255)&&s!="."&&s!=".."&&s[0]!='.'&&s.back()!='.'&&s.back()!=' '&&s.find_first_of("/\\:")==std::string::npos;
}
inline std::vector<std::string> fields(const std::string& line){
    std::vector<std::string> result;size_t p=0;
    for(;;){auto end=line.find('\t',p);result.push_back(line.substr(p,end-p));if(end==std::string::npos)return result;p=end+1;}
}
inline std::optional<Snapshot> read(const fs::path& app){
    constexpr size_t limit=2*1024*1024;
    int fd=open((app/".rom-list.tsv").c_str(),O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);
    if(fd<0)return {};
    struct stat st{};
    if(fstat(fd,&st)!=0||!S_ISREG(st.st_mode)||st.st_size<=0||st.st_size>static_cast<off_t>(limit)){close(fd);return {};}
    std::string raw(size_t(st.st_size),'\0');size_t p=0;
    while(p<raw.size()){auto n=::read(fd,raw.data()+p,raw.size()-p);if(n>0)p+=size_t(n);else if(n<0&&errno==EINTR)continue;else break;}
    close(fd);if(p!=raw.size())return {};
    std::istringstream in(raw);std::string line;
    if(!std::getline(in,line)||line!="ANBERHUB-ROMS\t1")return {};
    Snapshot out;std::set<std::string> systems,sources,folders;std::set<std::pair<std::string,std::string>> files;
    size_t lines=0;
    while(std::getline(in,line)){
        if(++lines>12000||line.size()>8192)return {};
        auto v=fields(line);if((v.size()!=4&&(v.size()!=5||v[0]!="available"))||!custom_sources::id_ok(v[1]))return {};
        if(v[0]=="system"){
            if(!plain_text(v[2],320)||!plain_text(v[3],480,true)||!systems.insert(v[1]).second||systems.size()>64)return {};
            out.systems.push_back({v[1],v[2],v[3]});
        }else if(v[0]=="source"){
            if(!plain_text(v[2],320)||(!v[3].empty()&&!custom_sources::id_ok(v[3]))||!sources.insert(v[1]).second||sources.size()>256)return {};
            out.sources.push_back({v[1],v[2],v[3]});
        }else if(v[0]=="scope"){
            auto it=std::find_if(out.sources.begin(),out.sources.end(),[&](const auto& s){return s.id==v[1];});
            if(it==out.sources.end()||(v[2]!="-"&&!custom_sources::id_ok(v[2]))||(v[3]!="0"&&v[3]!="1")||it->scope.size()>=64)return {};
            if(std::find(it->scope.begin(),it->scope.end(),v[2])!=it->scope.end())return {};
            it->scoped=true;it->catalog=it->catalog||v[3]=="1";it->scope.push_back(v[2]);
        }else if(v[0]=="catalog-state"){
            if(v[2].empty()||v[2].size()>2||v[2].find_first_not_of("0123456789")!=std::string::npos||(v[3]!="0"&&v[3]!="1")||out.catalogState(v[1]))return {};
            int pages=std::stoi(v[2]);if(pages>50)return {};
            out.catalogs.push_back({v[1],pages,v[3]=="1"});
        }else if(v[0]=="available"){
            if(!plain_text(v[2],400)||v[3]!=std::to_string(out.available.size())||out.available.size()>=1500)return {};
            if(v.size()==5&&(v[4].size()!=64||v[4].find_first_not_of("0123456789abcdef")!=std::string::npos))return {};
            out.available.push_back({v[1],v[2],v.size()==5?v[4]:""});
        }else if(v[0]=="path"){
            if(!plain_text(v[2],4096)||!fs::path(v[2]).is_absolute()||(v[3]!="0"&&v[3]!="1")||!folders.insert(v[1]).second)return {};
            out.paths.push_back({v[1],v[2],v[3]=="1"});
        }else if(v[0]=="rom"){
            if(!basename_ok(v[2])||v[3].empty()||v[3].size()>20||v[3].find_first_not_of("0123456789")!=std::string::npos||!files.emplace(v[1],v[2]).second)return {};
            std::uint64_t bytes=0;try{bytes=std::stoull(v[3]);}catch(...){return {};}
            out.roms.push_back({v[1],v[2],bytes});
        }else return {};
    }
    if(out.systems.empty()||out.paths.size()>1)return {};
    for(const auto& s:out.sources)if(!s.system.empty()&&!out.system(s.system))return {};
    for(const auto& s:out.sources)for(const auto& id:s.scope)if(id!="-"&&!out.system(id))return {};
    if(!out.available.empty()||!out.catalogs.empty()){
        if(out.paths.size()!=1)return {};
        std::set<std::string> catalogSources;
        for(const auto& s:out.eligible(out.paths.front().system))if(s.catalog)catalogSources.insert(s.id);
        for(const auto& a:out.available)if(!catalogSources.count(a.source))return {};
        for(const auto& c:out.catalogs)if(!catalogSources.count(c.source))return {};
    }
    for(const auto& f:out.paths)if(!out.system(f.system))return {};
    for(const auto& f:out.roms)if(!out.system(f.system)||!out.folder(f.system))return {};
    return out;
}
inline std::string filename_label(const std::string& name){
    constexpr char hex[]="0123456789ABCDEF";
    std::string result;
    for(size_t i=0;i<name.size();++i){
        unsigned char c=name[i],d=i+1<name.size()?name[i+1]:0;
        if(c>=32&&c<127)result+=char(c);
        else if((c==0xD0&&(d==0x81||(d>=0x90&&d<=0xBF)))||(c==0xD1&&((d>=0x80&&d<=0x8F)||d==0x91))){result+=char(c);result+=char(d);++i;}
        else {result+="\\x";result+=hex[c>>4];result+=hex[c&15];}
    }
    return result;
}
inline std::string size_text(uint64_t bytes){
    if(bytes<1024)return std::to_string(bytes)+" B";
    if(bytes<1024*1024)return std::to_string(bytes/1024)+" KiB";
    if(bytes<1024ull*1024*1024)return std::to_string(bytes/(1024*1024))+" MiB";
    return std::to_string(bytes/(1024ull*1024*1024))+" GiB";
}
}
