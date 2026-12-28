#pragma once

#include "ver002_bus.hpp"
#include "ft_scs.hpp"

namespace ver002 {
static_assert(kBaud == kFtBaud, "bus baud must agree");
static_assert(kMaxPositionCount == kFtPosMax, "servo position range must agree");

enum class ProbeStatus : uint8_t { Ok, Timeout, DeviceError, InvalidReply };

struct ProbeResult {
    ProbeStatus status;
    uint8_t error;
    uint16_t rawPosition;  // meaningful only for a successful servo READ
};

// No writes, broadcasts or legacy IDs. Transport must be the only bus master.
// Preserve the raw count; actual servo installation direction is not measured yet.
template <typename Bus>
ProbeResult probe(Bus& bus, const Node& node) {
    const Node* expected = findNode(node.id);
    if (!expected || expected->kind != node.kind || expected->channel != node.channel) {
        return {ProbeStatus::InvalidReply, 0, 0};
    }
    const bool servo = node.kind == Kind::Servo;
    const uint8_t params[] = {
        servo ? kFtRegPresent : kFootIdentityReg,
        servo ? uint8_t(2) : kFootIdentityLen,
    };
    FtPacket reply{};
    if (!bus.transact(node.id, kFtRead, params, sizeof(params), &reply)) {
        return {ProbeStatus::Timeout, 0, 0};
    }
    if (reply.id != node.id) return {ProbeStatus::InvalidReply, 0, 0};
    if (reply.inst != 0) return {ProbeStatus::DeviceError, reply.inst, 0};
    if (!servo) {
        return {validFootIdentity(node.id, reply.data, reply.len) ?
                ProbeStatus::Ok : ProbeStatus::InvalidReply, 0, 0};
    }
    if (reply.len != 2) return {ProbeStatus::InvalidReply, 0, 0};
    const uint16_t raw = ftU16Le(reply.data);
    if (raw > kMaxPositionCount) return {ProbeStatus::InvalidReply, 0, 0};
    return {ProbeStatus::Ok, 0, raw};
}

inline const char* statusName(ProbeStatus s) {
    switch (s) {
        case ProbeStatus::Ok: return "ok";
        case ProbeStatus::Timeout: return "timeout";
        case ProbeStatus::DeviceError: return "device_error";
        case ProbeStatus::InvalidReply: return "invalid_reply";
    }
    return "invalid_reply";
}
}  // namespace ver002
