#pragma once
#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <vector>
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
// UTF-8 search input: ASCII and the Cyrillic glyphs available in our atlas.
inline bool russianPair(unsigned char a,unsigned char b){
    return (a==0xD0&&(b==0x81||(b>=0x90&&b<=0xBF)))||(a==0xD1&&((b>=0x80&&b<=0x8F)||b==0x91));
}
inline void appendSearch(std::string& value,std::string_view input){
    for(std::size_t i=0;i<input.size()&&value.size()<64;){
        unsigned char a=input[i++];
        if(a>=32&&a<127)value+=char(a);
        else if(i<input.size()&&russianPair(a,static_cast<unsigned char>(input[i]))){
            if(value.size()+2>64)break;
            value+=char(a);value+=input[i++];
        }
    }
}
inline void eraseSearch(std::string& value){
    if(value.empty())return;
    while(!value.empty()&&(static_cast<unsigned char>(value.back())&0xC0)==0x80)value.pop_back();
    if(!value.empty())value.pop_back();
}
inline std::string searchFold(std::string value){
    for(std::size_t i=0;i<value.size();++i){
        unsigned char a=value[i];
        if(a>='a'&&a<='z')value[i]=char(a-'a'+'A');
        else if(i+1<value.size()){
            unsigned char b=value[i+1];
            if(!russianPair(a,b))continue;
            if(a==0xD0&&b>=0xB0)value[i+1]=char(b-0x20);
            else if(a==0xD1){value[i]=char(0xD0);value[i+1]=char(b==0x91?0x81:b+0x20);}
            ++i;
        }
    }
    return value;
}
// Keep visible positions independent of the number of bytes in each glyph.
inline const std::vector<std::string>& searchKeyboard(bool russian){
    static const auto build=[](const std::string& alphabet){
        std::vector<std::string> keys;
        for(size_t i=0;i<alphabet.size();){
            size_t bytes=static_cast<unsigned char>(alphabet[i])<128?1:2;
            keys.push_back(alphabet.substr(i,bytes));
            i+=bytes;
        }
        return keys;
    };
    static const auto latin=build("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -_./&!");
    static const auto cyrillic=build(u8"АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ0123456789 -_./&!");
    return russian?cyrillic:latin;
}
inline void editSearch(int action,bool& russian,int& cursor,std::string& text){
    if(action==2||action==3){russian=!russian;cursor=0;return;}
    const auto& keys=searchKeyboard(russian);
    cursor=moveKey(cursor,action==11?4:action,int(keys.size()),columns);
    if(action==5)appendSearch(text,keys[cursor]);
    if(action==8)eraseSearch(text);
}

// Only directional navigation repeats. A held confirm must never accept a modal.
class DirectionRepeat {
    int direction_=-1;
    std::uint32_t since_=0,delay_=0;
public:
    void press(int action,std::uint32_t now){
        direction_=(action==0||action==1||action==4||action==9)?action:-1;
        since_=now;delay_=360;
    }
    void reset(){direction_=-1;}
    int poll(std::uint32_t now){
        if(direction_<0||now-since_<delay_)return -1;
        since_=now;delay_=105;
        return direction_;
    }
};
inline std::string count(std::size_t n,std::string_view singular,std::string_view plural){
    return std::to_string(n)+" "+std::string(n==1?singular:plural);
}
inline std::string romAction(bool hasSources){return hasSources?"Get a ROM":"Import source JSON";}
inline std::string romBreadcrumb(std::string_view name){
    return "Home  /  ROM library"+(name.empty()?std::string{}:"  /  "+std::string(name));
}
}
