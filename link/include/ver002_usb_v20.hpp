#pragma once
#include "ver002_usb.hpp"
#include "ver002_joints.hpp"

// CoreS3 ten-axis wire contract.
namespace ver002_v20 {
using namespace ver002;
namespace legacy = ver002_usb;
constexpr uint8_t kVersion = 20;
constexpr uint8_t kControl = 0xA6, kTargets = 0xA7;
constexpr uint8_t kJointControl = 16, kUnifiedControl = 32; // all ten axes selectable at runtime
constexpr uint8_t kSplitLimits = 64, kLimitMargins = 128, kProtectiveHold = 1;
constexpr uint8_t kCapabilities = legacy::kFullFeedback | legacy::kFootFeedback; // read only
constexpr uint8_t kBatchOp = 8;
#pragma pack(push,1)
struct Header {
    uint8_t version;
    uint32_t request_id, boot_id, session;
    uint8_t op;
    JointMask mask;
};
struct ControlRequest { Header header; uint16_t target; };
struct TargetsRequest { Header header; uint16_t targets[kJointCount]; };
struct ControlState {
    uint32_t request_id;
    uint8_t mode;
    JointMask mask, unconfirmed;
    uint8_t fault, fault_ch;
    uint16_t targets[kJointCount];
};
struct Snapshot {
    uint8_t version;
    uint32_t boot_id, seq, uptime_ms, period_us, scan_us, tx_drops;
    legacy::NodeSample nodes[kNodeCount];
    ControlState drive;
    legacy::FootSample feet[kFootCount];
};
#pragma pack(pop)
static_assert(sizeof(ControlRequest)==18 && sizeof(TargetsRequest)==36, "v20 request");
static_assert(sizeof(ControlState)==31 && sizeof(Snapshot)==306, "v20 feedback");
static_assert(sizeof(Snapshot)<=kUsbMaxPayload, "v20 USB cap");

// Internal normalized mailbox entry, never transmitted as a struct.
struct Command : Header {
    uint16_t target;
    uint16_t targets[kJointCount];
};

inline bool valid(const Command& c) {
    if (c.version != kVersion) return false;
    if (c.op == uint8_t(legacy::Op::Target)) {
        if (!singleJoint(c.mask)) return false;
        for (unsigned i=0;i<kJointCount;++i)
            if (c.mask & (1u<<i)) return inRange(i,c.target);
        return false;
    }
    if (c.target) return false;
    if (c.op == kBatchOp) {
        if (!validMask(c.mask)) return false;
        for (unsigned i=0;i<kJointCount;++i)
            if ((c.mask & (1u<<i)) ? !inRange(i,c.targets[i]) : c.targets[i]!=legacy::kNoPosition)
                return false;
        return true;
    }
    if (c.op == uint8_t(legacy::Op::Arm)) return validMask(c.mask);
    return c.mask==0 && ((c.op>=uint8_t(legacy::Op::Zero) && c.op<=uint8_t(legacy::Op::Lease)) ||
        c.op==uint8_t(legacy::Op::Hold) || c.op==uint8_t(legacy::Op::Resume));
}

// Accept exactly one complete envelope. Leave output unchanged on error.
inline bool decode(const uint8_t* data, size_t n, Command& out) {
    if (!data || n<kUsbFrameOverhead || data[0]!=kUsbMagic0 || data[1]!=kUsbMagic1)
        return false;
    const bool batch=data[2]==kTargets;
    if (!batch && data[2]!=kControl) return false;
    const size_t len=batch ? sizeof(TargetsRequest) : sizeof(ControlRequest);
    if (n!=kUsbFrameOverhead+len || data[3]!=len || data[4] ||
        usbCrc16(data+2,len+3)!=(data[len+5] | (data[len+6]<<8))) return false;
    Command c{};
    memcpy(static_cast<Header*>(&c),data+5,sizeof(Header));
    if (batch!=(c.op==kBatchOp)) return false;
    const auto* payload=data+5+sizeof(Header);
    if (batch) memcpy(c.targets,payload,sizeof(c.targets));
    else memcpy(&c.target,payload,sizeof(c.target));
    if (!valid(c)) return false;
    out=c;
    return true;
}
}
