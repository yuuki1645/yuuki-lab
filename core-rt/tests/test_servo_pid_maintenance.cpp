#include <cassert>
#include <vector>
#include <cstring>
#include "servo_pid_maintenance/pid_maintenance.hpp"
namespace pm=pid_maintenance;

struct Write { unsigned ch,reg,value; };
struct Bus {
    pm::Config configs[pm::kCount]{};
    uint8_t torque[pm::kCount]{}, locked[pm::kCount]{}, status[pm::kCount]{};
    bool online[pm::kCount]{};
    bool dropUnlockAck=false, dropGainAck=false, dropLockAck=false, ignoreGain=false, corruptOther=false;
    bool torqueAfterUnlock=false, wrongReply=false;
    std::vector<Write> writes;
    unsigned feedback=0, reads=0;
    Bus() {
        for (unsigned ch=0;ch<pm::kCount;++ch) {
            online[ch]=true; locked[ch]=1;
            // Same position PID/mode as experiment 009; other bytes varied
            // to ensure no unintended register changes escape comparison.
            for (unsigned i=0;i<31;++i) configs[ch].bytes[i]=uint8_t(ch+i);
            configs[ch].bytes[12]=32; configs[ch].bytes[13]=32; configs[ch].bytes[14]=0;
            configs[ch].bytes[24]=0;
        }
    }
    bool transact(uint8_t id,uint8_t op,const uint8_t* req,uint8_t len,FtPacket* reply) {
        const auto* node=ver002::findNode(id);
        assert(node && node->kind==ver002::Kind::Servo && node->channel<pm::kCount);
        unsigned ch=node->channel;
        assert(len==2);
        if (!online[ch]) return false;
        *reply={}; reply->id=wrongReply ? uint8_t(id+1) : id;
        if (op==kFtRead) {
            reply->len=req[1];
            if (req[0]==ver002::kConfigStart && req[1]==31) {
                ++reads; memcpy(reply->data,configs[ch].bytes,31);
            } else {
                assert(req[0]==kFtRegFeedbackBlock && req[1]==31);
                ++feedback;
                reply->data[0]=torque[ch]; reply->data[15]=locked[ch];
                reply->data[17]=8; reply->data[25]=status[ch];
            }
            return true;
        }
        assert(op==kFtWrite);
        writes.push_back({ch,req[0],req[1]});
        if (req[0]==pm::kEepromLock) {
            assert(req[1]<=1);
            locked[ch]=req[1];
            if (!req[1]) {
                for(auto t:torque) assert(t==0);
                assert(reads>=pm::kCount && feedback>=pm::kCount);
                if (torqueAfterUnlock) torque[9]=1;
                if (dropUnlockAck) return false;
            } else if (dropLockAck) return false;
        } else {
            for(auto t:torque) assert(t==0);
            assert(locked[ch]==0 && req[0]==pm::kPositionP);
            assert(req[1]==32 || req[1]==36);
            if (!ignoreGain) configs[ch].bytes[12]=req[1];
            if (corruptOther) configs[ch].bytes[13]++;
            if (dropGainAck) return false;
        }
        return true;
    }
};
struct Log {
    unsigned failures=0, verified=0;
    void config(unsigned,const char* stage,const pm::Config&) {
        if (!strcmp(stage,"verified")) ++verified;
    }
    void failure(unsigned,const char*) { ++failures; }
};
static bool run(Bus& bus,pm::Command cmd,Log& log) {
    return pm::run(bus,cmd,log,[](unsigned){});
}
static void checkNoWritesOnBadPreflight() {
    for (unsigned scenario=0;scenario<6;++scenario) {
        Bus bus; Log log;
        switch(scenario) {
            case 0: bus.online[9]=false; break;
            case 1: bus.torque[9]=1; break;
            case 2: bus.configs[9].bytes[13]=31; break;
            case 3: bus.configs[9].bytes[12]=40; break;
            case 4: bus.locked[9]=0; break;
            case 5: bus.wrongReply=true; break;
        }
        assert(!run(bus,pm::Command::Apply,log) && bus.writes.empty() && log.failures);
    }
}
int main() {
    using C=pm::Command;
    assert(pm::parse("APPLY P36 ALL")==C::Apply && pm::parse("RESTORE P32 ALL")==C::Restore);
    assert(pm::parse("VERIFY P36 ALL")==C::Verify36 && pm::parse("VERIFY P32 ALL")==C::Verify32);
    for (const char* c:{"P36","APPLY P40 ALL","APPLY P36 23","APPLY P36 ALL extra",""}) assert(pm::parse(c)==C::Invalid);
    Bus bus; Log log;
    pm::Config originals[10];
    memcpy(originals,bus.configs,sizeof(originals));
    assert(!run(bus,C::Verify36,log) && bus.writes.empty());
    assert(run(bus,C::Apply,log) && bus.writes.size()==30 && log.verified==10);
    for(unsigned ch=0;ch<10;++ch) {
        assert(pm::matches(originals[ch],bus.configs[ch],36) && bus.locked[ch]==1);
        assert(bus.writes[3*ch].reg==55 && bus.writes[3*ch].value==0);
        assert(bus.writes[3*ch+1].reg==21 && bus.writes[3*ch+1].value==36);
        assert(bus.writes[3*ch+2].reg==55 && bus.writes[3*ch+2].value==1);
    }
    assert(run(bus,C::Apply,log) && run(bus,C::Verify36,log) && bus.writes.size()==30);
    assert(run(bus,C::Restore,log) && run(bus,C::Verify32,log) && bus.writes.size()==60);
    for(unsigned ch=0;ch<10;++ch) assert(pm::matches(originals[ch],bus.configs[ch],32));
    assert(!pm::checkedWrite(bus,0,40,1) && !pm::checkedWrite(bus,0,21,40) &&
           !pm::checkedWrite(bus,10,21,36) && bus.writes.size()==60);
    checkNoWritesOnBadPreflight();
    // Partial hardware failure: attempt relock but never continue changing
    // later joints. No lost ACK is interpreted as success.
    for (unsigned scenario=0;scenario<6;++scenario) {
        Bus f; Log l;
        switch(scenario) {
            case 0: f.dropUnlockAck=true; break;
            case 1: f.dropGainAck=true; break;
            case 2: f.dropLockAck=true; break;
            case 3: f.ignoreGain=true; break;
            case 4: f.corruptOther=true; break;
            case 5: f.torqueAfterUnlock=true; break;
        }
        assert(!run(f,C::Apply,l) && l.failures && f.locked[0]==1);
        assert(f.writes.size()==((scenario==0 || scenario==5) ? 2u : 3u));
        assert(f.writes.back().reg==55 && f.writes.back().value==1);
        for(auto w:f.writes) assert(w.ch==0);
        for(unsigned ch=1;ch<10;++ch) assert(f.configs[ch].p()==32);
    }
    // Recovery from a prior partially applied but confirmed/relocked set.
    Bus mixed; Log ml; mixed.configs[7].bytes[12]=36;
    assert(run(mixed,C::Restore,ml) && mixed.writes.size()==3);
    assert(run(mixed,C::Verify32,ml) && mixed.writes.size()==3);
}
