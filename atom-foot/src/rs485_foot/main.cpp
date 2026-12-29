/** ATOMS3 Lite / A131: 5 V ADS1115 and DF9-40, FT-SCS foot endpoint. */
#include <Arduino.h>
#include <Wire.h>
#include "ads1115_foot.hpp"

#ifndef VER002_FOOT_INDEX
#error "Select rs485-foot-right or rs485-foot-left"
#endif
static_assert(VER002_FOOT_INDEX == 0 || VER002_FOOT_INDEX == 1, "invalid foot side");
static constexpr uint8_t kMyId = ver002::footId(VER002_FOOT_INDEX);
static_assert(ver002::kBaud == kFtBaud, "bus baud must agree");
// M5Stack Grove: yellow GPIO2 = SDA, white GPIO1 = SCL.
static constexpr int kSda = 2, kScl = 1;
static HardwareSerial gBus(1);
static FtBus gFt;
static bool gReady = false;
static FtDiagnostics gDiag;
static uint32_t gRxAt = 0, gReplyAt = 0;
static bool gSawRx = false, gSawReply = false;

// Built-in front RGB LED, independent of ADS1115 and the RS485 master.
// Use the ESP32 Arduino RMT-backed LED driver (no extra library).
static constexpr uint8_t kStatusLed = 35;
static constexpr uint32_t kBlinkIntervalMs = 500;
static bool gLedOn = false;
static uint32_t gLedAt = 0;

static void updateHeartbeat(uint32_t now) {
    if (uint32_t(now - gLedAt) < kBlinkIntervalMs) return;
    gLedAt = now;
    gLedOn = !gLedOn;
    // Blue = a reply was submitted to UART recently; amber = raw UART
    // activity but no recent reply. Green remains the independent heartbeat.
    const bool replied = gSawReply && uint32_t(now-gReplyAt) < 1200;
    const bool received = gSawRx && uint32_t(now-gRxAt) < 1200;
    neopixelWrite(kStatusLed, gLedOn && received && !replied ? 32 : 0,
                  gLedOn && !replied ? (received ? 16 : 32) : 0,
                  gLedOn && replied ? 32 : 0);
}

struct AdcIo {
    bool probe(uint8_t addr) {
        Wire.beginTransmission(addr);
        return Wire.endTransmission(true) == 0;
    }
    bool writeReg(uint8_t addr, uint8_t reg, uint16_t value) {
        Wire.beginTransmission(addr);
        Wire.write(reg);
        Wire.write(uint8_t(value >> 8));
        Wire.write(uint8_t(value));
        return Wire.endTransmission(true) == 0;
    }
    bool readReg(uint8_t addr, uint8_t reg, uint16_t& value) {
        Wire.beginTransmission(addr);
        Wire.write(reg);
        if (Wire.endTransmission(false) != 0) return false;
        if (Wire.requestFrom(static_cast<int>(addr), 2) != 2) return false;
        const int high = Wire.read(), low = Wire.read();
        if (high < 0 || low < 0) return false;
        value = (uint16_t(high) << 8) | uint16_t(low);
        return true;
    }
};
static AdcIo gIo;
static foot_adc::Sampler<AdcIo> gAdc(gIo);

void setup() {
    Serial.setTxBufferSize(768);
    Serial.setTxTimeoutMs(20);
    Serial.begin(115200);
    neopixelWrite(kStatusLed, 0, 0, 0);
    if (!ftBuilderOk()) {
        neopixelWrite(kStatusLed, 32, 0, 0);
        Serial.println("@err ft_checksum; RS485 not started");
        return;
    }
    gFt.observe(&gDiag);
    gFt.begin(&gBus, 5, 6);  // A131 RX/TX; Grove remains available for I2C
    Wire.begin(kSda, kScl, 100000);
    Wire.setTimeOut(5);
    gReady = true;
    gLedOn = true;
    gLedAt = millis();
    neopixelWrite(kStatusLed, 0, 32, 0);
    Serial.printf("@hello name=ver002-foot-voltage id=%u sda=%d scl=%d vdd_mv=5000\n",
                  kMyId, kSda, kScl);
}
void loop() {
    if (!gReady) { delay(1000); return; }
    FtPacket packet;
    const uint32_t beforeRx = gDiag.rxBytes;
    while (gFt.pollForMe(kMyId, &packet)) {
        const uint32_t beforeTx = gDiag.txBytes;
        if (ver002::handleFootVoltage(gFt, kMyId, packet, gAdc.sample, millis()) &&
            gDiag.txBytes != beforeTx) {
            gSawReply = true; gReplyAt = millis();
        }
    }
    if (gDiag.rxBytes != beforeRx) { gSawRx = true; gRxAt = millis(); }
    gAdc.tick(millis());
    // Local diagnostics only. No unsolicited bytes on RS485. Skip logs if USB
    // cannot accept them so the foot can operate with no USB host.
    static uint32_t logAt = 0;
    const uint32_t now = millis();
    updateHeartbeat(now);
    if (uint32_t(now-logAt) >= 1000) {
        logAt = now;
        if (Serial && Serial.availableForWrite() >= 140) {
            if (gAdc.sample.fresh(now)) Serial.printf("@adc id=%u addr=0x%02X status=ok A0_mV=%u A1_mV=%u A2_mV=%u A3_mV=%u\n", kMyId, gAdc.address(),
                gAdc.sample.mv[0], gAdc.sample.mv[1], gAdc.sample.mv[2], gAdc.sample.mv[3]);
            else Serial.printf("@adc id=%u status=%s\n", kMyId, gAdc.error());
        }
        if (Serial && Serial.availableForWrite() >= 350) {
            char raw[97]; gDiag.rawHex(raw);
            Serial.printf("@rs485 id=%u rx=%lu tx=%lu frames=%lu addressed=%lu other=%lu echo=%lu crc=%lu lenerr=%lu drop=%lu overflow=%lu raw=%s\n",
                kMyId, (unsigned long)gDiag.rxBytes, (unsigned long)gDiag.txBytes,
                (unsigned long)gDiag.frames, (unsigned long)gDiag.matched, (unsigned long)gDiag.otherIds,
                (unsigned long)gDiag.echoes, (unsigned long)gDiag.checksumErrors, (unsigned long)gDiag.lengthErrors,
                (unsigned long)gDiag.discarded, (unsigned long)gDiag.overflow, raw[0] ? raw : "-");
        }
        gDiag.clearCapture();
    }
    delay(1);
}
