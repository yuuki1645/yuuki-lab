/**
 * Ver_002 CoreS3 direct RS485 commissioning, USB v20.
 * PORT.B U094: UART1 RX=G8, TX=G9. Loop owns RS485; USB task owns Serial.
 * Only the RS485 loop may control servo SRAM; no EEPROM or CAN.
 */
#include <Arduino.h>
#include <esp_system.h>
#include <soc/rtc_cntl_reg.h>
#if defined(ARDUINO_USB_MODE) && ARDUINO_USB_MODE && defined(CONFIG_IDF_TARGET_ESP32S3)
#include <hal/usb_serial_jtag_ll.h>
#endif
#include "../grove_power.hpp"
#include "probe.hpp"
#include "imu.hpp"
#include "foot_sample.hpp"
#include "ver002_usb.hpp"
#include "right_test.hpp"

namespace u = ver002_usb;
static HardwareSerial gBus(1);
#include "usb_tx.hpp"
namespace wire = transport20;
static wire::MeasuredBus gFt;
static wire::Timing gTiming{};
static feedback::Detail gFeedback{};
static feedback::ArmTiming gArmTiming{};
static joint_control::Inbox gInbox;
static u::BusState gBusState = u::BusState::GroveError;
static uint32_t gBootId;
static constexpr int kRxPin = 8;
static constexpr int kTxPin = 9;
static portMUX_TYPE gSnapshotLock = portMUX_INITIALIZER_UNLOCKED;
static wire::Snapshot gSnapshot{};
static bool gHasSample = false;
static portMUX_TYPE gControlLock = portMUX_INITIALIZER_UNLOCKED;
static int leaseValid();
static uint32_t clockMs() { return millis(); }
static joint_control::Controller<wire::MeasuredBus,decltype(&leaseValid),decltype(&clockMs)> gDrive(gFt,leaseValid,clockMs);

