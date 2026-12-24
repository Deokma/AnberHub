#pragma once
#include <algorithm>
#include <array>
#include <filesystem>
#include <fstream>
#include <optional>
#include <sstream>
#include <string>
#include <vector>
#include <unistd.h>

namespace appearance {
namespace fs=std::filesystem;
enum class Theme { Aero, NXE, Midnight, Classic };
enum class Layout { List, Grid, Carousel };
inline constexpr std::array<const char*,4> themes{"Aero Glass","Xbox-inspired NXE","Midnight","Classic"};
inline constexpr std::array<const char*,3> layouts{"List + cover","Cover grid","Carousel"};
inline constexpr std::array<const char*,8> tiles{"All games","PortMaster","OldBits","Deokma ports","ROM library","Settings","My library","Downloads"};
struct State {
    Theme theme=Theme::Aero;
    Layout layout=Layout::List;
    bool motion=true,largeTitles=false;
    std::array<int,8> order{0,1,2,3,4,5,6,7};
    std::array<bool,8> shown{true,true,true,true,true,true,true,true};
    std::vector<int> visible()const{
        std::vector<int> result;
        for(int i:order)if(shown[i])result.push_back(i);
        return result;
    }
    int index(int tile)const{
        auto v=visible();auto i=std::find(v.begin(),v.end(),tile);
        return i==v.end()?0:int(i-v.begin());
    }
    bool valid()const{
        if(int(theme)<0||int(theme)>3||int(layout)<0||int(layout)>2||!shown[5])return false;
        auto v=order;std::sort(v.begin(),v.end());return v==std::array<int,8>{0,1,2,3,4,5,6,7};
    }
};
inline int cycle(int current,int count,int delta){return (current+count+delta)%count;}
inline int listRows(const State& s){return s.largeTitles?6:7;}
inline int pageSize(const State& s){return s.layout==Layout::Grid?6:s.layout==Layout::Carousel?3:listRows(s);}
inline int move(int current,int count,Layout layout,int action,int rows){
    if(count<=0)return 0;
    int delta=0;
    if(action==2||action==3)delta=(action==2?-1:1)*(layout==Layout::Grid?6:layout==Layout::Carousel?3:rows);
    else if(layout==Layout::Grid){if(action==0)delta=-3;else if(action==1)delta=3;else if(action==9)delta=-1;else if(action==4)delta=1;}
    else if(layout==Layout::Carousel){if(action==0||action==9)delta=-1;else if(action==1||action==4)delta=1;}
    else{if(action==0)delta=-1;else if(action==1)delta=1;else if(action==9)delta=-rows;else if(action==4)delta=rows;}
    return std::clamp(current+delta,0,count-1);
}
inline std::string serialize(const State& s){
    std::ostringstream out;out<<"ANBERHUB-APPEARANCE 2\n"<<int(s.theme)<<' '<<int(s.layout)<<' '<<s.motion<<' '<<s.largeTitles<<'\n';
    for(int i:s.order)out<<i<<' ';out<<'\n';for(bool b:s.shown)out<<b<<' ';out<<'\n';return out.str();
}
inline std::optional<State> parse(const std::string& text){
    if(text.size()>512)return {};
    std::istringstream in(text);std::string h;std::getline(in,h);bool legacy=h=="ANBERHUB-APPEARANCE 1";if(!legacy&&h!="ANBERHUB-APPEARANCE 2")return {};
    State s;int t,l,m,b;if(!(in>>t>>l>>m>>b)||t<0||t>3||l<0||l>2||m<0||m>1||b<0||b>1)return {};
    s.theme=Theme(t);s.layout=Layout(l);s.motion=m;s.largeTitles=b;
    for(int i=0;i<(legacy?6:8);++i)if(!(in>>s.order[i]))return {};
    for(int i=0;i<(legacy?6:8);++i){int n;if(!(in>>n)||n<0||n>1)return {};s.shown[i]=n;}
    std::string extra;if(in>>extra||!s.valid())return {};return s;
}
inline State load(const fs::path& dir){
    auto p=dir/".appearance.tsv";std::error_code ec;
    if(fs::is_symlink(p,ec)||!fs::is_regular_file(p,ec)||ec||fs::file_size(p,ec)>512||ec)return {};
    std::ifstream in(p);std::string text((std::istreambuf_iterator<char>(in)),{});return parse(text).value_or(State{});
}
inline bool save(const fs::path& dir,const State& s){
    if(!s.valid())return false;
    auto p=dir/".appearance.tsv";std::error_code ec;
    auto st=fs::symlink_status(p,ec);
    if(!ec&&st.type()!=fs::file_type::not_found&&st.type()!=fs::file_type::regular)return false;
    auto tmp=(dir/".appearance.XXXXXX").string();std::vector<char> pattern(tmp.begin(),tmp.end());pattern.push_back(0);
    int fd=mkstemp(pattern.data());if(fd<0)return false;
    auto data=serialize(s);size_t n=0;bool ok=true;
    while(n<data.size()){auto rc=write(fd,data.data()+n,data.size()-n);if(rc<=0){ok=false;break;}n+=size_t(rc);}
    if(ok&&fsync(fd)!=0)ok=false;if(close(fd)!=0)ok=false;
    if(ok){fs::rename(pattern.data(),p,ec);ok=!ec;}
    if(!ok)fs::remove(pattern.data(),ec);
    return ok;
}
} // namespace appearance
