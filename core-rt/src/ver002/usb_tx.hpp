#pragma once
#include "v20_transport.hpp"
#include "usb_progress.hpp"

namespace transport20 {
constexpr uint8_t kUsbTx = 0x27;
constexpr size_t kRingBytes = 2048;
// Room for one sweep, one optional report and a control reply, not two sweeps.
constexpr size_t kQueueBudget = 640;
constexpr size_t kLegacyBatchBytes = sizeof(Snapshot)+sizeof(Timing)+sizeof(FeedbackFault)+3*kUsbFrameOverhead;
constexpr size_t kBatchBytes = kLegacyBatchBytes+sizeof(Schedule)+kUsbFrameOverhead;
static_assert(kLegacyBatchBytes+sizeof(ArmReport)+kUsbFrameOverhead+64<=kQueueBudget,
              "snapshot and diagnostics must fit together");
constexpr size_t kEvidenceBatchBytes=kBatchBytes+sizeof(FaultEvidence)+kUsbFrameOverhead;
static_assert(kEvidenceBatchBytes<=kQueueBudget-32, "fault evidence must leave control reservation");
static_assert(kBatchBytes<=kQueueBudget-32, "schedule evidence must leave control reservation");

#pragma pack(push,1)
struct TxCounts {
    uint32_t attempts, refused, incomplete;
};
struct TxReport {
    uint8_t version;
    uint32_t boot, seq, drops, acceptedBytes, shortWrites;
    uint16_t capacity, minFree;
    TxCounts frames[7]; // control, snapshot, timing, feedback, arm, imu, usb_tx
};
#pragma pack(pop)
static_assert(sizeof(TxReport)==109, "v20 USB TX counters");

// One producer (usbTask), no software FIFO. Frame boundaries and CRCs are
// unchanged. Give HWCDC a complete sweep in one call, without another FIFO
// kick between the snapshot and its diagnostics.
class UsbTx {
    uint8_t buffer[kEvidenceBatchBytes];
    TxReport stats{};
    TxCounts progressCounts{}, scheduleCounts{}, evidenceCounts{}, configCounts{}, trackingCounts{};
    bool evidenceAccepted_=false; // independent of the existing 0x27 counters
    struct Part { uint8_t slot; size_t end; };
    static uint8_t slot(uint8_t type) {
        switch (type) {
            case old::kSnapshot: return 1;
            case kTiming: return 2;
            case kFeedbackFault: return 3;
            case kArmTiming: return 4;
            case 0x24: return 5;
            case kUsbTx: return 6;
            case kUsbProgress: return 7;
            case kSchedule: return 8;
            case kFaultEvidence: return 9;
            case kServoConfig: return 10;
            case kTracking: return 11;
            default: return 0; // HELLO and ACK
        }
    }
    template<class Port>
    bool submit(Port& port, const Part* parts, unsigned count) {
        const int available=port.availableForWrite();
        const size_t free=available>0 ? size_t(available) : 0;
        if (free<stats.minFree) stats.minFree=uint16_t(free);
        const size_t used=stats.capacity>free ? stats.capacity-free : 0;
        const size_t n=parts[count-1].end;
        // Do not build a long backlog even if the physical ring is larger.
        // Optional frames yield to a pending sweep. Reserve 32 B for replies.
        const size_t limit=parts[0].slot>=4 ? n+32 :
                           (parts[0].slot==1 ? kQueueBudget-32 : kQueueBudget);
        const bool refuse=free<n || used+n>limit;
        const size_t written=refuse ? 0 : port.write(buffer,n);
        stats.acceptedBytes+=written;
        if (!refuse && written<n) ++stats.shortWrites;
        for (unsigned i=0;i<count;++i) {
            auto& c=parts[i].slot==11 ? trackingCounts : parts[i].slot==10 ? configCounts : parts[i].slot==9 ? evidenceCounts : parts[i].slot==8 ? scheduleCounts :
                      parts[i].slot==7 ? progressCounts : stats.frames[parts[i].slot];
            ++c.attempts;
            if (refuse) ++c.refused;
            else if (written<parts[i].end) ++c.incomplete;
        }
        if (parts[count-1].slot==9) evidenceAccepted_=written>=n;
        // Never retry a prefix or send the suffix alone. Count tx_drops
        // against the snapshot itself, not an incomplete trailing diagnostic.
        return written>=parts[0].end;
    }
public:
    void begin(uint16_t capacity) {
        stats={};
        progressCounts={};
        scheduleCounts={};
        evidenceCounts={}; configCounts={}; trackingCounts={};
        evidenceAccepted_=false;
        stats.version=kVersion;
        stats.capacity=stats.minFree=capacity;
    }
    const TxReport& counters() const { return stats; }
    // Local write acceptance only, not proof the host decoded the frame.
    bool evidenceAccepted() const { return evidenceAccepted_; }
    template<class Port>
    bool single(Port& port,uint8_t type,const void* payload,uint16_t len) {
        const Part part{slot(type),usbBuildFrame(buffer,sizeof(buffer),type,payload,len)};
        return part.end && submit(port,&part,1);
    }
    // Extra PID telemetry is strictly opportunistic. Do not consume any
    // existing queue reservation or retry a partially accepted frame.
    template<class Port>
    bool optional(Port& port,uint8_t type,const void* payload,uint16_t len) {
        if (!stats.capacity || port.availableForWrite()<stats.capacity) return false;
        return single(port,type,payload,len);
    }
    template<class Port>
    bool sweep(Port& port,const Snapshot& s,const Timing& t,const FeedbackFault* fault, const Schedule* schedule=nullptr, const FaultEvidence* evidence=nullptr) {
        Part parts[5];
        evidenceAccepted_=false;
        size_t n=usbBuildFrame(buffer,sizeof(buffer),old::kSnapshot,&s,sizeof(s));
        parts[0]={1,n};
        n+=usbBuildFrame(buffer+n,sizeof(buffer)-n,kTiming,&t,sizeof(t));
        parts[1]={2,n};
        unsigned count=2;
        if (fault) {
            n+=usbBuildFrame(buffer+n,sizeof(buffer)-n,kFeedbackFault,fault,sizeof(*fault));
            parts[count++]={3,n};
        }
        // Optional evidence must never turn an otherwise admissible primary
        // sweep into a refused write. Keep the existing ring/ACK budget.
        const int available=port.availableForWrite();
        const size_t free=available>0 ? size_t(available) : 0;
        const size_t used=stats.capacity>free ? stats.capacity-free : 0;
        const size_t withSchedule=n+sizeof(Schedule)+kUsbFrameOverhead;
        if (schedule && free>=withSchedule && used+withSchedule<=kQueueBudget-32) {
            n+=usbBuildFrame(buffer+n,sizeof(buffer)-n,kSchedule,schedule,sizeof(*schedule));
            parts[count++]={8,n};
        }
        // New evidence has lower priority than every existing sweep component.
        const size_t withEvidence=n+sizeof(FaultEvidence)+kUsbFrameOverhead;
        if (evidence && free>=withEvidence && used+withEvidence<=kQueueBudget-32) {
            n+=usbBuildFrame(buffer+n,sizeof(buffer)-n,kFaultEvidence,evidence,sizeof(*evidence));
            parts[count++]={9,n};
        }
        return submit(port,parts,count);
    }
    template<class Port>
    bool report(Port& port,uint32_t boot,uint32_t seq,uint32_t drops) {
        stats.boot=boot;
        stats.seq=seq;
        stats.drops=drops;
        return single(port,kUsbTx,&stats,sizeof(stats));
    }
};
} // namespace transport20