static int leaseValid() {
    portENTER_CRITICAL(&gControlLock);
    int valid = gInbox.status(millis());
    if (gInbox.pending && gInbox.command.op==uint8_t(u::Op::Stop))
        gDrive.stopRequested(gInbox.stopAt);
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
    gInbox.holdReady = gInbox.held && gDrive.protectiveHold();
    pending = gInbox.pending;
    if (pending) { cmd = gInbox.command; gInbox.pending = false; }
    if (!gDrive.active() && !pending) { gInbox.cancelled = false; gInbox.live = false; gInbox.held = false; gInbox.holdReady = false; }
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

static wire::UsbTx gTx;
static wire::TxProgress gTxProgress;
static uint8_t gLoopCore;
static constexpr int kUsbCore=0;

// The HWCDC ISR owns the ring and hardware FIFO. Only re-arm the same
// IN-empty interrupt used by HWCDC::write(); never call Serial.flush(),
// write dummy bytes, clear interrupts, reset USB, or touch the control inbox.
static bool kickUsbTx() {
#if defined(ARDUINO_USB_MODE) && ARDUINO_USB_MODE && defined(CONFIG_IDF_TARGET_ESP32S3)
    if (!Serial.isPlugged()) return false;
    static portMUX_TYPE kickLock=portMUX_INITIALIZER_UNLOCKED;
    portENTER_CRITICAL(&kickLock);
    // A writable FIFO is empty/available; flushing it can prompt the host
    // to complete an IN transaction. Never flush a FIFO still owned by USB.
    if (usb_serial_jtag_ll_txfifo_writable())
        usb_serial_jtag_ll_txfifo_flush();
    usb_serial_jtag_ll_ena_intr_mask(USB_SERIAL_JTAG_INTR_SERIAL_IN_EMPTY);
    portEXIT_CRITICAL(&kickLock);
    return true;
#else
    return false; // host tests and other USB implementations
#endif
}
static void initUsb() {
    // HWCDC::begin allocates its ISR on the calling CPU. Initialize from
    // the pinned USB task, not Arduino setup()/the RS485 loop.
    size_t capacity=Serial.setTxBufferSize(wire::kRingBytes);
    if (!capacity) capacity=Serial.setTxBufferSize(wire::kQueueBudget);
    gTx.begin(capacity);
    Serial.setTxTimeoutMs(20);
    Serial.begin(115200);
#if defined(RTC_CNTL_USB_CONF_REG) && defined(RTC_CNTL_USB_RESET_DISABLE)
    REG_SET_BIT(RTC_CNTL_USB_CONF_REG, RTC_CNTL_USB_RESET_DISABLE);
#endif
    gTxProgress.begin(wire::kVersion,gBootId,uint8_t(xPortGetCoreID()),gLoopCore);
}
static bool sendUsb(uint8_t type, const void* payload, uint16_t len) {
    return gTx.single(Serial,type,payload,len);
}

static void usbTask(void*) {
    initUsb();
    wire::CommandReader parser;
    bool active = false;
    bool sent = false;
    uint32_t lastHeartbeat = 0;
    uint32_t lastSeq = 0, imuSeq = 0;
    uint32_t drops = 0;
    uint32_t lastArm=0, lastReport=0, lastTxAttempt=0;
    uint8_t lastFault=0;
    uint8_t armAttemptsLeft=0;
    bool progressReportPending=false;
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
                        gTxProgress.idle();
                        progressReportPending=false;
                        session = esp_random();
                        portENTER_CRITICAL(&gControlLock);
                        gInbox.hello(session);
                        portEXIT_CRITICAL(&gControlLock);
                    }
                    const bool ok = wire::dispatch(type, request, gBootId, gBusState, sendUsb, session);
                    if (ok && type == u::kHelloRequest) {
                        waist::Batch prior{};
                        if (waist::take(prior, imuSeq)) imuSeq = prior.sequence;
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
                gInbox.hello(gInbox.session); // preserve an already queued STOP, latch hold
                gInbox.connected = false;
                portEXIT_CRITICAL(&gControlLock);
            }
        if (active) {
            wire::Snapshot snap{};
            wire::Timing timing{};
            feedback::Detail detail{};
            wire::ArmReport report{};
            bool hasSample;
            portENTER_CRITICAL(&gSnapshotLock);
            hasSample = gHasSample;
            if (hasSample) snap = gSnapshot;
            timing = gTiming;
            detail = gFeedback;
            report.metrics = gArmTiming;
            portEXIT_CRITICAL(&gSnapshotLock);
            if (hasSample && uint32_t(now - snap.uptime_ms) < u::kHeartbeatTimeoutMs &&
                (!sent || snap.seq != lastSeq)) {
                // A missed sweep is never queued. Count skipped samples only
                // within an active session, plus failed USB writes.
                if (sent) drops += uint32_t(snap.seq - lastSeq - 1);
                snap.tx_drops = drops;
                lastSeq = snap.seq;
                sent = true;
                armAttemptsLeft=0;
                const bool fault=snap.drive.fault==uint8_t(u::Fault::Feedback) && detail.bits;
                const auto diag=wire::diagnostic(gBootId,snap.seq,detail);
                if (!gTx.sweep(Serial,snap,timing,fault ? &diag : nullptr)) ++drops;
                else {
                    if (report.metrics.mask && snap.drive.mode!=uint8_t(u::DriveMode::Idle) &&
                        (lastArm!=report.metrics.request || lastFault!=snap.drive.fault ||
                         uint32_t(now-lastReport)>=1000)) armAttemptsLeft=3;
                }
            } else if (armAttemptsLeft && hasSample && snap.seq==lastSeq) {
                // Use a later USB tick, never block the control loop or crowd out
                // the fault packet. A newer sweep supersedes these attempts.
                --armAttemptsLeft;
                report.version=wire::kVersion;
                report.boot=gBootId;
                report.seq=lastSeq;
                if (sendUsb(wire::kArmTiming,&report,sizeof(report))) {
                    armAttemptsLeft=0;
                    lastArm=report.metrics.request;
                    lastFault=snap.drive.fault;
                    lastReport=now;
                }
            } else {
                waist::Batch batch{};
                if (waist::take(batch, imuSeq)) {
                    if (sendUsb(waist::kFrame, &batch, sizeof(batch))) imuSeq = batch.sequence;
                } else if (sent && uint32_t(now-lastTxAttempt)>=1000) {
                    lastTxAttempt=now;
                    if (gTx.report(Serial,gBootId,lastSeq,drops)) progressReportPending=true;
                } else if (progressReportPending && gTxProgress.counters().pendingBytes<=32) {
                    // Separate optional report: preserve the v20 0x27 layout.
                    const auto& progress=gTxProgress.counters();
                    if (sendUsb(wire::kUsbProgress,&progress,sizeof(progress))) progressReportPending=false;
                }
            }
        }
        // Service independent of incoming PING, after RX and primary TX.
        // No change to the lease, heartbeat, scan loop or queue limits.
        if (active) {
            const auto& tx=gTx.counters();
            gTxProgress.service(millis(),tx.capacity,Serial.availableForWrite(),
                                tx.acceptedBytes,true,kickUsbTx);
        } else {
            gTxProgress.idle();
            progressReportPending=false;
        }
        vTaskDelay(pdMS_TO_TICKS(2));
    }
}

