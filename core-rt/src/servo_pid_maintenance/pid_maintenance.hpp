#pragma once

#include "ver002/probe.hpp"

namespace pid_maintenance {
constexpr uint8_t kOriginalP=32, kExperimentP=36;
constexpr uint8_t kPositionP=21, kPositionD=22, kPositionI=23, kMode=33;
constexpr uint8_t kEepromLock=55;
constexpr uint8_t kLocked=1, kUnlocked=0;
constexpr unsigned kCount=ver002::kJointCount;
static_assert(kCount==10,"fixed ten-axis experiment");

struct Config {
    uint8_t bytes[ver002::kConfigLength]{};
    uint8_t p() const { return bytes[kPositionP-ver002::kConfigStart]; }
    uint8_t d() const { return bytes[kPositionD-ver002::kConfigStart]; }
    uint8_t i() const { return bytes[kPositionI-ver002::kConfigStart]; }
    bool compatible() const {
        return (p()==kOriginalP || p()==kExperimentP) && d()==32 && i()==0 &&
            bytes[kMode-ver002::kConfigStart]==0;
    }
};
inline bool matches(const Config& before,const Config& after,uint8_t p) {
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

// The maintenance program has no drive/USB v20 command parser. Only these
// two register addresses and two gain values can ever be transmitted as WRITE.
template<class Bus>
bool checkedWrite(Bus& bus,unsigned ch,uint8_t reg,uint8_t value) {
    if (ch>=kCount ||
        !((reg==kEepromLock && (value==kLocked || value==kUnlocked)) ||
          (reg==kPositionP && (value==kOriginalP || value==kExperimentP)))) return false;
    const uint8_t id=ver002::jointId(ch), params[]={reg,value};
    FtPacket reply{};
    return bus.transact(id,kFtWrite,params,sizeof(params),&reply) &&
        reply.id==id && reply.inst==0 && reply.len==0;
}
template<class Bus>
bool readConfig(Bus& bus,unsigned ch,Config& cfg) {
    uint8_t error=0;
    return ver002::readServoConfig(bus,ver002::kNodes[ch],cfg.bytes,error)==ver002::ProbeStatus::Ok;
}
template<class Bus>
bool offLocked(Bus& bus,unsigned ch,uint8_t expectedLock) {
    const uint8_t id=ver002::jointId(ch);
    const uint8_t params[]={kFtRegFeedbackBlock,kFtFeedbackBlockLen};
    FtPacket reply{};
    if (!bus.transact(id,kFtRead,params,sizeof(params),&reply) ||
        reply.id!=id || reply.inst!=0 || reply.len!=kFtFeedbackBlockLen) return false;
    const uint8_t* d=reply.data;
    // Torque OFF, stationary, no device status errors, and lock readback.
    return d[0]==0 && d[kEepromLock-kFtRegFeedbackBlock]==expectedLock &&
        ftU16Le(d+16)<=kFtPosMax && ftU16Le(d+18)==0 && d[25]==0 && d[26]==0;
}
template<class Bus,class Log>
bool allOff(Bus& bus,Log& log,unsigned unlocked=kCount) {
    // Verify the target last for the freshest feedback before its WRITE.
    for (unsigned ch=0;ch<kCount;++ch) {
        if (ch==unlocked) continue;
        if (!offLocked(bus,ch,kLocked)) { log.failure(ch,"off_or_lock"); return false; }
    }
    if (unlocked<kCount && !offLocked(bus,unlocked,kUnlocked)) {
        log.failure(unlocked,"off_or_unlock"); return false;
    }
    return true;
}

// No automatic writes at boot, no broadcasts, no torque/goal writes.
// On ambiguous ACK or readback, stop further gain writes and attempt relock.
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
        const bool off=offLocked(bus,ch,kLocked);
        if (read) log.config(ch,"before",before[ch]);
        if (!read || !off || !before[ch].compatible()) {
            log.failure(ch,"preflight"); valid=false;
        }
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
        // A lost ACK might still have unlocked the servo. Relock even then.
        const bool unlocked=checkedWrite(bus,ch,kEepromLock,kUnlocked);
        bool gainAck=false;
        if (unlocked && allOff(bus,log,ch)) {
            gainAck=checkedWrite(bus,ch,kPositionP,target);
            wait(50); // conservative post-write settling; outside control runtime
        }
        const bool lockAck=checkedWrite(bus,ch,kEepromLock,kLocked);
        wait(50);
        Config after{};
        const bool read=readConfig(bus,ch,after);
        const bool lockedAndOff=offLocked(bus,ch,kLocked);
        if (read) log.config(ch,"after",after);
        if (!unlocked || !gainAck || !lockAck || !read || !lockedAndOff ||
            !matches(before[ch],after,target)) {
            log.failure(ch,"write_or_relock_or_readback"); return false;
        }
    }
    // Verify ALL 31 config bytes of every axis after the last write.
    bool ok=true;
    for (unsigned ch=0;ch<kCount;++ch) {
        Config actual{};
        const bool read=readConfig(bus,ch,actual);
        const bool off=offLocked(bus,ch,kLocked);
        if (read) log.config(ch,"verified",actual);
        if (!read || !off || !matches(before[ch],actual,target)) {
            log.failure(ch,"final_verify"); ok=false;
        }
    }
    return ok;
}
} // namespace pid_maintenance
