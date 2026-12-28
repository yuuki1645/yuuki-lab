#pragma once

#include "ver002_bus.hpp"
#include "ft_scs.hpp"

namespace ver002 {
// Identity-only endpoint: no broadcasts, writes or sensor data.
template <typename Bus>
bool handleFootIdentity(Bus& bus, uint8_t id, const FtPacket& packet) {
    const Node* node = findNode(id);
    if (!node || node->kind != Kind::Foot || packet.id != id) return false;
    if (packet.inst == kFtPing && packet.len == 0) {
        bus.sendStatus(id, 0, nullptr, 0);
        return true;
    }
    if (packet.inst == kFtRead && packet.len == 2 &&
        packet.data[0] == kFootIdentityReg && packet.data[1] == kFootIdentityLen) {
        uint8_t identity[kFootIdentityLen];
        footIdentity(id, identity);
        bus.sendStatus(id, 0, identity, sizeof(identity));
        return true;
    }
    return false;
}
}  // namespace ver002
