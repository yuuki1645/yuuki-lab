#pragma once
#include "right_test.hpp"
#include "ver002_usb_v20.hpp"

namespace joint_control {
namespace wire = ver002_v20;
struct Profile {
    using Request = wire::Command;
    using State = wire::ControlState;
    using Mask = ver002::JointMask;
    static constexpr bool protective = true;
    static constexpr unsigned count = ver002::kJointCount;
    static constexpr uint16_t torqueLimit = 400; // 40% register setting, not safety-rated
    static constexpr uint16_t pauseLimit = 68; // 5.9765625 degrees; first exceeded at 69 counts
    static_assert(pauseLimit < right_test::kFollow, "hard following stop remains independent");
    // Provisional host-test ceiling, not hardware qualification.
    static constexpr uint32_t deadlineMs = 125;
    static bool validRequest(const Request& r) { return wire::valid(r); }
    static bool allowed(Mask m) { return ver002::validMask(m); }
    static bool batch(const Request& r) { return r.op==wire::kBatchOp; }
    static void apply(const Request& r, State& state) {
        for (unsigned ch=0;ch<count;++ch)
            if (r.mask & (1u<<ch)) state.targets[ch]=r.targets[ch];
    }
};

using Inbox = right_test::Mailbox<Profile>;
template<class Bus,class Guard,class Clock>
using Controller = right_test::Controller<Bus,Guard,Clock,Profile>;
}
