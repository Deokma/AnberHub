#!/usr/bin/env python3
"""Offline UI helper contracts, independent of SDL and external sources."""
from pathlib import Path
import tempfile, subprocess
root=Path(__file__).resolve().parents[1]
source=r"""
#include "ui_ux.hpp"
#include <vector>
#include "custom_sources.hpp"
#include "rom_ui.hpp"
#include <cassert>
#include <set>
int main(){
 using namespace ui_ux;
 assert(count(0,"file","files")=="0 files");
 const std::string low=u8"\u0441\u043e\u043d\u0438\u043a", upper=u8"\u0421\u041e\u041d\u0418\u041a";
 assert(searchFold(low)==upper);
 assert(searchFold(u8"\u0451\u0436")==u8"\u0401\u0416");
 std::string entered;appendSearch(entered,low);assert(entered==low);eraseSearch(entered);assert(entered==low.substr(0,low.size()-2));
 entered.assign(63,'x');appendSearch(entered,low);assert(entered.size()==63);
 bool ru=false;int cursor=0;std::string enteredByPad;
 editSearch(2,ru,cursor,enteredByPad);
 assert(ru&&searchKeyboard(ru).size()==50);
 editSearch(5,ru,cursor,enteredByPad);
 assert(enteredByPad==u8"\u0410");
 editSearch(8,ru,cursor,enteredByPad);assert(enteredByPad.empty());
 editSearch(3,ru,cursor,enteredByPad);editSearch(5,ru,cursor,enteredByPad);
 assert(!ru&&enteredByPad=="A");
 for(bool language:{true,false}){
     const auto& layout=searchKeyboard(language);std::string typed;
     for(auto& k:layout){typed.clear();appendSearch(typed,k);assert(typed==k);}
 }
 DirectionRepeat repeat;
 repeat.press(1,0xfffffff0u);assert(repeat.poll(1)==-1&&repeat.poll(344)==1);
 assert(repeat.poll(448)==-1&&repeat.poll(449)==1);
 repeat.press(5,600);assert(repeat.poll(2000)==-1);
 repeat.press(9,2200);repeat.reset();assert(repeat.poll(4000)==-1);
 assert(rom_ui::filename_label(low+".nes")==low+".nes");
 assert(rom_ui::filename_label("\x01") == "\\x01");

 assert(count(1,"file","files")=="1 file");
 assert(count(2,"source","sources")=="2 sources");
 assert(romAction(false)=="Import source JSON"&&romAction(true)=="Get a ROM");
 assert(romBreadcrumb("PlayStation 1")=="Home  /  ROM library  /  PlayStation 1");
 assert(urlKeys.size()<=60);
 std::set<char> keys;int i=0;
 for(size_t n=0;n<urlKeys.size();++n){keys.insert(key(i,false));i=moveKey(i,4,int(urlKeys.size()),columns);}
 for(char c:std::string(":?=#%@&"))assert(keys.count(c));
 assert(key(0,false)=='a'&&key(0,true)=='A');
 for(int k=0;k<int(urlKeys.size());k++)for(int a:{0,1,4,9}){int m=moveKey(k,a,int(urlKeys.size()),columns);assert(m>=0&&m<int(urlKeys.size()));}
 std::string url;for(char c:std::string("https://example.test/"))append(url,c);
 for(int j=0;j<600;j++)append(url,'a');
 assert(url.size()==512&&custom_sources::url_ok(url));
 append(url,'?');assert(url.size()==512);
 std::string invalid="https://example.test/path";for(char c:std::string("?q=1#@"))append(invalid,c);
 assert(invalid=="https://example.test/path?q=1#@"&&!custom_sources::url_ok(invalid));
}
"""
with tempfile.TemporaryDirectory() as d:
 exe=Path(d)/'check'
 subprocess.run(['c++','-std=c++17','-I',str(root/'src'),'-x','c++','-','-o',exe],input=source,text=True,check=True)
 subprocess.run([exe],check=True)
# All entries must equal the sum of source catalogues (including upcoming).
host=root/'build/host/anberhub'
result=subprocess.check_output([host,'--catalog',root/'docs/catalog.tsv','--check-catalog'],text=True)
counts=dict((k,int(v.strip())) for k,v in (line.split(':',1) for line in result.splitlines()))
assert counts['Library']==counts['Catalog entries']==sum(counts[k] for k in ('PortMaster','OB Released','OB Early','OB Upcoming','Deokma')),counts
print('UI keyboard, 512-byte limit, unchanged URL validation, pluralisation, breadcrumb, source action and catalogue counts: PASS')
