#pragma once
#include <algorithm>
#include <cstddef>
#include <string>
#include <string_view>

namespace ui_ux {
inline constexpr std::string_view urlKeys="abcdefghijklmnopqrstuvwxyz0123456789.-_~:/%+?=#@&!";
inline constexpr int columns=10;
inline constexpr std::size_t MaxUrl=512;
static_assert(urlKeys.size()==5*columns,"URL keyboard must fit 5 rows");
inline char key(int index,bool upper){
    char c=urlKeys[std::clamp(index,0,int(urlKeys.size())-1)];
    return upper&&c>='a'&&c<='z'?char(c-'a'+'A'):c;
}
inline bool accepts(char c){
    if(c>='A'&&c<='Z')c=char(c-'A'+'a');
    return urlKeys.find(c)!=std::string_view::npos;
}
inline void append(std::string& value,char c){
    if(value.size()<MaxUrl&&accepts(c))value+=c;
}
inline int moveKey(int index,int action,int count,int cols){
    if(count<=0)return 0;
    index=std::clamp(index,0,count-1);
    if(action==9)return (index+count-1)%count;
    if(action==4)return (index+1)%count;
    int rows=(count+cols-1)/cols,row=index/cols,col=index%cols;
    if(action==0||action==1){row=(row+rows+(action==0?-1:1))%rows;return std::min(row*cols+col,count-1);}
    return index;
}
inline std::string count(std::size_t n,std::string_view singular,std::string_view plural){
    return std::to_string(n)+" "+std::string(n==1?singular:plural);
}
inline std::string romAction(bool hasSources){return hasSources?"Get a ROM":"Import source JSON";}
inline std::string romBreadcrumb(std::string_view name){
    return "Home  /  ROM library"+(name.empty()?std::string{}:"  /  "+std::string(name));
}
}
