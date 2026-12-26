#pragma once
#include "rom_artwork_index.hpp"
#include <algorithm>
#include <array>
#include <memory>
#include <mutex>
#include <unordered_map>
#include <string>
#include <string_view>
#include <vector>

namespace rom_title_match {
inline bool ascii_alnum(unsigned char c){return (c>='0'&&c<='9')||(c>='a'&&c<='z')||(c>='A'&&c<='Z');}
inline char ascii_lower(char c){return c>='A'&&c<='Z'?char(c-'A'+'a'):c;}
inline std::string trim_lower(std::string_view s){
    while(!s.empty()&&s.front()==' ')s.remove_prefix(1);
    while(!s.empty()&&s.back()==' ')s.remove_suffix(1);
    std::string out(s); std::transform(out.begin(),out.end(),out.begin(),ascii_lower);return out;
}
struct Title { std::string key; unsigned regions=0; size_t qualifiers=0; };
// Exact, region-aware normalization. No substring or edit-distance matching.
// A list title may capitalize names, use curly punctuation, or put articles first.
inline std::string normalized(std::string_view title){
    std::string out, word;out.reserve(title.size());word.reserve(32);
    bool first=true,after_comma=false,word_after_comma=false;
    auto flush=[&]{if(word.empty())return;
        if(!((first||word_after_comma)&&word=="the"))out+=word;
        first=false;word.clear();};
    for(size_t i=0;i<title.size();){
        unsigned char c=title[i];
        // Unicode punctuation used by display catalogs: curly quotes, dashes,
        // non-breaking spaces and ellipsis. Keep other UTF-8 bytes intact.
        auto rest=title.substr(i);
        if(rest.size()>=3&&c==0xe2&&static_cast<unsigned char>(rest[1])==0x80){
            unsigned char tail=rest[2];
            if((tail>=0x90&&tail<=0x9f)||tail==0xa6||tail==0xaf){flush();i+=3;continue;}
        }
        if(rest.size()>=2&&c==0xc2&&static_cast<unsigned char>(rest[1])==0xa0){flush();i+=2;continue;}
        if(ascii_alnum(c)||c>=128){if(word.empty()){word_after_comma=after_comma;after_comma=false;}word+=ascii_lower(char(c));}
        else{flush();if(c==',')after_comma=true;else if(c!=' ')after_comma=false;}
        ++i;
    }
    flush();return out;
}
inline unsigned region(std::string_view tags){
    unsigned mask=0;
    while(!tags.empty()){
        auto p=tags.find(',');auto tag=trim_lower(tags.substr(0,p));
        if(tag=="usa")mask|=1;else if(tag=="world")mask|=2;else if(tag=="europe")mask|=4;
        else if(tag=="japan")mask|=8;else if(tag=="australia")mask|=16;else if(tag=="canada")mask|=32;
        else if(tag=="germany")mask|=64;else if(tag=="france")mask|=128;else if(tag=="spain")mask|=256;
        else if(tag=="italy")mask|=512;else if(tag=="korea")mask|=1024;else if(tag=="china")mask|=2048;
        else if(tag=="brazil")mask|=4096;else if(tag=="asia")mask|=8192;else if(tag=="russia")mask|=16384;
        else if(tag=="sweden"||tag=="netherlands"||tag=="taiwan"||tag=="uk"||tag=="united kingdom"||tag=="hong kong")mask|=32768;
        else return 0;
        if(p==std::string_view::npos)break;
        tags.remove_prefix(p+1);
    }return mask;
}
inline Title parse(std::string_view title){
    Title result;
    for(size_t pos=0;(pos=title.find(" (",pos))!=std::string_view::npos;){
        auto end=title.find(')',pos+2);if(end==std::string_view::npos)break;
        auto r=region(title.substr(pos+2,end-pos-2));
        if(r){result.regions=r;result.qualifiers=title.size()-end-1;result.key=normalized(title.substr(0,pos));return result;}
        pos=end+1;
    }
    result.key=normalized(title);return result;
}
inline unsigned preference(unsigned region_mask){
    for(unsigned i=0;i<16;++i)if(region_mask&(1u<<i))return i;
    return 16;
}
struct Match {std::string_view name;unsigned priority;size_t qualifiers;};
// The strings live in the embedded platform table. Build a lookup once on an
// artwork worker and share it across the page, retaining just the active system.
using NameIndex=std::unordered_multimap<std::string,std::string_view>;
inline std::shared_ptr<const NameIndex> indexFor(std::string_view system){
    auto all=rom_artwork_index::names(system);
    if(all.empty())return {};
    static std::mutex guard;
    static const char* active=nullptr;
    static std::shared_ptr<const NameIndex> cached;
    std::lock_guard<std::mutex> lock(guard);
    if(active==all.data())return cached;
    auto index=std::make_shared<NameIndex>();
    index->reserve(1+std::count(all.begin(),all.end(),'\n'));
    const auto* start=all.data();
    while(!all.empty()){
        auto end=all.find('\n');
        auto name=all.substr(0,end);
        index->emplace(parse(name).key,name);
        if(end==std::string_view::npos)break;
        all.remove_prefix(end+1);
    }
    active=start;
    cached=std::move(index);
    return cached;
}
inline std::vector<std::string> candidates(std::string_view system,std::string_view title,size_t limit=3){
    auto wanted=parse(title);if(wanted.key.empty()||limit==0)return {};
    auto index=indexFor(system);if(!index)return {};
    std::vector<Match> matches;
    auto full=normalized(title);
    auto range=index->equal_range(wanted.key);
    for(auto it=range.first;it!=range.second;++it){
        auto name=it->second;
        if(name==title)return {std::string(name)}; // exact canonical filename
        auto item=parse(name);if(item.key!=wanted.key)continue;
        if(wanted.regions&&item.regions&&(wanted.regions&item.regions)==0)continue;
        unsigned rank=(normalized(name)==full)?0u:1u+preference(item.regions);
        if(wanted.regions&& !item.regions)rank+=32;
        matches.push_back({name,rank,item.qualifiers});
        std::sort(matches.begin(),matches.end(),[](auto& a,auto& b){
            if(a.priority!=b.priority)return a.priority<b.priority;
            if(a.qualifiers!=b.qualifiers)return a.qualifiers<b.qualifiers;
            if(a.name.size()!=b.name.size())return a.name.size()<b.name.size();
            return a.name<b.name;});
        if(matches.size()>limit)matches.pop_back();
    }
    std::vector<std::string> out;for(const auto& m:matches)out.emplace_back(m.name);return out;
}
}
