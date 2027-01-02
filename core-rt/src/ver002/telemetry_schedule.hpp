#pragma once
#include "foot_sample.hpp"

namespace ver002 {
// Scheduling reservation only (NOT a safety threshold). One bounded FT-SCS
// READ plus the next safety READ, with a small scheduler allowance. UART/I/O
// jitter may exceed the estimate: Controller::service()/step() still enforce
// the original 125 ms deadline and stop/readback path.
constexpr uint32_t kBackgroundReadBudgetMs = kFtReplyTimeoutMs + 3;
constexpr uint32_t kBackgroundReserveMs = 2*kBackgroundReadBudgetMs + 2;
struct FootPoll {
    ProbeResult result{ProbeStatus::InvalidReply};
    ver002_usb::FootSample sample{};
    bool finished=false;
    uint32_t at=0;
};
struct FootWindow {
    FootPoll feet[2];
    uint8_t reads=0;
};

// Single bus owner. Each voltage READ has an identity READ from this window.
// A deferred operation emits NotPolled, never the preceding window's load.
// Alternate first foot so a busy round does not always penalize ID29.
template<class Bus, class Permit, class Service, class Clock>
FootWindow pollFootWindow(Bus& bus, unsigned first, Permit permit, Service service, Clock clock) {
    FootWindow out{};
    for (unsigned i=0;i<2;++i) {
        const unsigned ch=(first+i)%2;
        const auto& node=kNodes[kJointCount+ch];
        auto& foot=out.feet[ch];
        service();
        if (!permit()) break;
        foot.result=probe(bus,node);
        ++out.reads;
        foot.at=clock();
        service();
        if (foot.result.status!=ProbeStatus::Ok) {
            foot.finished=true;
            continue;
        }
        if (!permit()) break;
        foot.result=probeFootVoltage(bus,node,foot.sample);
        ++out.reads;
        foot.at=clock();
        foot.finished=true;
        service();
    }
    return out;
}
} // namespace ver002
