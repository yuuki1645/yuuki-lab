#pragma once

#include <stdint.h>
#include <stddef.h>

// Ver_002: one FT-SCS bus, CoreS3 is the only master.
// The logical joint order is the same as Hub/URDF (right five, left five).
namespace ver002 {
enum class Kind : uint8_t { Servo, Foot };
struct Node {
    uint8_t id;
    Kind kind;
    uint8_t channel;  // joint 0..9 or foot 0..1; never a bus address
    const char* name;
};

constexpr size_t kJointCount = 10;
constexpr size_t kFootCount = 2;
constexpr size_t kNodeCount = kJointCount + kFootCount;
constexpr uint8_t kInvalidId = 0;
constexpr Node kNodes[kNodeCount] = {
    {11, Kind::Servo, 0, "right_hip_roll"},
    {12, Kind::Servo, 1, "right_hip_pitch"},
    {13, Kind::Servo, 2, "right_knee_pitch"},
    {14, Kind::Servo, 3, "right_ankle_pitch"},
    {15, Kind::Servo, 4, "right_ankle_roll"},
    {21, Kind::Servo, 5, "left_hip_roll"},
    {22, Kind::Servo, 6, "left_hip_pitch"},
    {23, Kind::Servo, 7, "left_knee_pitch"},
    {24, Kind::Servo, 8, "left_ankle_pitch"},
    {25, Kind::Servo, 9, "left_ankle_roll"},
    {19, Kind::Foot, 0, "right_foot"},
    {29, Kind::Foot, 1, "left_foot"},
};

constexpr uint8_t jointId(size_t ch) {
    return ch < kJointCount ? kNodes[ch].id : kInvalidId;
}

constexpr uint8_t footId(size_t side) {
    return side < kFootCount ? kNodes[kJointCount + side].id : kInvalidId;
}

inline const Node* findNode(uint8_t id) {
    for (const auto& node : kNodes) {
        if (node.id == id) return &node;
    }
    return nullptr;  // including old IDs, factory ID, reserved IDs and broadcast
}

// Currently adopted baud rate from the FT-SCS bench test.
constexpr uint32_t kBaud = 115200;
constexpr uint16_t kNominalZeroCount = 2048;
constexpr uint16_t kMaxPositionCount = 4095;

// ID-only foot firmware. This is not a pressure-sample protocol.
// READ at 0x00 returns "YF", version, assigned ID. No fake sensor values.
constexpr uint8_t kFootIdentityReg = 0;
constexpr uint8_t kFootIdentityLen = 4;
constexpr uint8_t kFootIdentityVersion = 1;
inline void footIdentity(uint8_t id, uint8_t (&out)[kFootIdentityLen]) {
    out[0] = 'Y';
    out[1] = 'F';
    out[2] = kFootIdentityVersion;
    out[3] = id;
}
inline bool validFootIdentity(uint8_t id, const uint8_t* data, size_t len) {
    return len == kFootIdentityLen && data[0] == 'Y' && data[1] == 'F' &&
           data[2] == kFootIdentityVersion && data[3] == id;
}
}  // namespace ver002
