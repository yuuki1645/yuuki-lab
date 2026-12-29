// Execute the actual firmware setup with host stubs, not a duplicated pin map.
#include <assert.h>
#include <Arduino.h>
#include <Wire.h>

HardwareSerial Serial(0);
TwoWire Wire;
void setup();

int main() {
    setup();
    // ATOMS3 Lite HY2.0-4P: yellow GPIO2 = SDA, white GPIO1 = SCL.
    assert(Wire.sda == 2);
    assert(Wire.scl == 1);
    assert(Wire.frequency == 100000);
    return 0;
}
