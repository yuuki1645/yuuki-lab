/** Ver_002 CoreS3: dedicated right-foot READ-only FT-SCS voltage bench test.
 * No servo requests, USB control or driving; normal ver002 remains unchanged.
 */
#include <Arduino.h>
#include "../grove_power.hpp"
#include "ver002_foot_voltage.hpp"

static HardwareSerial gBus(1);
static FtBus gFt;
static constexpr uint8_t kId = ver002::footId(0);
static_assert(kId == 19, "right foot ID");
static bool gReady = false;
static const char* gSetupError = "not_initialized";

void setup() {
    Serial.setTxBufferSize(512);
    Serial.setTxTimeoutMs(20);
    Serial.begin(115200);
    if (!core_grove::enablePower()) {
        gSetupError = "grove_power";
        return;
    }
    if (!ftBuilderOk()) {
        gSetupError = "ft_checksum";
        return;
    }
    gFt.begin(&gBus, 8, 9);  // CoreS3 PORT.B / U094
    gReady = true;
    Serial.println("@hello name=ver002-right-foot-voltage id=19 mode=read_only");
}
void loop() {
    if (!gReady) { Serial.printf("@err %s\n", gSetupError); delay(1000); return; }
    // Confirm device identity before reading voltage, including on reconnect.
    FtPacket identity{};
    const uint8_t params[] = {ver002::kFootIdentityReg, ver002::kFootIdentityLen};
    if (!gFt.transact(kId, kFtRead, params, sizeof(params), &identity)) {
        Serial.println("@foot id=19 status=identity_timeout");
    } else if (identity.id != kId || identity.inst ||
               !ver002::validFootIdentity(kId, identity.data, identity.len)) {
        Serial.println("@foot id=19 status=identity_invalid");
    } else {
        ver002::FootVoltage sample{};
        const auto status = ver002::readFootVoltage(gFt, kId, sample);
        if (status == ver002::FootReadStatus::Ok) {
            Serial.printf("@foot id=19 status=ok A0_mV=%u A1_mV=%u A2_mV=%u A3_mV=%u\n",
                sample.mv[0], sample.mv[1], sample.mv[2], sample.mv[3]);
        } else {
            Serial.printf("@foot id=19 status=%s\n", ver002::footReadStatusName(status));
        }
    }
    delay(200);
}
