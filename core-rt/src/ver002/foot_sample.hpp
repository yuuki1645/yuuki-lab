#pragma once
#include "probe.hpp"
#include "ver002_foot_voltage.hpp"
#include "ver002_usb.hpp"
#include "df9_force.hpp"

namespace ver002 {
// The caller must validate the same foot's identity before this READ.
// No retained measurements are supplied after errors or deferred polls.
template<class Bus>
ProbeResult probeFootVoltage(Bus& bus, const Node& node, ver002_usb::FootSample& out) {
    out = ver002_usb::FootSample{};
    if (node.kind != Kind::Foot) return {ProbeStatus::InvalidReply};
    FootVoltage sample{};
    uint8_t error = 0;
    switch (readFootVoltage(bus, node.id, sample, &error)) {
        case FootReadStatus::Ok:
            for (unsigned i = 0; i < 4; ++i) {
                const float kg = df9FootForceKg(sample.mv[i]);
                out.mv[i] = sample.mv[i];
                out.grams[i] = uint16_t(lroundf(kg * 1000.f));
                if (kg >= kDf9ForceMaxKg) out.saturated_mask |= uint8_t(1u << i);
            }
            return {ProbeStatus::Ok};
        case FootReadStatus::Timeout: return {ProbeStatus::Timeout};
        case FootReadStatus::Unavailable:
        case FootReadStatus::DeviceError: return {ProbeStatus::DeviceError, error};
        default: return {ProbeStatus::InvalidReply};
    }
}
// Legacy/idle path: validate identity then sample, service controller between.
template<class Bus, class Service>
ProbeResult probeFoot(Bus& bus, const Node& node, ver002_usb::FootSample& out, Service service) {
    out = ver002_usb::FootSample{};
    if (node.kind != Kind::Foot) return {ProbeStatus::InvalidReply};
    const auto identity = probe(bus, node);
    if (identity.status != ProbeStatus::Ok) return identity;
    service();
    return probeFootVoltage(bus,node,out);
}
} // namespace ver002
