"""Dependency-free tests for first-run setup, advisory storage and persistence."""
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SOURCE = r"""
#include "setup_wizard.hpp"
#include <cassert>
#include <fstream>

namespace fs=std::filesystem;
namespace w=setup_wizard;

static void write(const fs::path& p,const char* data){std::ofstream(p)<<data;}
static void package(const fs::path& app){
    fs::create_directories(app/"versions"/"0.2.7");
    write(app/"current","0.2.7\n");
    write(app/"update.sh","fixture");
    write(app/"versions"/"0.2.7"/"anberhub","fixture, not executable");
    // The actual launcher copies the catalog on first start, so its presence
    // does not indicate later use.
    write(app/"catalog.tsv","fixture");
}
int main(int argc,char** argv){
    assert(argc==2);
    auto root=fs::path(argv[1]),card=root/"card",ports=card/"ports",app=ports/"anberhub";
    package(app);
    assert(w::shouldOffer(app)&&!w::done(app));

    auto repo=root/"source-tree";fs::create_directory(repo);
    assert(!w::shouldOffer(repo)); // no surprise for desktop/source test runs
    assert(!w::shouldOffer(root/"missing"));

    ::unsetenv("ANBERHUB_ROMS");
    auto evidence=w::detect(app,ports,{});
    assert(evidence.appDetected&&evidence.portsDetected&&evidence.ports==ports&&evidence.sd==card);
    assert(evidence.availableBytes.has_value());
    assert(evidence.romsFallback&&!evidence.romsDetected&&!evidence.romsInvalid&&evidence.roms==app/"roms");
    assert(!fs::exists(evidence.roms)&&!fs::exists(app/w::MarkerName));
    auto inferred=w::detect(app,{},{});
    assert(inferred.portsDetected&&inferred.ports==ports);

    fs::create_directory(app/"ROMS");
    evidence=w::detect(app,ports,{});
    assert(evidence.romsFallback&&evidence.romsDetected&&!evidence.romsInvalid&&evidence.roms==app/"ROMS");
    fs::create_directory(app/"roms");
    evidence=w::detect(app,ports,{});
    assert(evidence.romsFallback&&evidence.romsInvalid&&!evidence.romsDetected);
    fs::remove(app/"roms");fs::remove(app/"ROMS");
    fs::create_directory(card/"roms");
    fs::create_directory(card/"saves");
    fs::create_directory(root/"external");
    fs::create_directory_symlink(root/"external",root/"linked");
    fs::create_directory_symlink(root/"external",app/"roms");

    evidence=w::detect(app,ports,{root/"linked",card/"roms"});
    assert(evidence.romsDetected&&!evidence.romsFallback&&evidence.roms==card/"roms");
    evidence=w::detect(app,ports,{});
    assert(evidence.romsFallback&&evidence.romsInvalid&&!evidence.romsDetected);
    fs::remove(app/"roms");

    ::setenv("ANBERHUB_ROMS",(card/"roms").c_str(),1);
    evidence=w::detect(app,ports,{});
    assert(evidence.romsDetected&&!evidence.romsInvalid&&!evidence.romsFallback&&evidence.roms==card/"roms");
    for(auto p:{card/"saves",root/"linked",root/"missing",app,fs::path("/"),card/"../card/roms",fs::path("relative")}){
        ::setenv("ANBERHUB_ROMS",p.c_str(),1);
        evidence=w::detect(app,ports,{card/"roms"});
        assert(evidence.romsInvalid&&!evidence.romsDetected&&!evidence.romsFallback);
    }
    assert(!w::detect(root/"linked",ports,{}).appDetected);
    ::unsetenv("ANBERHUB_ROMS");

    appearance::State base;
    base.theme=appearance::Theme::Aero;base.layout=appearance::Layout::List;
    auto wizard=w::begin(app,ports,base);
    assert(wizard.step==w::Step::Welcome&&w::index(wizard.step)==0&&!wizard.last());
    assert(!wizard.change(1)&&!wizard.move(-1));
    wizard.move(1);assert(wizard.step==w::Step::Storage);
    wizard.move(1);assert(wizard.step==w::Step::Appearance);
    assert(wizard.change(-1)&&wizard.appearance.theme==appearance::Theme::Classic);
    wizard.layoutFocus=true;
    assert(wizard.change(1)&&wizard.appearance.layout==appearance::Layout::Grid);
    assert(base.theme==appearance::Theme::Aero&&base.layout==appearance::Layout::List);
    wizard.move(1);assert(wizard.step==w::Step::RomFolder);
    wizard.move(1);assert(wizard.step==w::Step::Sources);
    wizard.move(1);assert(wizard.last()&&!wizard.move(1));
    assert(!fs::exists(app/".appearance.tsv")&&!w::done(app));
    assert(std::string(w::title(w::Step::Review))=="Ready to go");

    assert(w::complete(app)&&w::done(app)&&!w::shouldOffer(app));
    assert(w::complete(app)); // idempotent
    assert(fs::is_regular_file(app/w::MarkerName));
    assert(!fs::exists(app/".appearance.tsv")); // appearance state saved separately
    fs::remove(app/w::MarkerName);
    write(app/"previous","0.2.6\n");
    assert(!w::shouldOffer(app));fs::remove(app/"previous");
    write(app/".appearance.tsv","existing appearance");
    assert(!w::shouldOffer(app));fs::remove(app/".appearance.tsv");
    write(app/"custom-sources.tsv","existing user sources");
    assert(!w::shouldOffer(app));fs::remove(app/"custom-sources.tsv");
    write(app/"current","../../outside\n");assert(!w::shouldOffer(app));
    write(app/"current","0.2.7\n");assert(w::shouldOffer(app));

    write(root/"unrelated","untouched");
    fs::create_symlink(root/"unrelated",app/w::MarkerName);
    assert(!w::done(app)&&!w::complete(app)&&!w::shouldOffer(app));
    assert(fs::is_symlink(app/w::MarkerName));
    std::ifstream in(root/"unrelated");std::string text;in>>text;assert(text=="untouched");
    fs::remove(app/w::MarkerName);fs::create_directory(app/w::MarkerName);
    assert(!w::complete(app));fs::remove(app/w::MarkerName);
    write(app/w::MarkerName,"broken");
    assert(!w::done(app)&&!w::shouldOffer(app)&&w::complete(app)&&w::done(app));
    assert(!w::complete(root/"linked")&&!fs::exists(root/"external"/w::MarkerName));
    for(auto& item:fs::directory_iterator(app))
        assert(item.path().filename().string().rfind(".setup-v1.tmp.",0)!=0);
}
"""


class SetupWizardTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("c++"), "C++ compiler unavailable")
    def test_setup_wizard(self):
        with tempfile.TemporaryDirectory() as name:
            d=pathlib.Path(name)
            src=d/"check.cpp"
            src.write_text(SOURCE)
            exe=d/"check"
            subprocess.run(["c++","-std=c++17","-I",str(ROOT/"src"),str(src),"-o",str(exe)],check=True)
            subprocess.run([str(exe),str(d)],check=True,env=os.environ.copy())


if __name__=="__main__":
    unittest.main()
