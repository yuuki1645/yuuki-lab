#pragma once
// Minimal host-only declarations for testing the FT-SCS packet/probe code.
#include <stdint.h>
#include <stddef.h>
constexpr int SERIAL_8N1 = 0;
class HardwareSerial {
public:
    explicit HardwareSerial(int) {}
    void setRxBufferSize(size_t) {}
    void setTxBufferSize(size_t) {}
    void setTxTimeoutMs(unsigned) {}
    int availableForWrite() { return 4096; }
    explicit operator bool() const { return false; } // no USB host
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
void neopixelWrite(uint8_t pin, uint8_t red, uint8_t green, uint8_t blue);
inline uint32_t millis() { static uint32_t now = 0; return ++now; }
inline void delayMicroseconds(unsigned) {}
inline void delay(unsigned) {}
inline void yield() {}
inline uint32_t micros() { return millis() * 1000; }
using portMUX_TYPE = int;
#define portMUX_INITIALIZER_UNLOCKED 0
inline void portENTER_CRITICAL(portMUX_TYPE*) {}
inline void portEXIT_CRITICAL(portMUX_TYPE*) {}
inline void vTaskDelay(unsigned) {}
#define pdMS_TO_TICKS(ms) (ms)
inline int xTaskCreatePinnedToCore(void(*)(void*), const char*, unsigned, void*, unsigned, void*, int) { return 1; }
