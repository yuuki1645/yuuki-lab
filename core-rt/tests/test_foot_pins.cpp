// Execute the actual firmware setup with host stubs, not a duplicated pin map.
#include <assert.h>
#include <Arduino.h>
#include <Wire.h>
#include "ft_scs.hpp"
#include "ver002_bus.hpp"

HardwareSerial Serial(0);
TwoWire Wire;
void setup();
void loop();

static unsigned ledWrites = 0;
static bool ledOn = false, sawOff = false, sawOnAgain = false;
static bool sawAmber = false, sawBlue = false;
static unsigned replies = 0;
void neopixelWrite(uint8_t pin, uint8_t red, uint8_t green, uint8_t blue) {
    assert(pin == 35);
    assert((red == 0 && blue == 0 && (green == 0 || green == 32)) ||
           (red == 32 && green == 16 && blue == 0) ||
           (red == 0 && green == 0 && blue == 32));
    sawAmber |= red == 32 && green == 16;
    sawBlue |= blue == 32;
    ++ledWrites;
    ledOn = red || green || blue;
    if (ledWrites > 2 && !ledOn) sawOff = true;
    if (sawOff && ledOn) sawOnAgain = true;
}

int main() {
    setup();
    // ATOMS3 Lite HY2.0-4P: yellow GPIO2 = SDA, white GPIO1 = SCL.
    assert(Wire.sda == 2);
    assert(Wire.scl == 1);
    assert(Wire.frequency == 100000);
    assert(ledWrites == 2 && ledOn);
    // No USB host, no valid ADC and no RS485 data in the stubs.
    // The real firmware loop must continue blinking without waiting for them.
    for (int i = 0; i < 1000; ++i) loop();
    assert(sawOff && sawOnAgain);
    assert(ledWrites < 20); // not updating the LED each iteration
    auto& uart = *HardwareSerial::uart1();
    uart.onWrite = [](HardwareSerial&, const uint8_t* bytes, size_t n) {
        uint8_t buf[48]; assert(n <= sizeof(buf)); memcpy(buf, bytes, n);
        FtPacket p{};
        assert(ftTakePacket(buf, &n, &p) && p.id == ver002::footId(VER002_FOOT_INDEX));
        assert(p.inst == 0 && p.len == 0);
        ++replies;
    };
    uint8_t ping[8];
    size_t n = ftBuild(ping, 11, kFtPing, nullptr, 0);
    uart.inject(ping, n);
    for (int i = 0; i < 550; ++i) loop();
    assert(sawAmber && !sawBlue && replies == 0);
    n = ftBuild(ping, ver002::footId(VER002_FOOT_INDEX), kFtPing, nullptr, 0);
    uart.inject(ping, n);
    for (int i = 0; i < 550; ++i) loop();
    assert(sawBlue && replies == 1);
    return 0;
}
