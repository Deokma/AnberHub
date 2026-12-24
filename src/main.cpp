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
#include "local_hub.hpp"
#include "link_request.hpp"
#include "store_status.hpp"
#include "custom_sources.hpp"
#include <memory>
namespace fs=std::filesystem;
struct Entry {std::string id,source,title,kind,status,compat,size,checksum,package,url,info;};
static bool obReleased(const Entry&e){return e.source=="OldBits"&&e.status=="Available";}
static bool obEarly(const Entry&e){return e.source=="OldBits"&&e.status=="Early access";}
static bool obFuture(const Entry&e){return e.source=="OldBits"&&!obReleased(e)&&!obEarly(e);}
static bool inSection(const Entry&e,int s){
    switch(s){case 1:return e.source=="PortMaster";case 2:return obReleased(e);case 3:return obEarly(e);case 4:return obFuture(e);case 5:return e.source=="Deokma";default:return !obFuture(e);}
}
static const char* sectionNames[]={"Library","PortMaster","OB Released","OB Early","OB Upcoming","Deokma"};
static const char* sectionArgs[]={"","PortMaster","OldBits","OldBitsEarly","OldBitsUpcoming","Deokma"};
static int sourceIndex(const std::string&s){for(int i=1;i<6;i++)if(s==sectionArgs[i])return i;return 0;}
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
    if(e.source!="Deokma"||!std::regex_match(e.checksum,std::regex("[a-f0-9]{64}"))||!std::regex_match(e.size,std::regex("[0-9]{1,9}")))return false;
    bool allowed=(e.package=="everlastingsummer.zip"&&e.url=="https://deokma.github.io/AnberHub/download/ports/everlastingsummer.zip") || (e.package=="sonicdx-muos-r11-author-preview.zip"&&e.url=="https://github.com/Deokma/SonicDXRecomp/releases/download/r11-preview/sonicdx-muos-r11-author-preview.zip");
    return (allowed||sonicR12(e))&&std::stoull(e.size)>0&&std::stoull(e.size)<=104857600;
}
struct Color{Uint8 r,g,b;};
static constexpr Color light{235,249,255}, muted{168,205,229}, accent{155,233,255}, ink{25,59,84}, quiet{65,99,122}, linkBlue{16,92,139};
static std::string displayText(const std::string& in){std::string s;for(unsigned char c:in){if(c>=32&&c<127)s.push_back(static_cast<char>(c));else if((c&0xc0)!=0x80)s+='?';}return s;}
static std::string asciiUpper(const std::string& in){std::string s;for(unsigned char c:in){if(c<128)s.push_back(static_cast<char>(std::toupper(c)));else if((c&0xc0)!=0x80)s+='?';}return s;}
static void label(SDL_Renderer* r,int x,int y,const std::string& str,int scale,Color color,int maxChars=80){
    auto s=displayText(str);if(static_cast<int>(s.size())>maxChars)s=s.substr(0,std::max(0,maxChars-3))+"...";
    hubfont::draw(r,x,y,s,scale,color.r,color.g,color.b);
}
static std::vector<std::string> wrap(std::string s,size_t n){std::vector<std::string> v;s=displayText(s);while(s.size()>n){auto i=s.rfind(' ',n);if(i==std::string::npos||i==0)i=n;v.push_back(s.substr(0,i));s.erase(0,i+(s[i]==' '?1:0));}if(!s.empty())v.push_back(s);return v;}
static pid_t spawn(const std::vector<std::string>& args){
    std::vector<char*> a;for(auto& x:args)a.push_back(const_cast<char*>(x.c_str()));a.push_back(nullptr);
    posix_spawnattr_t attr;if(posix_spawnattr_init(&attr)!=0)return 0;
    posix_spawnattr_setflags(&attr,POSIX_SPAWN_SETPGROUP);posix_spawnattr_setpgroup(&attr,0);
    pid_t pid=0;int rc=posix_spawn(&pid,a[0],nullptr,&attr,a.data(),environ);posix_spawnattr_destroy(&attr);
    return rc==0?pid:0;
}
int main(int argc,char**argv){
    fs::path catalog="catalog.tsv",autoinstall,manager="./manage.sh";std::string screenshot,initialSource,artFixture,initialSelected;bool windowed=false,check=false,returned=false,hubError=false,checkHub=false;
    for(int i=1;i<argc;i++){std::string a=argv[i];if(a=="--catalog"&&i+1<argc)catalog=argv[++i];else if(a=="--autoinstall"&&i+1<argc)autoinstall=argv[++i];else if(a=="--manager"&&i+1<argc)manager=argv[++i];else if(a=="--screenshot"&&i+1<argc){screenshot=argv[++i];windowed=true;}else if(a=="--artwork-file"&&i+1<argc)artFixture=argv[++i];else if(a=="--source"&&i+1<argc)initialSource=argv[++i];else if(a=="--selected-id"&&i+1<argc)initialSelected=argv[++i];else if(a=="--returned-from-hub")returned=true;else if(a=="--hub-error"){returned=true;hubError=true;}else if(a=="--check-oldbits-hub")checkHub=true;else if(a=="--windowed")windowed=true;else if(a=="--check-catalog")check=true;else{std::cerr<<"Unknown option\n";return 2;}}
    std::vector<Entry> entries;try{entries=readCatalog(catalog);}catch(const std::exception&e){std::cerr<<e.what()<<"\n";return 1;}
    if(!artFixture.empty()&&screenshot.empty()){std::cerr<<"--artwork-file requires --screenshot\n";return 2;}
    if(checkHub){auto path=localhub::find(catalog);std::cout<<(path.empty()?"Local Hub not found":path.string())<<"\n";return path.empty()?1:0;}
    if(check){std::cout<<"Catalog entries: "<<entries.size()<<"\n";for(int i=0;i<6;i++)std::cout<<sectionNames[i]<<": "<<std::count_if(entries.begin(),entries.end(),[&](const Entry&e){return inSection(e,i);})<<"\n";return 0;}
    if(SDL_Init(SDL_INIT_VIDEO|(screenshot.empty()?SDL_INIT_GAMECONTROLLER:0))!=0){std::cerr<<SDL_GetError()<<"\n";return 1;}
    SDL_Window* w=SDL_CreateWindow("AnberHub",SDL_WINDOWPOS_CENTERED,SDL_WINDOWPOS_CENTERED,640,480,windowed?0:SDL_WINDOW_FULLSCREEN_DESKTOP);
    if(!w){SDL_Quit();return 1;}SDL_Renderer* r=SDL_CreateRenderer(w,-1,screenshot.empty()?SDL_RENDERER_ACCELERATED|SDL_RENDERER_PRESENTVSYNC:SDL_RENDERER_SOFTWARE);
    if(!r)r=SDL_CreateRenderer(w,-1,SDL_RENDERER_SOFTWARE);if(!r){SDL_DestroyWindow(w);SDL_Quit();return 1;}SDL_RenderSetLogicalSize(r,640,480);
    SDL_GameController* pad=nullptr;for(int i=0;screenshot.empty()&&i<SDL_NumJoysticks()&&!pad;i++)if(SDL_IsGameController(i))pad=SDL_GameControllerOpen(i);
    artwork::Texture art;std::unique_ptr<artwork::Loader> loader;bool requested=false;
    if(screenshot.empty())loader=std::make_unique<artwork::Loader>(catalog.parent_path()/"artwork-cache");
    else if(!artFixture.empty()){auto im=artwork::decode(artFixture);if(!im.w){std::cerr<<"Invalid artwork fixture\n";return 3;}art.set(r,im,0);}
    std::vector<size_t> visible;int source=sourceIndex(initialSource),selected=0,top=0;aero::SelectionMotion motion;int lastTop=-1,lastSource=-1;bool ready=false,running=true,confirm=false;std::string query,notice,detailId;Uint32 detailStart=0;pid_t job=0;int mode=0;
    auto filter=[&](){visible.clear();for(size_t i=0;i<entries.size();i++){const auto&e=entries[i];if(!inSection(e,source))continue;if(ready&&e.kind!="Ready to run")continue;if(!query.empty()&&asciiUpper(e.title).find(asciiUpper(query))==std::string::npos)continue;visible.push_back(i);}selected=0;top=0;};
    fs::path hub=localhub::find(catalog);bool openHub=false;std::string hubSelection,hubReturnSection;
    if(returned)notice=hubError?"OldBits Hub closed with an error":"Returned from OldBits Hub";
    filter();if(!initialSelected.empty())for(size_t i=0;i<visible.size();i++)if(entries[visible[i]].id==initialSelected){selected=int(i);top=std::max(0,selected-8);break;}SDL_StartTextInput();if(screenshot.empty()&&!returned&&fs::is_regular_file(manager)){job=spawn({"/bin/sh",manager.string(),"refresh",catalog.string()});mode=1;if(job>0)notice="Refreshing catalogue...";}
    const auto linkDir=catalog.parent_path();
    const auto phaseFile=linkDir/".anberhub-install-state";
    const auto storeFile=linkDir/".store-status";
    auto installing=[&](){if(job>0&&mode==5){auto st=owned_store::read(storeFile);return st&&st->mode=="installing";}if(job<=0||mode!=2)return false;std::ifstream in(phaseFile);std::string phase;return bool(std::getline(in,phase))&&phase=="installing";};
    std::string installKind;
    const auto sonicDir=sonicInstall(catalog);
    auto sonicUpdate=[&](const Entry& e){return sonicR12(e)&&!sonicDir.empty();};
    auto linkReq=handheld_link::request(linkDir);
    std::optional<handheld_link::Status> linkStat;
    std::string linkPromptId,storePromptId,customId,customUrl,customMessage,customProvider;int storeChoice=0,customRow=0,keyIndex=0,customEditMode=0;bool customEdit=false;
    const std::string urlKeys="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-_~:/%+";
    auto customList=custom_sources::load(linkDir);Uint32 linkLastPoll=0;bool linkPoll=true;
    auto canLink=[](const Entry& e){return e.source=="PortMaster"&&handheld_link::supported(e.id);};
    auto linkActive=[&](){return linkReq&&(!linkStat||linkStat->state=="awaiting"||linkStat->state=="working");};
    auto startStore=[&](const std::string& id,const std::string& provider,const std::string& url=std::string{}){
        if(autoinstall.empty()){notice="Install PortMaster first";return;}
        std::error_code ec;if(fs::is_regular_file(storeFile,ec)&&!fs::is_symlink(storeFile,ec))fs::remove(storeFile,ec);
        std::vector<std::string> args{"/bin/sh",manager.string(),"store",provider,linkDir.string(),autoinstall.parent_path().string(),id};
        if(provider=="custom")args.push_back(url);job=spawn(args);mode=5;notice=job>0?"Preparing own game files...":"Cannot start store helper";
    };
    auto perform=[&](int action){
        if(!customId.empty()){
            if(!customList){if(action==6)customId.clear();return;}
            auto& urls=(*customList)[customId];int n=int(urls.size());
            if(customEdit){
                if(action==6){customEdit=false;customMessage.clear();return;}
                if(action==0)keyIndex=(keyIndex+int(urlKeys.size())-12)%int(urlKeys.size());
                if(action==1)keyIndex=(keyIndex+12)%int(urlKeys.size());
                if(action==9)keyIndex=(keyIndex+int(urlKeys.size())-1)%int(urlKeys.size());
                if(action==4)keyIndex=(keyIndex+1)%int(urlKeys.size());
                if(action==5&&customUrl.size()<512)customUrl+=urlKeys[keyIndex];
                if(action==8&&!customUrl.empty())customUrl.pop_back();
                if(action==7){
                    if(customEditMode==2){if(!custom_sources::id_ok(customUrl)){customMessage="Use the ID in sources.json";return;}customProvider=customUrl;customEditMode=3;customUrl="https://";keyIndex=0;customMessage.clear();return;}
                    if(customEditMode==4){if(customUrl!="local"&&!custom_sources::url_ok(customUrl)){customMessage="Enter HTTPS JSON address or local";return;}startStore(customId,"config",customUrl);customEdit=false;customId.clear();return;}
                    if(!custom_sources::url_ok(customUrl)&&!(customEditMode==3&&customUrl=="auto")){customMessage="Enter HTTPS URL or auto for parser";return;}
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
                customUrl=customEditMode==2?"":customEditMode==4?"local":"https://";keyIndex=0;customMessage.clear();return;}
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
        if(job>0&&mode==5&&action!=6)return;
        if(!linkPromptId.empty()){
            if(action==6){linkPromptId.clear();return;}
            if(action!=5)return;
            // Keep the ID shown in the modal even if a background catalogue refresh changes selection.
            auto r=handheld_link::create(linkDir,linkPromptId);
            if(r){linkReq=r;linkStat.reset();linkPoll=true;notice="Link request saved. On your PC open AnberHub Link.";}
            else notice="Cannot save Link request. Check SD card and free space.";
            linkPromptId.clear();return;
        }
        if(confirm){if(action==5&&!visible.empty()){auto&e=entries[visible[selected]];if(obReleased(e)||obEarly(e)){hub=localhub::find(catalog);if(!hub.empty()){hubSelection=e.id;hubReturnSection=obEarly(e)?"OldBitsEarly":"OldBits";openHub=true;running=false;}else notice="OldBits Hub not found";confirm=false;return;}if(sonicUpdate(e)){job=spawn({"/bin/sh",manager.string(),"sonic-update",sonicDir.string()});mode=4;notice=job>0?"Updating Sonic DX R12 test build...":"Cannot start update";confirm=false;return;}bool mine=ownDownload(e);auto dest=mine?(catalog.parent_path()/"downloads"):autoinstall;job=spawn({"/bin/sh",manager.string(),mine?"own":"install",dest.string(),e.package,e.url,e.size,e.checksum,phaseFile.string()});mode=mine?3:2;installKind=e.kind;notice=job>0?"Downloading official package...":"Cannot start downloader";}confirm=false;return;}
        if(action==6){if(job>0){if(installing()){notice="Installing with PortMaster - please wait";return;}kill(-job,SIGTERM);notice="Cancelling current operation...";return;}running=false;return;}
        if(action==0&&selected>0)--selected;
        if(action==1&&selected+1<static_cast<int>(visible.size()))++selected;
        if(action==2){selected=std::max(0,selected-9);}
        if(action==3){selected=std::min(std::max(0,static_cast<int>(visible.size())-1),selected+9);}
        if(action==4){source=(source+1)%6;ready=false;filter();}if(action==9){source=(source+5)%6;ready=false;filter();}
        if(action==8 && !job && !visible.empty() && canLink(entries[visible[selected]])){
            const auto& id=entries[visible[selected]].id;
            storePromptId=id;storeChoice=owned_store::steam(id)?0:1;return;
        }
        if(action==8||action==10){ready=!ready;filter();}
        if(action==7&&!job){job=spawn({"/bin/sh",manager.string(),"refresh",catalog.string()});mode=1;notice=job>0?"Refreshing catalogue...":"Cannot start refresh";}
        if(action==5&&!job&&!visible.empty()){const auto&e=entries[visible[selected]];if(obFuture(e)){notice="Upcoming title - not released";return;}if(e.source=="OldBits"){hub=localhub::find(catalog);if(hub.empty())notice="Local OldBits Hub not installed";else confirm=true;}else if((installable(e)&&!autoinstall.empty())||ownDownload(e))confirm=true;else notice="No compatible official package / autoinstall folder";}
        if(selected<top)top=selected;if(selected>=top+9)top=selected-8;
    };
    while(running){
        SDL_Event ev;while(SDL_PollEvent(&ev)){if(ev.type==SDL_QUIT){if(installing())notice="Installing with PortMaster - please wait";else running=false;}
            if(ev.type==SDL_TEXTINPUT){if(customEdit){for(const char* c=ev.text.text;*c&&customUrl.size()<512;++c)if(urlKeys.find(*c)!=std::string::npos)customUrl+=*c;}else if(!confirm&&linkPromptId.empty()&&storePromptId.empty()&&customId.empty()){query+=ev.text.text;filter();}}
            if(ev.type==SDL_KEYDOWN){switch(ev.key.keysym.sym){case SDLK_UP:perform(0);break;case SDLK_DOWN:perform(1);break;case SDLK_PAGEUP:perform(2);break;case SDLK_PAGEDOWN:perform(3);break;case SDLK_TAB:case SDLK_RIGHT:perform(4);break;case SDLK_LEFT:perform(9);break;case SDLK_RETURN:perform(5);break;case SDLK_ESCAPE:perform(6);break;case SDLK_F5:perform(7);break;case SDLK_F6:perform(8);break;case SDLK_F7:perform(10);break;case SDLK_BACKSPACE:if(customEdit){if(!customUrl.empty())customUrl.pop_back();break;}if(!confirm&&linkPromptId.empty()&&storePromptId.empty()&&customId.empty()&&!query.empty()){query.pop_back();filter();}break;default:break;}}
            if(ev.type==SDL_CONTROLLERBUTTONDOWN){switch(ev.cbutton.button){case SDL_CONTROLLER_BUTTON_DPAD_UP:perform(0);break;case SDL_CONTROLLER_BUTTON_DPAD_DOWN:perform(1);break;case SDL_CONTROLLER_BUTTON_LEFTSHOULDER:perform(2);break;case SDL_CONTROLLER_BUTTON_RIGHTSHOULDER:perform(3);break;case SDL_CONTROLLER_BUTTON_X:case SDL_CONTROLLER_BUTTON_DPAD_RIGHT:perform(4);break;case SDL_CONTROLLER_BUTTON_DPAD_LEFT:perform(9);break;case SDL_CONTROLLER_BUTTON_A:perform(5);break;case SDL_CONTROLLER_BUTTON_B:perform(6);break;case SDL_CONTROLLER_BUTTON_START:perform(7);break;case SDL_CONTROLLER_BUTTON_Y:perform(8);break;case SDL_CONTROLLER_BUTTON_BACK:perform(10);break;default:break;}}
        }
        if(job>0){int status=0;auto done=waitpid(job,&status,WNOHANG);if(done==job){job=0;bool ok=WIFEXITED(status)&&WEXITSTATUS(status)==0;if(mode==5){auto st=owned_store::read(storeFile);notice=st&&!st->detail.empty()?st->detail:ok?"Game files verified":"Store operation failed";}else if(ok&&mode==1){try{auto tmp=fs::path(catalog.string()+".next");auto fresh=readCatalog(tmp);fs::rename(tmp,catalog);entries=std::move(fresh);filter();notice="Catalogue updated";}catch(...){notice="Invalid new catalog - previous kept";}}else if(ok)notice=mode==4?"Sonic DX R12 ready; old binary saved":mode==3?"Package saved to downloads":(installKind=="Ready to run"?"Port installed - find it in Ports":"Port installed - add your own game files");else if(WIFEXITED(status)){
            switch(WEXITSTATUS(status)){
              case 2:notice="Invalid install path or package metadata";break;
              case 3:notice="Existing file or backup differs; kept untouched";break;
              case 4:notice="Not enough free space on the SD card";break;
              case 5:notice="Downloaded file failed size or SHA256 check";break;
              case 6:notice=mode==4?"Unknown Sonic build; manual install required":"Network name lookup failed";break;
              case 7:notice="Cannot write to SD card; check permissions";break;
              case 10:notice="HTTPS download failed; check Wi-Fi and clock";break;
              case 11:notice="Package queued; open PortMaster to install";break;
              case 12:notice="PortMaster install failed; verified ZIP kept";break;
              case 13:notice="Installed, but queued ZIP cleanup failed";break;
              case 130:notice="Operation cancelled; previous data kept";break;
              default:notice="Operation failed (code "+std::to_string(WEXITSTATUS(status))+"); previous data kept";
            }
        }else notice="Operation cancelled or interrupted";mode=0;}}
        if(installing())notice="Installing with official PortMaster - please wait";
        Uint32 now=SDL_GetTicks();
        if(linkReq&&(linkPoll||now-linkLastPoll>=1000)){
            if(auto st=handheld_link::status(linkDir,*linkReq))linkStat=std::move(st);
            linkLastPoll=now;linkPoll=false;
        }
        aero::background(r,screenshot.empty()?now:3200);
        aero::windowPanel(r,10,7,620,53,true);
        label(r,22,10,"AnberHub",3,ink);label(r,414,17,"RG40XX H / muOS",2,ink,18);
        label(r,24,39,std::string(sectionNames[source])+"  /  "+std::to_string(visible.size())+" games"+(ready?"  - Ready only":"")+(query.empty()?"":"  - Search: "+query),1,quiet,65);
        const int tabsX[]={12,91,197,306,400,523},tabsW[]={75,102,105,90,119,105};
        for(int t=0;t<6;t++){aero::windowPanel(r,tabsX[t],68,tabsW[t],27,true);if(t==source)aero::explorerSelection(r,tabsX[t]+2,70,tabsW[t]-4,23,.85f);label(r,tabsX[t]+7,74,sectionNames[t],1,ink,15);}
        aero::windowPanel(r,12,102,330,294);aero::windowPanel(r,354,102,274,294);
        if(top!=lastTop||source!=lastSource){motion.reset(108+(selected-top)*31,now);lastTop=top;lastSource=source;}else motion.target(108+(selected-top)*31,now);
        if(!visible.empty())aero::explorerSelection(r,18,motion.pixel(now),318,29,motion.activity(now));
        for(int i=0;i<9&&top+i<static_cast<int>(visible.size());i++){int row=top+i;const auto&e=entries[visible[row]];int y=110+i*31;label(r,26,y-1,e.title,2,ink,32);label(r,27,y+16,e.source+"  /  "+e.status,1,row==selected?linkBlue:quiet,36);}
        if(!visible.empty()){
            const auto&e=entries[visible[selected]];
            if(detailId!=e.id){detailId=e.id;detailStart=now;requested=false;if(screenshot.empty())art.clear();}
            if(loader&&e.source!="Deokma"&&!requested&&now-detailStart>=160){loader->request(e.id);requested=true;}
            if(loader){if(auto im=loader->take(e.id))art.set(r,*im,now);}
            float t=std::min(1.0f,float(now-detailStart)/180.0f);int dx=screenshot.empty()?int(8*(1-t)*(1-t)):0;
            int x=370+dx;
            if(e.source=="OldBits"){
                // Portrait box: game art keeps its native proportions, no horizontal letterboxing.
                aero::windowPanel(r,366,111,118,166,true);
                if(art.ready())art.draw(r,369,114,112,160,now,!screenshot.empty());
                else {label(r,385,176,"OldBits",2,quiet,12);label(r,374,198,requested?"Loading / offline":"Cover preview",1,quiet,19);}
                int y=120;label(r,494,115,"OldBits",2,linkBlue,13);
                y=140;for(const auto &line:wrap(e.title,14)){if(y>235)break;label(r,494,y,line,2,ink,14);y+=16;}
                y=235;for(const auto &line:wrap(e.status,19)){if(y>264)break;label(r,494,y,line,1,quiet,19);y+=14;}
                y=287;for(const auto &line:wrap(e.kind+"  /  "+e.compat,39)){if(y>334)break;label(r,x,y,line,1,quiet,39);y+=14;}
            }else{
                aero::windowPanel(r,366,111,250,120,true);
                if(e.source=="Deokma")coverart::draw(r,e.id,375+dx/2,117);
                else if(art.ready())art.draw(r,370,115,242,112,now,!screenshot.empty());
                else {label(r,420,153,"PortMaster",2,quiet,18);label(r,390,180,requested?"Artwork loading / offline":"Artwork preview",1,quiet,36);}
                int y=234;auto lines=wrap(e.title,28);for(size_t i=0;i<std::min<size_t>(lines.size(),3);i++){label(r,x,y,lines[i],2,ink,28);y+=16;}
                y=std::max(y+5,285);for(const auto&line:{e.status+"  /  "+e.kind,e.compat}){for(auto&t2:wrap(line,39)){if(y>343)break;label(r,x,y,t2,1,quiet,39);y+=14;}}
            }
            if(installable(e)&&!autoinstall.empty())label(r,370,356,"A: INSTALL PORT",2,linkBlue,20);
            else if(sonicUpdate(e))label(r,370,356,"A: UPDATE R12 TEST",2,linkBlue,22);
            else if(ownDownload(e))label(r,370,356,"A: DOWNLOAD ZIP",2,linkBlue,20);
            else if(obFuture(e))label(r,370,356,"NOT RELEASED YET",2,quiet,22);
            else if(e.source=="OldBits")label(r,370,356,hub.empty()?"HUB NOT INSTALLED":"A: OPEN OLDBITS HUB",2,hub.empty()?quiet:linkBlue,22);
            else label(r,370,356,"INFORMATION ONLY",2,quiet,20);
            if(canLink(e)){
                bool active=linkReq&&linkReq->id==e.id;
                label(r,370,377,active?(linkStat?handheld_link::describe(*linkStat):"Link: waiting for PC"):"Y: Get your own game files",1,linkBlue,39);
            }
        }else label(r,26,125,"NO MATCHING GAMES",2,quiet);
        bool showLink=!visible.empty()&&canLink(entries[visible[selected]]);
        aero::divider(r,12,407,616);label(r,14,418,notice.empty()?(showLink?"Y GAME FILES   SELECT READY   A PORT PACKAGE":"B BACK   X SOURCE   Y READY   START REFRESH"):notice,1,notice.empty()?light:accent,100);
        aero::windowPanel(r,12,433,616,40,true);label(r,24,436,"D-pad: Select / Source     LB/RB: Page     A: Select",1,ink,76);label(r,24,452,showLink?"Y/F6: Game files   Select/F7: Ready   Start: Refresh   B: Back":"X: Source     Y: Ready     Start: Refresh     B: Back",1,quiet,76);
        if(confirm){aero::modal(r,50,157,540,155);bool external=!visible.empty()&&entries[visible[selected]].source=="OldBits";bool sonic=!visible.empty()&&sonicUpdate(entries[visible[selected]]);label(r,68,176,sonic?"UPDATE SONIC DX TO R12 TEST?":external?"OPEN INSTALLED OLDBITS HUB?":!visible.empty()&&ownDownload(entries[visible[selected]])?"DOWNLOAD DEOKMA PORT ZIP?":"DOWNLOAD AND INSTALL PORT?",2,light);label(r,68,212,"A CONFIRM   B CANCEL",2,accent);label(r,68,254,sonic?("TARGET: "+sonicDir.filename().string()+"; SAVES UNCHANGED."):external?"EXTERNAL APP; RETURN TO ANBERHUB ON EXIT.":!visible.empty()&&ownDownload(entries[visible[selected]])?"MANUAL INSTALL; GAME DATA NOT INCLUDED.":"OFFICIAL INSTALLER; YOUR GAME FILES MAY BE REQUIRED.",1,muted,85);}
        if(!storePromptId.empty()){
            aero::modal(r,50,86,540,310);label(r,68,104,"GET YOUR GAME FILES",2,light);
            auto it=std::find_if(entries.begin(),entries.end(),[&](const Entry&e){return e.id==storePromptId;});
            label(r,68,131,it==entries.end()?storePromptId:it->title,2,accent,44);
            const char* names[]={"Steam - scan QR on your phone","Local files - GOG or your backups","Windows Link - optional","My sources - HTTPS ZIP"};
            for(int i=0;i<4;i++){int y=164+i*40;if(i==storeChoice)aero::explorerSelection(r,64,y-4,510,35,1.f);label(r,77,y,names[i],2,i==storeChoice?ink:(i==0&&!owned_store::steam(storePromptId)?muted:light),44);}
            label(r,68,342,"Install the port first. Only your original files.",1,muted,80);label(r,68,365,"UP/DOWN SELECT   A CONFIRM   B BACK",2,accent);
        }
        if(!customId.empty()){
            aero::modal(r,38,53,564,382);label(r,58,70,customEdit?(customEditMode==2?"PARSER CONFIG ID":customEditMode==3?"GAME PAGE URL":customEditMode==4?"IMPORT JSON CONFIG":"ENTER YOUR HTTPS SOURCE"):"MY DOWNLOAD SOURCES",2,light);
            if(customEdit){
                label(r,58,97,customEditMode==2?"Enter ID from sources.json. START continues.":customEditMode==3?"HTTPS game page or auto (URL template).":customEditMode==4?"local = sources.import.json; or HTTPS JSON file.":"Direct ZIP containing your own original game files",1,muted,80);
                aero::windowPanel(r,57,116,526,51,true);auto shown=customUrl.size()>72?customUrl.substr(customUrl.size()-72):customUrl;label(r,66,128,shown,1,ink,76);
                for(int i=0;i<int(urlKeys.size());++i){int x=59+i%12*43,y=181+i/12*30;if(i==keyIndex)aero::explorerSelection(r,x,y,40,28,1.f);label(r,x+13,y+4,std::string(1,urlKeys[i]),2,i==keyIndex?ink:light);}
                label(r,58,374,customMessage.empty()?"A TYPE  Y ERASE  START SAVE  B CANCEL":customMessage,1,accent,80);
                label(r,58,398,"USB keyboard also works. F5 saves, Backspace erases.",1,muted,85);
            }else if(!customList){label(r,58,125,"Invalid source list. B back; existing file kept.",1,muted,85);}
            else{auto& urls=(*customList)[customId];label(r,58,98,"Saved links for this game (up to five)",1,muted);int n=int(urls.size());for(int i=0;i<=n+(n<5?2:0);++i){int y=120+i*30;if(i==customRow)aero::explorerSelection(r,55,y-3,530,28,1.f);label(r,66,y,i<n?urls[i]:n<5&&i==n?"+ Direct HTTPS ZIP":n<5&&i==n+1?"+ JSON parser source":"Import JSON file",1,i==customRow?ink:light,77);}label(r,58,366,customMessage.empty()?"A DOWNLOAD / ADD   Y REMOVE LINK   B BACK":customMessage,1,accent,85);label(r,58,390,"Use only archives you own or may download.",1,muted,85);}
        }
        if(job>0&&mode==5){
            aero::modal(r,44,68,552,355);auto st=owned_store::read(storeFile);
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
        if(!screenshot.empty()){SDL_Surface*s=SDL_CreateRGBSurfaceWithFormat(0,640,480,32,SDL_PIXELFORMAT_ARGB8888);if(s){SDL_RenderReadPixels(r,nullptr,SDL_PIXELFORMAT_ARGB8888,s->pixels,s->pitch);SDL_SaveBMP(s,screenshot.c_str());SDL_FreeSurface(s);}break;}
        SDL_RenderPresent(r);SDL_Delay(16);
    }
    if(job>0){if(!installing())kill(-job,SIGTERM);waitpid(job,nullptr,0);}loader.reset();art.clear();coverart::release();hubfont::release();SDL_StopTextInput();if(pad)SDL_GameControllerClose(pad);SDL_DestroyRenderer(r);SDL_DestroyWindow(w);SDL_Quit();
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
