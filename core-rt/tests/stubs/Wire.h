#pragma once
#include <stdint.h>
#include <stddef.h>
class TwoWire {
public:
    int sda = -1, scl = -1;
    uint32_t frequency = 0;
    void begin(int sdaPin, int sclPin, uint32_t hz) {
        sda = sdaPin; scl = sclPin; frequency = hz;
    }
    void setTimeOut(uint32_t) {}
    uint8_t reg = 0, address = 0;
    size_t configBytes = 0;
    uint8_t registers[256]{};
    bool shortRead = false;
    void beginTransmission(uint8_t addr) { address = addr; }
    void write(uint8_t value) { reg = value; }
    size_t write(const uint8_t*, size_t n) { if (reg == 0x5e) configBytes += n; return n; }
    int endTransmission(bool) { return 0; }
    int requestFrom(int, int count) { return shortRead ? 0 : count; }
    int read() { return registers[reg++]; }
};
extern TwoWire Wire1;
extern TwoWire Wire;
