// Host test of the actual CoreS3 setup/loop and LCD text bounds.
#include <assert.h>
#include <Arduino.h>
#include <M5Unified.h>
#include "ver002_foot_voltage.hpp"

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
            data[2] = 0xe8; data[3] = 3; len = 8;
        }
    }
    const size_t count = ftBuild(buf, p.id, 0, data, len);
    uart.inject(buf, count);
}
int main() {
    setup();
    loop();
    assert(M5.Display.sawTimeout && !M5.Display.sawFootOk);
    HardwareSerial::uart1()->onWrite = reply;
    loop();
    assert(M5.Display.sawFootOk && M5.Display.sawAdcValue);
}
