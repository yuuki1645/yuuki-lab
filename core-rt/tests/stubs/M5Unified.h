#pragma once
#include <stdint.h>
#include <assert.h>
#include <string.h>
struct StubM5Config {
    unsigned serial_baudrate = 0;
    bool internal_imu = false, internal_rtc = false, internal_mic = false, internal_spk = false;
};
struct StubM5Display {
    int rotation = 1;
    void setRotation(int v) { rotation = v; }
    int width() const { return rotation % 2 ? 240 : 320; }
    int height() const { return rotation % 2 ? 320 : 240; }
    void setBrightness(int) {}
    void fillScreen(uint16_t) {}
    void fillRect(int x, int y, int w, int h, uint16_t) {
        assert(x >= 0 && y >= 0 && x+w <= width() && y+h <= height());
    }
    int size = 1, x = 0, y = 0;
    bool sawTimeout = false, sawFootOk = false, sawForceTop = false, sawForceBottom = false;
    bool sawSum = false, sawMissing = false;
    void setTextSize(int v) { size = v; }
    void setTextColor(uint16_t, uint16_t) {}
    void setCursor(int px, int py) { x = px; y = py; }
    void print(const char* msg) {
        assert(x + int(strlen(msg))*6*size <= width() && y+8*size <= height());
        sawTimeout |= strstr(msg, "CHECK MASTER/BUS") != nullptr;
        sawFootOk |= strstr(msg, "FOOT LINK OK") != nullptr;
        sawForceTop |= !strcmp(msg, "A0 0.00  A1 0.07 kg");
        sawForceBottom |= !strcmp(msg, "A3 2.00+  A2 0.20 kg");
        sawSum |= strstr(msg, "EST sum:>=2.27 kg") != nullptr;
        sawMissing |= !strcmp(msg, "A0 ----  A1 ---- kg");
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
