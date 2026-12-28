/**
 * Ver_002 CoreS3 direct RS485 commissioning (read-only).
 * PORT.B: U094, UART1 RX=G8 (white), TX=G9 (yellow).
 * No intermediate ATOM, CAN, PWM, legacy policy or servo writes.
 */
#include <Arduino.h>
#include "../grove_power.hpp"
#include "probe.hpp"

static HardwareSerial gBus(1);
static FtBus gFt;
static bool gReady = false;

static constexpr int kRxPin = 8;
static constexpr int kTxPin = 9;

void setup() {
    Serial.begin(115200);
    if (!core_grove::enablePower()) {
        Serial.println("@err grove_power; RS485 not started");
        return;
    }
    if (!ftBuilderOk()) {
        Serial.println("@err ft_checksum; RS485 not started");
        return;
    }
    gFt.begin(&gBus, kRxPin, kTxPin);
    gReady = true;
    Serial.printf("@hello name=core-ver002-id-check mode=read_only rx=%d tx=%d baud=%lu devices=%u\n",
                  kRxPin, kTxPin, static_cast<unsigned long>(ver002::kBaud),
                  static_cast<unsigned>(ver002::kNodeCount));
}

void loop() {
    if (!gReady) {
        delay(1000);
        return;
    }
    unsigned found = 0;
    for (const auto& node : ver002::kNodes) {
        const auto result = ver002::probe(gFt, node);
        const bool ok = result.status == ver002::ProbeStatus::Ok;
        if (ok) ++found;
        Serial.printf("@node id=%u kind=%s ch=%u name=%s status=%s error=%u",
                      node.id, node.kind == ver002::Kind::Servo ? "servo" : "foot",
                      node.channel, node.name, ver002::statusName(result.status), result.error);
        if (ok && node.kind == ver002::Kind::Servo) {
            Serial.printf(" raw=%u delta2048=%d", result.rawPosition,
                          static_cast<int>(result.rawPosition) - ver002::kNominalZeroCount);
        }
        Serial.println();
        yield();
    }
    Serial.printf("@summary found=%u expected=%u mode=read_only\n", found,
                  static_cast<unsigned>(ver002::kNodeCount));
    delay(500);
}
