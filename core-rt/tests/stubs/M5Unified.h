#pragma once
#include <stdint.h>
#include <assert.h>
#include <string.h>
struct StubM5Config {
    unsigned serial_baudrate = 0;
    bool internal_imu = false, internal_rtc = false, internal_mic = false, internal_spk = false;
};
struct StubM5Display {
    void setRotation(int) {}
    void setBrightness(int) {}
    void fillScreen(uint16_t) {}
    void fillRect(int x, int y, int w, int h, uint16_t) {
        assert(x >= 0 && y >= 0 && x+w <= 320 && y+h <= 240);
    }
    int size = 1, x = 0, y = 0;
    bool sawTimeout = false, sawFootOk = false, sawAdcValue = false;
    void setTextSize(int v) { size = v; }
    void setTextColor(uint16_t, uint16_t) {}
    void setCursor(int px, int py) { x = px; y = py; }
    void print(const char* msg) {
        assert(x + int(strlen(msg))*6*size <= 320 && y+8*size <= 240);
        sawTimeout |= strstr(msg, "CHECK MASTER/BUS") != nullptr;
        sawFootOk |= strstr(msg, "FOOT LINK OK") != nullptr;
        sawAdcValue |= strstr(msg, "A1 1000") != nullptr;
    }
};
struct StubM5Power {
    void setExtOutput(bool) {}
    bool getExtOutput() { return true; }
};
struct StubM5 {
    StubM5Display Display;
    StubM5Power Power;
    StubM5Config config() { return {}; }
    void begin(StubM5Config) {}
};
extern StubM5 M5;
