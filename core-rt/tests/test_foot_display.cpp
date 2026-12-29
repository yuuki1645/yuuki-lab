// Host test of the actual CoreS3 setup/loop and LCD text bounds.
#include <assert.h>
#include <Arduino.h>
#include <M5Unified.h>
#include "ver002_foot_voltage.hpp"
#include "df9_force.hpp"

HardwareSerial Serial(0);
StubM5 M5;
void setup();
void loop();

static void reply(HardwareSerial& uart, const uint8_t* tx, size_t n) {
    uint8_t buf[48];
    memcpy(buf, tx, n);
    FtPacket p{};
    assert(ftTakePacket(buf, &n, &p) && n == 0);
    uint8_t data[8]{}, len = 0;
    if (p.id >= 11 && p.id <= 15) {
        assert(p.inst == kFtRead && p.data[0] == kFtRegPresent && p.data[1] == 2);
        data[1] = 8; len = 2;
    } else {
        assert(p.id == 19);
        if (p.inst == kFtPing) assert(p.len == 0);
        else if (p.data[0] == ver002::kFootIdentityReg) {
            uint8_t ident[ver002::kFootIdentityLen];
            ver002::footIdentity(p.id, ident); memcpy(data, ident, sizeof(ident)); len = sizeof(ident);
        } else {
            assert(p.inst == kFtRead && p.data[0] == ver002::kFootVoltageReg);
            const uint16_t mv[] = {0, 1000, 2358, 4500};
            for (unsigned i = 0; i < 4; ++i) {
                data[2*i] = uint8_t(mv[i]); data[2*i+1] = uint8_t(mv[i] >> 8);
            }
            len = 8;
        }
    }
    const size_t count = ftBuild(buf, p.id, 0, data, len);
    uart.inject(buf, count);
}
int main() {
    // Same resistance table, but the new excitation is 5V.
    assert(df9VoltageToForceKg(0.f, 5.f) == 0.f);
    assert(df9VoltageToForceKg(0.01f, 5.f) == 0.f);
    assert(df9VoltageToForceKg(4.5f, 5.f) == 2.f);
    for (const auto& point : kDf9Table) {
        const float v = 5.f * kDf9R1Ohm / (point.rs_ohm + kDf9R1Ohm);
        assert(fabsf(df9VoltageToForceKg(v, 5.f) - point.force_kg) < 0.0001f);
    }
    assert(fabsf(df9VoltageToForceKg(1.f, 5.f) - 0.0703095f) < 0.0001f);
    // A 3.3V assumption would overestimate the same voltage.
    assert(df9VoltageToForceKg(1.f, 5.f) < df9VoltageToForceKg(1.f, 3.3f));
    float last = 0.f;
    for (int mv = 0; mv <= 5000; ++mv) {
        float kg = df9VoltageToForceKg(mv/1000.f, 5.f);
        assert(kg >= last - 0.00001f && kg <= 2.f);
        last = kg;
    }
    setup();
    loop();
    assert(M5.Display.sawTimeout && !M5.Display.sawFootOk && M5.Display.sawMissing);
    HardwareSerial::uart1()->onWrite = reply;
    loop();
    assert(M5.Display.sawFootOk && M5.Display.sawForceTop && M5.Display.sawForceBottom && M5.Display.sawSum);
    M5.Display.sawMissing = false;
    HardwareSerial::uart1()->onWrite = nullptr;
    loop();
    assert(M5.Display.sawMissing);
}
