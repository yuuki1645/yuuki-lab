#pragma once
#include "joint_control.hpp"

// No runtime unlock. The dedicated commissioning build must explicitly
// supply the set of physically checked axes. Both standard profiles stay unchanged.
namespace transport20 {
namespace v = ver002_v20;
namespace old = ver002_usb;
#if defined(VER002_SIMULATED_BUS) && !defined(ARDUINO)
constexpr uint16_t verified = ver002::kAllMask;
#elif defined(VER002_VERIFIED_JOINT_MASK)
static_assert(VER002_VERIFIED_JOINT_MASK > 0 &&
              VER002_VERIFIED_JOINT_MASK <= ver002::kAllMask, "invalid commissioning mask");
constexpr uint16_t verified = VER002_VERIFIED_JOINT_MASK;
#else
constexpr uint16_t verified = 0;
#endif
using Snapshot = v::Snapshot;
using ControlRequest = v::Command;
constexpr uint8_t kVersion = v::kVersion;
constexpr uint8_t kTiming = 0x23;
#pragma pack(push,1)
struct Timing {
    uint8_t version;
    uint32_t boot, seq, period, peak, failures, maxTransactionUs, stopMs, verifiedMask;
    uint16_t ageMs[ver002::kJointCount];
};
#pragma pack(pop)
static_assert(sizeof(Timing)==53, "v20 timing layout");

template<class Send>
bool dispatch(uint8_t type, const old::Request& r, uint32_t boot, old::BusState state,
              Send send, uint32_t session) {
    if (r.version!=kVersion) return false;
    if (type==old::kHelloRequest) {
        constexpr uint8_t caps = v::kCapabilities | (verified ? v::kJointControl : 0);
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
