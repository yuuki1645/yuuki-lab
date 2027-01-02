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
    bool torqueAfterUnlock=false, wrongReply=false, dirtySilence=false, ignoreUnlock=false, ignoreLock=false;
    bool explicitGainError=false, malformedLock=false, corruptResponse=false, failAfterGain=false;
    bool gainWritten=false, shortAck=false;
    std::vector<Write> writes;
    unsigned feedback=0, reads=0;
    Bus() {
        for (unsigned ch=0;ch<pm::kCount;++ch) {
            online[ch]=true; locked[ch]=1;
            // Same position PID/mode as experiment 009; other bytes varied
            // to ensure no unintended register changes escape comparison.
            for (unsigned i=0;i<31;++i) configs[ch].bytes[i]=uint8_t(ch+i);
            configs[ch].bytes[12]=32; configs[ch].bytes[13]=32; configs[ch].bytes[14]=0;
            configs[ch].bytes[24]=0; configs[ch].response[1]=1;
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
            if (req[0]==pm::kResponseStart && req[1]==pm::kResponseLength) {
                memcpy(reply->data,configs[ch].response,2);
            } else if (req[0]==ver002::kConfigStart && req[1]==31) {
                if (gainWritten && failAfterGain) return false;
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
            if (!(req[1]==0 ? ignoreUnlock : ignoreLock)) locked[ch]=req[1];
            if (!req[1]) {
                for(auto t:torque) assert(t==0);
                assert(reads>=pm::kCount && feedback>=pm::kCount);
                if (torqueAfterUnlock) torque[9]=1;
                if (dropUnlockAck) return false;
            } else {
                if (malformedLock) reply->len=1;
                if (dropLockAck) return false;
            }
        } else {
            for(auto t:torque) assert(t==0);
            assert(locked[ch]==0 && req[0]==pm::kPositionP);
            assert(req[1]==32 || req[1]==36);
            gainWritten=true;
            if (!ignoreGain) configs[ch].bytes[12]=req[1];
            if (corruptOther) configs[ch].bytes[13]++;
            if (corruptResponse) configs[ch].response[0]++;
            if (explicitGainError) reply->inst=8;
            if (shortAck) reply->id=uint8_t(id+1);
            if (dropGainAck) return false;
        }
        return true;
    }
    bool cleanWriteSilence(uint8_t,const uint8_t*) const { return !dirtySilence; }
};
struct Log {
    unsigned failures=0, verified=0, silent=0, confirmedCount=0;
    void config(unsigned,const char* stage,const pm::Config&) {
        if (!strcmp(stage,"verified")) ++verified;
    }
    void failure(unsigned,const char*) { ++failures; }
    void write(unsigned,const char*,pm::WriteResult r) { if(r==pm::WriteResult::Silent) ++silent; }
    void confirmed(unsigned) { ++confirmedCount; }
    void feedback(unsigned,uint8_t,const uint8_t*) {}
};
static bool run(Bus& bus,pm::Command cmd,Log& log) {
    return pm::run(bus,cmd,log,[](unsigned ms){ assert(ms==pm::kSettleMs); });
}
static void checkNoWritesOnBadPreflight() {
    for (unsigned scenario=0;scenario<7;++scenario) {
        Bus bus; Log log;
        switch(scenario) {
            case 0: bus.online[9]=false; break;
            case 1: bus.torque[9]=1; break;
            case 2: bus.configs[9].bytes[13]=31; break;
            case 3: bus.configs[9].bytes[12]=40; break;
            case 4: bus.locked[9]=0; break;
            case 5: bus.wrongReply=true; break;
            case 6: bus.configs[9].response[1]=2; break;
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
    assert(pm::checkedWrite(bus,0,40,1)==pm::WriteResult::Rejected &&
           pm::checkedWrite(bus,0,21,40)==pm::WriteResult::Rejected &&
           pm::checkedWrite(bus,10,21,36)==pm::WriteResult::Rejected && bus.writes.size()==60);
    checkNoWritesOnBadPreflight();
    // Clean silence on each write stage is only accepted after exact readback.
    // Model experiment: ID11 already P36, other nine still P32.
    for (unsigned scenario=0;scenario<4;++scenario) {
        Bus f; Log l; f.configs[0].bytes[12]=36;
        f.dropUnlockAck=scenario==0 || scenario==3;
        f.dropGainAck=scenario==1 || scenario==3;
        f.dropLockAck=scenario==2 || scenario==3;
        if (scenario==3) for(auto& c:f.configs) c.response[1]=0;
        assert(!run(f,C::Verify36,l) && f.writes.empty());
        Log apply;
        assert(run(f,C::Apply,apply) && f.writes.size()==27 && apply.confirmedCount==9 &&
               apply.silent==(scenario==3 ? 27u : 9u) && apply.failures==0);
        for(auto w:f.writes) assert(w.ch!=0);
        assert(run(f,C::Verify36,apply) && f.writes.size()==27);
    }
    // Explicit errors, missing/mismatched readback, unsafe feedback, dirty
    // silence all must stop on the first axis; relock is always attempted.
    for (unsigned scenario=0;scenario<11;++scenario) {
        Bus f; Log l;
        switch(scenario) {
            case 0: f.dropUnlockAck=true; f.dirtySilence=true; break;
            case 1: f.dropGainAck=true; f.dirtySilence=true; break;
            case 2: f.dropLockAck=true; f.dirtySilence=true; break;
            case 3: f.ignoreGain=true; f.dropGainAck=true; break;
            case 4: f.corruptOther=true; break;
            case 5: f.torqueAfterUnlock=true; break;
            case 6: f.ignoreUnlock=true; f.dropUnlockAck=true; break;
            case 7: f.ignoreLock=true; f.dropLockAck=true; break;
            case 8: f.explicitGainError=true; break;
            case 9: f.malformedLock=true; break;
            case 10: f.corruptResponse=true; break;
        }
        assert(!run(f,C::Apply,l) && l.failures && f.locked[0]==(scenario==7?0:1));
        assert(f.writes.size()==((scenario==0 || scenario==5 || scenario==6) ? 2u : 3u));
        assert(f.writes.back().reg==55 && f.writes.back().value==1);
        for(auto w:f.writes) assert(w.ch==0);
        for(unsigned ch=1;ch<10;++ch) assert(f.configs[ch].p()==32);
    }
    for (unsigned scenario=0;scenario<2;++scenario) {
        Bus f; Log l;
        f.failAfterGain=scenario==0; f.shortAck=scenario==1;
        assert(!run(f,C::Apply,l) && f.writes.size()==3 && f.locked[0]==1);
    }
    // Verify strictly read-only even with mismatching targets; restore mixed
    // profile without rewriting axes already at P32.
    Bus mixed; Log ml; mixed.configs[7].bytes[12]=36;
    assert(run(mixed,C::Restore,ml) && mixed.writes.size()==3);
    assert(run(mixed,C::Verify32,ml) && mixed.writes.size()==3);
    // Real transport diagnostic classification, including the exact echo.
    const uint8_t params[]={21,36};
    FtDiagnostics diag; diag.txBytes=8;
    assert(pm::cleanWriteSilence(diag,11,params));
    diag.txBytes=7; assert(!pm::cleanWriteSilence(diag,11,params));
    diag.txBytes=8; diag.checksumErrors=1; assert(!pm::cleanWriteSilence(diag,11,params));
    diag.checksumErrors=0; diag.rawLen=8; diag.rxBytes=8; diag.frames=1; diag.echoes=1;
    ftBuild(diag.raw,11,kFtWrite,params,2);
    assert(pm::cleanWriteSilence(diag,11,params));
    diag.raw[6]^=1; assert(!pm::cleanWriteSilence(diag,11,params));
    diag.raw[6]^=1; diag.otherIds=1; assert(!pm::cleanWriteSilence(diag,11,params));
    diag.otherIds=0; diag.discarded=1; assert(!pm::cleanWriteSilence(diag,11,params));
    diag.discarded=0; diag.rxBytes++; assert(!pm::cleanWriteSilence(diag,11,params));
}
