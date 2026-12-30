#pragma once
#include "ver002_bus.hpp"

namespace ver002 {
using JointMask = uint16_t;
constexpr JointMask kRightMask = 0x01f;
constexpr JointMask kLeftMask = 0x3e0;
constexpr JointMask kAllMask = kRightMask | kLeftMask;
static_assert(kAllMask == (1u << kJointCount) - 1, "joint mask layout");

constexpr bool validMask(JointMask mask) { return mask && !(mask & ~kAllMask); }
constexpr bool singleJoint(JointMask mask) { return validMask(mask) && !(mask & (mask-1)); }

// PR1_centered/BipedAssembly2_description: both legs have the same
// signed joint limits. Round inwards at 4096 counts/turn about 2048.
// Design limits do not grant hardware permission or change servo direction.
struct Range { uint16_t low, high; };
constexpr Range kLegRanges[] = {
    {1821,2560}, {797,2389}, {2048,3527}, {1821,3072}, {1707,2275}
};
static_assert(sizeof(kLegRanges)/sizeof(Range)*2 == kJointCount, "two legs");
constexpr bool inRange(unsigned ch, uint16_t raw) {
    return ch < kJointCount && raw >= kLegRanges[ch%5].low && raw <= kLegRanges[ch%5].high;
}
}
