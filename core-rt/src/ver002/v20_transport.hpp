#pragma once
#include "joint_control.hpp"

namespace transport20 {
namespace v = ver002_v20;
namespace old = ver002_usb;
using Snapshot = v::Snapshot;
using ControlRequest = v::Command;
constexpr uint8_t kVersion = v::kVersion;
constexpr uint8_t kTiming = 0x23;
constexpr uint8_t kFeedbackFault = 0x25;
constexpr uint8_t kArmTiming = 0x26;
constexpr uint8_t kSchedule = 0x29;
constexpr uint8_t kFaultEvidence = 0x2a;
constexpr uint8_t kServoConfig = 0x2b;
constexpr uint8_t kTracking = 0x2c;
#pragma pack(push,1)
struct ServoConfigReport {
    uint8_t version;
    uint32_t boot, session, uptime;
    uint8_t ch, status, error;
    uint8_t bytes[ver002::kConfigLength];
};
struct TrackingReport {
    uint8_t version;
    uint32_t boot, seq;
    uint16_t validMask, pausedMask;
    uint16_t goal67[ver002::kJointCount], lagAge[ver002::kJointCount];
    uint32_t faultEvent;
    uint8_t faultCh, faultValid;
    uint16_t faultGoal67;
};
static_assert(sizeof(ServoConfigReport)==47 && sizeof(TrackingReport)==61, "PID diagnostic layout");
struct ArmReport {
    uint8_t version;
    uint32_t boot, seq;
    feedback::ArmTiming metrics;
};
static_assert(sizeof(ArmReport)==124 && sizeof(ArmReport)<=sizeof(Snapshot), "arm report layout");
struct FeedbackFault {
    uint8_t version;
    uint32_t boot, seq;
    feedback::Detail detail;
    uint8_t minDv, maxDv, maxTemp;
    uint16_t maxCurrent;
};
struct FaultEvidence {
    uint8_t version;
    uint32_t boot, seq;
    feedback::FaultEvidence detail;
};
static_assert(sizeof(FaultEvidence)==86, "fault evidence layout");
struct Timing {
    uint8_t version;
    uint32_t boot, seq, period, peak, failures, maxTransactionUs, stopMs, faultDetail;
    uint16_t ageMs[ver002::kJointCount];
};
// Optional per-snapshot scheduling evidence. Feet age is the CoreS3
// response completion age, not the ATOMS3 ADC conversion timestamp.
struct Schedule {
    uint8_t version;
    uint32_t boot, seq, controlUs, footPathUs, publishUs, sweeps;
    uint16_t footAgeMs[2];
    uint8_t fast, footReads, footDeferred;
};
#pragma pack(pop)
static_assert(sizeof(Schedule)==32, "schedule diagnostic layout");
static_assert(sizeof(FeedbackFault)==46, "v20 feedback diagnostic layout");
inline FeedbackFault diagnostic(uint32_t boot,uint32_t seq,const feedback::Detail& detail) {
    // Legacy status 1 conflated both causes. Preserve frame size and the
    // communication bit, distinguish a valid but late sample from a failed READ.
    auto wire=detail;
    if (detail.bits==feedback::Communication) {
        if (detail.status==uint8_t(ver002::ProbeStatus::Ok)) wire.status=4;
        if (detail.status==uint8_t(ver002::ProbeStatus::Timeout)) wire.status=5;
    }
    return {kVersion,boot,seq,wire,feedback::kMinDv,feedback::kMaxDv,
            feedback::kMaxTemp,feedback::kMaxCurrent};
}
static_assert(sizeof(Timing)==53, "v20 timing layout");

template<class Send>
bool dispatch(uint8_t type, const old::Request& r, uint32_t boot, old::BusState state,
              Send send, uint32_t session) {
    if (r.version!=kVersion) return false;
    if (type==old::kHelloRequest) {
        constexpr uint8_t caps = v::kCapabilities | v::kJointControl | v::kUnifiedControl | v::kSplitLimits | v::kLimitMargins | v::kProtectiveHold;
        old::Hello h{kVersion,caps,uint8_t(state),ver002::kNodeCount,ver002::kJointCount,
                     boot,r.request_id,session};
        return send(old::kHello,&h,sizeof(h));
    }
    if (type!=old::kPing) return false;
    old::Ack ack{kVersion,type,0,boot,r.request_id};
    return send(old::kAck,&ack,sizeof(ack));
}

class CommandReader {
    uint8_t buf[sizeof(v::TargetsRequest)+kUsbFrameOverhead]{};
    size_t used=0;
    uint32_t last=0;
    void discard() { --used; memmove(buf,buf+1,used); }
public:
    void expire(uint32_t now) {
        if (uint32_t(now-last)>=200) used=0;
    }
    template<class Request, class Control>
    void feed(uint8_t b,uint32_t now,Request request,Control control) {
        expire(now); last=now;
        buf[used++]=b;
        while (used) {
            if (buf[0]!=kUsbMagic0 || (used>1 && buf[1]!=kUsbMagic1)) { discard(); continue; }
            if (used<5) return;
            const uint8_t type=buf[2];
            const size_t len=type==v::kControl ? sizeof(v::ControlRequest) :
                             type==v::kTargets ? sizeof(v::TargetsRequest) :
                             (type==old::kHelloRequest || type==old::kPing) ? sizeof(old::Request) : 0;
            if (!len || buf[3]!=len || buf[4]) { discard(); continue; }
            const size_t total=len+kUsbFrameOverhead;
            if (used<total) return;
            if (usbCrc16(buf+2,len+3)!=(buf[len+5] | (buf[len+6]<<8))) { discard(); continue; }
            if (len==sizeof(old::Request)) {
                old::Request r{};
                memcpy(&r,buf+5,sizeof(r));
                if (r.version==kVersion) request(type,r);
            } else {
                ControlRequest c{};
                if (v::decode(buf,total,c)) control(c);
            }
            used-=total;
            memmove(buf,buf+total,used);
        }
    }
};

class MeasuredBus : public FtBus {
public:
    uint32_t failures=0, maxUs=0;
    bool transact(uint8_t id,uint8_t op,const uint8_t* data,uint8_t n,FtPacket* reply) {
        const uint32_t start=micros();
        const bool ok=FtBus::transact(id,op,data,n,reply);
        const uint32_t elapsed=micros()-start;
        if (!ok) ++failures;
        if (elapsed>maxUs) maxUs=elapsed;
        return ok;
    }
};
}
