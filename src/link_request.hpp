#pragma once
// Local mailbox only. Existing authenticated muOS SFTP is the sole transport.
#include <algorithm>
#include <array>
#include <cerrno>
#include <charconv>
#include <cstdint>
#include <filesystem>
#include <limits>
#include <optional>
#include <string>
#include <string_view>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#include "link_recipe_ids.hpp"

namespace handheld_link {
using std::string;
namespace fs = std::filesystem;
inline constexpr char request_header[] = "ANBERHUB-LINK\t1\n";
inline constexpr char status_header[] = "ANBERHUB-LINK-STATUS\t1\n";
struct Request { string nonce, id; };
struct Status { string state; std::uint64_t done=0, total=0; };
inline bool supported(std::string_view id) { return std::find(recipe_ids.begin(),recipe_ids.end(),id)!=recipe_ids.end(); }
inline bool nonce_ok(std::string_view s) {
    return s.size()==32 && std::all_of(s.begin(),s.end(),[](char c){return (c>='0'&&c<='9')||(c>='a'&&c<='f');});
}
inline std::optional<string> small_file(const fs::path& path) {
    int fd=open(path.c_str(), O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);
    if(fd<0) return {};
    struct stat st{}; char buf[513]; size_t pos=0;
    bool ok=fstat(fd,&st)==0 && S_ISREG(st.st_mode) && st.st_size>=0 && st.st_size<=512;
    while(ok && pos<sizeof(buf)){
        ssize_t n=read(fd,buf+pos,sizeof(buf)-pos);
        if(n>0) pos+=size_t(n);
        else if(n==0) break;
        else if(errno!=EINTR) ok=false;
    }
    close(fd);
    if(!ok||pos>512) return {};
    return string(buf,pos);
}
template<size_t N> inline bool unpack(std::string_view in,std::string_view header,std::array<std::string_view,N>& out) {
    if(in.size()<=header.size()||in.substr(0,header.size())!=header||in.back()!='\n') return false;
    in.remove_prefix(header.size());in.remove_suffix(1);
    for(size_t i=0;i<N;++i){
        size_t tab=in.find('\t');
        if((i<N-1)==(tab==std::string_view::npos)) return false;
        out[i]=in.substr(0,tab);
        if(i<N-1) in.remove_prefix(tab+1);
    }
    return true;
}
inline std::optional<Request> request(const fs::path& dir) {
    auto raw=small_file(dir/"link-request.tsv");
    std::array<std::string_view,2> f;
    if(!raw||!unpack(*raw,request_header,f)||!nonce_ok(f[0])||!supported(f[1])) return {};
    return Request{string(f[0]),string(f[1])};
}
inline bool number(std::string_view s,std::uint64_t& v){
    if(s.empty()) return false;
    auto r=std::from_chars(s.data(),s.data()+s.size(),v);
    return r.ec==std::errc{} && r.ptr==s.data()+s.size() && v<=std::uint64_t(std::numeric_limits<std::int64_t>::max());
}
inline std::optional<Status> status(const fs::path& dir,const Request& req) {
    auto raw=small_file(dir/"link-status.tsv");
    std::array<std::string_view,4> f; Status value;
    if(!raw||!unpack(*raw,status_header,f)||!nonce_ok(f[0])||f[0]!=req.nonce) return {};
    if(f[1]!="awaiting"&&f[1]!="working"&&f[1]!="complete"&&f[1]!="error"&&f[1]!="cancelled") return {};
    if(!number(f[2],value.done)||!number(f[3],value.total)||value.done>value.total||
       (f[1]=="complete"&&value.done!=value.total)) return {};
    value.state=string(f[1]);return value;
}
inline std::optional<string> make_nonce(){
    std::array<unsigned char,16> b{};
    int fd=open("/dev/urandom",O_RDONLY|O_CLOEXEC);
    if(fd<0) return {};
    size_t pos=0;
    while(pos<b.size()){ssize_t n=read(fd,b.data()+pos,b.size()-pos);if(n>0)pos+=size_t(n);else if(n<0&&errno==EINTR)continue;else break;}
    close(fd);if(pos!=b.size())return {};
    constexpr char hex[]="0123456789abcdef";
    string s;for(auto c:b){s+=hex[c>>4];s+=hex[c&15];}return s;
}
inline std::optional<Request> create(const fs::path& dir,const string& id) {
    if(!supported(id))return {};
    const fs::path dest=dir/"link-request.tsv";
    struct stat st{};
    if(lstat(dest.c_str(),&st)==0){if(!S_ISREG(st.st_mode)||!request(dir))return {};}
    else if(errno!=ENOENT)return {};
    auto nonce=make_nonce();if(!nonce)return {};
    const fs::path temp=dir/(".link-request-"+*nonce+".tmp");
    string s=string(request_header)+*nonce+"\t"+id+"\n";
    int fd=open(temp.c_str(),O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC,0600);
    if(fd<0)return {};
    size_t pos=0;while(pos<s.size()){ssize_t n=write(fd,s.data()+pos,s.size()-pos);if(n>0)pos+=size_t(n);else if(n<0&&errno==EINTR)continue;else break;}
    bool ok=pos==s.size()&&fsync(fd)==0;
    if(close(fd)!=0)ok=false;
    if(!ok||rename(temp.c_str(),dest.c_str())!=0){unlink(temp.c_str());return {};}
    return Request{*nonce,id};
}
inline string describe(const Status& s) {
    if(s.state=="complete")return "Link: game files verified";
    if(s.state=="error")return "Link: error - see PC";
    if(s.state=="cancelled")return "Link: cancelled on PC";
    if(s.state=="working"){
        if(s.total)return "Link: transferring "+std::to_string(int(100.0L*s.done/s.total))+"%";
        return "Link: preparing on PC";
    }
    return "Link: waiting for PC";
}
} // namespace handheld_link
