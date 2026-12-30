#pragma once
#include "ver002_bus.hpp"
#include "ver002_limits.hpp"

namespace ver002 {
using JointMask = uint16_t;
constexpr JointMask kRightMask = 0x01f;
constexpr JointMask kLeftMask = 0x3e0;
constexpr JointMask kAllMask = kRightMask | kLeftMask;
static_assert(kAllMask == (1u << kJointCount) - 1, "joint mask layout");

constexpr bool validMask(JointMask mask) { return mask && !(mask & ~kAllMask); }
constexpr bool singleJoint(JointMask mask) { return validMask(mask) && !(mask & (mask-1)); }

static_assert(sizeof(kCommandRanges)/sizeof(Range)*2 == kJointCount, "two legs");
constexpr bool contains(Range r, uint16_t raw) {
    return raw >= r.low && raw <= r.high;
}
constexpr bool inRange(unsigned ch, uint16_t raw) {
    return ch < kJointCount && contains(kCommandRanges[ch%5], raw);
}
constexpr bool canHold(unsigned ch, uint16_t raw) {
    return ch < kJointCount && contains(kHoldRanges[ch%5], raw);
}
constexpr bool validFeedback(unsigned ch, uint16_t raw) {
    return ch < kJointCount && contains(kFeedbackRanges[ch%5], raw);
}
// Outside the command window only the original hold and monotonically
// inward ramp samples are legal. External TARGET(S) never use this test.
inline bool validStep(unsigned ch, uint16_t previous, uint16_t next) {
    if (inRange(ch,next)) return true;
    if (!canHold(ch,previous) || !canHold(ch,next)) return false;
    const auto r = kCommandRanges[ch%5];
    return (next < r.low && previous <= next) || (next > r.high && previous >= next);
}
}
