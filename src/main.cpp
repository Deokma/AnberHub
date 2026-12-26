#include <SDL.h>
#include <algorithm>
#include <array>
#include <cctype>
#include <cerrno>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <regex>
#include <stdexcept>
#include <string>
#include <vector>
#include <sys/wait.h>
#include <signal.h>
#include <unistd.h>
#include "theme.hpp"
#include "font_atlas.hpp"
#include "cover_atlas.hpp"
#include "artwork.hpp"
#include "rom_artwork.hpp"
#include "rom_visuals.hpp"
#include "local_hub.hpp"
#include "link_request.hpp"
#include "store_status.hpp"
#include "custom_sources.hpp"
#include "rom_ui.hpp"
#include "ui_ux.hpp"
#include "appearance.hpp"
#include "download_center.hpp"
#include "my_library.hpp"
#include "setup_wizard.hpp"
#include "game_details.hpp"
#include "update_offer.hpp"
#include <future>
#include <chrono>
#include <memory>
namespace fs=std::filesystem;
struct Entry {std::string id,source,title,kind,status,compat,size,checksum,package,url,info;};
static bool obReleased(const Entry&e){return e.source=="OldBits"&&e.status=="Available";}
static bool obEarly(const Entry&e){return e.source=="OldBits"&&e.status=="Early access";}
static bool obFuture(const Entry&e){return e.source=="OldBits"&&!obReleased(e)&&!obEarly(e);}
static bool inSection(const Entry&e,int s){
    switch(s){case 1:return e.source=="PortMaster";case 2:return obReleased(e);case 3:return obEarly(e);case 4:return obFuture(e);case 5:return e.source=="Deokma";default:return true; /* All catalogue rows, including upcoming titles; install guards are unchanged. */}
}
static const char* sectionNames[]={"Library","PortMaster","OB Released","OB Early","OB Upcoming","Deokma","ROMs"};
static const char* sectionArgs[]={"","PortMaster","OldBits","OldBitsEarly","OldBitsUpcoming","Deokma","ROMs"};
static int sourceIndex(const std::string&s){for(int i=1;i<7;i++)if(s==sectionArgs[i])return i;return 0;}
static std::vector<std::string> split(const std::string& line) {
    std::vector<std::string> v;size_t pos=0;for(;;){auto end=line.find('\t',pos);if(end==std::string::npos){v.push_back(line.substr(pos));return v;}v.push_back(line.substr(pos,end-pos));pos=end+1;}
}
static std::vector<Entry> readCatalog(const fs::path& path) {
    std::error_code ec;auto size=fs::file_size(path,ec);if(ec||size>12*1024*1024||!app_update::regular(path))throw std::runtime_error("Catalogue unavailable/too large");
    std::ifstream in(path);std::string l;std::getline(in,l);if(!l.empty()&&l.back()=='\r')l.pop_back();if(l!="ANBERHUB\t1")throw std::runtime_error("Incorrect catalog version");
    std::set<std::string> ids;
    std::vector<Entry> result;while(std::getline(in,l)){
        if(l.size()>16384||l.find('\0')!=std::string::npos)throw std::runtime_error("Invalid catalogue row");if(!l.empty()&&l.back()=='\r')l.pop_back();if(l.empty())continue;auto v=split(l);if(v.size()!=11||result.size()>=20000)throw std::runtime_error("Invalid catalog row");
        if(v[1]!="PortMaster"&&v[1]!="OldBits"&&v[1]!="Deokma")throw std::runtime_error("Unknown provider");
        if(v[0].empty()||v[0].size()>160||!ids.insert(v[0]).second)
            throw std::runtime_error("Invalid or duplicate catalogue ID");
        if(v[2].empty()||v[2].size()>1024||v[8].size()>255||v[9].size()>2048)
            throw std::runtime_error("Invalid catalogue fields");
        result.push_back({v[0],v[1],v[2],v[3],v[4],v[5],v[6],v[7],v[8],v[9],v[10]});
    }if(in.bad()||result.empty())throw std::runtime_error("Empty catalogue");return result;
}
static bool installable(const Entry& e){
    static const std::regex name("[A-Za-z0-9._+\\-]+\\.zip",std::regex::icase);
    static const std::regex url("https://github\\.com/PortsMaster/PortMaster-(New|Releases)/releases/download/[A-Za-z0-9._\\-]+/[A-Za-z0-9._+\\-]+\\.zip",std::regex::icase);
    static const std::regex checksum("[a-f0-9]{32}"),dec("[0-9]{1,10}");
    if(e.source!="PortMaster"||e.compat!="RG40XX H / muOS"||!std::regex_match(e.package,name)||!std::regex_match(e.url,url)||!std::regex_match(e.checksum,checksum)||!std::regex_match(e.size,dec))return false;
    auto size=std::stoull(e.size);return size>0&&size<=4294967296ULL&&e.url.substr(e.url.find_last_of('/')+1)==e.package;
}
static bool sonicR12(const Entry& e){
    return e.id=="deokma:sonicdx"&&e.source=="Deokma"&&e.package=="sonicdx-muos-r12-ui-cache-preview.zip"&&e.url=="https://deokma.github.io/AnberHub/download/ports/sonicdx-muos-r12-ui-cache-preview.zip"&&e.checksum=="d5e19f7d8a5851a871d21bc0791faaab4e8eeb67197fa84a75bc2ffcaf15fad1"&&e.size=="2411578";
}
static fs::path sonicInstall(const fs::path& catalog){
    auto ports=catalog.parent_path().parent_path();
    std::vector<fs::path> choices;
    for(const char* name:{"sonicdx","sonicdx-r10-test"}){
        for(const auto& base:std::vector<fs::path>{ports,ports/"../../ports",ports/"../../Ports","/mnt/mmc/ports","/mnt/sdcard/ports"})
            choices.push_back(base/name);
    }
    fs::path result;
    for(const auto& p:choices){
        std::error_code ec;
        if(!fs::is_regular_file(p/"sonic-dx.aarch64",ec)||ec||fs::is_symlink(p,ec)||ec||fs::is_symlink(p/"sonic-dx.aarch64",ec)||ec)continue;
        auto resolved=fs::canonical(p,ec);if(ec)continue;
        if(!result.empty()){
            // exFAT and other case-insensitive SD filesystems may resolve
            // "ports" and "Ports" to the same directory with different strings.
            if(!fs::equivalent(result,resolved,ec)||ec)return {};
            continue;
        }
        result=resolved;
    }
    return result;
}
static bool ownDownload(const Entry& e){
    static const std::regex hash("[a-f0-9]{64}"),decimal("[0-9]{1,9}");
    if(e.source!="Deokma"||!std::regex_match(e.checksum,hash)||!std::regex_match(e.size,decimal))return false;
    bool allowed=(e.package=="everlastingsummer.zip"&&e.url=="https://deokma.github.io/AnberHub/download/ports/everlastingsummer.zip") || (e.package=="sonicdx-muos-r11-author-preview.zip"&&e.url=="https://github.com/Deokma/SonicDXRecomp/releases/download/r11-preview/sonicdx-muos-r11-author-preview.zip");
    const bool tinyBunny=e.id=="deokma:tinybunny"&&e.package=="tinybunny.zip"&&e.url=="https://deokma.github.io/AnberHub/download/ports/tinybunny.zip"&&e.size=="38516"&&e.checksum=="5353f4c4462c52e4ae107d1195912393442da34c5f6970485ebf0827999f96c4";
    return (allowed||tinyBunny||sonicR12(e))&&std::stoull(e.size)>0&&std::stoull(e.size)<=104857600;
}
struct Color{Uint8 r,g,b;};
static constexpr Color light{235,249,255}, muted{168,205,229}, accent{155,233,255};
static Color ink{25,59,84}, quiet{65,99,122}, linkBlue{16,92,139};
static void applyAppearance(const appearance::State& s){
    int t=int(s.theme);aero::setTheme(t,s.motion);
    const Color colors[][3]={{{25,59,84},{65,99,122},{16,92,139}},{{30,62,33},{66,86,54},{39,104,28}},{{236,239,255},{188,197,224},{188,185,255}},{{39,44,55},{73,79,93},{46,78,130}}};
    ink=colors[t][0];quiet=colors[t][1];linkBlue=colors[t][2];
}
static std::string displayText(const std::string& in){std::string s;for(unsigned char c:in)s.push_back(c<32||c==127?'?':static_cast<char>(c));return s;}
static void label(SDL_Renderer* r,int x,int y,const std::string& str,int scale,Color color,int maxChars=80){
    auto s=displayText(str);if(static_cast<int>(s.size())>maxChars){size_t c=std::max(0,maxChars-3);while(c&&(s[c]&0xC0)==0x80)--c;s=s.substr(0,c)+"...";}
    hubfont::draw(r,x,y,s,scale,color.r,color.g,color.b);
}
namespace layout {
constexpr int margin=16, full=608, contentY=80, contentH=320;
constexpr int listX=16,listW=320,detailX=348,detailW=276;
constexpr int rowX=24,rowW=304,rowY=108,rowH=40,rows=7;
constexpr int detailLeft=360,detailInner=252,actionH=32,actionY=328,secondY=364;
}
static int textWidth(const std::string& value,int scale){
    const auto& f=hubfont::fonts[std::clamp(scale-1,0,2)];
    int n=0;auto t=displayText(value);for(size_t i=0;i<t.size();)n+=f.adv[hubfont::glyph(hubfont::next(t,i))];return n;
}
static std::string cropped(const std::string& value,int scale,int width){
    auto text=displayText(value);
    const auto& font=hubfont::fonts[std::clamp(scale-1,0,2)];
    const int room=width-3,ellipsis=3*font.adv[hubfont::glyph('.')];
    int used=0;size_t cut=0;
    for(size_t i=0;i<text.size();){
        used+=font.adv[hubfont::glyph(hubfont::next(text,i))];
        if(used>room)return text.substr(0,cut)+"...";
        if(used+ellipsis<=room)cut=i;
    }
    return text;
}
static void fit(SDL_Renderer* r,int x,int y,const std::string& value,int scale,Color c,int width){
    label(r,x,y,cropped(value,scale,width),scale,c,600);
}
static void rightText(SDL_Renderer* r,int right,int y,const std::string& value,int scale,Color c,int width){
    auto text=cropped(value,scale,width);label(r,right-textWidth(text,scale),y,text,scale,c,600);
}
static void centerText(SDL_Renderer* r,int x,int y,int w,const std::string& value,int scale,Color c){
    auto text=cropped(value,scale,w);label(r,x+(w-textWidth(text,scale))/2,y,text,scale,c,600);
}
static std::vector<std::string> wrapPixels(const std::string& value,int scale,int width,bool preserve=false){
    std::vector<std::string> out;auto text=displayText(value);
    while(!text.empty()){
        const auto& font=hubfont::fonts[std::clamp(scale-1,0,2)];
        size_t end=0;
        int used=0;
        while(end<text.size()){
            auto next=end;
            used+=font.adv[hubfont::glyph(hubfont::next(text,next))];
            if(end&&used>width-3)break;
            end=next;
        }
        if(!preserve&&end<text.size()){auto space=text.rfind(' ',end);if(space!=std::string::npos&&space>0)end=space;else if(!value.empty()&&value[0]=='/'){auto slash=text.rfind('/',end-1);if(slash!=std::string::npos&&slash>0)end=slash+1;}}
        out.push_back(text.substr(0,end));text.erase(0,end);
        if(!preserve&&!text.empty()&&text.front()==' ')text.erase(0,1);
    }
    return out;
}
static void paragraph(SDL_Renderer* r,int x,int y,int width,int scale,Color c,const std::string& value,int maxLines,int lineHeight){
    auto lines=wrapPixels(value,scale,width);
    for(int i=0;i<maxLines&&i<int(lines.size());++i){
        std::string line=lines[i];if(i==maxLines-1&&i+1<int(lines.size()))line+="...";
        fit(r,x,y+i*lineHeight,line,scale,c,width);
    }
}
static void button(SDL_Renderer* r,int x,int y,int w,int h,const std::string& key,const std::string& name,bool enabled=true){
    if(enabled)aero::explorerSelection(r,x,y,w,h,.75f);else aero::windowPanel(r,x,y,w,h,true);
    if(enabled){aero::gradient(r,x+8,y+5,28,h-10,{47,97,132,255},{19,47,76,255},5,3);
        centerText(r,x+8,y+(h-16)/2,28,key,1,light);}
    fit(r,x+(enabled?46:12),y+(h-21)/2,name,2,enabled?ink:quiet,w-(enabled?58:24));
}
static void listRow(SDL_Renderer* r,int y,const std::string& title,const std::string& subtitle,bool selected){
    fit(r,layout::rowX+8,y+1,title,2,ink,layout::rowW-16);
    fit(r,layout::rowX+8,y+21,subtitle,1,subtitle=="Playable"?(aero::themeIndex==2?Color{150,230,172}:Color{24,105,60}):selected?linkBlue:quiet,layout::rowW-16);
}
static void listPanel(SDL_Renderer* r,const std::string& title,const std::string& count){
    aero::windowPanel(r,layout::listX,layout::contentY,layout::listW,layout::contentH);
    aero::windowPanel(r,layout::detailX,layout::contentY,layout::detailW,layout::contentH);
    fit(r,layout::rowX+8,layout::contentY+6,title,1,linkBlue,192);
    rightText(r,layout::listX+layout::listW-16,layout::contentY+6,count,1,quiet,104);
}
static void footer(SDL_Renderer* r,const std::string& status,bool active,const std::vector<std::string>& controls){
    aero::divider(r,layout::margin,408,layout::full);
    fit(r,layout::margin+4,417,status,1,active?accent:light,layout::full-8);
    aero::windowPanel(r,layout::margin,440,layout::full,28,true);
    int count=int(std::count_if(controls.begin(),controls.end(),[](const auto& text){return !text.empty();}));
    int i=0;
    for(const auto& text:controls){
        if(text.empty())continue;
        int x=layout::margin+i*layout::full/count;
        int end=layout::margin+(i+1)*layout::full/count;
        centerText(r,x+3,446,end-x-6,text,1,ink);
        if(i++)aero::fill(r,x,447,1,14,aero::palette().borderBottom);
    }
}
static void downloadGauge(SDL_Renderer* r,int x,int y,int w,int percent){
    aero::gradient(r,x,y,w,18,{16,39,58,255},{56,83,103,255},5,3);
    int filled=std::clamp(percent,0,100)*(w-4)/100;
    if(filled==0)return;
    const bool green=aero::themeIndex==1;
    auto top=green?aero::Rgba{213,253,125,255}:aero::Rgba{144,237,255,255};
    auto base=green?aero::Rgba{91,178,38,255}:aero::Rgba{13,152,225,255};
    aero::gradient(r,x+2,y+2,filled,14,top,base,3,2);
    aero::fill(r,x+2,y+9,filled,4,base);
}
static void urlField(SDL_Renderer* r,const std::string& value){
    aero::windowPanel(r,57,116,526,51,true);
    const bool scrolled=textWidth(value,1)>494;
    const auto& f=hubfont::fonts[0];int width=scrolled?textWidth("...",1):0;size_t start=value.size();
    while(start>0){int next=f.adv[static_cast<unsigned char>(value[start-1])-32];if(width+next>494)break;width+=next;--start;}
    auto shown=(scrolled?"...":"")+value.substr(start);
    fit(r,67,133,shown,1,ink,500);
    aero::fill(r,67+textWidth(shown,1)+2,134,1,14,{17,92,139,255});
}
static void keyboardKey(SDL_Renderer* r,int x,int y,int w,int h,const std::string& key,bool selected){
    if(selected)aero::explorerSelection(r,x,y,w,h,1.f);
    else{aero::fill(r,x,y,w,h,{27,57,88,255});aero::outline(r,x,y,w,h,{63,107,143,255});}
    bool space=key==" ";
    centerText(r,x,y+(h-(space?16:21))/2,w,space?"Space":key,space?1:2,selected?ink:light);
}
static void searchPanel(SDL_Renderer* r,const std::string& title,const std::string& hint,
                        const std::string& text,int cursor,bool russian){
    aero::modal(r,38,53,564,382);
    aero::fill(r,0,436,640,44,{6,18,36,255});
    label(r,58,70,title,3,light);
    label(r,58,102,hint,1,muted);
    aero::windowPanel(r,57,125,526,47,true);
    auto shown=text;
    while(textWidth(shown,2)>465){
        size_t next=0;hubfont::next(shown,next);
        shown.erase(0,next);
    }
    if(shown.size()!=text.size())shown="..."+shown;
    fit(r,67,138,shown.empty()?"Type a name...":shown,2,shown.empty()?quiet:ink,506);
    if(!shown.empty())aero::fill(r,70+textWidth(shown,2),140,2,17,{linkBlue.r,linkBlue.g,linkBlue.b,255});
    const auto& keys=ui_ux::searchKeyboard(russian);
    for(int i=0;i<int(keys.size());++i)
        keyboardKey(r,58+i%10*53,184+i/10*34,49,30,keys[i],i==cursor);
    label(r,58,370,"A Type     Y Erase     Start Search     B Cancel",1,accent);
    label(r,58,398,russian?"LB/RB  English keyboard":"LB/RB  Russian keyboard",1,muted);
    rightText(r,582,398,"USB keyboard supported",1,muted,246);
}
static void homeIcon(SDL_Renderer* r,int x,int y,int kind){
    using aero::Rgba;const Rgba pale{223,246,255,255}, blue{103,198,244,255}, dark{23,58,92,255};
    auto fill=[&](int a,int b,int w,int h,Rgba c){aero::fill(r,x+a,y+b,w,h,c);};
    switch(kind){
      case 0: // Gamepad
        aero::gradient(r,x+6,y+14,37,23,pale,blue,7,3);
        fill(12,20,10,4,dark);fill(15,17,4,10,dark);fill(30,19,4,4,dark);fill(35,25,4,4,dark);break;
      case 1: // Package with a folded lid
        for(int i=0;i<9;++i)fill(23-i*2,7+i,2+i*4,1,pale);
        for(int i=0;i<15;++i){
            fill(8+i,17+i/2,1,16,blue);
            fill(25+i,24-i/2,1,16,pale);
        }
        fill(14,24,5,3,dark);
        break;
      case 2: // Cartridge
        aero::gradient(r,x+10,y+7,29,35,pale,blue,4,3);fill(14,12,21,13,dark);fill(18,16,13,4,blue);
        for(int i=0;i<6;i++)fill(14+i*4,34,2,5,dark);break;
      case 3: // Flag
        fill(13,8,4,33,pale);aero::gradient(r,x+17,y+9,23,20,blue,pale,2,3);fill(17,20,18,4,dark);break;
      case 4: // Disc
        for(int a=-16;a<=16;a++){int w=int(std::sqrt(256-a*a));fill(24-w,24+a,2*w+1,1,pale);}
        for(int a=-5;a<=5;a++){int w=int(std::sqrt(25-a*a));fill(24-w,24+a,2*w+1,1,dark);}
        fill(29,11,4,5,blue);break;
      case 5: // Cog
        for(int a=-15;a<=15;a++){int w=int(std::sqrt(225-a*a));fill(24-w,24+a,2*w+1,1,pale);}
        fill(21,5,7,39,pale);fill(5,21,39,7,pale);
        for(int a=-7;a<=7;a++){int w=int(std::sqrt(49-a*a));fill(24-w,24+a,2*w+1,1,dark);}break;
      case 6: // local library
        aero::gradient(r,x+7,y+12,34,27,pale,blue,4,3);fill(10,9,15,7,pale);fill(11,19,26,3,dark);fill(11,27,26,3,dark);break;
      case 7: // download center
        fill(10,31,28,7,pale);fill(21,8,6,23,blue);
        for(int i=0;i<9;i++)fill(15+i,20+i,18-2*i,1,blue);break;
    }
}
static const char* displaySection(int i){
    const char* labels[]={"All games","PortMaster","OldBits / Released","OldBits / Early access","OldBits / Upcoming","Deokma ports","ROM library"};return labels[std::clamp(i,0,6)];
}
static pid_t spawn(const std::vector<std::string>& args){
    std::vector<char*> a;for(auto& x:args)a.push_back(const_cast<char*>(x.c_str()));a.push_back(nullptr);
    posix_spawnattr_t attr;if(posix_spawnattr_init(&attr)!=0)return 0;
    posix_spawnattr_setflags(&attr,POSIX_SPAWN_SETPGROUP);posix_spawnattr_setpgroup(&attr,0);
    pid_t pid=0;int rc=posix_spawn(&pid,a[0],nullptr,&attr,a.data(),environ);posix_spawnattr_destroy(&attr);
    return rc==0?pid:0;
}
// Refreshing metadata never occupies the single installation slot. The helper
// stages .next. Validate and replace it off the SDL thread, then hand the new
// immutable rows to the UI only when it is safe to change the selection.
class CatalogRefresh {
    pid_t pid_=0;
    std::future<std::vector<Entry>> parsed_;
public:
    bool busy()const{return pid_>0||parsed_.valid();}
    bool begin(const fs::path& manager,const fs::path& catalog){
        if(!busy()&&app_update::regular(manager))
            pid_=spawn({"/bin/sh",manager.string(),"refresh",catalog.string()});
        return busy();
    }
    void stop(){
        if(pid_>0){
            kill(-pid_,SIGTERM);
            while(waitpid(pid_,nullptr,0)<0&&errno==EINTR){}
            pid_=0;
        }
        if(parsed_.valid())parsed_.wait();
    }
    ~CatalogRefresh(){stop();}
    std::optional<std::vector<Entry>> poll(const fs::path& catalog,bool canApply){
        if(pid_>0){
            int status=0;
            auto done=waitpid(pid_,&status,WNOHANG);
            if(done==0||(done<0&&errno==EINTR))return {};
            pid_=0;
            if(done<0||!WIFEXITED(status)||WEXITSTATUS(status)!=0)
                throw std::runtime_error("Refresh failed. Using the saved catalogue.");
            parsed_=std::async(std::launch::async,[catalog]{
                const fs::path tmp=catalog.string()+".next";
                auto fresh=readCatalog(tmp);
                fs::rename(tmp,catalog);
                return fresh;
            });
        }
        if(!canApply||!parsed_.valid()||parsed_.wait_for(std::chrono::milliseconds(0))!=std::future_status::ready)return {};
        return parsed_.get();
    }
};
int main(int argc,char**argv){
    fs::path catalog="catalog.tsv",autoinstall,manager="./manage.sh";std::string screenshot,initialSource,artFixture,initialSelected;Uint32 screenshotDelay=0;bool romFailed=false,windowed=false,check=false,returned=false,hubError=false,checkHub=false,startLibrary=false,startDownloads=false,startWizard=false,startCard=false;
    for(int i=1;i<argc;i++){std::string a=argv[i];if(a=="--catalog"&&i+1<argc)catalog=argv[++i];else if(a=="--autoinstall"&&i+1<argc)autoinstall=argv[++i];else if(a=="--manager"&&i+1<argc)manager=argv[++i];else if(a=="--screenshot"&&i+1<argc){screenshot=argv[++i];windowed=true;}else if(a=="--screenshot-delay"&&i+1<argc){try{screenshotDelay=std::min(5000u,static_cast<unsigned>(std::stoul(argv[++i])));}catch(...){return 2;}}else if(a=="--artwork-file"&&i+1<argc)artFixture=argv[++i];else if(a=="--source"&&i+1<argc)initialSource=argv[++i];else if(a=="--selected-id"&&i+1<argc)initialSelected=argv[++i];else if(a=="--rom-error")romFailed=true;else if(a=="--returned-from-hub")returned=true;else if(a=="--hub-error"){returned=true;hubError=true;}else if(a=="--check-oldbits-hub")checkHub=true;else if(a=="--library")startLibrary=true;else if(a=="--downloads")startDownloads=true;else if(a=="--setup")startWizard=true;else if(a=="--card")startCard=true;else if(a=="--windowed")windowed=true;else if(a=="--check-catalog")check=true;else{std::cerr<<"Unknown option\n";return 2;}}
    bool bundledFallback=false;
    std::vector<Entry> entries;
    try{entries=readCatalog(catalog);}
    catch(const std::exception& e){
        std::cerr<<e.what()<<"\n";
        // Keep a damaged SD cache in place for inspection. Use the catalogue
        // shipped next to this installed manager until a valid refresh arrives.
        if(check||!app_update::regular(manager)||manager.parent_path().parent_path().filename()!="versions")return 1;
        try{entries=readCatalog(manager.parent_path()/"catalog.tsv");bundledFallback=true;}
        catch(...){return 1;}
    }
    if(screenshotDelay&&screenshot.empty())return 2;
    if(!artFixture.empty()&&screenshot.empty()){std::cerr<<"--artwork-file requires --screenshot\n";return 2;}
    if(checkHub){auto path=localhub::find(catalog);std::cout<<(path.empty()?"Local Hub not found":path.string())<<"\n";return path.empty()?1:0;}
    if(check){std::cout<<"Catalog entries: "<<entries.size()<<"\n";for(int i=0;i<6;i++)std::cout<<sectionNames[i]<<": "<<std::count_if(entries.begin(),entries.end(),[&](const Entry&e){return inSection(e,i);})<<"\n";return 0;}
    artwork::Image fixture;
    if(!artFixture.empty()){
        fixture=artwork::decode(artFixture);
        if(!fixture.w){std::cerr<<"Invalid artwork fixture\n";return 3;}
    }
    if(SDL_Init(SDL_INIT_VIDEO|(screenshot.empty()?SDL_INIT_GAMECONTROLLER:0))!=0){std::cerr<<SDL_GetError()<<"\n";return 1;}
    SDL_Window* w=SDL_CreateWindow("AnberHub",SDL_WINDOWPOS_CENTERED,SDL_WINDOWPOS_CENTERED,640,480,windowed?0:SDL_WINDOW_FULLSCREEN_DESKTOP);
    if(!w){SDL_Quit();return 1;}SDL_Renderer* r=SDL_CreateRenderer(w,-1,screenshot.empty()?SDL_RENDERER_ACCELERATED|SDL_RENDERER_PRESENTVSYNC:SDL_RENDERER_SOFTWARE);
    if(!r)r=SDL_CreateRenderer(w,-1,SDL_RENDERER_SOFTWARE);if(!r){SDL_DestroyWindow(w);SDL_Quit();return 1;}SDL_RenderSetLogicalSize(r,640,480);
    SDL_GameController* pad=nullptr;for(int i=0;screenshot.empty()&&i<SDL_NumJoysticks()&&!pad;i++)if(SDL_IsGameController(i))pad=SDL_GameControllerOpen(i);
    artwork::Texture art;std::unique_ptr<artwork::Gallery> gallery;std::unique_ptr<rom_artwork::Gallery> romGallery;rom_visuals::DeviceAtlas romDevices;
    if(screenshot.empty())gallery=std::make_unique<artwork::Gallery>(catalog.parent_path()/"artwork-cache");
    else if(fixture.w)art.set(r,fixture,0);
    std::vector<size_t> visible;int source=sourceIndex(initialSource),selected=0,top=0;aero::SelectionMotion motion;int lastTop=-1,lastSource=-1;bool ready=false,running=true,confirm=false;std::string query,notice;bool home=initialSource.empty()&&!returned;int homePage=0,homeRow=0,oldRow=0,settingsRow=0,optionRow=0,searchKey=0;bool browseOptions=false,searchEdit=false,cardOpen=startCard&&!home;std::string searchDraft;bool russianSearch=false;pid_t job=0;int mode=0;
    appearance::State style=appearance::load(catalog.parent_path()),draft=style,tilesBackup=style;applyAppearance(style);
    int appearanceRow=0,tileRow=0;std::string appearanceNotice;
    auto filter=[&](){const auto folded=ui_ux::searchFold(query);visible.clear();for(size_t i=0;i<entries.size();i++){const auto&e=entries[i];if(!inSection(e,source))continue;if(ready&&e.kind!="Ready to run")continue;if(!query.empty()&&ui_ux::searchFold(e.title).find(folded)==std::string::npos)continue;visible.push_back(i);}selected=0;top=0;};
    std::array<size_t,4> sectionSizes{};
    auto countSections=[&](){
        sectionSizes={entries.size(),0,0,0};
        for(const auto& e:entries)++sectionSizes[e.source=="PortMaster"?1:e.source=="OldBits"?2:3];
    };
    countSections();
    fs::path hub=localhub::find(catalog);bool openHub=false;std::string hubSelection,hubReturnSection;
    if(returned)notice=hubError?"OldBits Hub closed with an error":"Returned from OldBits Hub";
    filter();if(!initialSelected.empty())for(size_t i=0;i<visible.size();i++)if(entries[visible[i]].id==initialSelected){selected=int(i);top=std::max(0,selected-(appearance::pageSize(style)-1));break;}SDL_StartTextInput();
    CatalogRefresh metadata;
    const std::string refreshing="Refreshing catalogue...";
    auto refresh=[&](){
        notice=metadata.begin(manager,catalog)?refreshing:"Cannot start refresh";
    };
    if(bundledFallback)notice="Using bundled catalogue. Start retries the refresh.";
    else if(screenshot.empty()&&!returned&&source!=6&&app_update::regular(manager))refresh();
    const auto linkDir=catalog.parent_path();
    const auto installedVersion=app_update::current(linkDir);
    app_update::Probe updateProbe;std::optional<app_update::Offer> updateOffer;
    bool updateManual=false,showUpdate=false,updateDismissed=false;
    std::string restartVersion,applyingVersion;
    auto checkUpdates=[&](bool manual){
        if(updateProbe.running()){if(manual){updateManual=true;notice="Checking for updates...";}return;}
        updateManual=manual;
        if(manual){updateDismissed=false;updateOffer.reset();notice="Checking for updates...";}
        if(!updateProbe.begin(manager,linkDir,manual)&&manual)notice="Update helper unavailable; install the current preview ZIP";
    };
    if(screenshot.empty()&&!returned&&!startLibrary&&!startDownloads&&!startWizard)checkUpdates(false);

    const auto portsRoot=autoinstall.empty()?linkDir.parent_path():autoinstall.parent_path();
    downloads::History history(linkDir);bool queueBlocked=false;
    std::vector<my_library::Record> localGames;std::future<std::vector<my_library::Record>> libraryScan;
    int libraryRow=0,downloadsRow=0;bool libraryConfirm=false;std::optional<my_library::Record> launchGame;
    std::string libraryNotice;bool launchSelected=false;
    auto scanLibrary=[&](){
        if(libraryScan.valid())return;
        if(!screenshot.empty())localGames=my_library::scan(linkDir,portsRoot);
        else try{libraryScan=std::async(std::launch::async,[linkDir,portsRoot](){return my_library::scan(linkDir,portsRoot);});}
        catch(...){libraryNotice="Could not start the library scan";}
    };
    auto openLibrary=[&](){home=true;homePage=6;homeRow=style.index(6);libraryRow=0;libraryConfirm=false;libraryNotice.clear();scanLibrary();};
    auto openDownloads=[&](){home=true;homePage=7;homeRow=style.index(7);downloadsRow=0;};
    std::optional<setup_wizard::State> wizard;
    bool wizardFromSettings=false;std::string wizardNotice;
    auto openWizard=[&](bool fromSettings){wizard=setup_wizard::begin(linkDir,portsRoot,style);wizardFromSettings=fromSettings;wizardNotice.clear();home=true;homePage=8;};
    if(startLibrary)openLibrary();else if(startDownloads)openDownloads();
    else if(startWizard||(home&&screenshot.empty()&&setup_wizard::shouldOffer(linkDir)))openWizard(false);

    // ROM launch state
    bool romLaunchPending=false;
    std::string romLaunchSystem,romLaunchFile;

    const auto phaseFile=linkDir/".anberhub-install-state";
    const auto storeFile=linkDir/".store-status";
    auto installing=[&](){if(job>0&&mode==7)return true;if(job>0&&(mode==5||mode==6)){auto st=owned_store::read(storeFile);return st&&st->mode=="installing";}if(job<=0||mode!=2)return false;return downloads::readFile(phaseFile,40)=="installing\n";};
    std::string installKind;
    const auto sonicDir=sonicInstall(catalog);
    auto sonicUpdate=[&](const Entry& e){return sonicR12(e)&&!sonicDir.empty();};
    auto canQueue=[&](const Entry&e){return !sonicUpdate(e)&&((installable(e)&&!autoinstall.empty())||ownDownload(e));};
    auto startPackage=[&](const Entry&e){
        if(!canQueue(e)||job)return false;
        bool mine=ownDownload(e);auto dest=mine?linkDir/"downloads":autoinstall;
        if(!history.start(e.id,e.title,mine?"own":"port",std::stoull(e.size),dest)){notice="Cannot persist download queue";return false;}
        job=spawn({"/bin/sh",manager.string(),mine?"own":"install",dest.string(),e.package,e.url,e.size,e.checksum,phaseFile.string()});
        mode=mine?3:2;installKind=e.kind;notice=job>0?"Downloading official package...":"Cannot start downloader";
        if(!job){history.finish("error",notice);mode=0;}
        return job>0;
    };

    auto linkReq=handheld_link::request(linkDir);
    std::optional<handheld_link::Status> linkStat;
    std::string linkPromptId,storePromptId,customId,customUrl,customMessage,customProvider;int storeChoice=0,customRow=0,keyIndex=0,customEditMode=0;bool customEdit=false;
    bool urlUpper=false;
    const auto urlKeys=ui_ux::urlKeys;
    auto customList=custom_sources::load(linkDir);Uint32 linkLastPoll=0;bool linkPoll=true;
    auto canLink=[](const Entry& e){return e.source=="PortMaster"&&handheld_link::supported(e.id);};
    auto linkActive=[&](){return linkReq&&(!linkStat||linkStat->state=="awaiting"||linkStat->state=="working");};
    auto startStore=[&](const std::string& id,const std::string& provider,const std::string& url=std::string{}){
        if(autoinstall.empty()){notice="Install PortMaster first";return;}if(job){notice="Finish the current operation first";return;}
        std::error_code ec;if(fs::is_regular_file(storeFile,ec)&&!fs::is_symlink(storeFile,ec))fs::remove(storeFile,ec);
        std::vector<std::string> args{"/bin/sh",manager.string(),"store",provider,linkDir.string(),autoinstall.parent_path().string(),id};
        if(provider=="custom"||provider=="parser"||provider=="config")args.push_back(url);
        if(provider!="config"){auto it=std::find_if(entries.begin(),entries.end(),[&](const Entry&e){return e.id==id;});history.start(id,it==entries.end()?id:it->title,"store");}
        job=spawn(args);mode=5;notice=job>0?"Preparing own game files...":"Cannot start store helper";
        if(!job&&history.active())history.finish("error",notice);
    };

    // ROMs is a separate backend-owned catalogue. No URLs or file paths are
    // inferred from the PortMaster catalogue, and no emulator is started here.
    std::optional<rom_ui::Snapshot> romSnapshot;
    std::future<std::optional<rom_ui::Snapshot>> romRead;
    std::string romFeedback;
    bool discardRead=false;
    std::string romSystem,romSystemName,romSourceId,romEditValue,romDeleteName,romMessage,romPending,romAction;
    int romStage=0,romRow=0,romSystemRow=0,romKey=0,romSourceRow=0;bool romImport=false,romUpper=false,romSearch=false,romRefresh=false;int romReturnStage=2,romSearchKey=0;bool romCoverGrid=true;
    std::string romQuery,romSearchDraft,romChosenToken,romChosenTitle,romInfoName;std::uint64_t romInfoSize=0;std::vector<rom_ui::Rom> romFiles;std::vector<rom_ui::Available> romAvailable;
    auto filterRomFiles=[&](){romFiles.clear();romAvailable.clear();if(romSnapshot){const auto& files=romSnapshot->files(romSystem);const auto q=ui_ux::searchFold(romQuery);for(const auto& f:files)if(q.empty()||ui_ux::searchFold(f.name).find(q)!=std::string::npos)romFiles.push_back(f);for(const auto& a:romSnapshot->available)if(((romStage!=6&&romStage!=7)||a.source==romSourceId)&&(q.empty()||ui_ux::searchFold(a.title).find(q)!=std::string::npos))romAvailable.push_back(a);}};
    const auto romPorts=autoinstall.empty()?linkDir:autoinstall.parent_path();
    const auto& romKeys=urlKeys;
    auto romEnter=[&](){
        romStage=0;romRow=0;romSystemRow=0;romSystem.clear();romSystemName.clear();romMessage.clear();romSnapshot.reset();romQuery.clear();romSearch=false;romRefresh=false;romFiles.clear();romAvailable.clear();
        if(screenshot.empty())romPending="all";
        else {
            romSnapshot=rom_ui::read(linkDir);
            if(romSnapshot&&!initialSelected.empty()&&romSnapshot->system(initialSelected)&&romSnapshot->folder(initialSelected)){
                romSystem=initialSelected;romSystemName=romSnapshot->system(romSystem)->name;romStage=1;filterRomFiles();
            }
        }
    };
    auto romLeave=[&](int section){
        discardRead=romRead.valid();romFeedback.clear();
        romPending.clear();romStage=0;romMessage.clear();romEditValue.clear();romSnapshot.reset();romQuery.clear();romSearch=false;romRefresh=false;romFiles.clear();romAvailable.clear();
        source=section;ready=false;filter();home=true;homePage=0;homeRow=style.index(4);
    };
    auto startRom=[&](const std::string& command,const std::string& system,const std::string& argument=std::string{}){
        if(job>0||!app_update::regular(manager)){romMessage="ROM helper is not available";return false;}
        {std::error_code ec;if(fs::is_regular_file(storeFile,ec)&&!fs::is_symlink(storeFile,ec))fs::remove(storeFile,ec);}
        std::vector<std::string> args{"/bin/sh",manager.string(),"store",command,linkDir.string(),romPorts.string(),system};
        if(command!="rom-list"&&command!="rom-list-refresh")args.push_back(argument);
        if(command=="rom"||command=="catalog-get")history.start("rom:"+system,"ROM library / "+system,"rom");
        job=spawn(args);if(job<=0){romMessage="Cannot start ROM helper";if(history.active())history.finish("error",romMessage);return false;}
        mode=6;romAction=command;return true;
    };
    auto romState=[&](){return romSnapshot?romSnapshot->catalogState(romSourceId):nullptr;};
    auto romView=[&](){return romStage==3||romStage==4?romReturnStage:romStage==5||romStage==9?1:romStage==7?6:romStage;};
    auto romTab=[&](){int view=romView();return view==1?0:view==8?2:1;};
    auto romSelectTab=[&](int tab){romStage=tab==0?1:tab==1?2:8;romRow=0;romQuery.clear();romMessage.clear();romSearch=false;filterRomFiles();};
    auto romCount=[&](){
        if(!romSnapshot)return 0;
        switch(romView()){
            case 0:return int(romSnapshot->systems.size());
            case 1:return int(romFiles.size());
            case 2:return int(romSnapshot->eligible(romSystem).size());
            case 8:return 1+int(romSnapshot->eligible(romSystem).size());
            case 6:return int(romAvailable.size())+(romState()?1:0);
        }
        return 0;
    };
    auto romMove=[&](int delta){romRow=std::clamp(romRow+delta,0,std::max(0,romCount()-1));};
    auto performRom=[&](int action){
        if(romRead.valid()){
            if(action==6)romLeave(0);
            return;
        }
        if(job>0||!romPending.empty()){
            if(action==10&&job>0&&history.active()){openDownloads();return;}
            if(action==6){
                if(job>0&&mode==6){
                    if(installing()||romAction=="rom-delete"){romMessage="Please wait for the local operation";return;}
                    romMessage="Cancelling current operation...";kill(-job,SIGTERM);
                }else romLeave(0);
            }
            return;
        }
        if(romSearch){
            if(action==6){romSearch=false;return;}
            ui_ux::editSearch(action,russianSearch,romSearchKey,romSearchDraft);
            if(action==7){romQuery=romSearchDraft;filterRomFiles();romRow=0;romSearch=false;romMessage.clear();}
            return;
        }
        if(romStage==3){
            if(action==6){romEditValue.clear();romStage=romReturnStage;romRow=0;return;}
            romKey=ui_ux::moveKey(romKey,action,int(romKeys.size()),ui_ux::columns);
            if(action==2)romUpper=!romUpper;
            if(action==5)ui_ux::append(romEditValue,ui_ux::key(romKey,romUpper));
            if(action==8&&!romEditValue.empty())romEditValue.pop_back();
            if(action==7){
                if(!custom_sources::url_ok(romEditValue)&&!(romImport&&romEditValue=="local")){romMessage=romImport?"Use local or HTTPS JSON URL without query/credentials":"HTTPS URL only; omit queries, fragments and credentials";return;}
                romMessage.clear();
                if(romImport){if(startRom("rom-config",romSystem,romEditValue)){romEditValue.clear();romStage=romReturnStage;}}
                else romStage=4;
            }return;
        }
        if(romStage==4){
            if(action==6){romStage=3;return;}
            if(action==5&&custom_sources::id_ok(romSourceId)&&custom_sources::url_ok(romEditValue)){
                if(startRom("rom",romSystem,"parser:"+romSourceId+"|"+romEditValue)){romEditValue.clear();romStage=1;romRow=0;}
            }return;
        }
        if(romStage==7){
            if(action==6){romStage=6;return;}
            if(action==5&&!romChosenToken.empty()&&startRom("catalog-get",romSystem,romSourceId+"|"+romChosenToken)){romStage=6;romChosenToken.clear();}
            return;
        }
        if(romStage==9){
            if(action==6){romStage=1;return;}
            if(action==5&&rom_ui::basename_ok(romInfoName)){
                if(!screenshot.empty())return;
                if(!app_update::regular(manager)){romMessage="ROM helper is not available";romStage=1;return;}
                romLaunchSystem=romSystem;
                romLaunchFile=romInfoName;
                romLaunchPending=true;
                running=false;
                return;
            }
            if(action==8&&rom_ui::basename_ok(romInfoName)&&rom_ui::filename_label(romInfoName).size()<=320){romDeleteName=romInfoName;romStage=5;}return;
        }
        // Shoulders switch tabs; D-pad navigates cards or entries.
        if((romStage==1||romStage==2||romStage==6||romStage==8)&&(action==2||action==3)){
            int next=std::clamp(romTab()+(action==3?1:-1),0,2);
            if(next!=romTab())romSelectTab(next);return;
        }
        if((romStage==1||romStage==6)&&action==10){romCoverGrid=!romCoverGrid;return;}
        if(romStage==6){
            if(action==6){romStage=2;romRow=romSourceRow;romQuery.clear();romMessage.clear();filterRomFiles();romPending=romSystem;return;}
            if(action==7){romMessage.clear();romRow=0;startRom("catalog-refresh",romSystem,romSourceId);return;}
            if(action==11){romSearch=true;romSearchDraft=romQuery;romSearchKey=0;return;}
            if(action==0)romMove(romCoverGrid?-3:-1);if(action==1)romMove(romCoverGrid?3:1);if(action==9)romMove(romCoverGrid?-1:-6);if(action==4)romMove(romCoverGrid?1:6);
            if(action==5&&romRow==int(romAvailable.size())&&romState()&&romState()->more){romMessage.clear();startRom("catalog-load-more",romSystem,romSourceId);return;}
            if(action==5&&romRow<int(romAvailable.size())){
                const auto& item=romAvailable[romRow];
                if(item.token.empty()){romMessage="Metadata only; authorized download not available";return;}
                romChosenToken=item.token;romChosenTitle=item.title;romStage=7;
            }
            return;
        }
        if(romStage==5){
            if(action==6){romStage=1;romDeleteName.clear();return;}
            if(action==5&&rom_ui::basename_ok(romDeleteName)){
                if(startRom("rom-delete",romSystem,romDeleteName)){romStage=1;romRow=0;romDeleteName.clear();}
            }return;
        }
        if(action==6){
            if(romStage==1||romStage==2||romStage==8){romStage=0;romRow=romSystemRow;romQuery.clear();romMessage.clear();romFiles.clear();romPending="all";}
            else romLeave(0);
            return;
        }
        if(action==7){romMessage.clear();romRefresh=false;romPending=romStage==0?"all":romSystem;return;}
        if(romStage==0){
            if(action==0)romMove(-3);if(action==1)romMove(3);
            if(action==9&&romRow%3>0)romMove(-1);
            if(action==4&&romRow%3<2)romMove(1);
            if(action==2)romMove(-6);if(action==3)romMove(6);
            if(romSnapshot&&action==5&&romRow<int(romSnapshot->systems.size())){
                romSystemRow=romRow;romSystem=romSnapshot->systems[romRow].id;romSystemName=romSnapshot->systems[romRow].name;
                romSelectTab(0);romFiles.clear();romPending=romSystem;
            }return;
        }
        if(action==0)romMove(romStage==1&&romCoverGrid?-3:-1);if(action==1)romMove(romStage==1&&romCoverGrid?3:1);if(action==9)romMove(romStage==1&&romCoverGrid?-1:-6);if(action==4)romMove(romStage==1&&romCoverGrid?1:6);
        if(!romSnapshot)return;
        if(romStage==1){
            if(action==11){romSearch=true;romSearchDraft=romQuery;romSearchKey=0;return;}
            if(action==5&&romFiles.empty()){romSelectTab(1);return;}
            if(romRow>=0&&romRow<int(romFiles.size())){
                const auto& file=romFiles[romRow];
                if(action==5){romInfoName=file.name;romInfoSize=file.size;romStage=9;return;}
                if(action==8&&rom_ui::basename_ok(file.name)){
                    if(rom_ui::filename_label(file.name).size()>320){romMessage="File name is too long to confirm safely";return;}
                    romDeleteName=file.name;romStage=5;
                }
            }return;
        }
        if(romStage==8&&action==5){
            if(romRow==0){romImport=true;romEditValue="local";romReturnStage=8;romKey=0;romUpper=false;romStage=3;romMessage.clear();}
            else {
                int selectedSource=romRow-1;
                romSelectTab(1);
                romRow=std::min(selectedSource,std::max(0,romCount()-1));
            }
            return;
        }
        if(romStage==2&&action==5){
            auto providers=romSnapshot->eligible(romSystem);
            if(providers.empty()){romSelectTab(2);return;}
            if(romRow>=int(providers.size()))return;
            const auto& selected=providers[romRow];
            romImport=false;romSourceId=selected.id;
            if(selected.catalog){
                romSourceRow=romRow;romStage=6;romRow=0;romQuery.clear();romMessage.clear();filterRomFiles();
                if(screenshot.empty())startRom("catalog",romSystem,romSourceId);return;
            }
            romEditValue="https://";romStage=3;romReturnStage=2;romKey=0;romUpper=false;romMessage.clear();return;
        }
    };
    if(source==6){
        romEnter();
        if(screenshot.empty()&&!initialSelected.empty()){
            romSystem=initialSelected;
            romStage=1;
            romPending=romSystem;
        }
    }
    auto enterSection=[&](int section,bool onlyReady=false){
        home=false;homePage=0;browseOptions=false;searchEdit=false;cardOpen=false;source=section;ready=onlyReady;query.clear();filter();
        if(section==6)romEnter();
    };
    auto perform=[&](int action){
        if(mode==7&&job)return;
        if(showUpdate&&updateOffer){
            if(action==6){showUpdate=false;updateDismissed=true;updateOffer.reset();notice="Update postponed";return;}
            if(action==5&&!job){
                auto o=*updateOffer;showUpdate=false;updateOffer.reset();updateDismissed=true;
                job=spawn({"/bin/sh",manager.string(),"update-apply",linkDir.string(),o.version,o.hash,o.size});
                if(job){mode=7;applyingVersion=o.version;notice="Updating AnberHub...";}
                else notice="Could not start update; check again in Settings";
            }return;
        }
        if(home){
            if(homePage==6){
                if(libraryConfirm){
                    if(action==6){libraryConfirm=false;launchGame.reset();}
                    if(action==5&&launchGame&&!job&&screenshot.empty()){
                        if(my_library::isLauncher(*launchGame,linkDir,portsRoot)){launchSelected=true;running=false;}
                        else{libraryNotice="Launcher is no longer available";libraryConfirm=false;launchGame.reset();}
                    }return;
                }
                if(action==6){homePage=0;return;}
                if(action==7){scanLibrary();return;}
                if(action==0)libraryRow=std::max(0,libraryRow-1);if(action==1)libraryRow=std::min(std::max(0,int(localGames.size())-1),libraryRow+1);
                if(action==2)libraryRow=std::max(0,libraryRow-7);if(action==3)libraryRow=std::min(std::max(0,int(localGames.size())-1),libraryRow+7);
                if(action==5&&!localGames.empty()&&libraryRow<int(localGames.size())){
                    auto& e=localGames[libraryRow];if(e.kind==my_library::Kind::Launcher&&!job){launchGame=e;libraryConfirm=true;}
                    else libraryNotice=job?"Finish the current operation first":"Archive only; install through its official workflow.";
                }return;
            }
            if(homePage==7){
                if(action==6){homePage=0;return;}
                if(action==7){queueBlocked=false;notice="Queue enabled";return;}
                if(action==0)downloadsRow=std::max(0,downloadsRow-1);if(action==1)downloadsRow=std::min(std::max(0,int(history.records.size())-1),downloadsRow+1);
                if(action==2)downloadsRow=std::max(0,downloadsRow-7);if(action==3)downloadsRow=std::min(std::max(0,int(history.records.size())-1),downloadsRow+7);
                if(action==8&&downloadsRow<int(history.records.size())){
                    auto e=history.records[downloadsRow];
                    if(e.state=="waiting"){notice=history.cancelQueued(e.id)?"Removed from download queue":"Could not update queue";}
                    else if(downloadsRow==0&&history.active()&&job&&!installing()){kill(-job,SIGTERM);notice="Cancelling download...";}
                    else notice="This operation cannot be cancelled";
                }
                if(action==5&&downloadsRow<int(history.records.size())){
                    auto e=history.records[downloadsRow];
                    if(downloads::retryable(e)){
                        auto it=std::find_if(entries.begin(),entries.end(),[&](const Entry& x){return x.id==e.id;});
                        if(it!=entries.end()&&canQueue(*it)&&std::stoull(it->size)==e.total&&
                           (e.kind=="own")==ownDownload(*it)&&history.enqueue(it->id,it->title,e.kind,e.total))
                            notice="Retry added to queue";
                        else notice="Retry through the original game card";
                    }
                }return;
            }
            if(homePage==8&&wizard){
                if(action==6){if(wizard->move(-1))return;applyAppearance(style);wizard.reset();homePage=wizardFromSettings?2:0;return;}
                if(wizard->step==setup_wizard::Step::Appearance){
                    if(action==0||action==1)wizard->layoutFocus=!wizard->layoutFocus;
                    if(action==4||action==9){wizard->change(action==4?1:-1);applyAppearance(wizard->appearance);}
                }
                if(action==5||action==7){
                    if(wizard->last()){
                        if(appearance::save(linkDir,wizard->appearance)){style=wizard->appearance;applyAppearance(style);if(setup_wizard::complete(linkDir)){wizard.reset();homePage=wizardFromSettings?2:0;notice="Setup complete";}else wizardNotice="Could not save setup marker; settings are kept.";}
                        else wizardNotice="Could not save appearance. Previous settings kept.";
                    }else wizard->move(1);
                }return;
            }
            if(homePage==4){
                if(action==6){draft=style;applyAppearance(style);homePage=2;appearanceNotice.clear();return;}
                if(action==0)appearanceRow=std::max(0,appearanceRow-1);
                if(action==1)appearanceRow=std::min(5,appearanceRow+1);
                int delta=action==9?-1:action==4||action==5?1:0;
                if(delta&&appearanceRow==0)draft.theme=appearance::Theme(appearance::cycle(int(draft.theme),4,delta));
                if(delta&&appearanceRow==1)draft.layout=appearance::Layout(appearance::cycle(int(draft.layout),3,delta));
                if(delta&&appearanceRow==2)draft.largeTitles=!draft.largeTitles;
                if(delta&&appearanceRow==3)draft.motion=!draft.motion;
                if(action==5&&appearanceRow==4){tilesBackup=draft;homePage=5;tileRow=0;}
                if(action==5&&appearanceRow==5)draft=appearance::State{};
                applyAppearance(draft);
                if(action==7){if(appearance::save(catalog.parent_path(),draft)){style=draft;homeRow=style.index(5);homePage=2;notice="Appearance saved";appearanceNotice.clear();}else appearanceNotice="Could not save settings. Previous settings kept.";}
                return;
            }
            if(homePage==5){
                if(action==6){draft=tilesBackup;homePage=4;return;}
                if(action==0)tileRow=std::max(0,tileRow-1);if(action==1)tileRow=std::min(int(draft.order.size())-1,tileRow+1);
                if(action==5&&draft.order[tileRow]!=5)draft.shown[draft.order[tileRow]]=!draft.shown[draft.order[tileRow]];
                if(action==2&&tileRow>0){std::swap(draft.order[tileRow],draft.order[tileRow-1]);--tileRow;}
                if(action==3&&tileRow+1<int(draft.order.size())){std::swap(draft.order[tileRow],draft.order[tileRow+1]);++tileRow;}
                if(action==7)homePage=4;return;
            }
            if(action==6){if(homePage){homePage=0;return;}if(job>0){if(!installing())kill(-job,SIGTERM);return;}running=false;return;}
            if(homePage==1){if(action==0)oldRow=std::max(0,oldRow-1);if(action==1)oldRow=std::min(2,oldRow+1);if(action==5)enterSection(2+oldRow);return;}
            if(homePage==2){if(action==0)settingsRow=std::max(0,settingsRow-1);if(action==1)settingsRow=std::min(5,settingsRow+1);if(action==5){if(settingsRow==0){draft=style;appearanceRow=0;homePage=4;appearanceNotice.clear();}else if(settingsRow==1)refresh();else if(settingsRow==2)homePage=3;else if(settingsRow==3)openWizard(true);else if(settingsRow==4)checkUpdates(true);else if(!job)running=false;}return;}
            if(homePage==3)return;
            auto homeTiles=style.visible();int last=int(homeTiles.size())-1;
            homeRow=std::clamp(homeRow,0,last);
            if(action==0&&homeRow>=2)homeRow-=2;if(action==1&&homeRow/2<last/2)homeRow=std::min(last,homeRow+2);
            if(action==9&&homeRow%2)homeRow--;if(action==4&&homeRow%2==0&&homeRow<last)homeRow++;
            if(action==5){switch(homeTiles[homeRow]){case 0:enterSection(0);break;case 1:enterSection(1);break;case 2:homePage=1;oldRow=0;break;case 3:enterSection(5);break;case 4:enterSection(6);break;case 5:homePage=2;settingsRow=0;break;case 6:openLibrary();break;case 7:openDownloads();break;}}
            if(action==7)refresh();return;
        }
        if(source==6){performRom(action);return;}
        if(!customId.empty()){
            if(!customList){if(action==6)customId.clear();return;}
            auto& urls=(*customList)[customId];int n=int(urls.size());
            if(customEdit){
                if(action==6){customEdit=false;customMessage.clear();return;}
                keyIndex=ui_ux::moveKey(keyIndex,action,int(urlKeys.size()),ui_ux::columns);
                if(action==2)urlUpper=!urlUpper;
                if(action==5)ui_ux::append(customUrl,ui_ux::key(keyIndex,urlUpper));
                if(action==8&&!customUrl.empty())customUrl.pop_back();
                if(action==7){
                    if(customEditMode==2){if(!custom_sources::id_ok(customUrl)){customMessage="Use the ID in sources.json";return;}customProvider=customUrl;customEditMode=3;customUrl="https://";keyIndex=0;urlUpper=false;customMessage.clear();return;}
                    if(customEditMode==4){if(customUrl!="local"&&!custom_sources::url_ok(customUrl)){customMessage="Use local or HTTPS JSON URL without query/credentials";return;}startStore(customId,"config",customUrl);customEdit=false;customId.clear();return;}
                    if(!custom_sources::url_ok(customUrl)&&!(customEditMode==3&&customUrl=="auto")){customMessage="Use HTTPS URL without query/credentials, or auto for parser";return;}
                    if(customEditMode==3)customUrl="parser:"+customProvider+"|"+customUrl;
                    if(n>=5||std::find(urls.begin(),urls.end(),customUrl)!=urls.end()){customMessage="Source already saved or list full";return;}
                    urls.push_back(customUrl);if(!custom_sources::save(linkDir,*customList)){urls.pop_back();customMessage="Could not save your source";return;}
                    customRow=n;customEdit=false;customMessage="Source saved. A downloads.";
                }return;
            }
            if(action==6){customId.clear();customMessage.clear();return;}
            if(action==0)customRow=std::max(0,customRow-1);
            if(action==1)customRow=std::min(n+(n<5?2:0),customRow+1);
            if(action==8&&customRow<n){auto old=urls;urls.erase(urls.begin()+customRow);if(!custom_sources::save(linkDir,*customList)){urls=std::move(old);customMessage="Could not remove source";}else customMessage="Source removed; game files kept";return;}
            if(action!=5)return;
            if(customRow>=n){
                customEdit=true;customEditMode=customRow==n&&n<5?1:customRow==n+1&&n<5?2:4;
                customUrl=customEditMode==2?"":customEditMode==4?"local":"https://";keyIndex=0;urlUpper=false;customMessage.clear();return;}
            startStore(customId,urls[customRow].rfind("parser:",0)==0?"parser":"custom",urls[customRow]);customId.clear();return;
        }
        if(!storePromptId.empty()){
            if(action==6){storePromptId.clear();return;}
            if(action==0||action==9)storeChoice=(storeChoice+3)%4;
            if(action==1||action==4)storeChoice=(storeChoice+1)%4;
            if(action!=5)return;
            if(storeChoice==2){linkPromptId=storePromptId;storePromptId.clear();return;}
            if(storeChoice==3){customId=storePromptId;storePromptId.clear();customRow=0;customMessage.clear();customList=custom_sources::load(linkDir);return;}
            if(storeChoice==0&&!owned_store::steam(storePromptId)){storeChoice=1;return;}
            startStore(storePromptId,storeChoice==0?"steam":"local");storePromptId.clear();return;
        }
        if(job>0&&mode==5&&action!=6){if(action==10)openDownloads();return;}
        if(!linkPromptId.empty()){
            if(action==6){linkPromptId.clear();return;}
            if(action!=5)return;
            // Keep the ID shown in the modal even if a background catalogue refresh changes selection.
            auto r=handheld_link::create(linkDir,linkPromptId);
            if(r){linkReq=r;linkStat.reset();linkPoll=true;notice="Link request saved. On your PC open AnberHub Link.";}
            else notice="Cannot save Link request. Check SD card and free space.";
            linkPromptId.clear();return;
        }
        if(searchEdit){
            if(action==6){searchEdit=false;return;}
            ui_ux::editSearch(action,russianSearch,searchKey,searchDraft);
            if(action==7){query=searchDraft;filter();searchEdit=false;browseOptions=false;}return;
        }
        if(browseOptions){
            if(action==6){browseOptions=false;return;}
            if(action==0)optionRow=std::max(0,optionRow-1);if(action==1)optionRow=std::min(4,optionRow+1);
            if(action==5){if(optionRow==0){searchDraft=query;searchKey=0;searchEdit=true;}
                else if(optionRow==1){ready=!ready;filter();browseOptions=false;}
                else if(optionRow==2){query.clear();ready=false;filter();browseOptions=false;}
                else if(optionRow==3){refresh();browseOptions=false;}else{cardOpen=!visible.empty();browseOptions=false;}}
            return;
        }
        if(confirm){
            if(action==5&&!visible.empty()){
                auto&e=entries[visible[selected]];
                if(job){
                    if(canQueue(e)&&history.enqueue(e.id,e.title,ownDownload(e)?"own":"port",std::stoull(e.size)))notice="Added to download queue";
                    else notice="Cannot add this operation to the queue";
                }else if(obReleased(e)||obEarly(e)){hub=localhub::find(catalog);if(!hub.empty()){hubSelection=e.id;hubReturnSection=obEarly(e)?"OldBitsEarly":"OldBits";openHub=true;running=false;}else notice="OldBits Hub not found";}
                else if(sonicUpdate(e)){
                    history.start(e.id,e.title,"sonic");
                    job=spawn({"/bin/sh",manager.string(),"sonic-update",sonicDir.string()});mode=4;notice=job>0?"Updating Sonic DX R12 test build...":"Cannot start update";
                    if(!job){history.finish("error",notice);mode=0;}
                }else startPackage(e);
            }
            confirm=false;return;
        }
        if(cardOpen){
            if(action==6){cardOpen=false;return;}
            if(action!=5&&action!=8)return;
            if(action==8&&(!visible.size()||!canLink(entries[visible[selected]])||job))return;
        }else if(action==10&&!visible.empty()){if(job&&history.active())openDownloads();else cardOpen=true;return;}

        if(action==6){
            if(job>0&&(mode==5||mode==6)){if(installing()){notice="Installing - please wait";return;}kill(-job,SIGTERM);notice="Cancelling current operation...";return;}
            home=true;homePage=0;homeRow=style.index(source==1?1:source>=2&&source<=4?2:source==5?3:0);if(!job)notice.clear();return;
        }
        selected=appearance::move(selected,int(visible.size()),style.layout,action,appearance::listRows(style));
        if(action==11){browseOptions=true;optionRow=0;return;}
        if(action==8 && !job && !visible.empty() && canLink(entries[visible[selected]])){
            const auto& id=entries[visible[selected]].id;
            storePromptId=id;storeChoice=owned_store::steam(id)?0:1;return;
        }
        if(action==8&&!cardOpen){ready=!ready;filter();}
        if(action==7)refresh();
        if(action==5&&!visible.empty()){const auto&e=entries[visible[selected]];if(job&&!canQueue(e)){notice="Finish the current operation first";return;}if(obFuture(e)){notice="Upcoming title - not released";return;}if(e.source=="OldBits"){hub=localhub::find(catalog);if(hub.empty())notice="Local OldBits Hub not installed";else confirm=true;}else if((installable(e)&&!autoinstall.empty())||ownDownload(e))confirm=true;else notice="No compatible official package / autoinstall folder";}
        int page=appearance::pageSize(style);if(selected<top)top=selected;if(selected>=top+page)top=selected-(page-1);
    };
    std::optional<owned_store::Status> storeStatus;
    pid_t polledJob=0;
    Uint32 lastStatus=0;
    ui_ux::DirectionRepeat repeat;
    Uint8 heldButton=SDL_CONTROLLER_BUTTON_INVALID;
    auto xAction=[&](){
        return home||(source==6&&((romStage!=1&&romStage!=6)||romSearch))||
            !customId.empty()||!storePromptId.empty()||searchEdit?4:11;
    };
    bool screenshotSaved=false;
    const Uint32 loopStart=SDL_GetTicks();
    Uint32 lastInput=loopStart;
    while(running){
        const auto frameStart=SDL_GetTicks();
        SDL_Event ev;while(running&&SDL_PollEvent(&ev)){
            if(ev.type==SDL_CONTROLLERBUTTONDOWN||ev.type==SDL_KEYDOWN||ev.type==SDL_TEXTINPUT)lastInput=frameStart;
            if(ev.type==SDL_CONTROLLERDEVICEREMOVED&&pad&&SDL_JoystickInstanceID(SDL_GameControllerGetJoystick(pad))==ev.cdevice.which){
                repeat.reset();SDL_GameControllerClose(pad);pad=nullptr;
                for(int i=0;i<SDL_NumJoysticks()&&!pad;++i)if(SDL_IsGameController(i))pad=SDL_GameControllerOpen(i);
            }
            if(ev.type==SDL_CONTROLLERDEVICEADDED&&!pad&&screenshot.empty()&&SDL_IsGameController(ev.cdevice.which))
                pad=SDL_GameControllerOpen(ev.cdevice.which);
            if(ev.type==SDL_QUIT){if(installing()){if(mode==6)romMessage="Installing ROM - please wait";else notice="Installing with PortMaster - please wait";}else running=false;}
            if(ev.type==SDL_TEXTINPUT){if(home){}else if(searchEdit){ui_ux::appendSearch(searchDraft,ev.text.text);}else if(source==6){if(romSearch){ui_ux::appendSearch(romSearchDraft,ev.text.text);}else if(romStage==3)for(const char* c=ev.text.text;*c;++c)ui_ux::append(romEditValue,*c);}else if(customEdit){for(const char* c=ev.text.text;*c;++c)ui_ux::append(customUrl,*c);}else if(!browseOptions&&!confirm&&linkPromptId.empty()&&storePromptId.empty()&&customId.empty()&&query.size()<64){ui_ux::appendSearch(query,ev.text.text);filter();}}
            if(ev.type==SDL_KEYDOWN){switch(ev.key.keysym.sym){case SDLK_UP:perform(0);break;case SDLK_DOWN:perform(1);break;case SDLK_PAGEUP:perform(2);break;case SDLK_PAGEDOWN:perform(3);break;case SDLK_TAB:perform(xAction());break;case SDLK_RIGHT:perform(4);break;case SDLK_LEFT:perform(9);break;case SDLK_RETURN:perform(5);break;case SDLK_ESCAPE:perform(6);break;case SDLK_F5:perform(7);break;case SDLK_F6:perform(8);break;case SDLK_F7:perform(10);break;case SDLK_BACKSPACE:if(home)break;if(searchEdit){if(!searchDraft.empty())ui_ux::eraseSearch(searchDraft);break;}if(source==6){if(romSearch&&!romSearchDraft.empty())ui_ux::eraseSearch(romSearchDraft);else if(romStage==3&&!romEditValue.empty())romEditValue.pop_back();break;}if(customEdit){if(!customUrl.empty())customUrl.pop_back();break;}if(!confirm&&linkPromptId.empty()&&storePromptId.empty()&&customId.empty()&&!query.empty()){ui_ux::eraseSearch(query);filter();}break;default:break;}}
            if(ev.type==SDL_CONTROLLERBUTTONUP&&ev.cbutton.button==heldButton)repeat.reset();
            if(ev.type==SDL_WINDOWEVENT&&ev.window.event==SDL_WINDOWEVENT_FOCUS_LOST)repeat.reset();
            if(ev.type==SDL_CONTROLLERBUTTONDOWN){
                int action=-1;
                switch(ev.cbutton.button){
                    case SDL_CONTROLLER_BUTTON_DPAD_UP:action=0;break;
                    case SDL_CONTROLLER_BUTTON_DPAD_DOWN:action=1;break;
                    case SDL_CONTROLLER_BUTTON_LEFTSHOULDER:action=2;break;
                    case SDL_CONTROLLER_BUTTON_RIGHTSHOULDER:action=3;break;
                    case SDL_CONTROLLER_BUTTON_X:action=xAction();break;
                    case SDL_CONTROLLER_BUTTON_DPAD_RIGHT:action=4;break;
                    case SDL_CONTROLLER_BUTTON_DPAD_LEFT:action=9;break;
                    case SDL_CONTROLLER_BUTTON_A:action=5;break;
                    case SDL_CONTROLLER_BUTTON_B:action=6;break;
                    case SDL_CONTROLLER_BUTTON_START:action=7;break;
                    case SDL_CONTROLLER_BUTTON_Y:action=8;break;
                    case SDL_CONTROLLER_BUTTON_BACK:action=10;break;
                    default:break;
                }
                repeat.reset();
                if(pad&&ev.cbutton.button>=SDL_CONTROLLER_BUTTON_DPAD_UP&&ev.cbutton.button<=SDL_CONTROLLER_BUTTON_DPAD_RIGHT){
                    heldButton=ev.cbutton.button;
                    repeat.press(action,SDL_GetTicks());
                }
                if(action>=0)perform(action);
            }
        }
        if(running&&pad){
            int action=repeat.poll(SDL_GetTicks());
            if(action>=0){
                if(SDL_GameControllerGetButton(pad,SDL_GameControllerButton(heldButton))){
                    lastInput=frameStart;
                    perform(action);
                }
                else repeat.reset();
            }
        }
        if(!running)break;
        if(metadata.busy()){
            bool safe=!confirm&&!cardOpen&&!showUpdate&&storePromptId.empty()&&linkPromptId.empty()&&customId.empty();
            try{
                if(auto fresh=metadata.poll(catalog,safe)){
                    const auto previous=visible.empty()?std::string{}:entries[visible[selected]].id;
                    int offset=std::max(0,selected-top);
                    entries=std::move(*fresh);
                    countSections();
                    filter();
                    auto found=std::find_if(visible.begin(),visible.end(),[&](size_t i){return entries[i].id==previous;});
                    if(found!=visible.end()){
                        selected=int(found-visible.begin());
                        top=std::max(0,selected-offset);
                    }
                    if(notice==refreshing)notice="Catalogue updated";
                }
            }catch(...){
                if(notice==refreshing)notice="Refresh failed. Using the saved catalogue.";
            }
        }
        if(job>0){int status=0;auto done=waitpid(job,&status,WNOHANG);if(done==job){job=0;bool ok=WIFEXITED(status)&&WEXITSTATUS(status)==0;
            if(mode==7){
                if(app_update::current(linkDir)==applyingVersion){restartVersion=applyingVersion;running=false;}
                else {notice="Update failed; previous version kept. Check again in Settings";applyingVersion.clear();}
                mode=0;continue;
            }
            if(history.active()){
                int code=WIFEXITED(status)?WEXITSTATUS(status):130;
                std::string finalState=ok?(mode==3?"downloaded":"complete"):code==11?"queued":code==130?"cancelled":"error";
                std::string finalDetail=ok?(mode==3?"Archive verified and saved":"Operation completed"):code==11?"Verified ZIP kept for official installer":code==130?"Cancelled; previous data kept":"Operation failed (code "+std::to_string(code)+")";
                if(mode==5||mode==6){
                    auto st=owned_store::read(storeFile);
                    if(st&&!st->detail.empty()&&(st->mode=="error"||st->mode=="cancelled"||st->mode=="complete"))finalDetail=st->detail;
                }else if(code==10){
                    finalDetail="Download interrupted. Check Wi-Fi and retry.";
                    if(history.nextQueued())queueBlocked=true;
                }else if(code==4){
                    finalDetail="Not enough space on the SD card.";
                    if(history.nextQueued())queueBlocked=true;
                }else if(code==5)finalDetail="File size or checksum mismatch.";
                else if(code==12)finalDetail="Installer failed. Verified ZIP kept.";
                history.finish(finalState,finalDetail);
            }
            if(mode==6){
            if(romAction=="rom-list"||romAction=="rom-list-refresh"||romAction=="catalog"||romAction=="catalog-refresh"||romAction=="catalog-load-more"){
                if(ok){
                    try{
                        discardRead=false;
                        romRead=std::async(std::launch::async,[linkDir]{return rom_ui::read(linkDir);});
                    }catch(...){romMessage="Could not read the library. Press Start to retry.";}
                }else{
                    auto st=owned_store::read(storeFile);
                    romMessage=st&&st->mode=="error"?st->detail:"Could not read the library. Press Start to retry.";
                }
            }else{
                auto st=owned_store::read(storeFile);
                romMessage=st&&!st->detail.empty()?st->detail:ok?"ROM operation complete":"ROM operation failed";
                if(home)romPending.clear();
                else {romFeedback=romMessage;romPending=romSystem.empty()?"all":romSystem;}
            }
        }else if(mode==5){auto st=owned_store::read(storeFile);notice=st&&!st->detail.empty()?st->detail:ok?"Game files verified":"Store operation failed";}else if(ok)notice=mode==4?"Sonic DX R12 ready; old binary saved":mode==3?"Package saved to downloads":(installKind=="Ready to run"?"Port installed - find it in Ports":"Port installed - add your own game files");else if(WIFEXITED(status)){
            switch(WEXITSTATUS(status)){
              case 2:notice="Invalid install path or package metadata";break;
              case 3:notice="Existing file or backup differs; kept untouched";break;
              case 4:notice="Not enough free space on the SD card";break;
              case 5:notice="Downloaded file failed size or checksum check";break;
              case 6:notice=mode==4?"Unknown Sonic build; manual install required":"Network name lookup failed";break;
              case 7:notice="Cannot write to SD card; check permissions";break;
              case 10:notice=queueBlocked?"Queue paused. Open Downloads and press Start to resume.":"HTTPS download failed. Check Wi-Fi and clock.";break;
              case 11:notice="Package queued; open PortMaster to install";break;
              case 12:notice="PortMaster install failed; verified ZIP kept";break;
              case 13:notice="Installed, but queued ZIP cleanup failed";break;
              case 130:notice="Operation cancelled; previous data kept";break;
              default:notice="Operation failed (code "+std::to_string(WEXITSTATUS(status))+"); previous data kept";
            }
        }else notice="Operation cancelled or interrupted";mode=0;}}
        if(romRead.valid()&&romRead.wait_for(std::chrono::milliseconds(0))==std::future_status::ready){
            std::optional<rom_ui::Snapshot> loaded;
            try{loaded=romRead.get();}catch(...){}
            if(!discardRead&&!home&&source==6){
                if(loaded&&(romStage==0||(loaded->system(romSystem)&&loaded->folder(romSystem)))){
                    romSnapshot=std::move(loaded);
                    if(auto* active=romSnapshot->system(romSystem))romSystemName=active->name;
                    auto st=owned_store::read(storeFile);
                    romMessage=std::move(romFeedback);
                    romFeedback.clear();
                    if(st&&st->detail!="ROM platforms ready"&&st->detail!="Catalog ready")romMessage=st->detail;
                    if(romStage==1){
                        for(size_t i=0;i<romSnapshot->systems.size();++i)
                            if(romSnapshot->systems[i].id==romSystem)romSystemRow=int(i);
                    }
                    if(romFailed){romMessage="Launch failed. Check ROM, emulator and core.";romFailed=false;}
                    filterRomFiles();
                    romRow=std::clamp(romRow,0,std::max(0,romCount()-1));
                }else romMessage="Could not read the library. Press Start to retry.";
            }
        }
        if(!home&&source==6&&job==0&&!romRead.valid()&&!romPending.empty()){
            auto requestedList=std::move(romPending);romPending.clear();
            bool refreshRequested=romRefresh;romRefresh=false;startRom(refreshRequested?"rom-list-refresh":"rom-list",requestedList);
        }
        if(libraryScan.valid()&&libraryScan.wait_for(std::chrono::milliseconds(0))==std::future_status::ready){try{localGames=libraryScan.get();libraryRow=std::clamp(libraryRow,0,std::max(0,int(localGames.size())-1));}catch(...){libraryNotice="Could not scan the library";}}
        // Throttle display reads only. Cancellation always checks the current phase.
        if(job&&(mode==5||mode==6)&&(polledJob!=job||SDL_GetTicks()-lastStatus>=150)){
            storeStatus=owned_store::read(storeFile);
            polledJob=job;lastStatus=SDL_GetTicks();
            if(history.active()&&storeStatus)history.update(storeStatus->mode,storeStatus->detail);
        }
        if(history.active()&&job){
            if(mode==2||mode==3)history.poll();
        }
        if(auto result=updateProbe.poll()){
            if(result->success&&result->offer&&result->offer->current==app_update::current(linkDir)&&!updateDismissed)updateOffer=std::move(result->offer);
            else if(updateManual)notice=result->success&&!result->offer?"AnberHub is up to date":app_update::errorMessage(result->code);
            updateManual=false;
        }
        if(updateOffer&&!job&&!romRead.valid()&&romPending.empty()&&!wizard&&!confirm&&!libraryConfirm&&!cardOpen&&!browseOptions&&!searchEdit&&customId.empty()&&storePromptId.empty()&&linkPromptId.empty()&&!romSearch&&(home||source!=6||romStage<3))showUpdate=true;
        if(queueBlocked&&!history.nextQueued())queueBlocked=false;
        if(running&&screenshot.empty()&&!showUpdate&&!queueBlocked&&!job&&!romRead.valid()&&romPending.empty()&&!confirm&&!libraryConfirm&&customId.empty()&&storePromptId.empty()&&linkPromptId.empty()&&!wizard){
            if(auto q=history.nextQueued()){
                auto it=std::find_if(entries.begin(),entries.end(),[&](const Entry&e){return e.id==q->id;});
                if(it!=entries.end()&&canQueue(*it)&&uint64_t(std::stoull(it->size))==q->total&&(q->kind=="own")==ownDownload(*it)){if(!startPackage(*it)&&history.nextQueued()&&history.nextQueued()->id==q->id)queueBlocked=true;}
                else if(!history.cancelQueued(q->id,"Catalogue changed; open the game to confirm again")){queueBlocked=true;notice="Cannot update queue; Start retries";}
            }
        }
        if(mode==2&&history.active()&&history.records.front().state=="installing")notice="Installing with official PortMaster - please wait";
        Uint32 now=SDL_GetTicks();
        if(linkReq&&(linkPoll||now-linkLastPoll>=1000)){
            if(auto st=handheld_link::status(linkDir,*linkReq))linkStat=std::move(st);
            linkLastPoll=now;linkPoll=false;
        }
        aero::background(r,screenshot.empty()?now:3200);
        aero::windowPanel(r,16,12,608,56,true);
        label(r,28,15,"AnberHub",3,ink);
        rightText(r,612,20,home?(homePage==6?"My library":homePage==7?"Downloads":homePage==8?"First setup":homePage==2?(installedVersion.empty()?"Version unknown":"Version "+installedVersion):"Home"):cardOpen?"Game details":displaySection(source),2,ink,300);
        if((home||source==6)&&gallery)gallery->update(r,{},now);
        if((home||source!=6)&&romGallery)romGallery->update(r,{},now);
        const std::string breadcrumb=home?(homePage==1?"Home  /  OldBits":homePage==2?"Home  /  Settings":homePage==3?"Home  /  Help":homePage==4?"Settings  /  Appearance":homePage==5?"Appearance  /  Home tiles":homePage==6?"Home  /  My library":homePage==7?"Home  /  Download center":homePage==8?"AnberHub  /  First setup":"Your games, one place"):source==6?(ui_ux::romBreadcrumb(romStage==0?std::string_view{}:std::string_view(romSystemName))+(romStage==0?"":romView()==1?"  /  Installed":romView()==8?"  /  Sources":romView()==6?"  /  Catalog":"  /  Browse")):std::string("Home  /  ")+displaySection(source)+"  |  "+ui_ux::count(visible.size(),"game","games")+(ready?"  |  Ready only":"")+(query.empty()?"":"  |  "+query);
        fit(r,28,46,breadcrumb,1,quiet,584);
        if(home){
            if(homePage==0){
                const char* subtitles[]={"All ports and previews","Linux ports and game files","Released and upcoming","Independent ports","Emulator game files","Appearance and setup","Installed games & archives","Queue and history"};
                auto tiles=style.visible();int h=tiles.size()>6?74:100,pitch=h+8;
                for(int j=0;j<int(tiles.size());j++){int i=tiles[j],x=16+(j%2)*310,y=80+(j/2)*pitch;bool focused=j==homeRow;
                    aero::windowPanel(r,x,y,298,h,focused);
                    if(focused){
                        aero::explorerSelection(r,x+3,y+3,292,h-6,1.f);
                        aero::fill(r,x+4,y+8,4,h-16,{linkBlue.r,linkBlue.g,linkBlue.b,255});
                    }
                    int iy=y+(h-48)/2-1;
                    aero::glass(r,x+14,iy,48,48,focused);homeIcon(r,x+14,iy,i);
                    fit(r,x+72,y+7,appearance::tiles[i],2,ink,214);
                    fit(r,x+72,y+31,subtitles[i],1,quiet,214);
                    if(focused)fit(r,x+72,y+h-20,"A Open",1,linkBlue,85);
                    if(i<4)rightText(r,x+286,y+h-20,ui_ux::count(sectionSizes[i],"game","games"),1,quiet,120);
                    if(i==4)rightText(r,x+286,y+h-20,"22 systems",1,quiet,120);
                    if(i==7){auto n=std::count_if(history.records.begin(),history.records.end(),[](const downloads::Record&r){return r.state=="waiting";});
                        rightText(r,x+286,y+h-20,history.active()?"Active":queueBlocked&&n?"Paused":ui_ux::count(n,"waiting","waiting"),1,quiet,120);}
                }
            }else if(homePage==1||homePage==2){
                const char* oldTitles[]={"Released games","Early access","Upcoming games"};
                const char* oldDesc[]={"Available through OldBits Hub","Preview builds and early access","Not yet available for installation"};
                const char* setTitles[]={"Appearance","Refresh catalogue","How to use AnberHub","First-time setup","Check for updates","Exit AnberHub"};
                const char* setDesc[]={"Themes, layouts and home tiles","Newest game listings","Controls and install steps","Storage, layout and sources","Check the AnberHub version","Return to the console menu"};
                for(int i=0;i<(homePage==1?3:6);i++){int h=homePage==1?100:48,y=80+i*(homePage==1?110:54);bool focus=i==(homePage==1?oldRow:settingsRow);
                    aero::windowPanel(r,16,y,608,h,true);if(focus)aero::explorerSelection(r,19,y+3,602,h-6,1.f);
                    label(r,32,y+(homePage==1?12:3),homePage==1?oldTitles[i]:setTitles[i],2,ink);
                    label(r,32,y+(homePage==1?40:24),homePage==1?oldDesc[i]:setDesc[i],1,quiet);
                    if(focus)rightText(r,608,y+(homePage==1?25:14),"A Open",1,linkBlue,90);
                }
            }else if(homePage==4){
                aero::windowPanel(r,16,80,314,320);aero::windowPanel(r,342,80,282,320);
                const std::string names[]={"Theme","Catalogue layout","List titles","Animations","Home tiles","Restore defaults"};
                const std::string values[]={appearance::themes[int(draft.theme)],appearance::layouts[int(draft.layout)],draft.largeTitles?"Large":"Standard",draft.motion?"On":"Off","Arrange or hide","Reset all options"};
                for(int i=0;i<6;i++){int y=90+i*49;if(i==appearanceRow)aero::explorerSelection(r,23,y,300,47,1.f);
                    fit(r,33,y+2,names[i],2,ink,280);fit(r,33,y+23,values[i],1,quiet,280);if(i==appearanceRow)rightText(r,313,y+13,i<4?"< >":"A",1,linkBlue,40);}
                label(r,356,94,"Live preview",2,ink);
                fit(r,356,123,appearance::themes[int(draft.theme)],1,linkBlue,253);
                aero::glass(r,357,151,252,174,true);
                auto mini=[&](int x,int y,int w,int h,bool focus){aero::windowPanel(r,x,y,w,h);if(focus)aero::explorerSelection(r,x+2,y+2,w-4,h-4,1.f);};
                if(draft.layout==appearance::Layout::List){mini(368,164,112,146,true);mini(488,164,108,146,false);for(int i=0;i<5;i++)aero::fill(r,378,181+i*23,87,4,aero::palette().selectBorder);coverart::draw(r,"deokma:sonicdx",493,198,98,46);}
                else if(draft.layout==appearance::Layout::Grid){for(int i=0;i<6;i++){int x=365+i%3*80,y=165+i/3*73;mini(x,y,74,67,i==0);coverart::draw(r,coverart::keys[i%5],x+4,y+9,66,31);}}
                else {mini(368,190,52,94,false);mini(425,165,114,145,true);mini(546,190,51,94,false);coverart::draw(r,"deokma:sonicdx",430,213,104,48);}
                paragraph(r,356,342,253,1,quiet,"Changes preview instantly. Start saves; B restores the previous appearance.",3,17);
            }else if(homePage==5){
                aero::windowPanel(r,16,80,608,320);
                for(int i=0;i<int(draft.order.size());i++){int y=88+i*38,id=draft.order[i];if(i==tileRow)aero::explorerSelection(r,23,y,594,35,1.f);
                    fit(r,35,y+5,appearance::tiles[id],2,ink,320);
                    rightText(r,603,y+7,id==5?"Always visible":draft.shown[id]?"Visible":"Hidden",1,quiet,180);}
            }else if(homePage==6){
                listPanel(r,"Local library",localGames.empty()?"":std::to_string(libraryRow+1)+" / "+std::to_string(localGames.size()));
                if(localGames.empty()){
                    fit(r,32,123,libraryScan.valid()?"Scanning SD card...":"No local games found",2,quiet,288);
                    paragraph(r,360,112,252,2,ink,"Your installed games",2,21);
                    paragraph(r,360,181,252,1,quiet,"AnberHub finds existing port launchers and downloaded archives. Install a port from the catalogue, then refresh here.",6,18);
                }else {
                    int first=std::max(0,libraryRow-6);
                    for(int i=0;i<7&&first+i<int(localGames.size());i++){int j=first+i,y=108+i*40;const auto&e=localGames[j];
                        if(j==libraryRow)aero::explorerSelection(r,24,y,304,40,1.f);
                        std::string status=e.kind==my_library::Kind::Launcher?"Local launcher":e.kind==my_library::Kind::PendingPackage?"Awaiting installer":e.verified?"Verified archive":"Downloaded archive";
                        listRow(r,y,e.title,status,j==libraryRow);
                    }
                    const auto&e=localGames[libraryRow];paragraph(r,360,96,252,2,ink,e.title,2,21);
                    label(r,360,141,e.kind==my_library::Kind::Launcher?"INSTALLED LAUNCHER":"PACKAGE FILE",1,linkBlue);
                    bool embedded=e.id.rfind("deokma:",0)==0;
                    if(embedded){aero::windowPanel(r,360,164,252,108);coverart::draw(r,e.id,376,170,220,96);paragraph(r,360,281,252,1,quiet,e.detail,3,18);}
                    else {paragraph(r,360,178,252,1,quiet,e.detail,4,18);paragraph(r,360,264,252,1,quiet,e.path.filename().string(),3,18);}
                    if(e.kind==my_library::Kind::Launcher)button(r,360,364,252,32,"A","Launch game",!job);
                    else button(r,360,364,252,32,"","Install via official tools",false);
                }
                if(libraryConfirm&&launchGame){aero::modal(r,45,143,550,193);label(r,65,163,"Launch this game?",3,light);fit(r,65,207,launchGame->title,2,accent,510);paragraph(r,65,240,510,1,muted,"AnberHub closes while the game runs and returns after exit.",2,19);label(r,65,305,"A Confirm    B Cancel",2,accent);}
            }else if(homePage==7){
                downloadsRow=std::clamp(downloadsRow,0,std::max(0,int(history.records.size())-1));
                auto statusName=[](const std::string& x){if(x=="waiting")return "Queued";if(x=="downloading")return "Downloading";if(x=="checking")return "Verifying";if(x=="installing")return "Installing";if(x=="complete")return "Complete";if(x=="downloaded")return "Archive saved";if(x=="queued")return "For official installer";if(x=="error")return "Failed";if(x=="cancelled")return "Cancelled";if(x=="interrupted")return "Interrupted";if(x=="auth"||x=="qr")return "Sign-in required";return "Preparing";};
                listPanel(r,"Downloads & history",history.records.empty()?"":std::to_string(downloadsRow+1)+" / "+std::to_string(history.records.size()));
                if(history.records.empty()){fit(r,32,123,"No downloads yet",2,quiet,288);paragraph(r,360,111,252,2,ink,"Queue your games",2,21);paragraph(r,360,173,252,1,quiet,"Confirmed catalogue downloads appear here. Only one operation runs at a time.",5,18);}
                else{
                    int first=std::max(0,downloadsRow-6);
                    for(int i=0;i<7&&first+i<int(history.records.size());++i){int j=first+i,y=108+i*40;const auto&e=history.records[j];
                        if(j==downloadsRow)aero::explorerSelection(r,24,y,304,40,1.f);
                        listRow(r,y,e.title,statusName(e.state),j==downloadsRow);
                    }
                    const auto&e=history.records[downloadsRow];
                    paragraph(r,360,95,252,2,ink,e.title,2,21);label(r,360,151,statusName(e.state),2,linkBlue);
                    int percent=e.total?int(std::min<uint64_t>(100,e.bytes*100/e.total)):0;
                    if(e.total){
                        downloadGauge(r,360,185,252,percent);
                        fit(r,360,214,rom_ui::size_text(e.bytes)+" / "+rom_ui::size_text(e.total),1,quiet,194);
                        rightText(r,612,211,std::to_string(percent)+"%",2,linkBlue,58);
                    }
                    else fit(r,360,190,"Progress size unavailable",1,quiet,252);
                    if(downloadsRow==0&&history.active()&&e.state=="downloading"){
                        fit(r,360,244,history.speed()?rom_ui::size_text(history.speed())+"/s":"Speed unavailable",1,quiet,252);
                        if(history.eta())fit(r,360,264,"Remaining: "+std::to_string(history.eta())+" s",1,quiet,252);
                    }
                    paragraph(r,360,289,252,1,quiet,e.detail,3,18);
                    if(e.state=="waiting"||(downloadsRow==0&&history.active()&&job&&e.state!="installing"))button(r,360,364,252,32,"Y",e.state=="waiting"?"Remove from queue":"Cancel download");
                    else if(downloads::retryable(e))button(r,360,364,252,32,"A","Retry");
                    else if(e.state=="error"||e.state=="cancelled"||e.state=="interrupted")
                        paragraph(r,360,350,252,1,quiet,e.kind=="rom"?"Retry from the ROM library.":"Retry from the game card.",2,17);
                }
            }else if(homePage==8&&wizard){
                aero::windowPanel(r,16,80,608,320);const auto& w=*wizard;int step=setup_wizard::index(w.step);
                rightText(r,604,93,"STEP "+std::to_string(step+1)+" / 6",1,linkBlue,120);
                for(int i=0;i<6;i++){int x=32+i*96;aero::windowPanel(r,x,118,86,7);if(i<=step)aero::fill(r,x+1,119,84,5,aero::palette().selectBorder);}
                fit(r,32,141,setup_wizard::title(w.step),3,ink,574);
                if(w.step==setup_wizard::Step::Welcome){
                    label(r,32,192,"Your library, one place.",2,ink);
                    paragraph(r,32,232,555,1,quiet,"Choose how AnberHub looks, check your SD card and learn where to add your own game files. No games or folders will be changed by setup.",5,20);
                }else if(w.step==setup_wizard::Step::Storage){
                    label(r,32,191,"App folder",1,linkBlue);paragraph(r,32,210,576,1,ink,w.evidence.app.string(),2,18);
                    label(r,32,255,w.evidence.portsDetected?"Ports folder detected":"Ports folder not detected",2,ink);
                    paragraph(r,32,279,576,1,quiet,w.evidence.ports.string(),2,18);
                    fit(r,32,330,w.evidence.availableBytes?"Free space: "+rom_ui::size_text(*w.evidence.availableBytes):"Free space unavailable",1,quiet,550);
                }else if(w.step==setup_wizard::Step::Appearance){
                    int y=191;if(!w.layoutFocus)aero::explorerSelection(r,27,y,324,62,1.f);
                    label(r,39,y+6,"Theme",2,ink);fit(r,39,y+30,appearance::themes[int(w.appearance.theme)],1,quiet,295);rightText(r,342,y+20,"< >",1,linkBlue,54);
                    y=261;if(w.layoutFocus)aero::explorerSelection(r,27,y,324,62,1.f);
                    label(r,39,y+6,"Catalogue layout",2,ink);fit(r,39,y+30,appearance::layouts[int(w.appearance.layout)],1,quiet,295);rightText(r,342,y+20,"< >",1,linkBlue,54);
                    aero::glass(r,370,191,231,131,true);coverart::draw(r,"deokma:sonicdx",381,206,210,98);
                    label(r,39,347,"Up/down chooses; left/right changes.",1,quiet);
                }else if(w.step==setup_wizard::Step::RomFolder){
                    label(r,32,190,w.evidence.romsDetected?"ROM folder detected":w.evidence.romsInvalid?"ROM folder requires attention":"App fallback (not yet created)",2,ink);
                    paragraph(r,32,229,576,1,quiet,w.evidence.roms.string(),3,18);
                    paragraph(r,32,305,576,1,quiet,"No ROMs have been moved or downloaded. The ROM library shows the exact configured folder.",3,19);
                }else if(w.step==setup_wizard::Step::Sources){
                    paragraph(r,32,194,576,2,ink,"PortMaster and OldBits are separate services.",2,23);
                    paragraph(r,32,254,576,1,quiet,"Install compatible ports, then add original game data from your own files, supported stores or authorized sources. AnberHub Link is optional.",4,20);
                    paragraph(r,32,349,576,1,quiet,"No account or download is needed to finish.",2,18);
                }else{
                    label(r,32,192,"Ready to explore",2,ink);fit(r,32,226,"Theme: "+std::string(appearance::themes[int(w.appearance.theme)]),1,quiet,576);fit(r,32,252,"Layout: "+std::string(appearance::layouts[int(w.appearance.layout)]),1,quiet,576);
                    paragraph(r,32,287,576,1,quiet,"A saves your choices. You can rerun setup at any time from Settings.",3,19);
                }
                button(r,400,355,204,32,"A",w.last()?"Complete setup":"Continue");
            }else{
                aero::windowPanel(r,16,80,608,320);
                label(r,30,99,"Make it yours",3,ink);
                label(r,30,151,"1. Choose a game or platform on Home.",2,ink);
                label(r,30,191,"2. Press A to install the port package.",2,ink);
                label(r,30,231,"3. Y adds your original game files.",2,ink);
                label(r,30,271,"X opens search; SELECT opens a full game card.",1,quiet);
                label(r,30,299,"B always returns to the previous screen.",1,quiet);
                label(r,30,327,"OldBits games open in the official Hub.",1,quiet);
                label(r,30,355,"ROMs uses your own authorized sources.",1,quiet);
            }
            if(homePage==4)footer(r,appearanceNotice.empty()?"Left / right changes the selected option.":appearanceNotice,!appearanceNotice.empty(),{"D-pad Change","A  Choose","Start  Save","B  Cancel"});
            else if(homePage==5)footer(r,"Settings stays visible. Start returns to Appearance.",false,{"D-pad Move","A  Toggle","LB / RB Reorder","Start Done / B Undo"});
            else if(homePage==6)footer(r,libraryNotice.empty()?"Select a local game to see its launcher or package.":libraryNotice,!libraryNotice.empty(),
                {"D-pad Move",!job&&!localGames.empty()&&localGames[libraryRow].kind==my_library::Kind::Launcher?"A Launch":"","Start Scan","B Back"});
            else if(homePage==7){
                const auto* item=history.records.empty()?nullptr:&history.records[downloadsRow];
                bool cancel=item&&downloadsRow==0&&history.active()&&job&&item->state!="installing";
                footer(r,queueBlocked?"Queue paused. Press Start to resume waiting downloads.":
                    notice.empty()?"One download at a time. Select an entry for details.":notice,!notice.empty(),
                    {item?"D-pad Move":"",item&&downloads::retryable(*item)?"A Retry":"",
                     item&&item->state=="waiting"?"Y Remove":cancel?"Y Cancel":"",queueBlocked?"Start Resume":"","B Back"});
            }
            else if(homePage==8&&wizard)footer(r,wizardNotice.empty()?"Setup never installs or changes game files.":wizardNotice,!wizardNotice.empty(),{"D-pad Change","A Continue","Start Continue","B Back"});

            else if(homePage==3)footer(r,"Controls and game files",false,{"B Back"});
            else footer(r,notice.empty()?(homePage==0?"Choose a library or manage your games.":"Choose an option."):notice,!notice.empty(),
                {"D-pad Move","A Open",homePage?"":"Start Refresh",homePage?"B Back":job?"B Cancel":"B Exit"});
        } else if(source==6){

            const int view=romView();
            const bool online=view==6;
            const rom_ui::System* sys=romSnapshot?romSnapshot->system(romSystem):nullptr;
            const std::string systemName=sys?sys->name:(romSystemName.empty()?"Platform":romSystemName);
            const auto providers=romSnapshot?romSnapshot->eligible(romSystem):std::vector<rom_ui::Source>{};
            const auto* folder=romSnapshot?romSnapshot->folder(romSystem):nullptr;
            const int count=romCount(), rows=6;
            const bool gamesView=view==1||online;
            const bool grid=gamesView&&romCoverGrid;
            auto coverFor=[&](int row)->std::optional<rom_artwork::Request>{
                if(view==1&&row<int(romFiles.size()))return rom_artwork::Request{romSystem,romFiles[row].name,true};
                if(online&&row<int(romAvailable.size()))return rom_artwork::Request{romSystem,romAvailable[row].title,false};
                return std::nullopt;
            };
            const int start=grid?(romRow/3)*3:std::max(0,romRow-(rows-1));
            const float focus=style.motion&&screenshot.empty()?.65f+.35f*std::sin(float(now%1800)*.00349f):.85f;
            const int floatY=style.motion&&screenshot.empty()?int(2.f*std::sin(float(now%2200)*.00285f)):0;
            if(gamesView&&count>0){
                if(!romGallery)romGallery=std::make_unique<rom_artwork::Gallery>(linkDir,screenshot.empty());
                std::vector<rom_artwork::Request> wanted;
                if(auto req=coverFor(romRow))wanted.push_back(*req);
                const int first=grid?start:romRow;
                for(int i=first;i<count&&i<first+(grid?6:3);++i)
                    if(i!=romRow)if(auto req=coverFor(i))wanted.push_back(*req);
                romGallery->update(r,wanted,now);
            }else if(romGallery)romGallery->update(r,{},now);
            auto cover=[&](int row,int x,int y,int w,int h){
                aero::glass(r,x,y,w,h,row==romRow);
                const auto req=coverFor(row);
                if(req&&romGallery&&romGallery->draw(r,*req,x+4,y+4,w-8,h-8,now,!style.motion||!screenshot.empty()))return;
                romDevices.draw(r,romSystem,x+6,y+h/4,w-12,h/2);
                centerText(r,x+4,y+h/2+36,w-8,req&&romGallery&&romGallery->finished(*req)?"No cover":"Loading...",1,light);
            };
            auto wideRow=[&](int row,int y,const std::string& title,const std::string& subtitle,const std::string& side,bool action=false){
                int width=gamesView?408:592;
                if(row==romRow)aero::explorerSelection(r,24,y,width,35,1.f);
                else if(action)aero::windowPanel(r,24,y+1,width,32,true);
                else if(row%2==1)aero::fill(r,25,y+1,width-2,32,aero::palette().panelBottom);
                int tx=gamesView?36:62;
                if(!gamesView){
                    int ix=29,iy=y+3;
                    aero::glass(r,ix,iy,28,28,row==romRow);
                    if(action){aero::fill(r,ix+7,iy+13,14,3,aero::white);aero::fill(r,ix+13,iy+7,3,14,aero::white);}
                    else if(view==2){aero::outline(r,ix+6,iy+7,16,13,aero::white);aero::fill(r,ix+6,iy+11,16,2,aero::white);aero::fill(r,ix+10,iy+15,8,2,aero::white);}
                    else {aero::outline(r,ix+8,iy+5,12,18,aero::white);aero::fill(r,ix+10,iy+10,8,2,aero::white);aero::fill(r,ix+10,iy+15,8,2,aero::white);}
                }
                fit(r,tx,y+(subtitle.empty()?7:0),title,2,ink,width-(tx-24)-(side.empty()?12:100));
                if(!subtitle.empty())fit(r,tx,y+18,subtitle,1,quiet,width-(tx-24)-12);
                rightText(r,24+width-10,y+(subtitle.empty()?10:4),side,1,linkBlue,88);
            };
            auto empty=[&](const std::string& title,const std::string& detail,const std::string& action){
                aero::glass(r,264,181,112,78,true);if(view==1)romDevices.draw(r,romSystem,270,185,100,70);else homeIcon(r,296,196,1);
                centerText(r,32,266,576,title,2,ink);
                paragraph(r,106,300,428,1,quiet,detail,3,18);
                if(!action.empty())button(r,197,362,246,32,"A",action);
            };
            if(view==0){
                if(romSnapshot&&!romSnapshot->systems.empty()){
                    const int first=(romRow/6)*6;
                    for(int i=0;i<6&&first+i<int(romSnapshot->systems.size());++i){
                        int idx=first+i,x=16+(i%3)*206,y=80+(i/3)*154;
                        const auto& system=romSnapshot->systems[idx];
                        const bool selected=idx==romRow;
                        auto tint=rom_visuals::accent(system.id);
                        if(selected)aero::explorerSelection(r,x,y,196,148,focus);
                        else aero::windowPanel(r,x,y,196,148);
                        // Consistent photographic stage with an independent text strip.
                        aero::gradient(r,x+3,y+3,190,101,aero::lerp(aero::Rgba{247,251,253,255},tint,.035f),
                            aero::lerp(aero::Rgba{218,231,239,255},tint,.06f),4,7);
                        aero::fill(r,x+5,y+104,186,1,aero::palette().borderBottom);
                        if(!romDevices.draw(r,system.id,x+10,y+5+(selected?floatY:0),176,95))homeIcon(r,x+74,y+26,2);
                        const auto lines=wrapPixels(system.name,2,174);
                        if(lines.size()<=1)centerText(r,x+8,y+116,180,system.name,2,ink);
                        else{
                            for(int l=0;l<std::min(2,int(lines.size()));++l)centerText(r,x+8,y+108+l*18,180,lines[l],2,ink);
                        }
                        auto n=romSnapshot->eligible(system.id).size();
                        if(n){
                            aero::glass(r,x+148,y+8,40,22,true);
                            centerText(r,x+150,y+11,36,std::to_string(n),1,light);
                        }
                        if(selected)rom_visuals::focusFrame(r,x,y,196,148,focus);

                    }
                    const int pages=(count+5)/6;
                    for(int i=0;i<pages;i++)aero::gradient(r,320-pages*9+i*18,391,12,6,
                        i==romRow/6?aero::white:aero::palette().borderBottom,i==romRow/6?aero::palette().selectBorder:aero::palette().glassBottom,3,2);
                    rightText(r,612,387,"Page "+std::to_string(romRow/6+1)+" / "+std::to_string(pages),1,light,180);
                }else{aero::windowPanel(r,16,80,608,320);empty("Library unavailable","Press Start to scan the systems.","");}
            }else{
                const int active=romTab();
                const std::array<std::string,3> titles={"Installed","Browse","Sources"};
                const std::array<std::string,3> hints={folder?ui_ux::count(romSnapshot->files(romSystem).size(),"local game","local games"):"Local games",ui_ux::count(providers.size(),"source","sources"),"Add or update"};
                for(int i=0;i<3;i++){
                    int x=16+i*206;
                    if(i==active)aero::explorerSelection(r,x,80,196,54,1.f);
                    else aero::windowPanel(r,x,80,196,54,true);
                    aero::glass(r,x+7,86,42,42,i==active);
                    homeIcon(r,x+4,83,i==0?6:i==1?7:5);
                    fit(r,x+55,86,titles[i],2,ink,132);
                    fit(r,x+55,108,hints[i],1,quiet,132);
                    if(i==active)aero::fill(r,x+5,130,186,3,{linkBlue.r,linkBlue.g,linkBlue.b,255});
                }
                aero::windowPanel(r,16,142,608,258);
                std::string subtitle;
                std::string right;
                if(view==1){subtitle=folder?folder->path:"SD card / local library";right=romFiles.empty()?"":std::to_string(romRow+1)+" / "+std::to_string(romFiles.size());}
                else if(view==2){subtitle="Choose where to browse";right=ui_ux::count(providers.size(),"source","sources");}
                else if(view==8){subtitle="Source configuration";right=ui_ux::count(providers.size(),"source","sources");}
                else {
                    auto src=std::find_if(providers.begin(),providers.end(),[&](const auto& x){return x.id==romSourceId;});
                    subtitle=src==providers.end()?romSourceId:src->name;
                    right=ui_ux::count(romAvailable.size(),"title","titles");
                }
                fit(r,30,149,subtitle,1,linkBlue,438);
                rightText(r,610,149,right,1,quiet,142);
                aero::divider(r,24,168,592);
                if(grid&&count>0){
                    for(int i=0;i<3&&start+i<count;i++){
                        const int row=start+i,x=24+i*198,y=172;
                        rom_visuals::tile(r,x,y,190,224,rom_visuals::accent(romSystem),row==romRow,focus);
                        if(coverFor(row)){
                            // More room for the cover and a separate title strip.
                            cover(row,x+35,y+3+(row==romRow?floatY:0),120,170);
                            const auto title=view==1?rom_ui::filename_label(fs::path(romFiles[row].name).stem().string()):romAvailable[row].title;
                            paragraph(r,x+10,y+176,170,1,ink,title,2,15);
                            fit(r,x+10,y+205,view==1?rom_ui::size_text(romFiles[row].size):romAvailable[row].token.empty()?"Info":"Available",1,quiet,170);
                        }else if(auto state=romState()){
                            aero::glass(r,x+48,y+22,92,92,true);
                            homeIcon(r,x+71,y+44,7);
                            paragraph(r,x+12,y+126,166,2,ink,state->more?"Load more":"End of catalog",3,24);
                            label(r,x+12,y+200,std::to_string(state->pages)+" pages",1,quiet);
                        }
                    }
                }else if(!grid){
                    if(gamesView&&count>0){
                        if(coverFor(romRow))cover(romRow,460,174,144,216);
                        else {aero::windowPanel(r,444,174,170,216,true);paragraph(r,454,224,150,2,ink,"More games",2,24);}
                    }
                    const int first=start;
                    for(int i=0;i<rows&&first+i<count;i++){
                        const int row=first+i,y=172+i*37;
                    if(view==1){
                        const auto& file=romFiles[row];
                        wideRow(row,y,rom_ui::filename_label(file.name),"",rom_ui::size_text(file.size));
                    }else if(view==2){
                        const auto& provider=providers[row];
                        wideRow(row,y,provider.name,provider.catalog?"Browse the game catalog":"Enter a game page URL",provider.catalog?"CATALOG":"MANUAL");
                    }else if(view==8){
                        if(row==0)wideRow(row,y,"Import source JSON","Add a new configuration or update an existing one","IMPORT",true);
                        else {const auto& provider=providers[row-1];wideRow(row,y,provider.name,provider.catalog?"Catalog source":"Manual URL source","SAVED");}
                    }else if(row<int(romAvailable.size())){
                        const auto& item=romAvailable[row];
                        wideRow(row,y,item.title,"",item.token.empty()?"INFO":"AVAILABLE");
                    }else if(auto state=romState()){
                        wideRow(row,y,state->more?"Load more games":"End of loaded catalog",std::to_string(state->pages)+" pages loaded",state->more?"A  MORE":"",true);
                    }
                    }
                }
                if(view==1&&!folder)empty("Files unavailable","Scan the SD card again with Start. Existing files are unchanged.","Browse sources");
                else if(view==1&&romFiles.empty())empty(romQuery.empty()?"No installed games":"No matching games",romQuery.empty()?"Choose Browse to see catalogs for this platform.":"Open search to change or clear your filter.","Browse sources");
                else if(view==2&&providers.empty())empty("No sources configured","Import your own source configuration in the Sources tab.","Add a source");
                else if(online&&romAvailable.empty()&&!romState())empty(romMessage.empty()?"No games listed":"Catalog unavailable","Press Start to refresh this source.","");
            }
            std::string romNotice=romMessage;
            if(romNotice.empty()){
                if(!romQuery.empty()&&(view==1||online)){
                    auto matches=online?romAvailable.size():romFiles.size();
                    romNotice="Search: "+romQuery+"  |  "+ui_ux::count(matches,"match","matches");
                }else if(view==0&&romSnapshot&&romRow<int(romSnapshot->systems.size())){
                    const auto& item=romSnapshot->systems[romRow];
                    romNotice=item.name+"  |  "+item.hint+"  |  "+ui_ux::count(romSnapshot->eligible(item.id).size(),"source","sources");
                }else romNotice=view==0?"Choose a platform":view==1?"Files on SD card  |  SELECT changes view":view==2?"Choose a source to browse its games":view==8?"Manage your source configurations":"Online catalog  |  SELECT changes view";
            }
            if(view==0)footer(r,romNotice,!romMessage.empty(),{"D-pad Move","A Open","LB/RB Page","B Home"});
            else {
                std::vector<std::string> keys={"LB/RB Tabs"};
                if(view==1)keys.push_back(romFiles.empty()?"A Browse":"A Info");
                else if(view==2)keys.push_back(providers.empty()?"A Add":"A Open");
                else if(view==8)keys.push_back(romRow==0?"A Import":"A Browse");
                else if(online&&romRow<int(romAvailable.size())&&!romAvailable[romRow].token.empty())keys.push_back("A Select");
                else if(online&&romRow==int(romAvailable.size())&&romState()&&romState()->more)keys.push_back("A More");
                if(gamesView)keys.push_back("X Search");
                if(view==1&&!romFiles.empty())keys.push_back("Y Remove");
                keys.push_back(online?"Start Reload":"Start Scan");keys.push_back("B Back");
                footer(r,romNotice,!romMessage.empty(),keys);
            }
            if(romSearch){
                searchPanel(r,online?"Search catalog":"Search installed games",
                    online?"Search this source. Clear to show all.":"Search this SD card. Clear to show all.",
                    romSearchDraft,romSearchKey,russianSearch);
            }
            if(romStage==3){
                aero::modal(r,38,53,564,382);aero::fill(r,0,436,640,44,{6,18,36,255});
                label(r,58,70,romImport?"IMPORT ROM SOURCE JSON":"ENTER GAME PAGE URL",2,light);
                label(r,58,97,romImport?"local = sources.import.json; or HTTPS JSON file.":"Explicit HTTPS URL for the selected source.",1,muted,80);
                urlField(r,romEditValue);
                for(int i=0;i<int(romKeys.size());++i){
                    int x=58+i%ui_ux::columns*53,y2=180+i/ui_ux::columns*30;keyboardKey(r,x,y2,49,27,std::string(1,ui_ux::key(i,romUpper)),i==romKey);
                }
                fit(r,58,340,romUpper?"LB  abc (lowercase)":"LB  ABC (uppercase)",1,muted,340);
                rightText(r,582,340,std::to_string(romEditValue.size())+"/512",1,muted,96);
                fit(r,58,374,romMessage.empty()?"Type URL: A Type  Y Erase  START Confirm  B Cancel":romMessage,1,accent,524);
                fit(r,58,398,"USB keyboard works. F5 confirms; no query or credentials.",1,muted,524);
            }
            if(romStage==9){
                aero::modal(r,38,64,564,352);
                fit(r,58,80,systemName,2,light,382);
                rightText(r,582,83,"Installed",1,accent,124);
                cover(romRow,58,122,142,202);
                paragraph(r,218,122,362,2,light,rom_ui::filename_label(romInfoName),4,22);
                fit(r,218,217,"File size  "+rom_ui::size_text(romInfoSize),1,accent,362);
                if(folder)paragraph(r,218,246,362,1,muted,folder->path,4,18);
                button(r,58,350,206,42,"A","Launch game");
                fit(r,282,363,"Y Remove game",1,light,166);
                rightText(r,582,363,"B Back",1,light,105);
            }
            if(romStage==4||romStage==5||romStage==7){
                bool deleting=romStage==5;
                aero::modal(r,38,64,564,352);
                fit(r,58,80,deleting?"Delete this ROM file?":"Download authorized ROM?",2,light,524);fit(r,58,107,sys?sys->name:romSystem,1,muted,524);
                auto detail=deleting?rom_ui::filename_label(romDeleteName):romStage==7?romChosenTitle:romSourceId;
                auto lines=wrapPixels(detail,1,524,true);
                for(size_t i=0;i<lines.size();++i) label(r,58,136+int(i)*16,lines[i],1,accent,600);
                fit(r,58,322,deleting?"Only the named ROM is removed. Saves are kept.":"Only install files you own or may download.",1,muted,524);
                if(deleting&&detail!=romDeleteName)fit(r,58,346,"Unsupported bytes shown as hexadecimal escapes.",1,muted,524);
                label(r,58,380,"A Confirm     B Back",2,accent);
            }
            if((job>0&&mode==6)||romRead.valid()||!romPending.empty()){
                bool catalogLoading=romAction=="catalog"||romAction=="catalog-refresh"||romAction=="catalog-load-more";
                bool listing=romRead.valid()||romAction=="rom-list"||romAction=="rom-list-refresh"||!romPending.empty();
                aero::modal(r,44,138,552,200);
                label(r,64,158,catalogLoading?(romAction=="catalog-load-more"?"LOADING MORE":"LOADING CATALOG"):listing?"REFRESHING ROM LIBRARY":"ROM OPERATION",2,light);
                auto st=listing?std::optional<owned_store::Status>{}:storeStatus;
                label(r,64,197,listing?"Checking configured systems and files...":st?st->detail:catalogLoading?"Loading catalog...":"Starting local ROM helper...",1,accent,85);
                label(r,64,242,listing?"Scanning the local library.":st&&st->mode=="installing"?"Do not power off while installing.":"Only the selected ROM operation is running.",1,muted,85);
                label(r,64,280,romAction=="rom-delete"||(st&&st->mode=="installing")?"Please wait.": "B: Cancel",1,muted,85);
            }
        }else{
        if(gallery){
            std::vector<std::string> wanted;
            if(!visible.empty()){
                wanted.push_back(entries[visible[selected]].id);
                int page=appearance::pageSize(style);
                int first=style.layout==appearance::Layout::List?top:style.layout==appearance::Layout::Grid?(selected/6)*6:std::max(0,selected-1);
                for(int i=first;i<std::min(int(visible.size()),first+page*2);++i)
                    if(i!=selected)wanted.push_back(entries[visible[i]].id);
            }
            gallery->update(r,wanted,now);
        }
        if(cardOpen&&!visible.empty()){
            const auto&e=entries[visible[selected]];
            auto c=game_details::make(e,{installable(e),!autoinstall.empty(),ownDownload(e),sonicUpdate(e),!hub.empty(),canLink(e),job==0});
            if(job&&canQueue(e)){c.primary.label="Queue package";c.primary.key="A";c.primary.enabled=true;}
            auto cardColor=[&](game_details::Role role){return role==game_details::Role::Muted?quiet:role==game_details::Role::Accent?linkBlue:ink;};
            game_details::render(c,[&](int x,int y,int w,int h,bool bar){aero::windowPanel(r,x,y,w,h,bar);},
              [&](int x,int y,int w,int h){if(e.source=="Deokma"){int cw=std::min(w,h*coverart::W/coverart::H),ch=cw*coverart::H/coverart::W;coverart::draw(r,e.id,x+(w-cw)/2,y+(h-ch)/2,cw,ch);}
                else if(gallery&&gallery->draw(r,e.id,x,y,w,h,now,!style.motion)){}else if(art.ready())art.draw(r,x,y,w,h,now,!style.motion||!screenshot.empty());
                else centerText(r,x,y+h/2-10,w,e.source+" cover",1,quiet);},
              [&](int x,int y,int w,int scale,game_details::Role role,const std::string& v){fit(r,x,y,v,scale,cardColor(role),w);},
              [&](int x,int y,int w,int scale,game_details::Role role,const std::string& v,int n,int lh){paragraph(r,x,y,w,scale,cardColor(role),v,n,lh);},
              [&](int x,int y,int w,int h,const std::string& key,const std::string& v,bool enabled){button(r,x,y,w,h,key,v,enabled);});
        }else if(style.layout==appearance::Layout::List){
        listPanel(r,"Games",visible.empty()?"":std::to_string(selected+1)+" / "+std::to_string(visible.size()));
        const int rows=appearance::listRows(style),rowH=style.largeTitles?46:layout::rowH;
        const int rowY=layout::rowY+(selected-top)*rowH;
        if(top!=lastTop||source!=lastSource){motion.reset(rowY,now);lastTop=top;lastSource=source;}else motion.target(rowY,now);
        if(!visible.empty())aero::explorerSelection(r,layout::rowX,motion.pixel(now),layout::rowW,rowH,motion.activity(now));
        for(int i=0;i<rows&&top+i<int(visible.size());i++){
            int row=top+i;const auto& e=entries[visible[row]];int y=layout::rowY+i*rowH; if(style.largeTitles){fit(r,32,y,e.title,3,ink,288);fit(r,32,y+27,source==5?e.status:e.source+"  /  "+e.status,1,quiet,288);}else listRow(r,y,e.title,source==5?e.status:e.source+"  /  "+e.status,row==selected);
        }
        if(!visible.empty()){
            const auto&e=entries[visible[selected]];
            constexpr int x=layout::detailLeft,w=layout::detailInner;
            if(e.source=="OldBits"){
                aero::windowPanel(r,x,92,116,172,true);
                if(gallery&&gallery->draw(r,e.id,x+4,96,108,164,now,!style.motion)){}else if(art.ready())art.draw(r,x+4,96,108,164,now,!screenshot.empty()||!style.motion);
                else {centerText(r,x+4,159,108,"OldBits",2,quiet);centerText(r,x+4,184,108,gallery&&!gallery->finished(e.id)?"Loading...":"No cover",1,quiet);}
                fit(r,x+128,96,e.source,1,linkBlue,124);
                paragraph(r,x+128,124,124,2,ink,e.title,5,21);
                paragraph(r,x+128,234,124,1,quiet,e.status,2,16);
                paragraph(r,x,276,w,1,quiet,e.kind+"  /  "+e.compat,2,16);
            }else{
                aero::windowPanel(r,x,92,w,120,true);
                if(e.source=="Deokma")coverart::draw(r,e.id,x+(w-coverart::W)/2,98);
                else if(gallery&&gallery->draw(r,e.id,x+4,96,w-8,112,now,!style.motion)){}else if(art.ready())art.draw(r,x+4,96,w-8,112,now,!screenshot.empty()||!style.motion);
                else {centerText(r,x+4,137,w-8,"PortMaster",2,quiet);centerText(r,x+4,164,w-8,gallery&&!gallery->finished(e.id)?"Loading artwork...":"No cover available",1,quiet);}
                paragraph(r,x,220,w,2,ink,e.title,2,21);
                paragraph(r,x,268,w,1,quiet,e.status+"  /  "+e.kind,2,16);
                fit(r,x,306,(e.source=="Deokma"&&e.status!="Playable"?"Test build, only: ":"")+e.compat,1,quiet,w);
            }
            const bool more=canLink(e);
            const int ay=more?layout::actionY:layout::secondY;
            if(installable(e)&&!autoinstall.empty())button(r,x,ay,w,layout::actionH,"A","Install port");
            else if(sonicUpdate(e))button(r,x,ay,w,layout::actionH,"A","Update port");
            else if(ownDownload(e))button(r,x,ay,w,layout::actionH,"A","Download ZIP");
            else if(obFuture(e))button(r,x,ay,w,layout::actionH,"","Not released yet",false);
            else if(e.source=="OldBits")button(r,x,ay,w,layout::actionH,"A",hub.empty()?"Hub not installed":"Open OldBits Hub",!hub.empty());
            else button(r,x,ay,w,layout::actionH,"",installable(e)&&autoinstall.empty()?"PortMaster required":"No package available",false);
            if(more)button(r,x,layout::secondY,w,layout::actionH,"Y","Add game files");
        }else fit(r,layout::rowX+8,124,"No matching games",2,quiet,layout::rowW-16);
        }else{
            const bool grid=style.layout==appearance::Layout::Grid;
            if(visible.empty()){aero::windowPanel(r,16,80,608,320);centerText(r,16,220,608,"No matching games",2,quiet);}
            else {
                int first=grid?(selected/6)*6:std::max(0,selected-1);
                auto drawCover=[&](const Entry&e,int x,int y,int w,int h){
                    if(e.source=="OldBits"){
                        int cw=std::min(w,h*5/7),ch=std::min(h,cw*7/5);
                        x+=(w-cw)/2;y+=(h-ch)/2;w=cw;h=ch;
                    }
                    bool ok=false;
                    if(e.source=="Deokma"){int cw=std::min(w,h*coverart::W/coverart::H),ch=cw*coverart::H/coverart::W;ok=coverart::draw(r,e.id,x+(w-cw)/2,y+(h-ch)/2,cw,ch);}
                    else if(gallery)ok=gallery->draw(r,e.id,x,y,w,h,now,!style.motion);
                    else if(e.id==entries[visible[selected]].id&&art.ready()){art.draw(r,x,y,w,h,now,true);ok=true;}
                    if(!ok){aero::glass(r,x+2,y+2,w-4,h-4,false,true);centerText(r,x,y+(h-18)/2,w,e.source,1,light);}
                };
                auto card=[&](int index,int x,int y,int w,int h){
                    if(index<0||index>=int(visible.size()))return;
                    const auto&e=entries[visible[index]];bool focus=index==selected;
                    aero::windowPanel(r,x,y,w,h,true);
                    if(focus)aero::explorerSelection(r,x+2,y+2,w-4,h-4,1.f);
                    if(grid&&e.source=="OldBits"){
                        // Two rows of three; portrait artwork at left, readable title at right.
                        drawCover(e,x+6,y+6,82,h-12);
                        paragraph(r,x+94,y+13,w-102,style.largeTitles?2:1,ink,e.title,4,style.largeTitles?19:15);
                        fit(r,x+94,y+h-22,e.status,1,focus?linkBlue:quiet,w-102);
                        return;
                    }
                    int artH=h-42;drawCover(e,x+5,y+5,w-10,artH-7);
                    fit(r,x+9,y+artH,e.title,style.largeTitles?2:1,ink,w-18);
                    fit(r,x+9,y+h-21,e.status,1,focus?linkBlue:quiet,w-18);
                };
                if(grid){for(int j=0;j<6;++j)card(first+j,16+(j%3)*206,80+(j/3)*137,196,130);}
                else{
                    card(selected-1,16,116,154,188);
                    card(selected,180,80,280,250);
                    card(selected+1,470,116,154,188);
                }
                const auto&e=entries[visible[selected]];
                aero::windowPanel(r,16,356,608,44,true);
                std::string actionLabel=obFuture(e)?"Not released":e.source=="OldBits"?(hub.empty()?"Hub not installed":"A Open Hub"):sonicUpdate(e)?"A Update":ownDownload(e)?"A Download":installable(e)&&!autoinstall.empty()?"A Install":"Package unavailable";
                fit(r,28,359,e.title,2,ink,365);fit(r,28,380,e.source+" / "+e.status,1,quiet,365);
                rightText(r,611,362,actionLabel,1,linkBlue,210);
                if(canLink(e))rightText(r,611,380,"Y Add game files",1,quiet,210);else rightText(r,611,380,std::to_string(selected+1)+" / "+std::to_string(visible.size()),1,quiet,210);
            }
        }
        bool showLink=!visible.empty()&&canLink(entries[visible[selected]]);
        std::string currentNotice=notice;
        if(currentNotice.empty()&&showLink&&linkReq&&linkReq->id==entries[visible[selected]].id)
            currentNotice=linkStat?handheld_link::describe(*linkStat):"Link: waiting for PC";
        if(cardOpen)footer(r,currentNotice.empty()?"Package metadata; original game data may be required.":currentNotice,!currentNotice.empty(),{"A Action",showLink?"Y Add files":"","","B Back"});
        else footer(r,currentNotice.empty()?(showLink?"Select opens details; Y adds your game files.":"Select opens the game card. X opens search."):currentNotice,!currentNotice.empty(),{"D-pad Move","A Action","Select Info / X Find","B Home"});
        if(browseOptions){
            aero::modal(r,70,68,500,344);label(r,87,86,"Find a game",3,light);
            const std::string items[]={"Search by name",ready?"Show all games":"Show ready-to-run only","Clear search and filters","Refresh catalogue","Open game details"};
            for(int i=0;i<5;i++){int y=125+i*46;if(i==optionRow)aero::explorerSelection(r,86,y-4,468,39,1.f);label(r,101,y+2,items[i],2,i==optionRow?ink:light);}
            label(r,88,376,"A Open     B Back",1,accent);
        }
        if(searchEdit){
            searchPanel(r,"Search games","Enter a name or part of a title.",searchDraft,searchKey,russianSearch);
        }
        if(confirm){aero::modal(r,50,157,540,155);bool external=!visible.empty()&&entries[visible[selected]].source=="OldBits";bool sonic=!visible.empty()&&sonicUpdate(entries[visible[selected]]);label(r,68,176,job?"Add package to download queue?":sonic?"Update Sonic DX to R12 test?":external?"Open installed OldBits Hub?":!visible.empty()&&ownDownload(entries[visible[selected]])?"Download Deokma port ZIP?":"Download and install port?",2,light);if(!visible.empty())fit(r,68,207,entries[visible[selected]].title,2,accent,496);label(r,68,283,"A Confirm     B Cancel",1,accent);label(r,68,254,sonic?("Target: "+sonicDir.filename().string()+"; saves unchanged."):external?"External app; return to AnberHub on exit.":!visible.empty()&&ownDownload(entries[visible[selected]])?"Manual install; game data not included.":"Official installer; your game files may be required.",1,muted,85);}
        if(!storePromptId.empty()){
            aero::modal(r,50,86,540,310);label(r,68,104,"Get your game files",2,light);
            auto it=std::find_if(entries.begin(),entries.end(),[&](const Entry&e){return e.id==storePromptId;});
            fit(r,68,131,it==entries.end()?storePromptId:it->title,2,accent,504);
            const char* names[]={"Steam - scan QR with your phone","Local game files (GOG / backups)","Transfer from your PC (optional)","My download sources (ZIP / JSON)"};
            for(int i=0;i<4;i++){int y=164+i*40;if(i==storeChoice)aero::explorerSelection(r,64,y-4,510,35,1.f);fit(r,77,y,names[i],2,i==storeChoice?ink:(i==0&&!owned_store::steam(storePromptId)?muted:light),484);}
            label(r,68,342,"Step 2: Add original files after installing the port.",1,muted,80);label(r,68,365,"UP/DOWN SELECT   A CONFIRM   B BACK",2,accent);
        }
        if(!customId.empty()){
            aero::modal(r,38,53,564,382);aero::fill(r,0,436,640,44,{6,18,36,255});label(r,58,70,customEdit?(customEditMode==2?"Parser config ID":customEditMode==3?"Game page URL":customEditMode==4?"Import JSON config":"Enter your HTTPS source"):"My download sources",2,light);
            if(customEdit){
                label(r,58,97,customEditMode==2?"Enter ID from sources.json. START continues.":customEditMode==3?"HTTPS game page or auto (URL template).":customEditMode==4?"local = sources.import.json; or HTTPS JSON file.":"Direct ZIP containing your own original game files",1,muted,80);
                urlField(r,customUrl);
                for(int i=0;i<int(urlKeys.size());++i){int x=58+i%ui_ux::columns*53,y=180+i/ui_ux::columns*30;keyboardKey(r,x,y,49,27,std::string(1,ui_ux::key(i,urlUpper)),i==keyIndex);}
                fit(r,58,340,urlUpper?"LB  abc (lowercase)":"LB  ABC (uppercase)",1,muted,340);
                rightText(r,582,340,std::to_string(customUrl.size())+"/512",1,muted,96);
                fit(r,58,374,customMessage.empty()?(customEditMode==2?"Type ID: A Type  Y Erase  START Confirm  B Cancel":"Type URL: A Type  Y Erase  START Confirm  B Cancel"):customMessage,1,accent,524);
                fit(r,58,398,"USB keyboard works. F5 confirms; no query or credentials.",1,muted,524);
            }else if(!customList){label(r,58,125,"Invalid source list. B back; existing file kept.",1,muted,85);}
            else{auto& urls=(*customList)[customId];label(r,58,98,"Saved links for this game (up to five)",1,muted);int n=int(urls.size());for(int i=0;i<=n+(n<5?2:0);++i){int y=120+i*30;if(i==customRow)aero::explorerSelection(r,55,y-3,530,28,1.f);fit(r,66,y,i<n?urls[i]:n<5&&i==n?"+ Direct HTTPS ZIP":n<5&&i==n+1?"+ JSON parser source":"Import JSON file",1,i==customRow?ink:light,508);}label(r,58,366,customMessage.empty()?"A DOWNLOAD / ADD   Y REMOVE LINK   B BACK":customMessage,1,accent,85);label(r,58,390,"Use only archives you own or may download.",1,muted,85);}
        }
        if(job>0&&mode==5){
            aero::modal(r,44,68,552,355);const auto& st=storeStatus;
            label(r,64,86,"ON-DEVICE GAME FILES",2,light);
            if(st){label(r,64,116,st->detail,1,accent,85);
                if(st->mode=="qr"&&!st->qr.empty()){
                    const int n=int(st->qr.size()),scale=std::max(2,240/n),side=n*scale,x=(640-side)/2,y=137;
                    SDL_Rect bg{x-4,y-4,side+8,side+8};SDL_SetRenderDrawColor(r,255,255,255,255);SDL_RenderFillRect(r,&bg);
                    SDL_SetRenderDrawColor(r,0,0,0,255);for(int row=0;row<n;row++)for(int col=0;col<n;col++)if(st->qr[row][col]=='1'){SDL_Rect q{x+col*scale,y+row*scale,scale,scale};SDL_RenderFillRect(r,&q);}
                    label(r,64,389,"Steam mobile app: approve your own sign-in.",1,light,80);
                }else{label(r,64,174,"Working on the handheld. No Windows app.",1,light,78);label(r,64,206,st->mode=="installing"?"Do not power off while installing.":"B cancels; existing game files are kept.",1,muted,80);}
            }else label(r,64,130,"Starting local store helper...",1,muted,80);
        }
        if(!linkPromptId.empty()){
            aero::modal(r,50,154,540,168);label(r,68,170,linkActive()?"REPLACE ACTIVE LINK REQUEST?":"REQUEST YOUR GAME FILES?",2,light);
            auto it=std::find_if(entries.begin(),entries.end(),[&](const Entry&e){return e.id==linkPromptId;});
            label(r,68,198,it==entries.end()?linkPromptId:it->title,2,accent,44);
            label(r,68,227,"On your PC: open AnberHub Link and approve the transfer.",1,muted,80);
            label(r,68,249,linkActive()?"The old request stops when the PC sees the replacement.":"Uses your own files. Install the port with A first.",1,muted,85);
            label(r,68,283,"A CONFIRM   B BACK",2,accent);
        }
        }
        if(showUpdate&&updateOffer){
            const auto&o=*updateOffer;
            aero::modal(r,46,99,548,280);label(r,66,119,"Update available",3,light);
            label(r,66,163,"A new AnberHub version is ready.",2,muted);
            aero::windowPanel(r,66,207,232,63,true);aero::windowPanel(r,342,207,232,63,true);
            centerText(r,66,214,232,"Installed version",1,quiet);centerText(r,66,234,232,o.current,3,ink);
            centerText(r,342,214,232,"New version",1,quiet);centerText(r,342,234,232,o.version,3,ink);
            centerText(r,298,228,44,">",2,accent);
            fit(r,66,281,"Download: "+rom_ui::size_text(std::stoull(o.size))+"  |  Your files and saves stay intact.",1,muted,508);
            button(r,66,321,246,39,"A","Update now");button(r,328,321,246,39,"B","Later");
        }
        if(mode==7&&job){
            aero::modal(r,46,145,548,190);label(r,66,166,"Updating AnberHub",3,light);
            fit(r,66,207,"Installing version "+applyingVersion,2,accent,508);
            paragraph(r,66,246,508,1,muted,"Downloading and validating the release. Please do not power off. AnberHub restarts when ready.",3,18);
        }
        if(!screenshot.empty()&&SDL_GetTicks()-loopStart>=screenshotDelay){
            auto* surface=SDL_CreateRGBSurfaceWithFormat(0,640,480,32,SDL_PIXELFORMAT_ARGB8888);
            if(surface){
                screenshotSaved=SDL_RenderReadPixels(r,nullptr,SDL_PIXELFORMAT_ARGB8888,surface->pixels,surface->pitch)==0&&
                    SDL_SaveBMP(surface,screenshot.c_str())==0;
                SDL_FreeSurface(surface);
            }
            if(!screenshotSaved)std::cerr<<"Screenshot failed: "<<SDL_GetError()<<"\n";
            break;
        }
        SDL_RenderPresent(r);
        // Present may already have waited for vsync. Avoid an additional full
        // frame delay during navigation. Idle screens need fewer redraws.
        const Uint32 interval=frameStart-lastInput<500?16:33;
        auto elapsed=SDL_GetTicks()-frameStart;
        if(elapsed<interval)SDL_Delay(interval-elapsed);
    }
    metadata.stop();
    updateProbe.stop();
    if(job>0){
        const bool safe=!installing();
        if(safe)kill(-job,SIGTERM);
        int status=0;
        pid_t done;
        do{done=waitpid(job,&status,0);}while(done<0&&errno==EINTR);
        bool success=done==job&&WIFEXITED(status)&&WEXITSTATUS(status)==0;
        if(history.active())history.finish(success?(mode==3?"downloaded":"complete"):safe?"cancelled":"error","AnberHub closed");
    }
    romDevices.clear();romGallery.reset();gallery.reset();art.clear();
    coverart::release();hubfont::release();SDL_StopTextInput();
    if(pad)SDL_GameControllerClose(pad);
    SDL_DestroyRenderer(r);SDL_DestroyWindow(w);SDL_Quit();
    if(!screenshot.empty()&&!screenshotSaved)return 3;
    if(!restartVersion.empty()){
        auto release=linkDir/"versions"/restartVersion;auto bin=release/"anberhub",nextManager=release/"manage.sh";
        std::error_code ec;
        if(app_update::current(linkDir)!=restartVersion||fs::is_symlink(release,ec)||!app_update::regular(bin)||!app_update::regular(nextManager))return 4;
        std::vector<std::string> args{bin.string(),"--catalog",catalog.string(),"--manager",nextManager.string(),"--autoinstall",autoinstall.string()};
        if(windowed)args.emplace_back("--windowed");std::vector<char*> av;for(auto& v:args)av.push_back(v.data());av.push_back(nullptr);
        execv(bin.c_str(),av.data());return 4;
    }
    if(romLaunchPending){
        // Release SDL before the emulator takes over the display and controller.
        auto pid=spawn({"/bin/sh",manager.string(),"store","rom-launch",linkDir.string(),
                        romPorts.string(),romLaunchSystem,romLaunchFile});
        int status=0;
        pid_t done=0;
        if(pid>0)do{done=waitpid(pid,&status,0);}while(done<0&&errno==EINTR);
        std::vector<std::string> args{argv[0],"--catalog",catalog.string(),"--manager",manager.string(),"--autoinstall",autoinstall.string(),"--source","ROMs","--selected-id",romLaunchSystem};
        if(done<=0||!WIFEXITED(status)||WEXITSTATUS(status)!=0)args.emplace_back("--rom-error");
        if(windowed)args.emplace_back("--windowed");
        std::vector<char*> av;for(auto& x:args)av.push_back(x.data());av.push_back(nullptr);
        execv("/proc/self/exe",av.data());
        return 4;
    }
    if(launchSelected&&launchGame&&my_library::isLauncher(*launchGame,linkDir,portsRoot)){
        auto absolute=fs::absolute(launchGame->path);
        auto oldDir=fs::current_path();std::error_code ec;fs::current_path(absolute.parent_path(),ec);auto pid=ec?0:spawn({"/bin/sh",absolute.string()});fs::current_path(oldDir,ec);if(pid>0)while(waitpid(pid,nullptr,0)<0&&errno==EINTR){}
        std::vector<std::string> args{argv[0],"--catalog",catalog.string(),"--manager",manager.string(),"--autoinstall",autoinstall.string(),"--library"};
        if(windowed)args.emplace_back("--windowed");std::vector<char*> av;for(auto& x:args)av.push_back(x.data());av.push_back(nullptr);
        execv("/proc/self/exe",av.data());return 4;
    }
    if(openHub){
        int rc=localhub::open(hub);
        std::vector<std::string> args{argv[0],"--catalog",catalog.string(),"--manager",manager.string(),
            "--autoinstall",autoinstall.string(),"--source",hubReturnSection,"--selected-id",hubSelection,rc==0?"--returned-from-hub":"--hub-error"};
        if(windowed)args.emplace_back("--windowed");
        std::vector<char*> av;for(auto& x:args)av.push_back(x.data());av.push_back(nullptr);
        execv("/proc/self/exe",av.data());return 4;
    }
    return 0;
}
