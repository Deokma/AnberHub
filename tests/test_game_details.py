"""Compile/run the dependency-free game card model and layout contract."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
PROGRAM = r'''
#include "game_details.hpp"
#include <cassert>
#include <string>
#include <vector>
struct Entry {
    std::string id,source,title,kind,status,compat,size,checksum,package,url,info;
};
int main() {
    using namespace game_details;
    assert(sizeLabel("0")=="Not listed");
    assert(sizeLabel("")=="Not listed");
    assert(sizeLabel("18446744073709551616")=="Not listed");
    assert(sizeLabel("-1")=="Not listed");
    assert(sizeLabel("1.5")=="Not listed");
    assert(sizeLabel("264")=="264 B");
    assert(sizeLabel("1024")=="1 KiB");
    assert(sizeLabel("1572864")=="1.5 MiB");
    assert(sizeLabel("1073741824")=="1 GiB");

    Entry e{"pm:sample.zip","PortMaster","Sample","Game files required","Available","RG40XX H / muOS",
            "1572864","","","","https://portmaster.games/port/?name=sample"};
    Capabilities ok{true,true,false,false,false,true,true};
    auto c=make(e,ok);
    assert(c.primary.enabled&&c.primary.type==ActionType::InstallPort&&c.primary.key=="A");
    assert(c.secondary&&c.secondary->enabled&&c.secondary->type==ActionType::AddGameFiles);
    assert(c.requirements=="Bring your own original files.");
    assert(c.packageSize=="1.5 MiB"&&c.status=="Available");
    assert(c.infoHost=="portmaster.games"&&c.infoPage==e.info);
    ok.installerAvailable=false;
    auto missing=make(e,ok);
    assert(!missing.primary.enabled&&!missing.secondary->enabled&&missing.primary.label=="PortMaster required");
    ok.installerAvailable=true;ok.idle=false;
    auto busy=make(e,ok);
    assert(!busy.primary.enabled&&!busy.secondary->enabled&&busy.primary.key.empty());
    ok.idle=true;ok.officialPackage=false;ok.addFiles=false;
    assert(!make(e,ok).primary.enabled);
    e.kind="Ready to run";
    assert(make(e,ok).requirements=="Ready to run (catalogue)");
    e.info="https://portmaster.games.evil.test/port/?name=sample";
    assert(make(e,ok).infoPage.empty());
    assert(sourcePage("PortMaster","https://portmaster.games/port/?name=sample&x=y").empty());
    assert(sourcePage("OldBits","https://oldbits.net/games/../../games/foo").empty());
    assert(sourcePage("Deokma","https://github.com/Deokma/%2e%2e").empty());
    assert(sourcePage("Deokma","https://github.com/Deokma/repo#hack").empty());
    assert(sourcePage("Deokma","https://evil.test/Deokma/repo").empty());
    assert(sourcePage("Deokma","https://github.com/Deokma/SonicDXRecomp")=="https://github.com/Deokma/SonicDXRecomp");
    assert(sourcePage("Deokma","https://deokma.github.io/ports/#tinybunny")=="https://deokma.github.io/ports/#tinybunny");
    assert(sourcePage("OldBits","https://oldbits.net/games/alienhominid")=="https://oldbits.net/games/alienhominid");

    Entry ob{"ob:test","OldBits","Test","Xbox","Early access","Check device support","0","","","","https://oldbits.net/games/test"};
    Capabilities hub{};hub.hubAvailable=true;
    auto early=make(ob,hub);
    assert(early.primary.enabled&&early.primary.type==ActionType::OpenOldBits&&early.packageSize=="Not listed");
    hub.hubAvailable=false;assert(!make(ob,hub).primary.enabled);
    hub.hubAvailable=true;ob.status="Coming soon";assert(!make(ob,hub).primary.enabled);
    ob.status="In development";assert(!make(ob,hub).primary.enabled);
    ob.status="Invalid";assert(!make(ob,hub).primary.enabled);
    assert(!early.secondary);

    Entry own{"deokma:sonicdx","Deokma","Sonic","R12 UI-cache test preview","Porting","RG40XX H / muOS","1024","","","","https://github.com/Deokma/SonicDXRecomp"};
    Capabilities owncaps{};owncaps.ownPackage=true;
    assert(make(own,owncaps).primary.type==ActionType::DownloadZip);
    owncaps.sonicUpdate=true;
    assert(make(own,owncaps).primary.type==ActionType::UpdateSonic);
    owncaps.ownPackage=false;
    assert(!make(own,owncaps).primary.enabled);

    // Independently validate all drawing callbacks against the actual content
    // rectangle, including the compact action buttons and optional secondary.
    int panels=0,covers=0,texts=0,paragraphs=0,buttons=0;
    auto rect=[](int x,int y,int w,int h){assert(x>=16&&y>=80&&x+w<=624&&y+h<=402&&w>0&&h>0);};
    auto panel=[&](int x,int y,int w,int h,bool){rect(x,y,w,h);++panels;};
    auto cover=[&](int x,int y,int w,int h){rect(x,y,w,h);++covers;};
    auto text=[&](int x,int y,int w,int scale,Role,const std::string&){rect(x,y,w,16*scale);++texts;};
    auto paragraph=[&](int x,int y,int w,int,Role,const std::string&,int lines,int line){rect(x,y,w,lines*line);++paragraphs;};
    auto button=[&](int x,int y,int w,int h,const std::string&,const std::string&,bool){rect(x,y,w,h);++buttons;};
    render(c,panel,cover,text,paragraph,button);
    assert(panels>=3&&covers==1&&texts>=6&&paragraphs>=1&&buttons==2);
    buttons=0;render(early,panel,cover,text,paragraph,button);assert(buttons==1);
}
'''


@unittest.skipUnless(shutil.which("g++"), "g++ required for native card contract")
class GameDetailsTests(unittest.TestCase):
    def test_model_and_layout(self):
        with tempfile.TemporaryDirectory(prefix="anberhub-card-") as tmp:
            out = pathlib.Path(tmp) / "fixture"
            subprocess.run(["g++", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            "-I", str(ROOT / "src"), "-x", "c++", "-", "-o", str(out)],
                           input=PROGRAM, text=True, check=True, timeout=45)
            subprocess.run([str(out)], check=True, timeout=10)


if __name__ == "__main__":
    unittest.main()
