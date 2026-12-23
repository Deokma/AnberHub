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
namespace fs=std::filesystem;
struct Entry {std::string id,source,title,kind,status,compat,size,checksum,package,url,info;};
static std::vector<std::string> split(const std::string& line) {
    std::vector<std::string> v;size_t pos=0;for(;;){auto end=line.find('\t',pos);if(end==std::string::npos){v.push_back(line.substr(pos));return v;}v.push_back(line.substr(pos,end-pos));pos=end+1;}
}
static std::vector<Entry> readCatalog(const fs::path& path) {
    std::error_code ec;auto size=fs::file_size(path,ec);if(ec||size>12*1024*1024)throw std::runtime_error("Catalogue unavailable/too large");
    std::ifstream in(path);std::string l;std::getline(in,l);if(!l.empty()&&l.back()=='\r')l.pop_back();if(l!="ANBERHUB\t1")throw std::runtime_error("Incorrect catalog version");
    std::vector<Entry> result;while(std::getline(in,l)){if(!l.empty()&&l.back()=='\r')l.pop_back();if(l.empty())continue;auto v=split(l);if(v.size()!=11||result.size()>=20000)throw std::runtime_error("Invalid catalog row");
        if(v[1]!="PortMaster"&&v[1]!="OldBits"&&v[1]!="Deokma")throw std::runtime_error("Unknown provider");
        if(v[2].empty())throw std::runtime_error("Empty title");
        result.push_back({v[0],v[1],v[2],v[3],v[4],v[5],v[6],v[7],v[8],v[9],v[10]});
    }if(result.empty())throw std::runtime_error("Empty catalogue");return result;
}
static bool installable(const Entry& e){
    static const std::regex name("[A-Za-z0-9._+\\-]+\\.zip",std::regex::icase);
    static const std::regex url("https://github\\.com/PortsMaster/PortMaster-(New|Releases)/releases/download/[A-Za-z0-9._\\-]+/[A-Za-z0-9._+\\-]+\\.zip",std::regex::icase);
    static const std::regex checksum("[a-f0-9]{32}"),dec("[0-9]{1,10}");
    if(e.source!="PortMaster"||e.compat!="RG40XX H / muOS"||!std::regex_match(e.package,name)||!std::regex_match(e.url,url)||!std::regex_match(e.checksum,checksum)||!std::regex_match(e.size,dec))return false;
    auto size=std::stoull(e.size);return size>0&&size<=4294967296ULL&&e.url.substr(e.url.find_last_of('/')+1)==e.package;
}
static bool ownDownload(const Entry& e){
    if(e.source!="Deokma"||!std::regex_match(e.checksum,std::regex("[a-f0-9]{64}"))||!std::regex_match(e.size,std::regex("[0-9]{1,9}")))return false;
    bool allowed=(e.package=="everlastingsummer.zip"&&e.url=="https://deokma.github.io/AnberHub/download/ports/everlastingsummer.zip") || (e.package=="sonicdx-muos-r11-author-preview.zip"&&e.url=="https://github.com/Deokma/SonicDXRecomp/releases/download/r11-preview/sonicdx-muos-r11-author-preview.zip");
    return allowed&&std::stoull(e.size)>0&&std::stoull(e.size)<=104857600;
}
struct Color{Uint8 r,g,b;};
static constexpr Color light{235,249,255}, muted{168,205,229}, accent{155,233,255};
static std::string displayText(const std::string& in){std::string s;for(unsigned char c:in){if(c>=32&&c<127)s.push_back(static_cast<char>(c));else if((c&0xc0)!=0x80)s+='?';}return s;}
static std::string asciiUpper(const std::string& in){std::string s;for(unsigned char c:in){if(c<128)s.push_back(static_cast<char>(std::toupper(c)));else if((c&0xc0)!=0x80)s+='?';}return s;}
static void label(SDL_Renderer* r,int x,int y,const std::string& str,int scale,Color color,int maxChars=80){
    auto s=displayText(str);if(static_cast<int>(s.size())>maxChars)s=s.substr(0,std::max(0,maxChars-3))+"...";
    hubfont::draw(r,x,y,s,scale,color.r,color.g,color.b);
}
static std::vector<std::string> wrap(std::string s,size_t n){std::vector<std::string> v;s=displayText(s);while(s.size()>n){auto i=s.rfind(' ',n);if(i==std::string::npos||i==0)i=n;v.push_back(s.substr(0,i));s.erase(0,i+(s[i]==' '?1:0));}if(!s.empty())v.push_back(s);return v;}
static pid_t spawn(const std::vector<std::string>& args){
    auto pid=fork();if(pid==0){setpgid(0,0);std::vector<char*> a;for(auto& x:args)a.push_back(const_cast<char*>(x.c_str()));a.push_back(nullptr);execv(a[0],a.data());_exit(127);}if(pid>0)setpgid(pid,pid);return pid>0?pid:0;
}
int main(int argc,char**argv){
    fs::path catalog="catalog.tsv",autoinstall,manager="./manage.sh";std::string screenshot,initialSource;bool windowed=false,check=false;
    for(int i=1;i<argc;i++){std::string a=argv[i];if(a=="--catalog"&&i+1<argc)catalog=argv[++i];else if(a=="--autoinstall"&&i+1<argc)autoinstall=argv[++i];else if(a=="--manager"&&i+1<argc)manager=argv[++i];else if(a=="--screenshot"&&i+1<argc){screenshot=argv[++i];windowed=true;}else if(a=="--source"&&i+1<argc)initialSource=argv[++i];else if(a=="--windowed")windowed=true;else if(a=="--check-catalog")check=true;else{std::cerr<<"Unknown option\n";return 2;}}
    std::vector<Entry> entries;try{entries=readCatalog(catalog);}catch(const std::exception&e){std::cerr<<e.what()<<"\n";return 1;}
    if(check){std::cout<<"Catalog entries: "<<entries.size()<<"\n";return 0;}
    if(SDL_Init(SDL_INIT_VIDEO|(screenshot.empty()?SDL_INIT_GAMECONTROLLER:0))!=0){std::cerr<<SDL_GetError()<<"\n";return 1;}
    SDL_Window* w=SDL_CreateWindow("AnberHub",SDL_WINDOWPOS_CENTERED,SDL_WINDOWPOS_CENTERED,640,480,windowed?0:SDL_WINDOW_FULLSCREEN_DESKTOP);
    if(!w){SDL_Quit();return 1;}SDL_Renderer* r=SDL_CreateRenderer(w,-1,screenshot.empty()?SDL_RENDERER_ACCELERATED|SDL_RENDERER_PRESENTVSYNC:SDL_RENDERER_SOFTWARE);
    if(!r)r=SDL_CreateRenderer(w,-1,SDL_RENDERER_SOFTWARE);if(!r){SDL_DestroyWindow(w);SDL_Quit();return 1;}SDL_RenderSetLogicalSize(r,640,480);
    SDL_GameController* pad=nullptr;for(int i=0;screenshot.empty()&&i<SDL_NumJoysticks()&&!pad;i++)if(SDL_IsGameController(i))pad=SDL_GameControllerOpen(i);
    std::vector<size_t> visible;int source=initialSource=="Deokma"?3:initialSource=="OldBits"?2:initialSource=="PortMaster"?1:0,selected=0,top=0;aero::SelectionMotion motion;int lastTop=-1,lastSource=-1;bool ready=false,running=true,confirm=false;std::string query,notice,detailId;Uint32 detailStart=0;pid_t job=0;int mode=0;
    auto filter=[&](){visible.clear();for(size_t i=0;i<entries.size();i++){const auto&e=entries[i];if(source==1&&e.source!="PortMaster")continue;if(source==2&&e.source!="OldBits")continue;if(source==3&&e.source!="Deokma")continue;if(ready&&e.kind!="Ready to run")continue;if(!query.empty()&&asciiUpper(e.title).find(asciiUpper(query))==std::string::npos)continue;visible.push_back(i);}selected=0;top=0;};
    filter();SDL_StartTextInput();if(screenshot.empty()&&fs::is_regular_file(manager)){job=spawn({"/bin/sh",manager.string(),"refresh",catalog.string()});mode=1;if(job>0)notice="Refreshing catalogue...";}
    auto perform=[&](int action){
        if(confirm){if(action==5&&!visible.empty()){auto&e=entries[visible[selected]];bool mine=ownDownload(e);auto dest=mine?(catalog.parent_path()/"downloads"):autoinstall;job=spawn({"/bin/sh",manager.string(),mine?"own":"queue",dest.string(),e.package,e.url,e.size,e.checksum});mode=mine?3:2;notice=job>0?"Downloading official package...":"Cannot start downloader";}confirm=false;return;}
        if(action==6){if(job>0){kill(-job,SIGTERM);notice="Cancelling current operation...";return;}running=false;return;}
        if(action==0&&selected>0)--selected;
        if(action==1&&selected+1<static_cast<int>(visible.size()))++selected;
        if(action==2){selected=std::max(0,selected-9);}
        if(action==3){selected=std::min(std::max(0,static_cast<int>(visible.size())-1),selected+9);}
        if(action==4){source=(source+1)%4;filter();}if(action==9){source=(source+3)%4;filter();}
        if(action==8){ready=!ready;filter();}
        if(action==7&&!job){job=spawn({"/bin/sh",manager.string(),"refresh",catalog.string()});mode=1;notice=job>0?"Refreshing catalogue...":"Cannot start refresh";}
        if(action==5&&!job&&!visible.empty()){const auto&e=entries[visible[selected]];if((installable(e)&&!autoinstall.empty())||ownDownload(e))confirm=true;else notice=e.source=="OldBits"?"Catalog information only":"No compatible official package / autoinstall folder";}
        if(selected<top)top=selected;if(selected>=top+9)top=selected-8;
    };
    while(running){
        SDL_Event ev;while(SDL_PollEvent(&ev)){if(ev.type==SDL_QUIT)running=false;
            if(ev.type==SDL_TEXTINPUT&&!confirm){query+=ev.text.text;filter();}
            if(ev.type==SDL_KEYDOWN){switch(ev.key.keysym.sym){case SDLK_UP:perform(0);break;case SDLK_DOWN:perform(1);break;case SDLK_PAGEUP:perform(2);break;case SDLK_PAGEDOWN:perform(3);break;case SDLK_TAB:case SDLK_RIGHT:perform(4);break;case SDLK_LEFT:perform(9);break;case SDLK_RETURN:perform(5);break;case SDLK_ESCAPE:perform(6);break;case SDLK_F5:perform(7);break;case SDLK_F6:perform(8);break;case SDLK_BACKSPACE:if(!query.empty()){query.pop_back();filter();}break;default:break;}}
            if(ev.type==SDL_CONTROLLERBUTTONDOWN){switch(ev.cbutton.button){case SDL_CONTROLLER_BUTTON_DPAD_UP:perform(0);break;case SDL_CONTROLLER_BUTTON_DPAD_DOWN:perform(1);break;case SDL_CONTROLLER_BUTTON_LEFTSHOULDER:perform(2);break;case SDL_CONTROLLER_BUTTON_RIGHTSHOULDER:perform(3);break;case SDL_CONTROLLER_BUTTON_X:case SDL_CONTROLLER_BUTTON_DPAD_RIGHT:perform(4);break;case SDL_CONTROLLER_BUTTON_DPAD_LEFT:perform(9);break;case SDL_CONTROLLER_BUTTON_A:perform(5);break;case SDL_CONTROLLER_BUTTON_B:perform(6);break;case SDL_CONTROLLER_BUTTON_START:perform(7);break;case SDL_CONTROLLER_BUTTON_Y:perform(8);break;default:break;}}
        }
        if(job>0){int status=0;auto done=waitpid(job,&status,WNOHANG);if(done==job){job=0;bool ok=WIFEXITED(status)&&WEXITSTATUS(status)==0;if(ok&&mode==1){try{auto tmp=fs::path(catalog.string()+".next");auto fresh=readCatalog(tmp);fs::rename(tmp,catalog);entries=std::move(fresh);filter();notice="Catalogue updated";}catch(...){notice="Invalid new catalog - previous kept";}}else if(ok)notice=mode==3?"Package saved to downloads":"Package queued for PortMaster";else notice="Operation failed - previous data kept";mode=0;}}
        aero::background(r);aero::header(r);label(r,22,10,"AnberHub",3,light);label(r,414,17,"RG40XX H / muOS",2,light,18);label(r,24,39,"Ports & games  /  "+std::to_string(entries.size())+(query.empty()?"":"  -  Search: "+query),1,muted,65);
        const char* names[]={"All games","PortMaster","OldBits","Deokma"};const int tabsX[]={12,115,228,330},tabsW[]={99,109,98,105};for(int t=0;t<4;t++){aero::glass(r,tabsX[t],68,tabsW[t],27,false,true);if(t==source)aero::selection(r,tabsX[t]+2,70,tabsW[t]-4,23,.85f);label(r,tabsX[t]+10,72,names[t],2,t==source?light:muted,14);}label(r,448,70,std::to_string(visible.size())+" games",2,light,20);if(ready)label(r,448,86,"Ready only",1,accent,20);
        aero::glass(r,12,102,330,294,false,true);aero::glass(r,354,102,274,294,false,true);Uint32 now=SDL_GetTicks();if(top!=lastTop||source!=lastSource){motion.reset(108+(selected-top)*31,now);lastTop=top;lastSource=source;}else motion.target(108+(selected-top)*31,now);if(!visible.empty())aero::selection(r,18,motion.pixel(now),318,29,motion.activity(now));
        for(int i=0;i<9&&top+i<static_cast<int>(visible.size());i++){int row=top+i;const auto&e=entries[visible[row]];int y=110+i*31;label(r,26,y-1,e.title,2,row==selected?light:muted,32);label(r,27,y+16,e.source+"  /  "+e.status,1,row==selected?accent:muted,36);}
        if(!visible.empty()){auto&e=entries[visible[selected]];if(detailId!=e.id){detailId=e.id;detailStart=now;}float t=std::min(1.0f,float(now-detailStart)/180.0f);int dx=screenshot.empty()?int(8*(1-t)*(1-t)):0;int x=370+dx;
            if(e.source=="Deokma"){aero::glass(r,366,111,250,120,false,true);coverart::draw(r,e.id,375+dx/2,117);int y=234;auto lines=wrap(e.title,28);for(size_t i=0;i<std::min<size_t>(lines.size(),3);i++){label(r,x,y,lines[i],2,light,28);y+=16;}y=std::max(y+5,285);for(const auto&s:{e.status+"  /  "+e.kind,e.compat}){for(auto&t2:wrap(s,39)){label(r,x,y,t2,1,muted,39);y+=14;}}}
            else {label(r,x,117,e.source,2,accent,20);aero::glass(r,366,141,250,64,false,false);label(r,x+8,151,e.source=="PortMaster"?"PortMaster":"OldBits",3,light,20);int y=215;auto lines=wrap(e.title,28);for(size_t i=0;i<std::min<size_t>(lines.size(),3);i++){label(r,x,y,lines[i],2,light,28);y+=17;}y=std::max(y+9,272);for(const auto&s:{e.kind,e.status,e.compat}){for(auto&t2:wrap(s,36)){label(r,x,y,t2,1,muted,36);y+=14;}}}if(installable(e)&&!autoinstall.empty()){label(r,370,356,"A: QUEUE PACKAGE",2,accent,20);}else if(ownDownload(e))label(r,370,356,"A: DOWNLOAD ZIP",2,accent,20);else label(r,370,356,"INFORMATION ONLY",2,muted,20);}
        else label(r,26,125,"NO MATCHING GAMES",2,muted);
        aero::divider(r,12,407,616);label(r,14,418,notice.empty()?"B BACK   X SOURCE   Y READY   START REFRESH":notice,1,notice.empty()?muted:accent,100);
        aero::glass(r,12,433,616,40,false,true);label(r,24,436,"D-pad: Select / Source     LB/RB: Page     A: Download",1,light,76);label(r,24,452,"X: Source     Y: Ready     Start: Refresh     B: Back",1,muted,76);
        if(confirm){aero::modal(r,50,157,540,155);label(r,68,176,!visible.empty()&&ownDownload(entries[visible[selected]])?"DOWNLOAD DEOKMA PORT ZIP?":"QUEUE OFFICIAL PORT PACKAGE?",2,light);label(r,68,212,"A CONFIRM   B CANCEL",2,accent);label(r,68,254,!visible.empty()&&ownDownload(entries[visible[selected]])?"MANUAL INSTALL; GAME DATA NOT INCLUDED.":"PORTMASTER INSTALLS THE ZIP; GAME DATA NOT INCLUDED.",1,muted,85);}
        if(!screenshot.empty()){SDL_Surface*s=SDL_CreateRGBSurfaceWithFormat(0,640,480,32,SDL_PIXELFORMAT_ARGB8888);if(s){SDL_RenderReadPixels(r,nullptr,SDL_PIXELFORMAT_ARGB8888,s->pixels,s->pitch);SDL_SaveBMP(s,screenshot.c_str());SDL_FreeSurface(s);}break;}
        SDL_RenderPresent(r);SDL_Delay(16);
    }
    if(job>0){kill(-job,SIGTERM);waitpid(job,nullptr,0);}coverart::release();hubfont::release();SDL_StopTextInput();if(pad)SDL_GameControllerClose(pad);SDL_DestroyRenderer(r);SDL_DestroyWindow(w);SDL_Quit();return 0;
}
