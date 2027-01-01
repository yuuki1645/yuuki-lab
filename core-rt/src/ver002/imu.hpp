#pragma once
#include <Arduino.h>
#include "ver002_usb_v20.hpp"
#include "../bmi270_waist.hpp"

// Single producer on core 0 after Grove setup. Never touch the RS485 bus,
// drive inbox or USB here. Only the newest complete batch is retained.
namespace waist {
constexpr uint8_t kFrame = 0x24;
struct Reading { uint32_t us; int16_t counts[6]; };
struct Batch {
    uint32_t boot, sequence, errors;
    Reading rows[4];
    uint8_t version, validMask, ready, reserved;
};
static_assert(sizeof(Reading) == 16 && sizeof(Batch) == 80, "IMU wire layout");
static portMUX_TYPE lock = portMUX_INITIALIZER_UNLOCKED;
static Batch latest{};

static bool take(Batch& out, uint32_t previous) {
    portENTER_CRITICAL(&lock);
    const bool changed = latest.sequence != previous;
    if (changed) out = latest;
    portEXIT_CRITICAL(&lock);
    return changed;
}

static void sampleTask(void* boot) {
    Batch b{};
    b.boot = *static_cast<const uint32_t*>(boot);
    b.version = ver002_v20::kVersion;
    for (;;) {
        b.ready = bmi270Begin();
        unsigned failures = 0;
        do {
            b.validMask = 0;
            for (unsigned i = 0; i < 4; ++i) {
                auto& row = b.rows[i];
                row = {};
                const uint32_t start = micros();
                int rc = -1;
                if (b.ready) {
                    do {
                        rc = bmi270Fresh(row.counts);
                        if (rc != 0) break;
                        vTaskDelay(pdMS_TO_TICKS(1));
                    } while (uint32_t(micros() - start) < 20000);
                }
                row.us = micros();
                if (rc == 1) {
                    b.validMask |= 1u << i;
                    failures = 0;
                } else {
                    ++b.errors;
                    ++failures;
                }
                vTaskDelay(pdMS_TO_TICKS(b.ready ? 5 : 10));
            }
            ++b.sequence;
            portENTER_CRITICAL(&lock);
            latest = b;
            portEXIT_CRITICAL(&lock);
        } while (b.ready && failures < 20);
        vTaskDelay(pdMS_TO_TICKS(2000));
    }
}
} // namespace waist
