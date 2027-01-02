#pragma once

#include "ver002/probe.hpp"

namespace pid_maintenance {
constexpr uint8_t kOriginalP=32, kExperimentP=36;
constexpr uint8_t kPositionP=21, kPositionD=22, kPositionI=23, kMode=33;
constexpr uint8_t kEepromLock=55;
constexpr uint8_t kLocked=1, kUnlocked=0;
constexpr uint8_t kResponseStart=7, kResponseLength=2;
constexpr unsigned kSettleMs=100; // maintenance only, never a control-loop timeout
constexpr unsigned kCount=ver002::kJointCount;
static_assert(kCount==10,"fixed ten-axis experiment");

struct Config {
    uint8_t bytes[ver002::kConfigLength]{};
    uint8_t response[kResponseLength]{}; // return delay and status return level
    uint8_t p() const { return bytes[kPositionP-ver002::kConfigStart]; }
    uint8_t d() const { return bytes[kPositionD-ver002::kConfigStart]; }
    uint8_t i() const { return bytes[kPositionI-ver002::kConfigStart]; }
    bool compatible() const {
        return response[1]<=1 && (p()==kOriginalP || p()==kExperimentP) && d()==32 && i()==0 &&
            bytes[kMode-ver002::kConfigStart]==0;
    }
};
inline bool matches(const Config& before,const Config& after,uint8_t p) {
    if (memcmp(before.response,after.response,kResponseLength)!=0) return false;
    for (unsigned i=0;i<ver002::kConfigLength;++i)
        if (after.bytes[i]!=(i==kPositionP-ver002::kConfigStart ? p : before.bytes[i])) return false;
    return true;
}

enum class Command { Invalid, Apply, Restore, Verify36, Verify32 };
inline Command parse(const char* line) {
    if (!strcmp(line,"APPLY P36 ALL")) return Command::Apply;
    if (!strcmp(line,"RESTORE P32 ALL")) return Command::Restore;
    if (!strcmp(line,"VERIFY P36 ALL")) return Command::Verify36;
    if (!strcmp(line,"VERIFY P32 ALL")) return Command::Verify32;
    return Command::Invalid;
}

// A missing ACK is only a candidate for readback-based verification if the
// UART accepted the entire WRITE and no non-echo response or framing error
// was observed. Explicit error packets, malformed traffic and short writes
// stay fatal even when the register itself changed.
inline bool cleanWriteSilence(const FtDiagnostics& d,uint8_t id,const uint8_t* params) {
    uint8_t tx[48];
    const size_t n=ftBuild(tx,id,kFtWrite,params,2);
    return d.txBytes==n && !d.matched && !d.otherIds && !d.checksumErrors &&
        !d.lengthErrors && !d.discarded && !d.overflow &&
        ((d.rxBytes==0 && d.rawLen==0 && d.frames==0 && d.echoes==0) ||
         (d.rxBytes==n && d.rawLen==n && d.frames==1 && d.echoes==1 &&
          memcmp(d.raw,tx,n)==0));
}
enum class WriteResult { Ack, Silent, Rejected };
inline bool candidate(WriteResult r) { return r!=WriteResult::Rejected; }
inline const char* writeName(WriteResult r) {
    switch(r) {
        case WriteResult::Ack: return "ack";
        case WriteResult::Silent: return "no_ack_needs_readback";
        case WriteResult::Rejected: return "rejected";
    }
    return "rejected";
}
// Only these registers and values can ever be transmitted as WRITE.
template<class Bus>
WriteResult checkedWrite(Bus& bus,unsigned ch,uint8_t reg,uint8_t value) {
    if (ch>=kCount ||
        !((reg==kEepromLock && (value==kLocked || value==kUnlocked)) ||
          (reg==kPositionP && (value==kOriginalP || value==kExperimentP)))) return WriteResult::Rejected;
    const uint8_t id=ver002::jointId(ch), params[]={reg,value};
    FtPacket reply{};
    if (bus.transact(id,kFtWrite,params,sizeof(params),&reply))
        return reply.id==id && reply.inst==0 && reply.len==0 ? WriteResult::Ack : WriteResult::Rejected;
    return bus.cleanWriteSilence(id,params) ? WriteResult::Silent : WriteResult::Rejected;
}
template<class Bus>
bool readConfig(Bus& bus,unsigned ch,Config& cfg) {
    const uint8_t id=ver002::jointId(ch), params[]={kResponseStart,kResponseLength};
    FtPacket reply{};
    if (!bus.transact(id,kFtRead,params,sizeof(params),&reply) ||
        reply.id!=id || reply.inst!=0 || reply.len!=kResponseLength) return false;
    memcpy(cfg.response,reply.data,kResponseLength);
    uint8_t error=0;
    return ver002::readServoConfig(bus,ver002::kNodes[ch],cfg.bytes,error)==ver002::ProbeStatus::Ok;
}
template<class Bus,class Log>
bool offLocked(Bus& bus,Log& log,unsigned ch,uint8_t expectedLock) {
    const uint8_t id=ver002::jointId(ch);
    const uint8_t params[]={kFtRegFeedbackBlock,kFtFeedbackBlockLen};
    FtPacket reply{};
    if (!bus.transact(id,kFtRead,params,sizeof(params),&reply) ||
        reply.id!=id || reply.inst!=0 || reply.len!=kFtFeedbackBlockLen) {
        log.failure(ch,"feedback_reply"); return false;
    }
    const uint8_t* d=reply.data;
    bool ok=true;
    if (d[0]!=0) { log.failure(ch,"torque_not_off"); ok=false; }
    if (d[kEepromLock-kFtRegFeedbackBlock]!=expectedLock) { log.failure(ch,"lock_mismatch"); ok=false; }
    if (ftU16Le(d+16)>kFtPosMax) { log.failure(ch,"position_invalid"); ok=false; }
    if (ftU16Le(d+18)!=0) { log.failure(ch,"speed_not_zero"); ok=false; }
    if (d[25]!=0) { log.failure(ch,"servo_status_error"); ok=false; }
    if (d[26]!=0) { log.failure(ch,"moving"); ok=false; }
    if (!ok) log.feedback(ch,expectedLock,d);
    return ok;
}
template<class Bus,class Log>
bool allOff(Bus& bus,Log& log,unsigned unlocked=kCount) {
    // Verify the target last for the freshest feedback before its WRITE.
    for (unsigned ch=0;ch<kCount;++ch) {
        if (ch==unlocked) continue;
        if (!offLocked(bus,log,ch,kLocked)) return false;
    }
    return unlocked==kCount || offLocked(bus,log,unlocked,kUnlocked);
}

// No automatic writes at boot, no broadcasts, no torque/goal writes.
// Only a clean missing WRITE ACK can be resolved by independent readback.
// On explicit errors or failed verification, stop and attempt relock.
// A power interruption can leave a partial set of gains; explicit VERIFY or
// RESTORE after power cycling is required. A ten-axis operation is not atomic.
template<class Bus,class Log,class Wait>
bool run(Bus& bus,Command command,Log& log,Wait wait) {
    if (command==Command::Invalid) return false;
    const bool change=command==Command::Apply || command==Command::Restore;
    const uint8_t target=(command==Command::Apply || command==Command::Verify36) ? kExperimentP : kOriginalP;
    Config before[kCount]{};
    bool valid=true;
    // Read every joint before the first EEPROM mutation. No writes if any
    // axis is absent, energized, unlocked or not the expected PID profile.
    for (unsigned ch=0;ch<kCount;++ch) {
        const bool read=readConfig(bus,ch,before[ch]);
        const bool off=offLocked(bus,log,ch,kLocked);
        if (read) log.config(ch,"before",before[ch]);
        if (!read) { log.failure(ch,"config_read"); valid=false; }
        if (!off) { log.failure(ch,"preflight_off_lock"); valid=false; }
        if (read && !before[ch].compatible()) { log.failure(ch,"unexpected_profile"); valid=false; }
        if (!change && read && before[ch].p()!=target) {
            log.failure(ch,"verify_target"); valid=false;
        }
    }
    if (!valid || !change) return valid;
    for (unsigned ch=0;ch<kCount;++ch) {
        if (before[ch].p()==target) continue; // no EEPROM wear on unchanged axes
        Config current{};
        if (!readConfig(bus,ch,current) || !matches(before[ch],current,before[ch].p())) {
            log.failure(ch,"changed_before_write"); return false;
        }
        if (!allOff(bus,log)) return false;
        // Each write is sent exactly once, even if its ACK is missing.
        // Wait for settling before issuing a fresh READ (or relocking).
        const auto unlock=checkedWrite(bus,ch,kEepromLock,kUnlocked);
        log.write(ch,"unlock",unlock);
        wait(kSettleMs);
        bool ready=false, gainOk=false;
        if (candidate(unlock)) {
            ready=allOff(bus,log,ch);
            if (!ready) log.failure(ch,"unlock_readback");
        } else log.failure(ch,"unlock_reply");
        if (ready) {
            const auto gain=checkedWrite(bus,ch,kPositionP,target);
            log.write(ch,"gain",gain);
            wait(kSettleMs);
            gainOk=candidate(gain);
            if (!gainOk) log.failure(ch,"gain_reply");
        }
        // Relock even if the unlock/gain reply or safety read failed.
        const auto lock=checkedWrite(bus,ch,kEepromLock,kLocked);
        log.write(ch,"relock",lock);
        wait(kSettleMs);
        Config after{};
        const bool read=readConfig(bus,ch,after);
        const bool lockedAndOff=offLocked(bus,log,ch,kLocked);
        if (read) log.config(ch,"after",after);
        if (!candidate(lock)) log.failure(ch,"relock_reply");
        if (!read) log.failure(ch,"post_write_config_read");
        if (!lockedAndOff) log.failure(ch,"relock_feedback");
        const bool same=read && matches(before[ch],after,target);
        if (read && !same) log.failure(ch,"config_mismatch");
        if (!ready || !gainOk || !candidate(lock) || !same || !lockedAndOff) return false;
        // All writes are proven by fresh, independent reads; no ACK alone
        // can authorize another axis. Silence is logged, not silently ignored.
        log.confirmed(ch);
    }
    // Verify response settings and ALL 31 config bytes of every axis after the last write.
    bool ok=true;
    for (unsigned ch=0;ch<kCount;++ch) {
        Config actual{};
        const bool read=readConfig(bus,ch,actual);
        const bool off=offLocked(bus,log,ch,kLocked);
        if (read) log.config(ch,"verified",actual);
        if (!read || !off || !matches(before[ch],actual,target)) {
            log.failure(ch,"final_verify"); ok=false;
        }
    }
    return ok;
}
} // namespace pid_maintenance
