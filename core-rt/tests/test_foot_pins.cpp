// Execute the actual firmware setup with host stubs, not a duplicated pin map.
#include <assert.h>
#include <Arduino.h>
#include <Wire.h>

HardwareSerial Serial(0);
TwoWire Wire;
void setup();
void loop();

static unsigned ledWrites = 0;
static bool ledOn = false, sawOff = false, sawOnAgain = false;
void neopixelWrite(uint8_t pin, uint8_t red, uint8_t green, uint8_t blue) {
    assert(pin == 35 && red == 0 && blue == 0);
    assert(green == 0 || green == 32);
    ++ledWrites;
    ledOn = green != 0;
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
    return 0;
}
