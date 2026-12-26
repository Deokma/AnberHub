#!/usr/bin/env python3
"""A paused catalogue refresh must never block user operations or retarget selection."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build/host"
CM = BUILD / "CMakeFiles/anberhub.dir"
LIBS = [v for v in shlex.split((CM / "link.txt").read_text()) if v.endswith((".a", ".so")) or ".so." in v]

DRIVER = r"""
#include <SDL2/SDL.h>
#include <cstdlib>
#include <fstream>
#include <thread>
#include <chrono>
#include <string>
extern "C" int anberhub_fixture_entry(int,char**);
int main(int argc,char** argv){
    if(SDL_Init(SDL_INIT_VIDEO|SDL_INIT_EVENTS)!=0)return 9;
    bool ok=false;
    std::thread input([&]{
        using namespace std::chrono_literals;
        auto press=[](int key){
            SDL_Event e{};e.type=SDL_CONTROLLERBUTTONDOWN;e.cbutton.button=key;SDL_PushEvent(&e);
        };
        auto wait=[](const char* path){
            for(int i=0;i<200;++i){
                if(std::ifstream(path).good())return true;
                std::this_thread::sleep_for(20ms);
            }
            return false;
        };
        const auto mode=std::string(getenv("SCENARIO"));
        if(mode=="network"){
            if(wait("interrupted")){
                std::this_thread::sleep_for(600ms);
                if(!std::ifstream("installed")){
                    press(SDL_CONTROLLER_BUTTON_START);
                    ok=wait("installed");
                    std::this_thread::sleep_for(250ms);
                }
            }
            SDL_Event quit{};quit.type=SDL_QUIT;SDL_PushEvent(&quit);
        }else if(wait("refreshing")){
            if(mode=="frozen")press(SDL_CONTROLLER_BUTTON_A);
            if(mode!="paused"){
                std::ofstream("go")<<"ok";
                wait("staged");
                std::this_thread::sleep_for(500ms);
            }
            if(mode!="frozen")press(SDL_CONTROLLER_BUTTON_A);
            press(SDL_CONTROLLER_BUTTON_A);
            ok=wait("installed");
            SDL_Event quit{};quit.type=SDL_QUIT;SDL_PushEvent(&quit);
        }else{SDL_Event quit{};quit.type=SDL_QUIT;SDL_PushEvent(&quit);}
    });
    int rc=anberhub_fixture_entry(argc,argv);
    input.join();return rc||!ok?10:0;
}
"""

MANAGER = """#!/bin/sh
set -eu
case "$1" in
 refresh)
   touch refreshing
   while [ ! -e go ]; do sleep 0.04; done
   cp changed "$2.next"
   touch staged
   ;;
 install)
   if [ "$SCENARIO" = network ] && [ "$3" = first.zip ]; then
       touch interrupted
       exit 10
   fi
   printf '%s' "$3" > installed
   ;;
 *) exit 2;;
esac
"""


def row(name):
    return "\t".join(["pm:"+name, "PortMaster", name, "Ready to run", "Available",
                     "RG40XX H / muOS", "32", "1"*32, name,
                     "https://github.com/PortsMaster/PortMaster-New/releases/download/offline/"+name, ""])+"\n"


with tempfile.TemporaryDirectory(prefix="anberhub-background-") as name:
    root = Path(name)
    engine, exe = root / "engine.o", root / "fixture"
    subprocess.run(["objcopy", "--redefine-sym", "main=anberhub_fixture_entry",
                    CM / "src/main.cpp.o", engine], check=True)
    (root / "driver.cpp").write_text(DRIVER)
    subprocess.run(["c++", root / "driver.cpp", engine, "-o", exe, *LIBS, "-pthread"], check=True)
    (root / "curl").write_text("#!/bin/sh\nexit 22\n")
    (root / "curl").chmod(0o755)
    for mode in ("paused", "frozen", "reordered", "broken"):
        app = root / mode
        app.mkdir()
        manager = app / "manage.sh"
        manager.write_text(MANAGER)
        catalog = app / "catalog.tsv"
        initial = "ANBERHUB\t1\n" + row("first.zip") + row("second.zip")
        changed = "ANBERHUB\t1\n" + row("second.zip") + row("first.zip")
        if mode == "broken":
            changed += row("first.zip")
        catalog.write_text(initial)
        (app / "changed").write_text(changed)
        env = dict(os.environ, PATH=str(root)+":"+os.environ["PATH"], SDL_VIDEODRIVER="dummy",
                   SDL_AUDIODRIVER="dummy", SCENARIO=mode)
        subprocess.run([exe, "--catalog", catalog, "--manager", manager, "--autoinstall", app,
                        "--source", "PortMaster", "--windowed"], cwd=app, env=env, timeout=12, check=True)
        assert (app / "installed").read_text() == "first.zip", mode
        assert catalog.read_text() == (initial if mode in ("paused", "broken") else changed), mode
    app = root / "network"
    app.mkdir()
    (app / "catalog.tsv").write_text(initial)
    (app / "manage.sh").write_text(MANAGER)
    history = app / ".download-history.tsv"
    history.write_text("ANBERHUB-DOWNLOADS\t1\n" + "".join(
        f"pm:{name}.zip\t{name}\tport\twaiting\tWaiting\t0\t32\t1\n"
        for name in ("second", "first")))
    subprocess.run([exe, "--catalog", app / "catalog.tsv", "--manager", app / "manage.sh",
                    "--autoinstall", app, "--downloads", "--returned-from-hub", "--windowed"],
                   cwd=app, env={**env, "SCENARIO": "network"}, timeout=12, check=True)
    assert (app / "installed").read_text()=="second.zip"
    assert "\terror\t" in history.read_text() and "\tcomplete\t" in history.read_text()
    app = root / "fallback"
    version = app / "versions/0.3.0"
    version.mkdir(parents=True)
    (version / "catalog.tsv").write_text(initial)
    (version / "manage.sh").write_text(MANAGER)
    (app / "catalog.tsv").write_text("damaged")
    subprocess.run([BUILD / "anberhub", "--catalog", app / "catalog.tsv", "--manager",
                    version / "manage.sh", "--screenshot", app / "fallback.bmp"], env=env, check=True)
    assert (app / "catalog.tsv").read_text() == "damaged"
    assert (app / "fallback.bmp").stat().st_size > 500000
print("SDL catalogue refresh: delayed, confirmation open, reordered, invalid and fallback cases PASS")
