#include <algorithm>
#include <array>
#include <cerrno>
#include <cstdint>
#include <string>
#include <vector>
#include <iostream>
#include "../src/artwork.hpp"
int main(int argc,char**argv){
    if(argc!=4)return 10;
    auto webp=artwork::decode(argv[1]);auto png=artwork::decode(argv[2]);
    if(webp.w<=0||png.w<=0||artwork::decode(argv[3]).w!=0)return 11;
    if(artwork::urlFor("ob:alienhominid")!="https://oldbits.net/media/covers/alienhominid_lb.webp"||!artwork::urlFor("ob:../../bad").empty()||artwork::urlFor("pm:sprout.zip").empty())return 12;
    auto cache=std::filesystem::path(argv[3]).parent_path()/"cache";
    auto await=[&](artwork::Loader& l){
        l.request("ob:alienhominid");
        for(int i=0;i<200;i++){if(auto im=l.take("ob:alienhominid"))return im->w>0;std::this_thread::sleep_for(std::chrono::milliseconds(20));}
        return false;
    };
    {artwork::Loader l(cache);if(!await(l))return 13;}
    if(!std::filesystem::is_regular_file(cache/"ob_alienhominid.cover"))return 14;
    // The second load must work with a disabled downloader, from the cached bytes.
    setenv("PATH","/nonexistent",1);
    {artwork::Loader l(cache);if(!await(l))return 15;}
    std::cout<<"WebP, PNG, invalid input, URL allowlist, asynchronous fetch and offline cache: PASS\n";
}
