#pragma once
#include <stdint.h>
#include <stddef.h>

namespace transport20 {
// Transport service intervals only; independent of lease/freshness thresholds.
constexpr uint32_t kTxStallMs = 10;
constexpr uint32_t kTxKickIntervalMs = 10;
constexpr uint8_t kUsbProgress = 0x28;
#pragma pack(push,1)
struct TxProgressReport {
    uint8_t version;
    uint32_t boot, kicks, stalls, maxStallMs;
    uint16_t pendingBytes;
    uint8_t initCore, loopCore;
};
#pragma pack(pop)
static_assert(sizeof(TxProgressReport)==21, "USB progress report wire layout");

// Track actual ring progress, not the number of write() calls. New writes
// can refill the ring while it is draining; accepted-used accounts for that.
// Never wait for, remove or replay data. The caller owns the only TX task.
class TxProgress {
    TxProgressReport stats{};
    bool tracking=false, stalled=false;
    uint32_t drained=0, since=0, lastKick=0;
public:
    void begin(uint8_t version,uint32_t boot,uint8_t initCore,uint8_t loopCore) {
        *this=TxProgress{};
        stats.version=version; stats.boot=boot;
        stats.initCore=initCore; stats.loopCore=loopCore;
    }
    const TxProgressReport& counters() const { return stats; }
    void idle() { tracking=false; stalled=false; stats.pendingBytes=0; }
    template<class Kick>
    void service(uint32_t now,uint16_t capacity,int free,uint32_t accepted,bool active,Kick kick) {
        // A zero free reading can also be a driver lock timeout. Do not
        // poke the peripheral on an invalid/ambiguous capacity observation.
        if (!active || !capacity || free<=0 || free>capacity || free==capacity) {
            idle(); return;
        }
        const auto used=uint16_t(capacity-free);
        stats.pendingBytes=used;
        const uint32_t progress=accepted-used;
        if (!tracking || progress!=drained) {
            tracking=true; stalled=false; drained=progress;
            since=lastKick=now;
            return;
        }
        const uint32_t age=now-since;
        if (age>stats.maxStallMs) stats.maxStallMs=age;
        if (age<kTxStallMs) return;
        if (!stalled) { stalled=true; ++stats.stalls; }
        if (uint32_t(now-lastKick)<kTxKickIntervalMs) return;
        lastKick=now;
        if (kick()) ++stats.kicks;
    }
};
} // namespace transport20
