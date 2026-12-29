#pragma once
#include <stdint.h>
#include "ver002_foot_voltage.hpp"

namespace foot_adc {
// ADS1115: 5 V supply/excitation, single-ended, +/-6.144 V PGA,
// 128 SPS, comparator disabled, single-shot. Each register is big-endian.
constexpr uint8_t kConversion = 0x00, kConfig = 0x01;
constexpr uint16_t kReady = 0x8000;
constexpr uint16_t config(unsigned ch) {
    return uint16_t(0x8000 | ((4u + ch) << 12) | 0x0100 | 0x0080 | 0x0003);
}
inline uint16_t toMv(int16_t raw) {
    // 6.144 V / 32768 = 0.1875 mV/count; single-ended zero may be
    // slightly negative due to ADC offset. Round to nearest mV.
    return raw <= 0 ? 0 : uint16_t((int32_t(raw) * 3 + 8) / 16);
}

// IO exposes probe(address), writeReg(address, reg, value), readReg(...).
// No delays: RS485 is serviced between I2C transactions and conversions.
template <typename IO>
class Sampler {
public:
    explicit Sampler(IO& io): io_(io) {}
    ver002::FootVoltage sample{};
    uint8_t address() const { return address_; }
    const char* error() const { return error_; }
    void tick(uint32_t now) {
        if (!address_) {
            if (uint32_t(now - lastAttempt_) < 250 && attempted_) return;
            lastAttempt_ = now; attempted_ = true;
            uint8_t found = 0;
            for (uint8_t a = 0x48; a <= 0x4B; ++a) {
                if (!io_.probe(a)) continue;
                if (found) { fail("multiple_adc"); return; }
                found = a;
            }
            if (!found) { fail("adc_not_found"); return; }
            address_ = found; ch_ = 0; waiting_ = false;
        }
        if (!waiting_) {
            if (!io_.writeReg(address_, kConfig, config(ch_))) { fail("i2c_write"); return; }
            started_ = now; waiting_ = true;
            return;
        }
        if (uint32_t(now - started_) < 9) return;
        if (uint32_t(now - started_) >= 30) { fail("conversion_timeout"); return; }
        uint16_t value = 0;
        if (!io_.readReg(address_, kConfig, value)) { fail("i2c_config"); return; }
        // Check all programmed config bits (except OS); a wrong device
        // or lost config must not look like a valid zero-voltage sample.
        if ((value & 0x7FFF) != (config(ch_) & 0x7FFF)) { fail("config_mismatch"); return; }
        if (!(value & kReady)) return;
        if (!io_.readReg(address_, kConversion, value)) { fail("i2c_read"); return; }
        const int32_t signedRaw = value >= 0x8000 ? int32_t(value) - 65536 : value;
        if (signedRaw < -32) { fail("negative_input"); return; }
        const uint16_t mv = toMv(int16_t(signedRaw));
        if (mv > ver002::kFootMaxMv) { fail("input_range"); return; }
        current_[ch_] = mv;
        waiting_ = false;
        if (++ch_ == 4) {
            ch_ = 0;
            for (unsigned i = 0; i < 4; ++i) sample.mv[i] = current_[i];
            sample.at = now; sample.valid = true; error_ = "none";
        }
    }
private:
    IO& io_;
    uint8_t address_ = 0, ch_ = 0;
    bool waiting_ = false, attempted_ = false;
    uint32_t started_ = 0, lastAttempt_ = 0;
    uint16_t current_[4]{};
    const char* error_ = "not_sampled";
    void fail(const char* error) {
        error_ = error;
        sample = ver002::FootVoltage{};
        address_ = 0; ch_ = 0; waiting_ = false;
    }
};
}  // namespace foot_adc
