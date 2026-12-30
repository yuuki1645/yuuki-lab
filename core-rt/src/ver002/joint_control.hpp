#pragma once
#include "right_test.hpp"
#include "ver002_usb_v20.hpp"

// v20 profile. The standard v19 firmware still uses RightProfile.
// A default instantiation cannot arm any joint. Only host tests supply
// a nonzero verified mask until the physical axes have been checked.
namespace joint_control {
namespace wire = ver002_v20;
template<ver002::JointMask Verified=0>
struct Profile {
    using Request = wire::Command;
    using State = wire::ControlState;
    using Mask = ver002::JointMask;
    static constexpr unsigned count = ver002::kJointCount;
    // Provisional host-test ceiling, not hardware qualification.
    static constexpr uint32_t deadlineMs = 125;
    static_assert(!(Verified & ~ver002::kAllMask), "unknown verified axis");
    static bool validRequest(const Request& r) { return wire::valid(r); }
    static bool allowed(Mask m) { return ver002::validMask(m) && !(m & ~Verified); }
    static bool batch(const Request& r) { return r.op==wire::kBatchOp; }
    static void apply(const Request& r, State& state) {
        for (unsigned ch=0;ch<count;++ch)
            if (r.mask & (1u<<ch)) state.targets[ch]=r.targets[ch];
    }
};

template<ver002::JointMask Verified=0>
using Inbox = right_test::Mailbox<Profile<Verified>>;
template<class Bus,class Guard,class Clock,ver002::JointMask Verified=0>
using Controller = right_test::Controller<Bus,Guard,Clock,Profile<Verified>>;
}
