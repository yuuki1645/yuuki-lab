#pragma once
#include <stdint.h>
class TwoWire {
public:
    void begin(int, int, uint32_t) {}
    void setTimeOut(uint32_t) {}
    void beginTransmission(uint8_t) {}
    void write(uint8_t) {}
    int endTransmission(bool) { return 0; }
    int requestFrom(int, int count) { return count; }
    int read() { return 0; }
};
extern TwoWire Wire1;
extern TwoWire Wire;
