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
namespace fs=std::filesystem;
struct Entry {std::string id,source,title,kind,status,compat,size,checksum,package,url,info;};
static std::vector<std::string> split(const std::string& line) {
    std::vector<std::string> v;size_t pos=0;for(;;){auto end=line.find('\t',pos);if(end==std::string::npos){v.push_back(line.substr(pos));return v;}v.push_back(line.substr(pos,end-pos));pos=end+1;}
}
static std::vector<Entry> readCatalog(const fs::path& path) {
    std::error_code ec;auto size=fs::file_size(path,ec);if(ec||size>12*1024*1024)throw std::runtime_error("Catalogue unavailable/too large");
    std::ifstream in(path);std::string l;std::getline(in,l);if(!l.empty()&&l.back()=='\r')l.pop_back();if(l!="ANBERHUB\t1")throw std::runtime_error("Incorrect catalog version");
    std::vector<Entry> result;while(std::getline(in,l)){if(!l.empty()&&l.back()=='\r')l.pop_back();if(l.empty())continue;auto v=split(l);if(v.size()!=11||result.size()>=20000)throw std::runtime_error("Invalid catalog row");
        if(v[1]!="PortMaster"&&v[1]!="OldBits")throw std::runtime_error("Unknown provider");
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
struct Color{Uint8 r,g,b;};
static constexpr Color bg{12,23,33}, panel{23,40,52}, line{52,79,91}, light{223,237,240}, muted{145,173,189}, accent{104,227,172}, bad{243,172,111};
static void rect(SDL_Renderer* r,int x,int y,int w,int h,Color c){SDL_SetRenderDrawColor(r,c.r,c.g,c.b,255);SDL_Rect a{x,y,w,h};SDL_RenderFillRect(r,&a);}
static std::array<unsigned char,7> glyph(char ch){
    switch(ch){
#define G(k,a,b,c,d,e,f,g) case k:return {a,b,c,d,e,f,g}
    G('A',14,17,17,31,17,17,17);G('B',30,17,17,30,17,17,30);G('C',14,17,16,16,16,17,14);
    G('D',30,17,17,17,17,17,30);G('E',31,16,16,30,16,16,31);G('F',31,16,16,30,16,16,16);
    G('G',14,17,16,23,17,17,14);G('H',17,17,17,31,17,17,17);G('I',14,4,4,4,4,4,14);
    G('J',7,2,2,2,18,18,12);G('K',17,18,20,24,20,18,17);G('L',16,16,16,16,16,16,31);
    G('M',17,27,21,21,17,17,17);G('N',17,25,21,19,17,17,17);G('O',14,17,17,17,17,17,14);
    G('P',30,17,17,30,16,16,16);G('Q',14,17,17,17,21,18,13);G('R',30,17,17,30,20,18,17);
    G('S',15,16,16,14,1,1,30);G('T',31,4,4,4,4,4,4);G('U',17,17,17,17,17,17,14);
    G('V',17,17,17,17,17,10,4);G('W',17,17,17,21,21,27,17);G('X',17,17,10,4,10,17,17);
    G('Y',17,17,10,4,4,4,4);G('Z',31,1,2,4,8,16,31);
    G('0',14,17,19,21,25,17,14);G('1',4,12,4,4,4,4,14);G('2',14,17,1,2,4,8,31);
    G('3',30,1,1,14,1,1,30);G('4',2,6,10,18,31,2,2);G('5',31,16,16,30,1,1,30);
    G('6',14,16,16,30,17,17,14);G('7',31,1,2,4,8,8,8);G('8',14,17,17,14,17,17,14);
    G('9',14,17,17,15,1,1,14);G(' ',0,0,0,0,0,0,0);G('-',0,0,0,31,0,0,0);G('/',1,2,2,4,8,8,16);
    G('.',0,0,0,0,0,12,12);G(':',0,12,12,0,12,12,0);G('?',14,17,1,2,4,0,4);G('!',4,4,4,4,4,0,4);
    G('(',2,4,8,8,8,4,2);G(')',8,4,2,2,2,4,8);G('&',12,18,20,8,21,18,13);G('\'',4,4,8,0,0,0,0);
    G('+',0,4,4,31,4,4,0);G(',',0,0,0,0,0,4,8);G('_',0,0,0,0,0,0,31);G('%',17,2,4,8,16,0,17);
#undef G
    default:return {14,17,1,2,4,0,4};}
}
static std::string asciiUpper(const std::string& in){std::string s;for(unsigned char c:in){if(c<128)s.push_back(static_cast<char>(std::toupper(c)));else if((c&0xc0)!=0x80)s+='?';}return s;}
static void label(SDL_Renderer* r,int x,int y,const std::string& str,int scale,Color color,int maxChars=80){
    auto s=asciiUpper(str);if(static_cast<int>(s.size())>maxChars)s=s.substr(0,std::max(0,maxChars-3))+"...";
    SDL_SetRenderDrawColor(r,color.r,color.g,color.b,255);for(char c:s){auto g=glyph(c);for(int row=0;row<7;row++)for(int col=0;col<5;col++)if(g[row]&(1<<(4-col))){SDL_Rect a{x+col*scale,y+row*scale,scale,scale};SDL_RenderFillRect(r,&a);}x+=6*scale;}
}
static std::vector<std::string> wrap(std::string s,size_t n){std::vector<std::string> v;s=asciiUpper(s);while(s.size()>n){auto i=s.rfind(' ',n);if(i==std::string::npos||i==0)i=n;v.push_back(s.substr(0,i));s.erase(0,i+(s[i]==' '?1:0));}if(!s.empty())v.push_back(s);return v;}
static pid_t spawn(const std::vector<std::string>& args){
    auto pid=fork();if(pid==0){setpgid(0,0);std::vector<char*> a;for(auto& x:args)a.push_back(const_cast<char*>(x.c_str()));a.push_back(nullptr);execv(a[0],a.data());_exit(127);}if(pid>0)setpgid(pid,pid);return pid>0?pid:0;
}
int main(int argc,char**argv){
    fs::path catalog="catalog.tsv",autoinstall,manager="./manage.sh";std::string screenshot;bool windowed=false,check=false;
    for(int i=1;i<argc;i++){std::string a=argv[i];if(a=="--catalog"&&i+1<argc)catalog=argv[++i];else if(a=="--autoinstall"&&i+1<argc)autoinstall=argv[++i];else if(a=="--manager"&&i+1<argc)manager=argv[++i];else if(a=="--screenshot"&&i+1<argc){screenshot=argv[++i];windowed=true;}else if(a=="--windowed")windowed=true;else if(a=="--check-catalog")check=true;else{std::cerr<<"Unknown option\n";return 2;}}
    std::vector<Entry> entries;try{entries=readCatalog(catalog);}catch(const std::exception&e){std::cerr<<e.what()<<"\n";return 1;}
    if(check){std::cout<<"Catalog entries: "<<entries.size()<<"\n";return 0;}
    if(SDL_Init(SDL_INIT_VIDEO|(screenshot.empty()?SDL_INIT_GAMECONTROLLER:0))!=0){std::cerr<<SDL_GetError()<<"\n";return 1;}
    SDL_Window* w=SDL_CreateWindow("AnberHub",SDL_WINDOWPOS_CENTERED,SDL_WINDOWPOS_CENTERED,640,480,windowed?0:SDL_WINDOW_FULLSCREEN_DESKTOP);
    if(!w){SDL_Quit();return 1;}SDL_Renderer* r=SDL_CreateRenderer(w,-1,screenshot.empty()?SDL_RENDERER_ACCELERATED|SDL_RENDERER_PRESENTVSYNC:SDL_RENDERER_SOFTWARE);
    if(!r)r=SDL_CreateRenderer(w,-1,SDL_RENDERER_SOFTWARE);if(!r){SDL_DestroyWindow(w);SDL_Quit();return 1;}SDL_RenderSetLogicalSize(r,640,480);
    SDL_GameController* pad=nullptr;for(int i=0;screenshot.empty()&&i<SDL_NumJoysticks()&&!pad;i++)if(SDL_IsGameController(i))pad=SDL_GameControllerOpen(i);
    std::vector<size_t> visible;int source=0,selected=0,top=0;bool ready=false,running=true,confirm=false;std::string query,notice;pid_t job=0;int mode=0;
    auto filter=[&](){visible.clear();for(size_t i=0;i<entries.size();i++){const auto&e=entries[i];if(source==1&&e.source!="PortMaster")continue;if(source==2&&e.source!="OldBits")continue;if(ready&&e.kind!="Ready to run")continue;if(!query.empty()&&asciiUpper(e.title).find(asciiUpper(query))==std::string::npos)continue;visible.push_back(i);}selected=0;top=0;};
    filter();SDL_StartTextInput();if(screenshot.empty()&&fs::is_regular_file(manager)){job=spawn({"/bin/sh",manager.string(),"refresh",catalog.string()});mode=1;if(job>0)notice="Refreshing catalogue...";}
    auto perform=[&](int action){
        if(confirm){if(action==5&&!visible.empty()){auto&e=entries[visible[selected]];job=spawn({"/bin/sh",manager.string(),"queue",autoinstall.string(),e.package,e.url,e.size,e.checksum});mode=2;notice=job>0?"Downloading official package...":"Cannot start downloader";}confirm=false;return;}
        if(action==6){if(job>0){kill(-job,SIGTERM);notice="Cancelling current operation...";return;}running=false;return;}
        if(action==0&&selected>0)--selected;
        if(action==1&&selected+1<static_cast<int>(visible.size()))++selected;
        if(action==2){selected=std::max(0,selected-9);}
        if(action==3){selected=std::min(std::max(0,static_cast<int>(visible.size())-1),selected+9);}
        if(action==4){source=(source+1)%3;filter();}
        if(action==8){ready=!ready;filter();}
        if(action==7&&!job){job=spawn({"/bin/sh",manager.string(),"refresh",catalog.string()});mode=1;notice=job>0?"Refreshing catalogue...":"Cannot start refresh";}
        if(action==5&&!job&&!visible.empty()){const auto&e=entries[visible[selected]];if(installable(e)&&!autoinstall.empty())confirm=true;else notice=e.source=="OldBits"?"Catalog information only":"No compatible official package / autoinstall folder";}
        if(selected<top)top=selected;if(selected>=top+9)top=selected-8;
    };
    while(running){
        SDL_Event ev;while(SDL_PollEvent(&ev)){if(ev.type==SDL_QUIT)running=false;
            if(ev.type==SDL_TEXTINPUT&&!confirm){query+=ev.text.text;filter();}
            if(ev.type==SDL_KEYDOWN){switch(ev.key.keysym.sym){case SDLK_UP:perform(0);break;case SDLK_DOWN:perform(1);break;case SDLK_PAGEUP:perform(2);break;case SDLK_PAGEDOWN:perform(3);break;case SDLK_TAB:perform(4);break;case SDLK_RETURN:perform(5);break;case SDLK_ESCAPE:perform(6);break;case SDLK_F5:perform(7);break;case SDLK_F6:perform(8);break;case SDLK_BACKSPACE:if(!query.empty()){query.pop_back();filter();}break;default:break;}}
            if(ev.type==SDL_CONTROLLERBUTTONDOWN){switch(ev.cbutton.button){case SDL_CONTROLLER_BUTTON_DPAD_UP:perform(0);break;case SDL_CONTROLLER_BUTTON_DPAD_DOWN:perform(1);break;case SDL_CONTROLLER_BUTTON_LEFTSHOULDER:perform(2);break;case SDL_CONTROLLER_BUTTON_RIGHTSHOULDER:perform(3);break;case SDL_CONTROLLER_BUTTON_X:perform(4);break;case SDL_CONTROLLER_BUTTON_A:perform(5);break;case SDL_CONTROLLER_BUTTON_B:perform(6);break;case SDL_CONTROLLER_BUTTON_START:perform(7);break;case SDL_CONTROLLER_BUTTON_Y:perform(8);break;default:break;}}
        }
        if(job>0){int status=0;auto done=waitpid(job,&status,WNOHANG);if(done==job){job=0;bool ok=WIFEXITED(status)&&WEXITSTATUS(status)==0;if(ok&&mode==1){try{auto tmp=fs::path(catalog.string()+".next");auto fresh=readCatalog(tmp);fs::rename(tmp,catalog);entries=std::move(fresh);filter();notice="Catalogue updated";}catch(...){notice="Invalid new catalog - previous kept";}}else if(ok)notice="Package queued for PortMaster";else notice="Operation failed - previous data kept";mode=0;}}
        rect(r,0,0,640,480,bg);rect(r,0,0,640,62,panel);label(r,18,12,"ANBERHUB",3,accent);label(r,414,16,"RG40XX H / MUOS",2,muted,18);label(r,18,42,"PORTS AND GAMES  /  "+std::to_string(entries.size()),1,muted);
        const char* names[]={"ALL","PORTMASTER","OLDBITS"};label(r,14,77,std::string("SOURCE: ")+names[source]+(ready?" / READY":"")+(query.empty()?"":" / "+query),2,light,49);label(r,505,78,std::to_string(visible.size())+" RESULTS",1,muted,22);
        rect(r,12,102,330,294,panel);rect(r,354,102,274,294,panel);
        for(int i=0;i<9&&top+i<static_cast<int>(visible.size());i++){int row=top+i;const auto&e=entries[visible[row]];int y=110+i*31;if(row==selected){rect(r,18,y-2,318,29,{39,77,82});rect(r,18,y-2,3,29,accent);}label(r,26,y+1,e.title,2,row==selected?light:muted,24);label(r,27,y+17,e.source,1,row==selected?accent:muted,24);}
        if(!visible.empty()){auto&e=entries[visible[selected]];label(r,370,116,e.source,2,accent,20);int y=144;auto lines=wrap(e.title,20);for(size_t i=0;i<std::min<size_t>(lines.size(),4);i++){label(r,370,y,lines[i],2,light,20);y+=18;}y=std::max(y+12,221);
            for(const auto&s:{e.kind,e.status,e.compat}){for(auto&t:wrap(s,20)){label(r,370,y,t,2,muted,20);y+=17;}y+=5;}if(installable(e)&&!autoinstall.empty()){label(r,370,356,"A: QUEUE PACKAGE",2,accent,20);}else label(r,370,356,"INFORMATION ONLY",2,muted,20);}
        else label(r,26,125,"NO MATCHING GAMES",2,muted);
        rect(r,12,407,616,1,line);label(r,14,418,notice.empty()?"B BACK   X SOURCE   Y READY   START REFRESH":notice,1,notice.empty()?muted:accent,100);
        label(r,14,440,"UP/DOWN SELECT  LB/RB PAGE  A QUEUE",2,muted,51);label(r,14,461,"X SOURCE  Y READY  START SYNC  B BACK",2,muted,51);
        if(confirm){rect(r,50,157,540,155,{31,54,65});rect(r,50,157,540,3,accent);label(r,68,176,"QUEUE OFFICIAL PORT PACKAGE?",2,light);label(r,68,212,"A CONFIRM   B CANCEL",2,accent);label(r,68,254,"PORTMASTER INSTALLS THE ZIP; GAME DATA NOT INCLUDED.",1,muted,85);}
        if(!screenshot.empty()){SDL_Surface*s=SDL_CreateRGBSurfaceWithFormat(0,640,480,32,SDL_PIXELFORMAT_ARGB8888);if(s){SDL_RenderReadPixels(r,nullptr,SDL_PIXELFORMAT_ARGB8888,s->pixels,s->pitch);SDL_SaveBMP(s,screenshot.c_str());SDL_FreeSurface(s);}break;}
        SDL_RenderPresent(r);SDL_Delay(16);
    }
    if(job>0){kill(-job,SIGTERM);waitpid(job,nullptr,0);}SDL_StopTextInput();if(pad)SDL_GameControllerClose(pad);SDL_DestroyRenderer(r);SDL_DestroyWindow(w);SDL_Quit();return 0;
}
