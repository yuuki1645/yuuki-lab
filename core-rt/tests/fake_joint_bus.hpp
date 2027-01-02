#pragma once
#include <cassert>
#include <vector>
#include "ver002/right_test.hpp"
struct Write { unsigned ch, addr, value; };
template<unsigned N> struct FakeBus {
    uint16_t raw[N]{2100,2000,2100,2100,2000}, goal[N]{}, speed[N]{}, limit[N]{};
    uint8_t acc[N]{}, torque[N]{}, mode[N]{}, temp[N]{35,35,35,35,35};
    uint16_t current[N]{};
    uint16_t residual=0;
    bool response[N]{true,true,true,true,true}, stuck=false, lossOnGoal=false, noOff=false;
    int failGoalCh=-1;
    std::vector<Write> writes;
    bool transact(uint8_t id,uint8_t inst,const uint8_t* data,uint8_t len,FtPacket* out) {
        assert((id>=11 && id<=15) || (id>=21 && id<=25));
        const unsigned ch=id<20?id-11:id-16, addr=data[0];
        assert(ch<N);
        if(!response[ch]) return false;
        out->id=id; out->inst=0; out->len=0;
        auto put=[&](int pos,uint16_t v){out->data[pos]=uint8_t(v);out->data[pos+1]=uint8_t(v>>8);};
        if(inst==kFtRead) {
            out->len=data[1];
            memset(out->data,0,sizeof(out->data));
            if(addr==40 && data[1]==31) {
                out->data[0]=torque[ch]; put(2,goal[ch]); out->data[1]=acc[ch]; put(6,speed[ch]); put(8,limit[ch]); put(16,raw[ch]);
                out->data[22]=120; out->data[23]=temp[ch]; put(29,current[ch]); put(27,goal[ch]+1);
            } else if(addr==right_test::kModeReg) out->data[0]=mode[ch];
            else if(addr==kFtRegTorque) out->data[0]=torque[ch];
            else if(addr==kFtRegSpeed) put(0,speed[ch]);
            else if(addr==kFtRegTorqueLimit) put(0,limit[ch]);
            else if(addr==kFtRegAcc) out->data[0]=acc[ch];
            else assert(false);
        } else {
            assert(inst==kFtWrite);
            unsigned v=len==2?data[1]:ftU16Le(data+1);
            writes.push_back({ch,addr,v});
            if(addr==kFtRegTorque) { assert(v==0); if(!noOff) torque[ch]=0; }
            else if(addr==kFtRegTorqueLimit) limit[ch]=v;
            else if(addr==kFtRegAcc) acc[ch]=v;
            else if(addr==kFtRegSpeed) speed[ch]=v;
            else if(addr==kFtRegGoal) {
                assert(limit[ch]==(N==10 ? 400 : 250) && acc[ch]==right_test::kAcc && speed[ch]==right_test::kSpeed);
                assert(torque[ch] ? ver002::validStep(ch,goal[ch],v) :
                       (ver002::canHold(ch,v) && v==raw[ch])); goal[ch]=v; torque[ch]=1;
                if(!stuck) raw[ch]=v+residual;
                if(lossOnGoal || int(ch)==failGoalCh) return false; // write applied, ACK lost
            } else assert(false);
        }
        return true;
    }
};
