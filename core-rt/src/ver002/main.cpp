/**
 * Ver_002 CoreS3 direct RS485 commissioning, USB v19 (right-leg test).
 * PORT.B U094: UART1 RX=G8, TX=G9. Loop owns RS485; USB task owns Serial.
 * Only the RS485 loop may control right-leg SRAM; no EEPROM or CAN.
 */
#include <Arduino.h>
#include <esp_system.h>
#include <soc/rtc_cntl_reg.h>
#include "../grove_power.hpp"
#include "probe.hpp"
#include "foot_sample.hpp"
#include "ver002_usb.hpp"
#include "right_test.hpp"

namespace u = ver002_usb;
static HardwareSerial gBus(1);
static FtBus gFt;
static u::BusState gBusState = u::BusState::GroveError;
static uint32_t gBootId;
static constexpr int kRxPin = 8;
static constexpr int kTxPin = 9;
static portMUX_TYPE gSnapshotLock = portMUX_INITIALIZER_UNLOCKED;
static u::Snapshot gSnapshot{};
static bool gHasSample = false;
static portMUX_TYPE gControlLock = portMUX_INITIALIZER_UNLOCKED;
static right_test::Inbox gInbox;
static bool leaseValid() {
    portENTER_CRITICAL(&gControlLock);
    bool valid = gInbox.valid(millis());
    portEXIT_CRITICAL(&gControlLock);
    return valid;
}
static uint32_t clockMs() { return millis(); }
static right_test::Controller<FtBus,decltype(&leaseValid),decltype(&clockMs)> gDrive(gFt,leaseValid,clockMs);

static void driveService() {
    // Process cancellations before allowing another arm. The inbox expires
    // even if no control is active; late leases must not revive it.
    leaseValid();
    gDrive.service();
    u::ControlRequest cmd{};
    bool pending;
    portENTER_CRITICAL(&gControlLock);
    pending = gInbox.pending;
    if (pending) { cmd = gInbox.command; gInbox.pending = false; }
    if (!gDrive.active() && !pending) gInbox.cancelled = false;
    portEXIT_CRITICAL(&gControlLock);
    if (pending) gDrive.execute(cmd);
    gDrive.step();
}

static u::NodeStatus nodeStatus(ver002::ProbeStatus s) {
    switch (s) {
        case ver002::ProbeStatus::Ok: return u::NodeStatus::Ok;
        case ver002::ProbeStatus::Timeout: return u::NodeStatus::Timeout;
        case ver002::ProbeStatus::DeviceError: return u::NodeStatus::DeviceError;
        default: return u::NodeStatus::InvalidReply;
    }
}

// Bounded USB send. Do not wait for a host or queue up old telemetry.
// A failed/partial frame is recoverable by CRC and magic at the host.
static bool sendUsb(uint8_t type, const void* payload, uint16_t len) {
    uint8_t buf[kUsbFrameOverhead + sizeof(u::Snapshot)];
    const size_t n = usbBuildFrame(buf, sizeof(buf), type, payload, len);
    return n && Serial.availableForWrite() >= static_cast<int>(n) &&
           Serial.write(buf, n) == n;
}

static void usbTask(void*) {
    u::CommandReader parser;
    bool active = false;
    bool sent = false;
    uint32_t lastHeartbeat = 0;
    uint32_t lastSeq = 0;
    uint32_t drops = 0;
    for (;;) {
        // Bound input work so a noisy host can't starve snapshot transmission.
        for (unsigned i = 0; i < 128 && Serial.available() > 0; ++i) {
            const uint32_t now = millis();
            const int byte = Serial.read();
            if (byte < 0) break;
            parser.feed(static_cast<uint8_t>(byte), now,
                [&](uint8_t type, const u::Request& request) {
                    uint32_t session = 0;
                    if (request.version == u::kVersion && type == u::kHelloRequest) {
                        active = false;
                        session = esp_random();
                        portENTER_CRITICAL(&gControlLock);
                        gInbox.hello(session);
                        portEXIT_CRITICAL(&gControlLock);
                    }
                    const bool ok = u::dispatch(type, request, gBootId, gBusState, sendUsb, session);
                    if (ok && type == u::kHelloRequest) {
                        active = true;
                        sent = false; // deliver latest complete sweep after HELLO
                        lastHeartbeat = now;
                    } else if (ok && active && type == u::kPing) {
                        lastHeartbeat = now;
                    }
                }, [&](const u::ControlRequest& request) {
                    if (!active || gBusState != u::BusState::Ready) return;
                    portENTER_CRITICAL(&gControlLock);
                    gInbox.accept(request, gBootId, now);
                    portEXIT_CRITICAL(&gControlLock);
                });
        }
        const uint32_t now = millis();
        parser.expire(now);
        if (active && uint32_t(now - lastHeartbeat) >= u::kHeartbeatTimeoutMs)
            {
                active = false;
                portENTER_CRITICAL(&gControlLock);
                gInbox.live = false; gInbox.pending = false; gInbox.cancelled = true;
                portEXIT_CRITICAL(&gControlLock);
            }
        if (active) {
            u::Snapshot snap{};
            bool hasSample;
            portENTER_CRITICAL(&gSnapshotLock);
            hasSample = gHasSample;
            if (hasSample) snap = gSnapshot;
            portEXIT_CRITICAL(&gSnapshotLock);
            if (hasSample && uint32_t(now - snap.uptime_ms) < u::kHeartbeatTimeoutMs &&
                (!sent || snap.seq != lastSeq)) {
                // A missed sweep is never queued. Count skipped samples only
                // within an active session, plus failed USB writes.
                if (sent) drops += uint32_t(snap.seq - lastSeq - 1);
                snap.tx_drops = drops;
                lastSeq = snap.seq;
                sent = true;
                if (!sendUsb(u::kSnapshot, &snap, sizeof(snap))) ++drops;
            }
        }
        vTaskDelay(pdMS_TO_TICKS(2));
    }
}

