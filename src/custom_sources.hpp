#pragma once
#include "link_request.hpp"
#include <sstream>
#include <map>
namespace custom_sources {
using namespace handheld_link;
using Sources=std::map<string,std::vector<string>>;
inline bool url_ok(std::string_view u){
    if(u.size()<12||u.size()>512||u.substr(0,8)!="https://")return false;
    auto end=u.find('/',8);if(end==std::string_view::npos||end==8||end==u.size()-1)return false;
    return std::all_of(u.begin()+8,u.end(),[](unsigned char c){return (c>='a'&&c<='z')||(c>='A'&&c<='Z')||(c>='0'&&c<='9')||std::string_view(".-_~:/%+").find(c)!=std::string_view::npos;});
}
inline bool id_ok(std::string_view id){return !id.empty()&&id.size()<=40&&((id[0]>='a'&&id[0]<='z')||(id[0]>='0'&&id[0]<='9'))&&std::all_of(id.begin(),id.end(),[](char c){return (c>='a'&&c<='z')||(c>='0'&&c<='9')||c=='-'||c=='_';});}
inline bool spec_ok(std::string_view s){if(url_ok(s))return true;if(s.substr(0,7)!="parser:")return false;auto sep=s.find('|',7);if(sep==std::string_view::npos)return false;auto u=s.substr(sep+1);return id_ok(s.substr(7,sep-7))&&(u=="auto"||url_ok(u));}
inline std::optional<Sources> read_kind(const fs::path& dir,bool parsers){
    auto p=dir/(parsers?"custom-parsers.tsv":"custom-sources.tsv");struct stat st{};
    if(lstat(p.c_str(),&st)!=0)return errno==ENOENT?std::optional<Sources>(Sources{}):std::nullopt;
    if(!S_ISREG(st.st_mode)||st.st_size<=0||st.st_size>32768)return {};
    int fd=open(p.c_str(),O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);if(fd<0)return {};
    string data(size_t(st.st_size),'\0');size_t pos=0;while(pos<data.size()){auto n=read(fd,data.data()+pos,data.size()-pos);if(n<=0)break;pos+=size_t(n);}close(fd);if(pos!=data.size())return {};
    std::istringstream in(data);string line;if(!std::getline(in,line)||line!="ANBERHUB-SOURCES\t1")return {};
    Sources result;while(std::getline(in,line)){auto t=line.find('\t');if(t==string::npos)return {};auto id=line.substr(0,t),url=line.substr(t+1);if(!supported(id)||!spec_ok(url)||(url.rfind("parser:",0)==0)!=parsers)return {};auto& list=result[id];if(list.size()>=5||std::find(list.begin(),list.end(),url)!=list.end())return {};list.push_back(url);}return result;
}
inline std::optional<Sources> load(const fs::path& dir){
    auto direct=read_kind(dir,false),parsers=read_kind(dir,true);if(!direct||!parsers)return {};
    for(auto& [id,urls]:*parsers){auto& list=(*direct)[id];if(list.size()+urls.size()>5)return {};list.insert(list.end(),urls.begin(),urls.end());}return direct;
}
inline bool write_kind(const fs::path& dir,const Sources& sources,bool parsers){
    auto old=read_kind(dir,parsers);if(!old)return false;Sources subset;
    for(auto& [id,urls]:sources)for(auto& u:urls)if((u.rfind("parser:",0)==0)==parsers)subset[id].push_back(u);
    if(*old==subset)return true;string raw="ANBERHUB-SOURCES\t1\n";
    for(auto& [id,urls]:subset)for(auto& u:urls)raw+=id+'\t'+u+'\n';
    auto nonce=make_nonce();if(!nonce||raw.size()>32768)return false;auto tmp=dir/(".custom-source-"+*nonce),p=dir/(parsers?"custom-parsers.tsv":"custom-sources.tsv");
    int fd=open(tmp.c_str(),O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC,0600);if(fd<0)return false;
    size_t pos=0;while(pos<raw.size()){auto n=write(fd,raw.data()+pos,raw.size()-pos);if(n>0)pos+=size_t(n);else if(n<0&&errno==EINTR)continue;else break;}bool ok=pos==raw.size()&&fsync(fd)==0;if(close(fd))ok=false;
    if(!ok||rename(tmp.c_str(),p.c_str())!=0){unlink(tmp.c_str());return false;}return true;
}
inline bool save(const fs::path& dir,const Sources& sources){
    if(!load(dir))return false;
    for(auto& [id,urls]:sources){if(!supported(id)||urls.size()>5)return false;for(auto& u:urls)if(!spec_ok(u))return false;}
    return write_kind(dir,sources,false)&&write_kind(dir,sources,true);
}
}
