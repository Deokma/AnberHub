#include "../src/local_hub.hpp"
#include <iostream>
int main(int argc,char**argv){
    if(argc!=3)return 1;
    auto absent=localhub::find(argv[1],false);
    auto installed=localhub::find(argv[2],false);
    if(!absent.empty()||installed.empty())return 2;
    if(localhub::open(installed)!=0)return 3;
    std::cout<<"Missing/installed Hub detection and external process return: PASS\n";
}
