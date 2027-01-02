#pragma once
// Minimal host-only declarations for testing the FT-SCS packet/probe code.
#include <stdint.h>
#include <stddef.h>
constexpr int SERIAL_8N1 = 0;
class HardwareSerial {
public:
    explicit HardwareSerial(int index) { if (index == 1) uart1() = this; }
    static HardwareSerial*& uart1() { static HardwareSerial* port = nullptr; return port; }
    void setRxBufferSize(size_t) {}
    size_t setTxBufferSize(size_t n) { return n; }
    void setTxTimeoutMs(unsigned) {}
    int availableForWrite() { return 4096; }
    explicit operator bool() const { return false; } // no USB host
    bool plugged=false;
    bool isPlugged() const { return plugged; }
    void begin(uint32_t, int, int, int) {}
    void begin(uint32_t) {}
    int available() { return int(rxEnd - rxAt); }
    int read() { return rxAt < rxEnd ? rx[rxAt++] : -1; }
    void inject(const uint8_t* p, size_t n) {
        if (rxAt == rxEnd) rxAt = rxEnd = 0;
        for (size_t i = 0; i < n && rxEnd < sizeof(rx); ++i) rx[rxEnd++] = p[i];
    }
    void (*onWrite)(HardwareSerial&, const uint8_t*, size_t) = nullptr;
    size_t write(const uint8_t* p, size_t n) {
        if (onWrite) onWrite(*this, p, n);
        return n;
    }
private:
    uint8_t rx[512]{};
    size_t rxAt = 0, rxEnd = 0;
public:
    void flush() {}
    template<typename... Args> void printf(const char*, Args...) {}
    void println(const char* = "") {}
};
extern HardwareSerial Serial;
void neopixelWrite(uint8_t pin, uint8_t red, uint8_t green, uint8_t blue);
#ifdef VER002_SIMULATED_BUS
inline bool& timedBus() { static bool enabled=false; return enabled; }
inline uint64_t& busClockUs() { static uint64_t now=0; return now; }
inline void advanceBusUs(uint32_t amount) { if (timedBus()) busClockUs()+=amount; }
#endif
inline uint32_t millis() {
#ifdef VER002_SIMULATED_BUS
    if (timedBus()) return uint32_t(busClockUs()/1000);
#endif
    static uint32_t now = 0;
#ifdef VER002_SIMULATED_BUS
    // Multiple clock reads per transaction in the 10-axis loop fixture.
    return ++now / 10;
#else
    return ++now;
#endif
}
inline void delayMicroseconds(unsigned us) {
#ifdef VER002_SIMULATED_BUS
    advanceBusUs(us);
#else
    (void)us;
#endif
}
inline void delay(unsigned ms) {
#ifdef VER002_SIMULATED_BUS
    advanceBusUs(ms*1000);
#else
    (void)ms;
#endif
}
inline void yield() {}
inline uint32_t micros() {
#ifdef VER002_SIMULATED_BUS
    if (timedBus()) return uint32_t(busClockUs());
#endif
    return millis()*1000;
}
using portMUX_TYPE = int;
#define portMUX_INITIALIZER_UNLOCKED 0
inline void portENTER_CRITICAL(portMUX_TYPE*) {}
inline void portEXIT_CRITICAL(portMUX_TYPE*) {}
inline void vTaskDelay(unsigned) {}
inline int& simulatedCore() { static int core=1; return core; }
inline int xPortGetCoreID() { return simulatedCore(); }
#define pdMS_TO_TICKS(ms) (ms)
inline int xTaskCreatePinnedToCore(void(*)(void*), const char*, unsigned, void*, unsigned, void*, int) { return 1; }
