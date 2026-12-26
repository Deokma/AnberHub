#pragma once
// A game card is resolved entirely from the locally cached catalogue and the
// caller's existing, validated install capabilities. This header does not
// fetch assets, launch games, or alter the install security boundary.
#include <cstdint>
#include <iomanip>
#include <limits>
#include <locale>
#include <optional>
#include <sstream>
#include <string>
#include <string_view>
#include <utility>

namespace game_details {
enum class Role { Title, Ink, Muted, Accent };
enum class ActionType { None, InstallPort, DownloadZip, UpdateSonic, OpenOldBits, AddGameFiles };

struct Capabilities {
    bool officialPackage=false;       // existing installable(Entry) check
    bool installerAvailable=false;    // autoinstall directory / backend available
    bool ownPackage=false;            // existing ownDownload(Entry) check
    bool sonicUpdate=false;           // existing sonicUpdate(Entry) check
    bool hubAvailable=false;          // localhub::find() passed
    bool addFiles=false;              // existing canLink(Entry) check
    bool idle=true;                   // another operation must not be interrupted
};

struct Action {
    std::string key,label;
    bool enabled=false;
    ActionType type=ActionType::None;
};

struct Card {
    std::string id,title,source,status,kind,compatibility,packageSize,requirements;
    std::string infoPage,infoHost,footer;
    Action primary;
    std::optional<Action> secondary;
};

// Reject malformed and overflowing catalogue byte counts; zero denotes that a
// package size was not provided, not a zero-byte game.
inline std::optional<std::uint64_t> byteCount(std::string_view text) {
    if(text.empty()||text.size()>20)return {};
    std::uint64_t n=0;
    for(char c:text){
        if(c<'0'||c>'9')return {};
        auto d=std::uint64_t(c-'0');
        if(n>(std::numeric_limits<std::uint64_t>::max()-d)/10)return {};
        n=n*10+d;
    }
    if(!n)return {};
    return n;
}

inline std::string sizeLabel(std::string_view bytes) {
    auto size=byteCount(bytes);
    if(!size)return "Not listed";
    static constexpr const char* units[]={"B","KiB","MiB","GiB","TiB","PiB","EiB"};
    double n=double(*size);
    unsigned unit=0;
    while(n>=1024.0&&unit<6){n/=1024.0;++unit;}
    std::ostringstream out;
    out.imbue(std::locale::classic());
    if(unit==0)out<<*size;
    else {
        out<<std::fixed<<std::setprecision(1)<<n;
        // Suppress uninformative trailing zeros (e.g. 1 MiB).
        auto label=out.str();
        if(label.size()>2&&label.substr(label.size()-2)==".0")label.resize(label.size()-2);
        return label+" "+units[unit];
    }
    return out.str()+" "+units[unit];
}

inline bool component(std::string_view value) {
    // Only ordinary ASCII slugs, never path traversal, percent-encoded
    // characters, userinfo, or arbitrary query parameters.
    if(value.empty()||value.size()>200||value=="."||value=="..")return false;
    for(char c:value)if(!((c>='a'&&c<='z')||(c>='A'&&c<='Z')||
                          (c>='0'&&c<='9')||c=='-'||c=='_'||c=='.'||c=='+'))return false;
    return true;
}
inline bool startsWith(std::string_view s,std::string_view prefix) {
    return s.size()>=prefix.size()&&s.substr(0,prefix.size())==prefix;
}
inline std::string sourcePage(std::string_view source,std::string_view value) {
    // These whitelisted forms are informational only: no implicit external
    // browser opening or downloads, and never use them as installer URLs.
    auto checked=[&](std::string_view prefix){
        return startsWith(value,prefix)&&component(value.substr(prefix.size()));
    };
    if(source=="PortMaster"&&checked("https://portmaster.games/port/?name="))return std::string(value);
    if(source=="OldBits"&&checked("https://oldbits.net/games/"))return std::string(value);
    if(source=="Deokma"&&(checked("https://github.com/Deokma/")||
                           checked("https://deokma.github.io/ports/#")))return std::string(value);
    return {};
}

inline std::string listed(std::string_view value) {
    return value.empty()?"Not listed":std::string(value);
}
inline std::string sourceHost(std::string_view page) {
    constexpr std::string_view prefix="https://";
    if(!startsWith(page,prefix))return {};
    auto end=page.find('/',prefix.size());
    return std::string(page.substr(prefix.size(),end-prefix.size()));
}

template<class Entry>
inline Card make(const Entry& e,const Capabilities& caps) {
    Card c;
    c.id=e.id;c.title=listed(e.title);c.source=listed(e.source);
    c.status=listed(e.status);c.kind=listed(e.kind);
    c.compatibility=listed(e.compat);
    c.packageSize=sizeLabel(e.size);
    c.infoPage=sourcePage(e.source,e.info);c.infoHost=sourceHost(c.infoPage);
    if(e.kind=="Ready to run"&&e.source=="PortMaster")
        c.requirements="Ready to run (catalogue)";
    else if((e.source=="PortMaster"&&e.kind=="Game files required")||
            (e.source=="Deokma"&&e.kind=="Bring your own game files"))
        c.requirements="Bring your own original files.";
    else if(e.source=="OldBits")
        c.requirements="Check requirements in OldBits Hub.";
    else c.requirements="Check the original project.";

    auto action=[&](ActionType type,std::string text,bool allowed){
        c.primary={allowed?"A":"",std::move(text),allowed&&caps.idle,type};
    };
    if(e.source=="OldBits") {
        if(e.status!="Available"&&e.status!="Early access") {
            action(ActionType::None,"Not available yet",false);
            c.footer="This title is listed as upcoming or in development.";
        } else if(!caps.hubAvailable) {
            action(ActionType::None,"OldBits Hub required",false);
            c.footer="Install OldBits Hub on the device to open this title.";
        } else {
            action(ActionType::OpenOldBits,"Open OldBits Hub",true);
            c.footer="OldBits Hub handles availability and downloads.";
        }
    } else if(e.source=="PortMaster") {
        if(!caps.officialPackage) {
            action(ActionType::None,"Package unavailable",false);
            c.footer="No verified compatible official package is listed.";
        } else if(!caps.installerAvailable) {
            action(ActionType::None,"PortMaster required",false);
            c.footer="PortMaster autoinstall folder is not available.";
        } else {
            action(ActionType::InstallPort,"Install port",true);
            c.footer=e.kind=="Game files required"?
                "Install the port first, then provide your own game files.":
                "Installation uses the existing verified PortMaster package.";
        }
        if(caps.addFiles) {
            c.secondary=Action{caps.installerAvailable?"Y":"","Add game files",
                caps.installerAvailable&&caps.idle,ActionType::AddGameFiles};
        }
    } else if(e.source=="Deokma") {
        if(caps.sonicUpdate&&caps.ownPackage) {
            action(ActionType::UpdateSonic,"Update port",true);
            c.footer="Updates the existing verified port; saves stay unchanged.";
        } else if(caps.ownPackage) {
            action(ActionType::DownloadZip,"Download ZIP",true);
            c.footer="A package download does not mean the game is installed.";
        } else {
            action(ActionType::None,"Package unavailable",false);
            c.footer=e.status=="Porting"?"This port is still in development.":"No verified package is listed.";
        }
    } else {
        action(ActionType::None,"Package unavailable",false);
        c.footer="The source does not provide an available package.";
    }
    if(!caps.idle) {
        c.primary.key="";
        if(c.secondary)c.secondary->key="";
        c.footer="Another operation is active. Wait until it finishes.";
    }
    return c;
}

// Complete card within the shared 640x480 scene. The main renderer supplies
// themed text, cover drawing and buttons; the caller draws common header and
// footer. No coupling to SDL globals or a particular theme.
template<class Panel,class Cover,class Text,class Paragraph,class Button>
inline void render(const Card& c,Panel panel,Cover cover,Text text,Paragraph paragraph,Button button) {
    // Two columns with consistent margins, plus a full-width action strip.
    panel(16,80,240,246,false);
    panel(268,80,356,246,false);
    panel(16,338,608,64,true);

    if(c.source=="OldBits"){
        panel(79,87,114,160,true);cover(83,91,106,152);
    }else{
        panel(27,91,218,156,true);cover(31,95,210,148);
    }
    text(28,258,216,1,Role::Muted,"Source");
    text(28,277,216,2,Role::Ink,c.source);
    text(28,302,216,1,Role::Muted,c.infoHost.empty()?"No project page listed":c.infoHost);

    paragraph(280,91,332,3,Role::Title,c.title,2,25);
    text(280,146,332,2,Role::Accent,c.status);
    text(280,172,332,1,Role::Muted,"Port type / original platform");
    text(280,190,332,1,Role::Ink,c.kind);
    text(280,211,332,1,Role::Muted,"Compatibility");
    text(280,229,332,1,Role::Ink,c.compatibility);
    text(280,250,332,1,Role::Muted,"Original game files");
    paragraph(280,268,332,1,Role::Ink,c.requirements,1,17);
    text(280,290,200,1,Role::Muted,"Archive size (listed)");
    // Size is archive metadata only, never installed disk usage.
    text(470,290,142,1,Role::Ink,c.packageSize);

    int primaryWidth=c.secondary?284:584;
    button(28,350,primaryWidth,40,c.primary.key,c.primary.label,c.primary.enabled);
    if(c.secondary)button(328,350,284,40,c.secondary->key,c.secondary->label,c.secondary->enabled);
}
} // namespace game_details
