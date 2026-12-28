/**
 * Ver_002 foot ATOMS3 Lite / A131. Only speaks when addressed by CoreS3.
 * Identity-only commissioning firmware, no DF9/ADS1115 readings yet.
 * The legacy I2C firmware and random-data FT-SCS bench test stay separate.
 */
#include <Arduino.h>
#include "ver002_foot_identity.hpp"

#ifndef VER002_FOOT_INDEX
#error "Select rs485-id-right or rs485-id-left"
#endif
static_assert(VER002_FOOT_INDEX == 0 || VER002_FOOT_INDEX == 1, "invalid foot side");
static constexpr uint8_t kMyId = ver002::footId(VER002_FOOT_INDEX);
static_assert(ver002::kBaud == kFtBaud, "bus baud must agree");

static HardwareSerial gBus(1);
static FtBus gFt;
static bool gReady = false;

void setup() {
    Serial.begin(115200);
    if (!ftBuilderOk()) {
        Serial.println("@err ft_checksum; RS485 not started");
        return;
    }
    // A131 base: GPIO5 RX, GPIO6 TX; Grove remains available for ADS1115.
    gFt.begin(&gBus, 5, 6);
    gReady = true;
    Serial.printf("@hello name=ver002-foot-id id=%u mode=identity_only\n", kMyId);
}

void loop() {
    if (!gReady) {
        delay(1000);
        return;
    }
    FtPacket packet;
    while (gFt.pollForMe(kMyId, &packet)) {
        (void)ver002::handleFootIdentity(gFt, kMyId, packet);
    }
    delay(1);
}
