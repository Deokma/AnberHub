#include "../src/rom_title_match.hpp"
#include <cassert>
#include <iostream>
using rom_title_match::candidates;
static void check(std::string_view system,std::string_view title,std::string_view expected){
    auto matches=candidates(system,title);if(matches.empty()||matches[0]!=expected){
        std::cerr<<title<<": "<<(matches.empty()?"no match":matches[0])<<" != "<<expected<<'\n';std::exit(1);}
}
int main(){
    check("snes","SUPER MARIO WORLD","Super Mario World (USA)");
    check("snes","SUPER MARIO ALL-STARS + SUPER MARIO WORLD","Super Mario All-Stars + Super Mario World (USA)");
    check("snes","Donkey Kong Country","Donkey Kong Country (USA)");
    check("snes","Mega Man X","Mega Man X (USA)");
    check("snes","The Legend of Zelda: A Link to the Past","Legend of Zelda, The - A Link to the Past (USA)");
    check("snes","SUPER MARIO WORLD 2 – YOSHI’S ISLAND","Super Mario World 2 - Yoshi's Island (USA)");
    check("snes","Donkey Kong Country 2: Diddy’s Kong Quest","Donkey Kong Country 2 - Diddy's Kong Quest (USA) (En,Fr)");
    check("snes","SUPER MARIO KART","Super Mario Kart (USA)");
    check("snes","SUPER MARIO WORLD (Europe)","Super Mario World (Europe)");
    check("nes","Metroid (USA)","Metroid (USA)");
    auto nes=rom_title_match::indexFor("nes");
    assert(nes&&rom_title_match::indexFor("nes")==nes);
    assert(!rom_title_match::indexFor("unknown"));
    assert(candidates("snes","Super Mario World 4387").empty());
    // An in-flight worker may still be reading the last platform after a switch.
    assert(nes->count(rom_title_match::parse("Metroid (USA)").key)>0);
    check("nes","Metroid (USA)","Metroid (USA)");
    assert(candidates("unknown","Super Mario World").empty());
    std::cout<<"Public filename lookup: actual eight console titles, region, exact matching and platform isolation PASS\n";
}
