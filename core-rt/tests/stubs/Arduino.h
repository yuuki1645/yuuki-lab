#pragma once
// Minimal host-only declarations for testing the FT-SCS packet/probe code.
#include <stdint.h>
#include <stddef.h>
constexpr int SERIAL_8N1 = 0;
class HardwareSerial {
public:
    explicit HardwareSerial(int) {}
    void setRxBufferSize(size_t) {}
    void begin(uint32_t, int, int, int) {}
    void begin(uint32_t) {}
    int available() { return 0; }
    int read() { return 0; }
    size_t write(const uint8_t*, size_t n) { return n; }
    void flush() {}
    template<typename... Args> void printf(const char*, Args...) {}
    void println(const char* = "") {}
};
extern HardwareSerial Serial;
inline uint32_t millis() { static uint32_t now = 0; return ++now; }
inline void delayMicroseconds(unsigned) {}
inline void delay(unsigned) {}
inline void yield() {}