void setup() {
    gLoopCore=uint8_t(xPortGetCoreID());
    gBootId = esp_random();
    if (!core_grove::enablePower()) gBusState = u::BusState::GroveError;
    else if (!ftBuilderOk()) gBusState = u::BusState::ChecksumError;
    else {
        gFt.begin(&gBus, kRxPin, kTxPin);
        gBusState = u::BusState::Ready;
    }
    // Like legacy core-s3, USB runs independently on core 0.
    xTaskCreatePinnedToCore(usbTask, "ver002-usb", 4096, nullptr, 2, nullptr, kUsbCore);
    if (gBusState == u::BusState::Ready)
        xTaskCreatePinnedToCore(waist::sampleTask, "waist-imu", 4096, &gBootId, 1, nullptr, 0);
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
    uint32_t sampled[ver002::kJointCount]{};
    const auto activeMask = gDrive.pollMask();
    for (size_t i = 0; i < ver002::kNodeCount; ++i) {
        const auto& node = ver002::kNodes[i];
        // Safety reads precede telemetry. Check lease and service due steps
        // between lower-priority transactions, including the two foot reads.
        ver002::ProbeResult result(ver002::ProbeStatus::InvalidReply);
        if (node.kind==ver002::Kind::Foot) {
            result=ver002::probeFoot(gFt,node,snap.feet[node.channel],[] { gDrive.step(); });
        } else if (!gDrive.cached(i,result,sampled[i])) {
            result=ver002::probe(gFt,node);
            sampled[i]=millis();
            gDrive.observeIdle(i,result);
        }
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
        if (i>=ver002::kJointCount || !(activeMask & (1u<<i))) gDrive.step();
        else gDrive.service();
        yield();
    }
    snap.drive = gDrive.state;
    snap.uptime_ms = millis();
    snap.scan_us = uint32_t(micros() - start);
    portENTER_CRITICAL(&gSnapshotLock);
    gSnapshot = snap;
    gFeedback = gDrive.feedbackFault;
    gArmTiming = gDrive.armTiming;
    gTiming={wire::kVersion,gBootId,snap.seq,gDrive.periodMs,gDrive.peakPeriodMs,
             gFt.failures,gFt.maxUs,gDrive.stopMs,gDrive.faultDetail,{}};
    for (size_t i=0;i<ver002::kJointCount;++i) {
        const auto age=uint32_t(snap.uptime_ms-sampled[i]);
        gTiming.ageMs[i]=age>65535 ? 65535 : uint16_t(age);
    }
    gHasSample = true;
    portEXIT_CRITICAL(&gSnapshotLock);
    delay(activeMask ? 5 : 50);
}
