#pragma once
#include <array>
#include <optional>
#include <string>
#include <string_view>
#include <vector>
#include <filesystem>
#include <fstream>
#include <algorithm>
#include <cerrno>
#include <fcntl.h>
#include <signal.h>
#include <spawn.h>
#include <sys/wait.h>
#include <unistd.h>
extern char **environ;

namespace app_update {
namespace fs=std::filesystem;
struct Offer {std::string current,version,hash,size;};
inline std::optional<std::array<unsigned,3>> version(std::string_view s){
    std::array<unsigned,3> v{};size_t i=0;
    for(int part=0;part<3;part++){
        int n=0;while(i<s.size()&&s[i]>='0'&&s[i]<='9'){
            if(++n>3)return {};v[part]=v[part]*10+unsigned(s[i++]-'0');
        }
        if(!n)return {};
        if(part<2){if(i>=s.size()||s[i++]!='.')return {};}
    }
    if(i!=s.size())return {};return v;
}
inline bool regular(const fs::path& p){std::error_code e;return !fs::is_symlink(p,e)&&fs::is_regular_file(p,e)&&!e;}
inline std::string current(const fs::path& root){
    auto p=root/"current";std::error_code e;
    if(!regular(p)||fs::file_size(p,e)>16||e)return {};
    std::ifstream in(p);std::string s;std::getline(in,s);
    return version(s)?s:std::string{};
}
inline std::optional<Offer> parse(const std::string& raw){
    constexpr std::string_view h="ANBERHUB-UPDATE\t1\n";
    if(raw.size()>512||raw.rfind(h,0)!=0||raw.back()!='\n')return {};
    std::vector<std::string> f;size_t p=h.size();
    while(p<raw.size()-1){auto end=raw.find_first_of("\t\n",p);if(end==std::string::npos)return {};
        f.push_back(raw.substr(p,end-p));if(raw[end]=='\n'&&end!=raw.size()-1)return {};p=end+1;}
    if(f.size()!=4)return {};
    auto a=version(f[0]),b=version(f[1]);if(!a||!b||*a>=*b)return {};
    if(f[2].size()!=64||f[2].find_first_not_of("0123456789abcdef")!=std::string::npos)return {};
    if(f[3].empty()||f[3].size()>8||f[3].find_first_not_of("0123456789")!=std::string::npos)return {};
    auto n=std::stoull(f[3]);if(n==0||n>20971520)return {};
    return Offer{f[0],f[1],f[2],f[3]};
}
struct Result {bool success=false;std::optional<Offer> offer;int code=-1;};
inline std::string errorMessage(int code){
    switch(code){
      case 6:return "Update DNS lookup failed (6). Check Wi-Fi";
      case 7:return "Update connection or storage failed (7)";
      case 22:return "Update server HTTP error (22)";
      case 28:return "Update network timeout (28). Check Wi-Fi";
      case 35:case 60:return "Update TLS error. Check date and time";
      case 2:return "Invalid update helper or release manifest (2)";
      case 3:return "Updater differs from shipped version (3)";
      case -1:return "Invalid response from update helper";
      default:return "Could not check for updates (code "+std::to_string(code)+")";
    }
}
class Probe {
    pid_t pid_=0;int fd_=-1;std::string output_;bool overflow_=false;
    void readAvailable(){
        char b[256];while(fd_>=0){auto n=::read(fd_,b,sizeof(b));
            if(n>0){if(output_.size()+size_t(n)<=512)output_.append(b,size_t(n));else overflow_=true;continue;}
            if(n<0&&(errno==EAGAIN||errno==EWOULDBLOCK))break;
            if(n<0&&errno==EINTR)continue;close(fd_);fd_=-1;break;
        }
    }
public:
    void stop(){
        if(pid_>0){
            kill(-pid_,SIGTERM);
            while(waitpid(pid_,nullptr,0)<0&&errno==EINTR){}
            pid_=0;
        }
        if(fd_>=0){close(fd_);fd_=-1;}
    }
    ~Probe(){stop();}
    bool running()const{return pid_>0;}
    bool begin(const fs::path& manager,const fs::path& root,bool manual){
        if(pid_>0||!regular(manager)||!regular(root/"update.sh")||current(root).empty())return false;
        int pipefd[2];if(pipe2(pipefd,O_CLOEXEC)!=0)return false;
        posix_spawn_file_actions_t act;posix_spawnattr_t attr;
        if(posix_spawn_file_actions_init(&act)!=0){close(pipefd[0]);close(pipefd[1]);return false;}
        if(posix_spawnattr_init(&attr)!=0){posix_spawn_file_actions_destroy(&act);close(pipefd[0]);close(pipefd[1]);return false;}
        posix_spawn_file_actions_adddup2(&act,pipefd[1],STDOUT_FILENO);
        posix_spawn_file_actions_addclose(&act,pipefd[0]);posix_spawn_file_actions_addclose(&act,pipefd[1]);
        posix_spawnattr_setflags(&attr,POSIX_SPAWN_SETPGROUP);posix_spawnattr_setpgroup(&attr,0);
        std::vector<std::string> args{"/bin/sh",manager.string(),manual?"update-check-manual":"update-check",root.string()};
        std::vector<char*> av;for(auto& x:args)av.push_back(x.data());av.push_back(nullptr);
        pid_t child=0;int rc=posix_spawn(&child,av[0],&act,&attr,av.data(),environ);
        posix_spawn_file_actions_destroy(&act);posix_spawnattr_destroy(&attr);close(pipefd[1]);
        if(rc){close(pipefd[0]);return false;}
        fd_=pipefd[0];fcntl(fd_,F_SETFL,fcntl(fd_,F_GETFL)|O_NONBLOCK);
        pid_=child;output_.clear();overflow_=false;return true;
    }
    std::optional<Result> poll(){
        if(!pid_)return {};readAvailable();int status=0;auto done=waitpid(pid_,&status,WNOHANG);
        if(done==0||(done<0&&errno==EINTR))return {};
        readAvailable();if(fd_>=0){close(fd_);fd_=-1;}pid_=0;
        bool ok=done>0&&WIFEXITED(status)&&WEXITSTATUS(status)==0&&!overflow_;
        auto offer=ok&&!output_.empty()?parse(output_):std::optional<Offer>{};
        if(ok&&!output_.empty()&&!offer)ok=false;
        return Result{ok,std::move(offer),!ok&&done>0&&WIFEXITED(status)&&WEXITSTATUS(status)!=0?WEXITSTATUS(status):-1};
    }
};
}
