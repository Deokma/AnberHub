"""Dependency-free C++17 appearance settings contract."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT=pathlib.Path(__file__).resolve().parents[1]
SOURCE=r"""
#include "appearance.hpp"
#include <cassert>
#include <fstream>
int main(int argc,char**argv) {
 namespace a=appearance; namespace fs=std::filesystem;
 auto dir=fs::path(argv[1]);
 a::State state;assert(state.valid()&&state.visible().size()==8);
 state.theme=a::Theme::NXE;state.layout=a::Layout::Grid;
 state.shown[0]=false;std::swap(state.order[0],state.order[1]);
 state.motion=false;state.largeTitles=true;
 assert(state.visible().front()==1&&state.index(5)==4&&a::pageSize(state)==6);
 assert(a::save(dir,state));auto loaded=a::load(dir);
 assert(a::serialize(loaded)==a::serialize(state));
 auto legacy=a::parse("ANBERHUB-APPEARANCE 1\n1 2 0 0\n1 0 2 3 4 5\n0 1 1 1 1 1\n");assert(legacy&&legacy->order[6]==6&&legacy->shown[7]&&legacy->visible().size()==7);
 assert(a::move(0,5,a::Layout::Grid,1,7)==3);
 assert(a::move(3,5,a::Layout::Grid,4,7)==4);
 assert(a::move(4,5,a::Layout::Carousel,4,7)==4);
 assert(a::move(0,20,a::Layout::List,3,7)==7);
 assert(a::listRows(loaded)==6);
 auto invalid=state;invalid.shown[5]=false;assert(!invalid.valid()&&!a::save(dir,invalid));
 invalid=state;invalid.order[0]=invalid.order[1];assert(!a::parse(a::serialize(invalid)));
 assert(!a::parse("ANBERHUB-APPEARANCE 1\n99 0 1 0\n0 1 2 3 4 5\n1 1 1 1 1 1\n"));
 assert(!a::parse(a::serialize(state)+"unexpected"));
 assert(a::serialize(a::load(dir))==a::serialize(state));
 fs::remove(dir/".appearance.tsv");std::ofstream(dir/"unrelated")<<"untouched";
 fs::create_symlink(dir/"unrelated",dir/".appearance.tsv");
 assert(!a::save(dir,state));
 assert(a::load(dir).theme==a::Theme::Aero);
 std::ifstream in(dir/"unrelated");std::string text;in>>text;assert(text=="untouched");
}
"""
class AppearanceTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("c++"),"C++ compiler unavailable")
    def test_settings_and_layout(self):
        with tempfile.TemporaryDirectory() as name:
            d=pathlib.Path(name);src=d/"check.cpp";src.write_text(SOURCE)
            exe=d/"check"
            subprocess.run(["c++","-std=c++17","-I",str(ROOT/"src"),str(src),"-o",str(exe)],check=True)
            subprocess.run([str(exe),str(d)],check=True)

if __name__=="__main__":
    unittest.main()
