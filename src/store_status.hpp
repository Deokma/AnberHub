#pragma once
#include <filesystem>
#include <fstream>
#include <string>
#include <vector>
#include <optional>
#include <algorithm>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#include "link_recipe_ids.hpp"
namespace owned_store {
struct Status {std::string mode, detail; std::vector<std::string> qr;};
inline bool steam(std::string_view id) {return std::find(handheld_link::steam_recipe_ids.begin(),handheld_link::steam_recipe_ids.end(),id)!=handheld_link::steam_recipe_ids.end();}
inline std::optional<Status> read(const std::filesystem::path& path) {
    int fd=open(path.c_str(),O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);if(fd<0)return {};
    struct stat s{};char bytes[11000];ssize_t n=0;bool ok=fstat(fd,&s)==0&&S_ISREG(s.st_mode)&&s.st_size>0&&s.st_size<(long)sizeof(bytes);
    if(ok)n=::read(fd,bytes,sizeof(bytes));close(fd);if(!ok||n!=s.st_size)return {};
    std::string raw(bytes,size_t(n));const std::string h="ANBERHUB-STORE\t1\n";if(raw.rfind(h,0)!=0)return {};
    size_t pos=h.size(),tab=raw.find('\t',pos),end=raw.find('\n',pos);if(tab==std::string::npos||end==std::string::npos||tab>=end)return {};
    Status result{raw.substr(pos,tab-pos),raw.substr(tab+1,end-tab-1),{}};
    const std::string states[]={"backend","auth","qr","downloading","checking","installing","complete","cancelled","error"};
    if(std::find(std::begin(states),std::end(states),result.mode)==std::end(states)||result.detail.size()>85||std::any_of(result.detail.begin(),result.detail.end(),[](char c){return c<32||c>126;}))return {};
    pos=end+1;
    while(pos<raw.size()){end=raw.find('\n',pos);if(end==std::string::npos)return {};auto row=raw.substr(pos,end-pos);if(row.size()<21||row.size()>97||row.find_first_not_of("01")!=std::string::npos)return {};result.qr.emplace_back(std::move(row));pos=end+1;}
    if(result.mode=="qr"){if(result.qr.size()<21||result.qr.size()>97)return {};for(auto& row:result.qr)if(row.size()!=result.qr.size())return {};}
    else if(!result.qr.empty())return {};
    return result;
}
}
