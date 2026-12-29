#pragma once
#include "ver002_foot_identity.hpp"

namespace ver002 {
// READ 0x10/8: four little-endian uint16 voltages in mV, in A0..A3 order.
// TL, TR, BR, BL as seen from above with toes forward (either foot).
constexpr uint8_t kFootVoltageReg = 0x10;
constexpr uint8_t kFootVoltageLen = 8;
constexpr uint8_t kFootUnavailable = 0x40;  // foot-specific FT-SCS error
constexpr uint16_t kFootMaxMv = 5500;  // ADS1115 recommended maximum VDD
constexpr uint32_t kFootFreshMs = 250;

struct FootVoltage {
    uint16_t mv[4]{};
    uint32_t at = 0;
    bool valid = false;
    bool fresh(uint32_t now) const {
        return valid && uint32_t(now - at) < kFootFreshMs;
    }
};

inline bool validFootVoltage(const FootVoltage& sample) {
    for (auto mv : sample.mv) if (mv > kFootMaxMv) return false;
    return true;
}

// Only the assigned foot ID and the exact documented READ are supported.
template <typename Bus>
bool handleFootVoltage(Bus& bus, uint8_t id, const FtPacket& packet,
                       const FootVoltage& sample, uint32_t now) {
    if (handleFootIdentity(bus, id, packet)) return true;
    const Node* node = findNode(id);
    if (!node || node->kind != Kind::Foot || packet.id != id ||
        packet.inst != kFtRead || packet.len != 2 ||
        packet.data[0] != kFootVoltageReg || packet.data[1] != kFootVoltageLen) return false;
    if (!sample.fresh(now) || !validFootVoltage(sample)) {
        bus.sendStatus(id, kFootUnavailable, nullptr, 0);
        return true;
    }
    uint8_t data[kFootVoltageLen];
    for (unsigned i = 0; i < 4; ++i) {
        data[2*i] = uint8_t(sample.mv[i]);
        data[2*i+1] = uint8_t(sample.mv[i] >> 8);
    }
    bus.sendStatus(id, 0, data, sizeof(data));
    return true;
}

enum class FootReadStatus { Ok, Timeout, InvalidReply, Unavailable, DeviceError };
template <typename Bus>
FootReadStatus readFootVoltage(Bus& bus, uint8_t id, FootVoltage& sample, uint8_t* deviceError = nullptr) {
    if (deviceError) *deviceError = 0;
    sample = FootVoltage{};  // never carry a previous good sample into an error
    const Node* node = findNode(id);
    if (!node || node->kind != Kind::Foot) return FootReadStatus::InvalidReply;
    const uint8_t params[] = {kFootVoltageReg, kFootVoltageLen};
    FtPacket reply{};
    if (!bus.transact(id, kFtRead, params, sizeof(params), &reply)) return FootReadStatus::Timeout;
    if (reply.id != id) return FootReadStatus::InvalidReply;
    if (reply.inst != 0) {
        if (deviceError) *deviceError = reply.inst;
        return reply.inst == kFootUnavailable && reply.len == 0 ?
            FootReadStatus::Unavailable : FootReadStatus::DeviceError;
    }
    if (reply.len != kFootVoltageLen) return FootReadStatus::InvalidReply;
    FootVoltage result{};
    for (unsigned i = 0; i < 4; ++i) result.mv[i] = ftU16Le(reply.data + 2*i);
    if (!validFootVoltage(result)) return FootReadStatus::InvalidReply;
    result.valid = true;
    sample = result;
    return FootReadStatus::Ok;
}
inline const char* footReadStatusName(FootReadStatus status) {
    switch (status) {
        case FootReadStatus::Ok: return "ok";
        case FootReadStatus::Timeout: return "timeout";
        case FootReadStatus::InvalidReply: return "invalid_reply";
        case FootReadStatus::Unavailable: return "adc_unavailable";
        default: return "device_error";
    }
}
}  // namespace ver002
