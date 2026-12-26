#pragma once
#include <algorithm>
#include <cerrno>
#include <string_view>
#include <chrono>
#include <cstdint>
#include <ctime>
#include <cstdlib>
#include <iterator>
#include <utility>
#include <filesystem>
#include <limits>
#include <optional>
#include <sstream>
#include <string>
#include <vector>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

namespace downloads {
namespace fs=std::filesystem;
inline constexpr size_t MaxRecords=48, MaxWaiting=16, MaxHistoryBytes=65536;
inline constexpr uint64_t MaxBytes=8ULL*1024*1024*1024;
struct Record {
    std::string id,title,kind,state,detail;
    uint64_t bytes=0,total=0,when=0;
};
inline bool terminal(const std::string& state){
    return state=="complete"||state=="downloaded"||state=="queued"||
           state=="error"||state=="cancelled"||state=="interrupted";
}
inline bool validState(const std::string& state){
    return terminal(state)||state=="starting"||state=="downloading"||state=="checking"||
           state=="installing"||state=="auth"||state=="waiting"||state=="backend"||state=="qr";
}
inline std::string field(std::string text,size_t limit){
    // TSV fields are inert text, never paths, commands or authentication material.
    for(char& c:text)if(static_cast<unsigned char>(c)<32||c==127)c=' ';
    if(text.size()>limit){
        size_t end=limit;
        while(end&&(static_cast<unsigned char>(text[end])&0xc0)==0x80)--end;
        text.resize(end);
    }
    return text;
}
inline bool clean(const std::string& text,size_t limit){return field(text,limit)==text;}
inline std::optional<std::string> readFile(const fs::path& path,size_t limit){
    // No symlinks, devices, FIFO, or unbounded files, even if an SD-card entry is replaced.
    int fd=open(path.c_str(),O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);
    if(fd<0)return {};
    struct stat st{};
    if(fstat(fd,&st)!=0||!S_ISREG(st.st_mode)||st.st_size<0||uint64_t(st.st_size)>limit){
        close(fd);return {};
    }
    std::string raw(size_t(st.st_size)+1,'\0');
    size_t pos=0;
    while(pos<raw.size()){
        auto n=::read(fd,raw.data()+pos,raw.size()-pos);
        if(n<=0){if(n<0){close(fd);return {};}break;}
        pos+=size_t(n);
    }
    close(fd);
    if(pos!=size_t(st.st_size))return {};
    raw.resize(pos);return raw;
}
inline std::vector<std::string> split(const std::string& text){
    std::vector<std::string> tokens;size_t p=0;
    for(;;){auto end=text.find('\t',p);tokens.push_back(text.substr(p,end-p));if(end==std::string::npos)break;p=end+1;}
    return tokens;
}
inline std::optional<uint64_t> number(const std::string& v){
    if(v.empty()||v.size()>20)return {};
    uint64_t n=0;
    for(char c:v){if(c<'0'||c>'9'||n>(std::numeric_limits<uint64_t>::max()-uint64_t(c-'0'))/10)return {};
        n=n*10+uint64_t(c-'0');}
    return n;
}
inline bool validQueueId(const std::string& id){
    if(id.size()>160)return false;
    size_t offset=0;
    if(id.rfind("pm:",0)==0){offset=3;if(id.size()<=7||id.substr(id.size()-4)!=".zip")return false;}
    else if(id.rfind("deokma:",0)==0){offset=7;if(id.size()<=offset)return false;}
    else return false;
    for(size_t i=offset;i<id.size();++i){char c=id[i];if(!((c>='A'&&c<='Z')||(c>='a'&&c<='z')||(c>='0'&&c<='9')||c=='.'||c=='_'||c=='+'||c=='-'))return false;}
    return true;
}
inline bool validQueue(const std::string& id,const std::string& kind){
    return validQueueId(id)&&((kind=="port"&&id.rfind("pm:",0)==0)||(kind=="own"&&id.rfind("deokma:",0)==0));
}
// Only package downloads can be repeated from history. A store or ROM request
// must be authorized again at its original source, even if its ID matches a port.
inline bool retryable(const Record& r){
    return (r.state=="error"||r.state=="cancelled"||r.state=="interrupted")&&validQueue(r.id,r.kind);
}
inline std::optional<std::vector<Record>> parse(const std::string& raw){
    if(raw.size()>MaxHistoryBytes)return {};
    std::istringstream in(raw);std::string line;
    if(!std::getline(in,line)||line!="ANBERHUB-DOWNLOADS\t1")return {};
    std::vector<Record> records;size_t waiting=0;
    while(std::getline(in,line)){
        auto f=split(line);
        if(records.size()>=MaxRecords||f.size()!=8||f[0].empty()||f[1].empty()||f[2].empty()||
           !clean(f[0],160)||!clean(f[1],240)||!clean(f[2],64)||!validState(f[3])||!clean(f[4],240))return {};
        if(f[3]=="waiting"&&(!validQueue(f[0],f[2])||++waiting>MaxWaiting||
           std::any_of(records.begin(),records.end(),[&](const Record& r){return r.state=="waiting"&&r.id==f[0];})))return {};
        auto bytes=number(f[5]),total=number(f[6]),when=number(f[7]);
        if(!bytes||!total||!when||*bytes>MaxBytes||*total>MaxBytes||(*total&&*bytes>*total))return {};
        records.push_back({f[0],f[1],f[2],f[3],f[4],*bytes,*total,*when});
    }
    return records;
}
inline std::string serialize(const std::vector<Record>& records){
    std::ostringstream out;out<<"ANBERHUB-DOWNLOADS\t1\n";
    for(size_t i=0;i<std::min(records.size(),MaxRecords);++i){const auto& r=records[i];
        out<<r.id<<'\t'<<r.title<<'\t'<<r.kind<<'\t'<<r.state<<'\t'<<r.detail<<'\t'
           <<r.bytes<<'\t'<<r.total<<'\t'<<r.when<<'\n';}
    return out.str();
}
inline bool save(const fs::path& path,const std::vector<Record>& records){
    auto raw=serialize(records);if(!parse(raw))return false;
    struct stat st{};
    if(lstat(path.c_str(),&st)==0&&!S_ISREG(st.st_mode))return false;
    auto pattern=(path.parent_path()/".downloads.XXXXXX").string();
    std::vector<char> buf(pattern.begin(),pattern.end());buf.push_back('\0');
    int fd=mkstemp(buf.data());if(fd<0)return false;
    size_t n=0;bool ok=true;
    while(n<raw.size()){auto written=::write(fd,raw.data()+n,raw.size()-n);if(written<=0){ok=false;break;}n+=size_t(written);}
    if(ok&&fsync(fd)!=0)ok=false;if(close(fd)!=0)ok=false;
    if(ok&&rename(buf.data(),path.c_str())!=0)ok=false;
    if(!ok)unlink(buf.data());
    return ok;
}
inline std::optional<uint64_t> progressBytes(const fs::path& sidecar,const fs::path& dest,uint64_t total){
    if(dest.empty()||total==0||total>MaxBytes)return {};
    auto raw=readFile(sidecar,128);if(!raw)return {};
    constexpr char header[]="ANBERHUB-DOWNLOAD\t1\n";
    if(raw->rfind(header,0)!=0||raw->empty()||raw->back()!='\n')return {};
    auto name=raw->substr(sizeof(header)-1,raw->size()-sizeof(header));
    // mktemp uses exactly six unpredictable alphanumeric characters. No absolute paths,
    // traversal or arbitrary filenames can be read through a tampered sidecar.
    constexpr std::string_view prefix=".anberhub.";
    if(name.size()!=prefix.size()+6||name.rfind(prefix,0)!=0)return {};
    for(size_t i=prefix.size();i<name.size();++i){char c=name[i];if(!((c>='A'&&c<='Z')||(c>='a'&&c<='z')||(c>='0'&&c<='9')))return {};}
    int fd=open(dest.c_str(),O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);if(fd<0)return {};
    struct stat st{};bool ok=fstatat(fd,name.c_str(),&st,AT_SYMLINK_NOFOLLOW)==0&&
        S_ISREG(st.st_mode)&&st.st_size>=0&&uint64_t(st.st_size)<=total;
    close(fd);if(!ok)return {};return uint64_t(st.st_size);
}
inline bool clearStale(const fs::path& p){
    // Unlink only the fixed app-owned progress marker, and only an ordinary file.
    struct stat st{};
    if(lstat(p.c_str(),&st)!=0)return errno==ENOENT;
    return S_ISREG(st.st_mode)&&unlink(p.c_str())==0;
}
class History {
    using Clock=std::chrono::steady_clock;
    fs::path dir_,path_,dest_;
    bool active_=false,pollEnabled_=false,historyReadable_=true;
    bool persist()const{return historyReadable_&&save(path_,records);}
    Clock::time_point lastPoll_{},lastMeasure_{};
    uint64_t measured_=0,speed_=0;
    void trim(){
        while(records.size()>MaxRecords){
            auto it=std::find_if(records.rbegin(),records.rend(),[](const Record& r){return terminal(r.state);});
            if(it==records.rend())break; // max 16 waiting and one active makes this unreachable.
            records.erase(std::next(it).base());
        }
    }
    void measure(uint64_t bytes){
        auto now=Clock::now();
        auto elapsed=std::chrono::duration_cast<std::chrono::milliseconds>(now-lastMeasure_).count();
        if(elapsed<500)return;
        speed_=bytes>=measured_?(bytes-measured_)*1000/uint64_t(elapsed):0;
        measured_=bytes;lastMeasure_=now;
    }
public:
    std::vector<Record> records;
    explicit History(fs::path dir):dir_(std::move(dir)),path_(dir_/".download-history.tsv"){
        if(auto raw=readFile(path_,MaxHistoryBytes)){
            if(auto parsed=parse(*raw))records=std::move(*parsed);
            else historyReadable_=false;
        }else{
            struct stat st{};
            historyReadable_=lstat(path_.c_str(),&st)!=0&&errno==ENOENT;
        }
        // A process which no longer exists must not remain displayed as active.
        // Defer writing this recovery until a subsequent operation (read-only startup).
        for(auto& r:records)if(!terminal(r.state)&&r.state!="waiting"){r.state="interrupted";r.detail="Previous session ended";}
    }
    bool active()const{return active_&&!records.empty();}
    bool enqueue(std::string id,std::string title,std::string kind,uint64_t total=0){
        if(!validQueue(id,kind)||total>MaxBytes)return false;
        title=field(std::move(title),240);kind=field(std::move(kind),64);
        if(title.empty()||kind.empty()||(active()&&records.front().id==id))return false;
        size_t count=0;
        for(const auto& r:records)if(r.state=="waiting"){if(r.id==id)return false;++count;}
        if(count>=MaxWaiting)return false;
        auto when=std::time(nullptr);auto previous=records;
        records.insert(records.begin()+(active()?1:0),
                       Record{std::move(id),std::move(title),std::move(kind),"waiting","Waiting for previous download",0,total,when>0?uint64_t(when):0});
        trim();if(!persist()){records=std::move(previous);return false;}return true;
    }
    std::optional<Record> nextQueued()const{
        // Waiting records are newest-first, so iterate backwards for FIFO dispatch.
        for(auto it=records.rbegin();it!=records.rend();++it)if(it->state=="waiting")return *it;
        return {};
    }
    bool cancelQueued(const std::string& id,std::string detail="Removed from download queue"){
        auto it=std::find_if(records.begin(),records.end(),[&](const Record& r){return r.state=="waiting"&&r.id==id;});
        if(it==records.end())return false;
        auto previous=*it;
        it->state="cancelled";it->detail=field(std::move(detail),240);
        if(!persist()){*it=std::move(previous);return false;}return true;
    }
    bool start(std::string id,std::string title,std::string kind,uint64_t total=0,fs::path destination={}){
        if(active())return false;
        id=field(std::move(id),160);title=field(std::move(title),240);kind=field(std::move(kind),64);
        if(id.empty()||title.empty()||kind.empty()||total>MaxBytes)return false;
        dest_=std::move(destination);pollEnabled_=!dest_.empty();
        if(pollEnabled_){
            // Must run before spawning the downloader, otherwise we might clear its new marker.
            bool clearedProgress=clearStale(dir_/".anberhub-download-progress");
            bool clearedPhase=clearStale(dir_/".anberhub-install-state");
            pollEnabled_=clearedProgress&&clearedPhase;
        }
        auto when=std::time(nullptr);
        auto pending=std::find_if(records.begin(),records.end(),[&](const Record& r){return r.state=="waiting"&&r.id==id&&r.kind==kind;});
        const bool promoting=pending!=records.end();
        auto previous=promoting?records:std::vector<Record>{};
        if(promoting)records.erase(pending);
        records.insert(records.begin(),Record{std::move(id),std::move(title),std::move(kind),"starting","Preparing download",0,total,when>0?uint64_t(when):0});
        trim();
        active_=true;speed_=measured_=0;lastMeasure_=Clock::now();lastPoll_={};
        if(!persist()&&promoting){
            // Never dispatch a queued operation unless its promotion was durably recorded.
            records=std::move(previous);active_=false;speed_=0;dest_.clear();pollEnabled_=false;return false;
        }
        return true; // An unwritable history must not block a fresh, explicitly confirmed operation.
    }
    bool update(std::string state,std::string detail){
        if(!active()||!validState(state)||terminal(state)||state=="waiting")return false;
        auto& r=records.front();
        bool changed=r.state!=state;
        r.state=std::move(state);r.detail=field(std::move(detail),240);
        if(r.state!="downloading")speed_=0;
        // Persist transitions only; avoid writes for repeated, high-frequency progress updates.
        if(changed)persist();
        return true;
    }
    bool update(std::string state,std::string detail,uint64_t bytes,uint64_t total){
        if(!active()||bytes>MaxBytes||total>MaxBytes||(total&&bytes>total)||
           !validState(state)||terminal(state)||state=="waiting")return false;
        auto& r=records.front();
        r.bytes=bytes;r.total=total;
        if(state=="downloading")measure(bytes);
        return update(std::move(state),std::move(detail));
    }
    void poll(){
        if(!active()||!pollEnabled_)return;
        auto now=Clock::now();
        if(now-lastPoll_<std::chrono::milliseconds(250))return;
        lastPoll_=now;
        auto& r=records.front();
        if(auto phase=readFile(dir_/".anberhub-install-state",40)){
            if(*phase=="downloading\n")update("downloading","Downloading verified package");
            else if(*phase=="checking\n")update("checking","Checking size and checksum");
            else if(*phase=="installing\n")update("installing","Installing with PortMaster");
        }
        if(auto bytes=progressBytes(dir_/".anberhub-download-progress",dest_,r.total)){
            if(*bytes>=r.bytes)r.bytes=*bytes;
        }
        if(r.state=="downloading")measure(r.bytes);
    }
    uint64_t speed()const{return active()&&records.front().state=="downloading"?speed_:0;}
    uint64_t eta()const{
        auto rate=speed();
        if(!rate||records.front().total<=records.front().bytes)return 0;
        return (records.front().total-records.front().bytes+rate-1)/rate;
    }
    bool finish(std::string state,std::string detail){
        if(!active()||!terminal(state))return false;
        auto& r=records.front();
        r.state=std::move(state);r.detail=field(std::move(detail),240);
        if((r.state=="complete"||r.state=="downloaded"||r.state=="queued")&&r.total)r.bytes=r.total;
        active_=false;speed_=0;dest_.clear();pollEnabled_=false;
        persist();return true;
    }
};
} // namespace downloads
