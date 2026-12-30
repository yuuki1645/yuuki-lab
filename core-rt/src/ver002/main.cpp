/**
 * Ver_002 CoreS3 direct RS485 commissioning, USB v19 (default) or opt-in v20.
 * PORT.B U094: UART1 RX=G8, TX=G9. Loop owns RS485; USB task owns Serial.
 * Only the RS485 loop may control servo SRAM; no EEPROM or CAN.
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
#ifdef VER002_USB_V20
#include "v20_transport.hpp"
namespace wire = transport20;
static wire::MeasuredBus gFt;
static wire::Timing gTiming{};
static joint_control::Inbox<wire::verified> gInbox;
#else
namespace wire = ver002_usb;
static FtBus gFt;
static right_test::Inbox gInbox;
#endif
static u::BusState gBusState = u::BusState::GroveError;
static uint32_t gBootId;
static constexpr int kRxPin = 8;
static constexpr int kTxPin = 9;
static portMUX_TYPE gSnapshotLock = portMUX_INITIALIZER_UNLOCKED;
static wire::Snapshot gSnapshot{};
static bool gHasSample = false;
static portMUX_TYPE gControlLock = portMUX_INITIALIZER_UNLOCKED;
static bool leaseValid();
static uint32_t clockMs() { return millis(); }
#ifdef VER002_USB_V20
static joint_control::Controller<wire::MeasuredBus,decltype(&leaseValid),decltype(&clockMs),
                                 wire::verified> gDrive(gFt,leaseValid,clockMs);
#else
static right_test::Controller<FtBus,decltype(&leaseValid),decltype(&clockMs)> gDrive(gFt,leaseValid,clockMs);
#endif

static bool leaseValid() {
    portENTER_CRITICAL(&gControlLock);
    bool valid = gInbox.valid(millis());
#ifdef VER002_USB_V20
    if (gInbox.pending && gInbox.command.op==uint8_t(u::Op::Stop))
        gDrive.stopRequested(gInbox.stopAt);
#endif
    portEXIT_CRITICAL(&gControlLock);
    return valid;
}
static void driveService() {
    // Process cancellations before allowing another arm. The inbox expires
    // even if no control is active; late leases must not revive it.
    leaseValid();
    gDrive.service();
    wire::ControlRequest cmd{};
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
    uint8_t buf[kUsbFrameOverhead + sizeof(wire::Snapshot)];
    const size_t n = usbBuildFrame(buf, sizeof(buf), type, payload, len);
    return n && Serial.availableForWrite() >= static_cast<int>(n) &&
           Serial.write(buf, n) == n;
}

static void usbTask(void*) {
    wire::CommandReader parser;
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
                    if (request.version == wire::kVersion && type == u::kHelloRequest) {
                        active = false;
                        session = esp_random();
                        portENTER_CRITICAL(&gControlLock);
                        gInbox.hello(session);
                        portEXIT_CRITICAL(&gControlLock);
                    }
                    const bool ok = wire::dispatch(type, request, gBootId, gBusState, sendUsb, session);
                    if (ok && type == u::kHelloRequest) {
                        active = true;
                        sent = false; // deliver latest complete sweep after HELLO
                        lastHeartbeat = now;
                    } else if (ok && active && type == u::kPing) {
                        lastHeartbeat = now;
                    }
                }, [&](const wire::ControlRequest& request) {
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
            wire::Snapshot snap{};
#ifdef VER002_USB_V20
            wire::Timing timing{};
#endif
            bool hasSample;
            portENTER_CRITICAL(&gSnapshotLock);
            hasSample = gHasSample;
            if (hasSample) snap = gSnapshot;
#ifdef VER002_USB_V20
            timing = gTiming;
#endif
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
#ifdef VER002_USB_V20
                else sendUsb(wire::kTiming,&timing,sizeof(timing));
#endif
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
    xTaskCreatePinnedToCore(usbTask, "ver002-usb", 4096, nullptr, 2, nullptr, 0);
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
    wire::Snapshot snap{};
    snap.version = wire::kVersion;
    snap.boot_id = gBootId;
    snap.seq = ++seq;
    snap.period_us = havePrevious ? uint32_t(start - previous) : 0;
    previous = start;
    havePrevious = true;
#ifdef VER002_USB_V20
    uint32_t sampled[ver002::kJointCount]{};
#endif
    const auto activeMask = gDrive.pollMask();
    for (size_t i = 0; i < ver002::kNodeCount; ++i) {
        const auto& node = ver002::kNodes[i];
#ifdef VER002_USB_V20
        // Safety reads precede telemetry. Check lease and service due steps
        // between lower-priority transactions, including the two foot reads.
        ver002::ProbeResult result(ver002::ProbeStatus::InvalidReply);
        if (node.kind==ver002::Kind::Foot) {
            result=ver002::probeFoot(gFt,node,snap.feet[node.channel],[] { gDrive.step(); });
        } else if (!gDrive.cached(i,result,sampled[i])) {
            result=ver002::probe(gFt,node);
            sampled[i]=millis();
            if (wire::verified) gDrive.observeIdle(i,result);
        }
#else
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
#endif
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
#ifdef VER002_USB_V20
        if (i>=ver002::kJointCount || !(activeMask & (1u<<i))) gDrive.step();
        else gDrive.service();
#else
        gDrive.service();
#endif
        yield();
    }
    snap.drive = gDrive.state;
    snap.uptime_ms = millis();
    snap.scan_us = uint32_t(micros() - start);
    portENTER_CRITICAL(&gSnapshotLock);
    gSnapshot = snap;
#ifdef VER002_USB_V20
    gTiming={wire::kVersion,gBootId,snap.seq,gDrive.periodMs,gDrive.peakPeriodMs,
             gFt.failures,gFt.maxUs,gDrive.stopMs,wire::verified,{}};
    for (size_t i=0;i<ver002::kJointCount;++i) {
        const auto age=uint32_t(snap.uptime_ms-sampled[i]);
        gTiming.ageMs[i]=age>65535 ? 65535 : uint16_t(age);
    }
#endif
    gHasSample = true;
    portEXIT_CRITICAL(&gSnapshotLock);
    delay(activeMask ? 5 : 50);
}
