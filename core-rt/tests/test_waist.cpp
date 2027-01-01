#include <cassert>
#include <Wire.h>
#include "bmi270_waist.hpp"

TwoWire Wire1;
int main() {
    int16_t data[6]{};
    assert(!bmi270Begin());
    assert(bmi270Fresh(data) < 0);
    Wire1.registers[0] = 0x24;
    Wire1.registers[0x21] = 1;
    assert(bmi270Begin());
    assert(Wire1.address == 0x69 && Wire1.configBytes == 8192);
    Wire1.registers[3] = 0x80;
    assert(bmi270Fresh(data) == 0);
    Wire1.registers[3] = 0xc0;
    Wire1.registers[0x11] = 0x20;
    Wire1.registers[0x16] = 0xff;
    Wire1.registers[0x17] = 0xff;
    assert(bmi270Fresh(data) == 1 && data[2] == 8192 && data[5] == -1);
    Wire1.shortRead = true;
    assert(bmi270Fresh(data) < 0);
}
