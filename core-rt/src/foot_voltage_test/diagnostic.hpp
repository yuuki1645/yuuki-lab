#pragma once

#include "ver002_foot_voltage.hpp"

namespace foot_diag {
enum class Status { NotRun, Ok, Timeout, Invalid, DeviceError, AdcUnavailable };
inline const char* name(Status s) {
    switch (s) {
        case Status::Ok: return "ok";
        case Status::Timeout: return "timeout";
        case Status::Invalid: return "invalid_reply";
        case Status::DeviceError: return "device_error";
        case Status::AdcUnavailable: return "adc_unavailable";
        default: return "not_run";
    }
}
struct Result {
    Status status = Status::NotRun;
    uint16_t raw = 0;
    uint8_t error = 0;
};
struct Sweep {
    Result servo[5];
    Result ping, identity, voltage;
    ver002::FootVoltage sample;
    unsigned servoOk() const {
        unsigned n = 0;
        for (const auto& r : servo) if (r.status == Status::Ok) ++n;
        return n;
    }
};
inline Result check(bool received, const FtPacket& p, uint8_t id, uint8_t len) {
    Result r;
    if (!received) r.status = Status::Timeout;
    else if (p.id != id) r.status = Status::Invalid;
    else if (p.inst) { r.status = Status::DeviceError; r.error = p.inst; }
    else r.status = p.len == len ? Status::Ok : Status::Invalid;
    return r;
}
// Each stage is read-only and independently observable. PING failure does not
// suppress identity READ. Voltage READ requires a verified footprint identity.
// Report receives one result after each transaction, including the raw bus stats.
template<class Bus, class Report>
Sweep run(Bus& bus, Report report) {
    Sweep s{};
    for (unsigned i = 0; i < 5; ++i) {
        const uint8_t id = ver002::jointId(i);
        const uint8_t params[] = {kFtRegPresent, 2};
        FtPacket p{};
        const bool received = bus.transact(id, kFtRead, params, 2, &p);
        auto& r = s.servo[i];
        r = check(received, p, id, 2);
        if (r.status == Status::Ok) {
            r.raw = ftU16Le(p.data);
            if (r.raw > kFtPosMax) r.status = Status::Invalid;
        }
        report(id, "position", r);
    }
    constexpr uint8_t id = ver002::footId(0);
    FtPacket p{};
    bool received = bus.transact(id, kFtPing, nullptr, 0, &p);
    s.ping = check(received, p, id, 0);
    report(id, "ping", s.ping);
    const uint8_t params[] = {ver002::kFootIdentityReg, ver002::kFootIdentityLen};
    received = bus.transact(id, kFtRead, params, 2, &p);
    s.identity = check(received, p, id, ver002::kFootIdentityLen);
    if (s.identity.status == Status::Ok &&
        !ver002::validFootIdentity(id, p.data, p.len)) s.identity.status = Status::Invalid;
    report(id, "identity", s.identity);
    if (s.identity.status == Status::Ok) {
        const auto status = ver002::readFootVoltage(bus, id, s.sample);
        switch (status) {
            case ver002::FootReadStatus::Ok: s.voltage.status = Status::Ok; break;
            case ver002::FootReadStatus::Timeout: s.voltage.status = Status::Timeout; break;
            case ver002::FootReadStatus::InvalidReply: s.voltage.status = Status::Invalid; break;
            case ver002::FootReadStatus::Unavailable: s.voltage.status = Status::AdcUnavailable; break;
            default: s.voltage.status = Status::DeviceError; break;
        }
        report(id, "voltage", s.voltage);
    }
    return s;
}
} // namespace foot_diag
