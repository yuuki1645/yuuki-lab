#pragma once

#include "ver002_bus.hpp"
#include "ft_scs.hpp"

namespace ver002 {
static_assert(kBaud == kFtBaud, "bus baud must agree");
static_assert(kMaxPositionCount == kFtPosMax, "servo position range must agree");

enum class ProbeStatus : uint8_t { Ok, Timeout, DeviceError, InvalidReply };

struct Settings {
    uint8_t acceleration;
    uint16_t speed, limit;
};

struct ProbeResult {
    Settings settings{};
    bool deadlineExceeded=false;
    ProbeStatus status;
    uint8_t error;
    uint16_t rawPosition;
    uint16_t goal;
    uint16_t internalGoal=0xffff; // raw register 67 (readback only)
    uint8_t voltage_dv;
    uint16_t current_raw;
    uint16_t speed_raw;
    uint16_t load_raw;
    uint8_t temp_c;
    uint8_t torque;
    uint8_t moving;
    uint8_t servo_status;
    ProbeResult(ProbeStatus s, uint8_t e = 0, uint16_t pos = 0)
        : status(s), error(e), rawPosition(pos), goal(0), voltage_dv(0),
          current_raw(0), speed_raw(0), load_raw(0), temp_c(0), torque(0),
          moving(0), servo_status(0) {}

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
        servo ? kFtRegFeedbackBlock : kFootIdentityReg,
        servo ? kFtFeedbackBlockLen : kFootIdentityLen,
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
    if (reply.len != kFtFeedbackBlockLen) return {ProbeStatus::InvalidReply, 0, 0};
    const uint8_t* d = reply.data;
    const uint16_t raw = ftU16Le(d + 16);
    if (raw > kMaxPositionCount) return {ProbeStatus::InvalidReply, 0, 0};
    // SM105BL SRAM 40..70: same 31-byte READ as the proven old monitor.
    ProbeResult result(ProbeStatus::Ok, 0, raw);
    result.torque = d[0];
    result.settings = {d[kFtRegAcc-kFtRegFeedbackBlock],
                       ftU16Le(d+(kFtRegSpeed-kFtRegFeedbackBlock)),
                       ftU16Le(d+(kFtRegTorqueLimit-kFtRegFeedbackBlock))};
    result.goal = ftU16Le(d + 2);
    result.internalGoal = ftU16Le(d + 27);
    result.speed_raw = ftU16Le(d + 18);
    result.load_raw = ftU16Le(d + 20);
    result.voltage_dv = d[22];
    result.temp_c = d[23];
    result.servo_status = d[25];
    result.moving = d[26];
    result.current_raw = ftU16Le(d + 29);
    return result;
}

// SM105BL register map 9..39. Read-only; called only by the idle bus owner.
constexpr uint8_t kConfigStart=9, kConfigLength=31;
template<class Bus>
ProbeStatus readServoConfig(Bus& bus,const Node& node,uint8_t (&bytes)[kConfigLength],uint8_t& error) {
    const auto* expected=findNode(node.id);
    error=0;
    if (!expected || expected->kind!=Kind::Servo || node.kind!=Kind::Servo ||
        expected->channel!=node.channel) return ProbeStatus::InvalidReply;
    const uint8_t request[]={kConfigStart,kConfigLength};
    FtPacket reply{};
    if (!bus.transact(node.id,kFtRead,request,sizeof(request),&reply)) return ProbeStatus::Timeout;
    if (reply.id!=node.id) return ProbeStatus::InvalidReply;
    if (reply.inst) { error=reply.inst; return ProbeStatus::DeviceError; }
    if (reply.len!=kConfigLength) return ProbeStatus::InvalidReply;
    memcpy(bytes,reply.data,kConfigLength);
    return ProbeStatus::Ok;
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
