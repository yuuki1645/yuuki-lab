#pragma once
#include <stdint.h>
class TwoWire {
public:
    int sda = -1, scl = -1;
    uint32_t frequency = 0;
    void begin(int sdaPin, int sclPin, uint32_t hz) {
        sda = sdaPin; scl = sclPin; frequency = hz;
    }
    void setTimeOut(uint32_t) {}
    void beginTransmission(uint8_t) {}
    void write(uint8_t) {}
    int endTransmission(bool) { return 0; }
    int requestFrom(int, int count) { return count; }
    int read() { return 0; }
};
extern TwoWire Wire1;
extern TwoWire Wire;