void setup() {
    // HWCDC::begin installs the ISR; size the ring before that rather than
    // reallocating a live interrupt-owned buffer. Keep the queue small.
    Serial.setTxBufferSize(512);
    Serial.setTxTimeoutMs(20);
    Serial.begin(115200);
#if defined(RTC_CNTL_USB_CONF_REG) && defined(RTC_CNTL_USB_RESET_DISABLE)
    REG_SET_BIT(RTC_CNTL_USB_CONF_REG, RTC_CNTL_USB_RESET_DISABLE);
#endif
    gBootId = esp_random();
    if (!core_grove::enablePower()) gBusState = u::BusState::GroveError;
    else if (!ftBuilderOk()) gBusState = u::BusState::ChecksumError;
    else {
        gFt.begin(&gBus, kRxPin, kTxPin);
        gBusState = u::BusState::Ready;
    }
    // Like legacy core-s3, USB runs independently on core 0.
    xTaskCreatePinnedToCore(usbTask, "usb19", 4096, nullptr, 2, nullptr, 0);
}

void loop() {
    if (gBusState != u::BusState::Ready) {
        delay(500);
        return;
    }
    driveService();
    static uint32_t seq = 0;
    static uint32_t previous = 0;
    static bool havePrevious = false;
    const uint32_t start = micros();
    u::Snapshot snap{};
    snap.version = u::kVersion;
    snap.boot_id = gBootId;
    snap.seq = ++seq;
    snap.period_us = havePrevious ? uint32_t(start - previous) : 0;
    previous = start;
    havePrevious = true;
    const uint8_t activeMask = gDrive.pollMask();
    for (size_t i = 0; i < ver002::kNodeCount; ++i) {
        const auto& node = ver002::kNodes[i];
        if (activeMask && node.kind == ver002::Kind::Servo && i >= 5) {
            snap.nodes[i].id = node.id;
            snap.nodes[i].status = uint8_t(u::NodeStatus::NotPolled);
            snap.nodes[i].raw = u::kNoPosition;
            continue;
        }
        const auto result = node.kind == ver002::Kind::Foot
            ? ver002::probeFoot(gFt, node, snap.feet[node.channel], [] { gDrive.service(); })
            : ver002::probe(gFt, node);
        // During an active sweep the controller also checks its own fresh
        // feedback. Keep left servos out of the active sweep; feet are read-only.
        if (i < 5 && !(activeMask & (1u << i))) gDrive.observeIdle(i, result);
        const auto status = nodeStatus(result.status);
        auto& sample = snap.nodes[i];
        sample.id = node.id;
        sample.status = static_cast<uint8_t>(status);
        sample.error = result.error;
        sample.raw = u::kNoPosition;
        if (status == u::NodeStatus::Ok && node.kind == ver002::Kind::Servo) {
            sample.raw = result.rawPosition;
            sample.goal = result.goal;
            sample.voltage_dv = result.voltage_dv;
            sample.current_raw = result.current_raw;
            sample.speed_raw = result.speed_raw;
            sample.load_raw = result.load_raw;
            sample.temp_c = result.temp_c;
            sample.torque = result.torque;
            sample.moving = result.moving;
            sample.servo_status = result.servo_status;
        }
        gDrive.service();
        yield();
    }
    snap.drive = gDrive.state;
    snap.uptime_ms = millis();
    snap.scan_us = uint32_t(micros() - start);
    portENTER_CRITICAL(&gSnapshotLock);
    gSnapshot = snap;
    gHasSample = true;
    portEXIT_CRITICAL(&gSnapshotLock);
    delay(activeMask ? 5 : 50);
}
