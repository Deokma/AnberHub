#pragma once
#include <filesystem>
#include <vector>
#include <spawn.h>
#include <sys/wait.h>
#include <cerrno>
extern char **environ;
namespace localhub {
namespace fs=std::filesystem;
inline fs::path find(const fs::path& catalog,bool firmwarePaths=true){
    std::error_code ec;
    std::vector<fs::path> roots{fs::absolute(catalog,ec).parent_path().parent_path()};
    if(firmwarePaths)for(auto p:{"/mnt/mmc/ROMS/Ports","/mnt/sdcard/ROMS/Ports","/mnt/mmc/ports","/mnt/sdcard/ports","/mnt/union/ROMS/Ports","/mnt/union/ports","/userdata/roms/ports"})roots.emplace_back(p);
    for(const auto& root:roots){
        if(root.empty())continue;
        const auto launcher=root/"OldBits Hub.sh",binary=root/"oldbits-hub"/"lbhub";
        if(fs::is_regular_file(launcher,ec)&&!fs::is_symlink(launcher,ec)&&fs::is_regular_file(binary,ec)&&!fs::is_symlink(binary,ec))
            return launcher;
    }
    return {};
}
inline int open(const fs::path& launcher){
    // No title, URL, credentials, or download instructions are passed.
    // The existing application runs as an independent child after SDL shuts down.
    if(launcher.empty())return 2;
    std::string path=launcher.string();
    char bash[]="/bin/bash";char* argv[]={bash,path.data(),nullptr};
    pid_t pid=0;if(posix_spawn(&pid,bash,nullptr,nullptr,argv,environ)!=0)return 3;
    int status=0;while(waitpid(pid,&status,0)<0){if(errno!=EINTR)return 3;}
    return WIFEXITED(status)?WEXITSTATUS(status):4;
}
}
