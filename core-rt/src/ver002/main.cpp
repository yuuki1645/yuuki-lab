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
#include "telemetry_schedule.hpp"
#include "ver002_usb.hpp"
#include "right_test.hpp"

namespace u = ver002_usb;
static HardwareSerial gBus(1);
#include "usb_tx.hpp"
namespace wire = transport20;
static wire::MeasuredBus gFt;
static wire::Timing gTiming{};
static wire::Schedule gSchedule{};
static wire::TrackingReport gTracking{};
static wire::ServoConfigReport gConfigs[ver002::kJointCount]{};
static uint16_t gConfigReady=0;
static uint32_t gConfigSession=0;
static feedback::Detail gFeedback{};
static feedback::FaultEvidence gFaultEvidence{};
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
    uint8_t armAttemptsLeft=0, evidenceCopies=0;
    uint32_t lastEvidenceEvent=0, lastEvidenceAt=0;
    bool progressReportPending=false;
    uint32_t usbSession=0, lastExtraAttempt=0, lastTrackingAt=0, lastTrackingSeq=0, lastTrackingFault=0;
    uint16_t configSent=0, lastPauseMask=0;
    bool primaryAccepted=false;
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
                        evidenceCopies=0;
                        usbSession=session; configSent=0; lastTrackingSeq=0;
                        lastTrackingFault=0; lastPauseMask=0; primaryAccepted=false;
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
            wire::Schedule schedule{};
            wire::TrackingReport tracking{};
            feedback::Detail detail{};
            feedback::FaultEvidence evidence{};
            wire::ArmReport report{};
            bool hasSample;
            portENTER_CRITICAL(&gSnapshotLock);
            hasSample = gHasSample;
            if (hasSample) snap = gSnapshot;
            timing = gTiming;
            schedule = gSchedule;
            tracking = gTracking;
            detail = gFeedback;
            if (snap.drive.mode==uint8_t(u::DriveMode::Fault)) evidence = gFaultEvidence;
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
                const bool hasEvidence=snap.drive.mode==uint8_t(u::DriveMode::Fault) &&
                    evidence.eventId && evidence.fault==snap.drive.fault && evidence.ch==snap.drive.fault_ch;
                if (evidence.eventId!=lastEvidenceEvent) {
                    lastEvidenceEvent=evidence.eventId; evidenceCopies=0;
                }
                // Try initial copies on consecutive admitted sweeps, then a slow
                // retry while latched so fault-state diagnostics do not flood USB.
                const bool sendEvidence=hasEvidence && (evidenceCopies<3 || uint32_t(now-lastEvidenceAt)>=1000);
                const wire::FaultEvidence extra{wire::kVersion,gBootId,snap.seq,evidence};
                primaryAccepted=gTx.sweep(Serial,snap,timing,fault ? &diag : nullptr,&schedule,sendEvidence ? &extra : nullptr);
                if (!primaryAccepted) ++drops;
                else {
                    if (sendEvidence && gTx.evidenceAccepted()) {
                        if (evidenceCopies<3) ++evidenceCopies;
                        lastEvidenceAt=now;
                    }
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
                } else if (primaryAccepted && hasSample && tracking.seq==lastSeq &&
                           uint32_t(now-snap.uptime_ms)<u::kHeartbeatTimeoutMs &&
                           uint32_t(now-lastExtraAttempt)>=250) {
                    // All mandatory traffic has priority. Tracking is sampled,
                    // never queued, and only paired with an accepted snapshot.
                    lastExtraAttempt=now;
                    const bool driving=snap.drive.mode!=uint8_t(u::DriveMode::Idle);
                    if (driving && tracking.seq!=lastTrackingSeq &&
                        (uint32_t(now-lastTrackingAt)>=500 || tracking.pausedMask!=lastPauseMask ||
                         tracking.faultEvent!=lastTrackingFault)) {
                        if (gTx.optional(Serial,wire::kTracking,&tracking,sizeof(tracking))) {
                            lastTrackingSeq=tracking.seq; lastTrackingAt=now;
                            lastTrackingFault=tracking.faultEvent; lastPauseMask=tracking.pausedMask;
                        }
                    } else if (!driving) {
                        wire::ServoConfigReport cfg{};
                        bool ready=false;
                        portENTER_CRITICAL(&gSnapshotLock);
                        if (gConfigSession==usbSession) for (unsigned ch=0;ch<ver002::kJointCount;++ch)
                            if ((gConfigReady & ~configSent)&(1u<<ch)) {
                                cfg=gConfigs[ch]; ready=true; break;
                            }
                        portEXIT_CRITICAL(&gSnapshotLock);
                        if (ready && gTx.optional(Serial,wire::kServoConfig,&cfg,sizeof(cfg)))
                            configSent|=1u<<cfg.ch;
                    }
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

static void putNode(wire::Snapshot& snap, wire::TrackingReport& tracking, unsigned i, const ver002::ProbeResult& result) {
    const auto& node=ver002::kNodes[i];
    auto& sample=snap.nodes[i];
    sample.id=node.id;
    sample.status=uint8_t(nodeStatus(result.status));
    sample.error=result.error;
    sample.raw=u::kNoPosition;
    if (i<ver002::kJointCount) { tracking.validMask&=~(1u<<i); tracking.goal67[i]=0; }
    if (result.status==ver002::ProbeStatus::Ok && node.kind==ver002::Kind::Servo) {
        tracking.validMask|=1u<<i;
        tracking.goal67[i]=result.internalGoal;
        sample.raw=result.rawPosition;
        sample.goal=result.goal;
        sample.voltage_dv=result.voltage_dv;
        sample.current_raw=result.current_raw;
        sample.speed_raw=result.speed_raw;
        sample.load_raw=result.load_raw;
        sample.temp_c=result.temp_c;
        sample.torque=result.torque;
        sample.moving=result.moving;
        sample.servo_status=result.servo_status;
    }
}

static uint16_t ageMs(uint32_t now,uint32_t at) {
    const uint32_t age=now-at;
    return age>65535 ? 65535 : uint16_t(age);
}

// Same snapshot/sequence contract and atomic publication to the existing USB
// task. Only the RS485 owner writes the snapshot. No replay or new USB FIFO.
static void publishSnapshot(wire::Snapshot& snap, uint32_t start, uint32_t scanStart,
                            const uint32_t (&sampled)[ver002::kJointCount],
                            const uint32_t (&footAt)[2], wire::Schedule& schedule, wire::TrackingReport& tracking) {
    static uint32_t seq=0, previous=0;
    static bool havePrevious=false;
    snap.version=wire::kVersion;
    snap.boot_id=gBootId;
    snap.seq=++seq;
    snap.period_us=havePrevious ? uint32_t(start-previous) : 0;
    previous=start;
    havePrevious=true;
    snap.drive=gDrive.state;
    snap.uptime_ms=millis();
    snap.scan_us=uint32_t(micros()-scanStart);
    schedule.version=wire::kVersion;
    schedule.boot=gBootId;
    schedule.seq=snap.seq;
    schedule.publishUs=uint32_t(micros()-start);
    schedule.sweeps=gDrive.completedSweeps();
    for (unsigned ch=0;ch<2;++ch)
        schedule.footAgeMs[ch]=snap.nodes[ver002::kJointCount+ch].status==uint8_t(u::NodeStatus::Ok)
            ? ageMs(snap.uptime_ms,footAt[ch]) : 65535;
    tracking.version=wire::kVersion;
    tracking.boot=gBootId; tracking.seq=snap.seq;
    tracking.pausedMask=gDrive.laggingMask();
    for (unsigned ch=0;ch<ver002::kJointCount;++ch)
        tracking.lagAge[ch]=gDrive.lagAge(ch,snap.uptime_ms);
    tracking.faultCh=255;
    if (snap.drive.mode==uint8_t(u::DriveMode::Fault)) {
        tracking.faultEvent=gDrive.faultEvidence.eventId;
        tracking.faultCh=gDrive.faultEvidence.ch;
        tracking.faultValid=gDrive.faultInternalGoalValid;
        tracking.faultGoal67=gDrive.faultInternalGoal;
    }
    portENTER_CRITICAL(&gSnapshotLock);
    gSnapshot=snap;
    gTracking=tracking;
    gFeedback=gDrive.feedbackFault;
    if (snap.drive.mode==uint8_t(u::DriveMode::Fault)) gFaultEvidence=gDrive.faultEvidence;
    gArmTiming=gDrive.armTiming;
    gTiming={wire::kVersion,gBootId,snap.seq,gDrive.periodMs,gDrive.peakPeriodMs,
             gFt.failures,gFt.maxUs,gDrive.stopMs,gDrive.faultDetail,{}};
    for (unsigned i=0;i<ver002::kJointCount;++i)
        gTiming.ageMs[i]=ageMs(snap.uptime_ms,sampled[i]);
    gSchedule=schedule;
    gHasSample=true;
    portEXIT_CRITICAL(&gSnapshotLock);
}

// Read one configuration block within the existing idle sleep budget only.
// No torque-enabled, fault, arming, or unconfirmed-OFF read; no write path.
static void readIdleConfig(const wire::Snapshot& snap) {
    if (snap.drive.mode!=uint8_t(u::DriveMode::Idle) || snap.drive.unconfirmed) return;
    for (unsigned ch=0;ch<ver002::kJointCount;++ch)
        if (snap.nodes[ch].status!=uint8_t(u::NodeStatus::Ok) || snap.nodes[ch].torque!=0) return;
    uint32_t session;
    bool allowed;
    portENTER_CRITICAL(&gControlLock);
    session=gInbox.session;
    allowed=gInbox.connected && !gInbox.pending && !gInbox.live && !gInbox.held;
    portEXIT_CRITICAL(&gControlLock);
    if (!allowed) return;
    unsigned ch=0;
    portENTER_CRITICAL(&gSnapshotLock);
    if (gConfigSession!=session) { gConfigSession=session; gConfigReady=0; }
    while (ch<ver002::kJointCount && (gConfigReady&(1u<<ch))) ++ch;
    portEXIT_CRITICAL(&gSnapshotLock);
    if (ch==ver002::kJointCount) return;
    wire::ServoConfigReport cfg{};
    cfg.version=wire::kVersion; cfg.boot=gBootId; cfg.session=session; cfg.ch=ch;
    // Packed wire member is copied from an aligned local array.
    uint8_t bytes[ver002::kConfigLength]{}, error=0;
    cfg.status=uint8_t(ver002::readServoConfig(static_cast<FtBus&>(gFt),ver002::kNodes[ch],bytes,error));
    cfg.error=error; cfg.uptime=millis();
    memcpy(cfg.bytes,bytes,sizeof(bytes));
    portENTER_CRITICAL(&gSnapshotLock);
    gConfigs[ch]=cfg; gConfigReady|=1u<<ch;
    portEXIT_CRITICAL(&gSnapshotLock);
}

void loop() {
    if (gBusState != u::BusState::Ready) {
        delay(500);
        return;
    }
    const uint32_t start=micros();
    driveService();
    const uint32_t scanStart=micros();
    wire::Schedule schedule{};
    schedule.controlUs=uint32_t(scanStart-start);
    static uint32_t lastPublishedSweep=0;
    static unsigned firstFoot=0;
    // Never starve healthy feet under sustained bus load: after two windows
    // with deferred work, use the original fully serviced poll path once.
    // This is a scheduling policy, not a changed monitoring/fault threshold.
    static unsigned partialWindows=0;
    constexpr auto all=ver002::JointMask((1u<<ver002::kJointCount)-1);
    if (gDrive.pollMask()==all) {
        // A complete successful feedback pass (or verified ARM) is now the
        // publication trigger. Do not emit repeated joint data when step()
        // returns before its existing minimum interval.
        if (gDrive.completedSweeps()==lastPublishedSweep) {
            delay(1);
            return;
        }
        if (partialWindows<2) {
            wire::Snapshot snap{};
            wire::TrackingReport tracking{};
            uint32_t sampled[ver002::kJointCount]{}, footAt[2]{};
            const auto window=ver002::pollFootWindow(gFt,firstFoot,
                [&] { return gDrive.backgroundFits(ver002::kBackgroundReserveMs); },
                [&] { gDrive.service(); }, clockMs);
            firstFoot^=1;
            schedule.footPathUs=uint32_t(micros()-scanStart);
            schedule.footReads=window.reads;
            for (unsigned ch=0;ch<2;++ch) {
                const unsigned i=ver002::kJointCount+ch;
                const auto& foot=window.feet[ch];
                if (foot.finished) {
                    putNode(snap,tracking,i,foot.result);
                    snap.feet[ch]=foot.sample;
                    footAt[ch]=foot.at;
                } else {
                    snap.nodes[i].id=ver002::footId(ch);
                    snap.nodes[i].status=uint8_t(u::NodeStatus::NotPolled);
                    snap.nodes[i].raw=u::kNoPosition;
                    schedule.footDeferred|=uint8_t(1u<<ch);
                }
            }
            // Read the final validated cache AFTER executing the bounded foot
            // transactions. If a deadline/lease/stop is detected, do not publish
            // the previous active state or its potentially energized readings.
            gDrive.service();
            bool ready=gDrive.pollMask()==all;
            for (unsigned i=0;i<ver002::kJointCount && ready;++i) {
                ver002::ProbeResult result(ver002::ProbeStatus::InvalidReply);
                ready=gDrive.cached(i,result,sampled[i]);
                if (ready) putNode(snap,tracking,i,result);
            }
            gDrive.service();
            if (ready && gDrive.pollMask()==all) {
                schedule.fast=1;
                partialWindows=schedule.footDeferred ? partialWindows+1 : 0;
                lastPublishedSweep=gDrive.completedSweeps();
                publishSnapshot(snap,start,scanStart,sampled,footAt,schedule,tracking);
                delay(1);
                return;
            }
            // The controller's original deadline and stop/readback paths remain
            // authoritative. Fall through to real idle/fault feedback, not a replay.
        }
    }

    partialWindows=0;
    // Existing per-node path for idle, partial selection, fault/stop and
    // periodic full-axis foot fallback. OFF confirmation retains fresh reads.
    wire::Snapshot snap{};
    wire::TrackingReport tracking{};
    uint32_t sampled[ver002::kJointCount]{}, footAt[2]{};
    const auto activeMask=gDrive.pollMask();
    schedule.footDeferred=0;
    const uint32_t legacyScan=micros();
    for (size_t i=0;i<ver002::kNodeCount;++i) {
        const auto& node=ver002::kNodes[i];
        ver002::ProbeResult result(ver002::ProbeStatus::InvalidReply);
        if (node.kind==ver002::Kind::Foot) {
            const uint32_t footStart=micros();
            ++schedule.footReads;
            result=ver002::probeFoot(gFt,node,snap.feet[node.channel],[&] {
                ++schedule.footReads;
                gDrive.step();
            });
            footAt[node.channel]=millis();
            schedule.footPathUs+=uint32_t(micros()-footStart);
        } else if (!gDrive.cached(i,result,sampled[i])) {
            result=ver002::probe(gFt,node);
            sampled[i]=millis();
            gDrive.observeIdle(i,result);
        }
        putNode(snap,tracking,i,result);
        if (i>=ver002::kJointCount || !(activeMask & (1u<<i))) gDrive.step();
        else gDrive.service();
        yield();
    }
    // Full-axis fallback can service several complete safety passes while
    // polling feet. Prefer the final verified cache, not the early copy.
    if (activeMask==all && gDrive.pollMask()==all) {
        gDrive.service();
        for (unsigned i=0;i<ver002::kJointCount;++i) {
            ver002::ProbeResult result(ver002::ProbeStatus::InvalidReply);
            if (gDrive.cached(i,result,sampled[i])) putNode(snap,tracking,i,result);
        }
    }
    lastPublishedSweep=gDrive.completedSweeps();
    publishSnapshot(snap,start,legacyScan,sampled,footAt,schedule,tracking);
    const uint32_t idleStart=millis();
    if (!activeMask) readIdleConfig(snap);
    const uint32_t used=millis()-idleStart;
    const uint32_t budget=activeMask ? 5 : 50;
    if (used<budget) delay(budget-used);
}
