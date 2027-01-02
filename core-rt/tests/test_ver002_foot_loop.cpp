// Actual production setup()/loop() on a simulated single UART bus.
#include <cassert>
#include <cstdio>
#include <vector>
#include "ver002/main.cpp"

#ifdef VER002_SIMULATED_BUS
#include "fake_joint_bus.hpp"
static FakeBus<10> fullBus;
static bool allAxes=false;
static unsigned safetyReads=0;
#endif
HardwareSerial Serial(0);
TwoWire Wire1, Wire;
static bool rightOnline = true, leftOnline = false, rightAdc = true;
static std::vector<unsigned> readIds, readRegs;
static uint16_t goal = 0, speed = 0, torqueLimit = 0;
static uint8_t torque = 0, acc = 0;
static bool allowDrive = false;
static unsigned configReads=0;

static void respond(HardwareSerial& uart, const uint8_t* tx, size_t n) {
    uint8_t buf[64]; memcpy(buf, tx, n);
    FtPacket packet{};
    assert(ftTakePacket(buf, &n, &packet) && n == 0);
    const auto* node = ver002::findNode(packet.id);
    assert(node);
    uint8_t data[32]{}, len = 0, error = 0;
#ifdef VER002_SIMULATED_BUS
    if (allAxes && node->kind==ver002::Kind::Servo) {
        if (packet.inst==kFtRead && packet.data[0]==ver002::kConfigStart) {
            assert(!gDrive.active() && packet.data[1]==ver002::kConfigLength);
            for (auto t:fullBus.torque) assert(t==0);
            ++configReads;
            data[12]=32;
            advanceBusUs(5600);
            uart.inject(buf,ftBuild(buf,packet.id,0,data,ver002::kConfigLength));
            return;
        }
        const bool feedback=packet.inst==kFtRead && packet.data[0]==kFtRegFeedbackBlock;
        if (feedback) ++safetyReads;
        advanceBusUs(feedback ? 5600 : 2300);
        FtPacket reply{};
        assert(fullBus.transact(packet.id,packet.inst,packet.data,packet.len,&reply));
        uart.inject(buf,ftBuild(buf,packet.id,reply.inst,reply.data,reply.len));
        return;
    }
#endif
    if (packet.inst == kFtWrite) {
        // Only the explicit right-axis arm/stop below can generate writes.
        assert(allowDrive && packet.id == 11);
        unsigned v = packet.len == 2 ? packet.data[1] : ftU16Le(packet.data+1);
        switch (packet.data[0]) {
            case kFtRegTorqueLimit: torqueLimit = v; break;
            case kFtRegSpeed: speed = v; break;
            case kFtRegAcc: acc = v; break;
            case kFtRegGoal: assert(v == 2048); goal = v; torque = 1; break;
            case kFtRegTorque: assert(v == 0); torque = 0; break;
            default: assert(false);
        }
        uart.inject(buf, ftBuild(buf, packet.id, 0, nullptr, 0));
        return;
    }
    assert(packet.inst == kFtRead && packet.len == 2);
    readIds.push_back(packet.id);
    readRegs.push_back(packet.data[0]);
    if (node->kind == ver002::Kind::Servo) {
        auto put = [&](unsigned i, uint16_t v) { data[i] = uint8_t(v); data[i+1] = uint8_t(v >> 8); };
        len = packet.data[1];
        if (packet.data[0] == kFtRegFeedbackBlock && len == kFtFeedbackBlockLen) {
            assert(len == kFtFeedbackBlockLen);
            put(16,2048);
            data[22] = 120;
            put(27,2050);
            if (packet.id == 11) { data[0] = torque; put(2,goal); data[1]=acc; put(6,speed); put(8,torqueLimit); }
        } else if (packet.data[0]==ver002::kConfigStart) {
            assert(torque==0 && !gDrive.active() && len==ver002::kConfigLength);
            ++configReads;
            data[12]=32;
        } else {
            assert(allowDrive && packet.id == 11);
            switch (packet.data[0]) {
                case right_test::kModeReg: data[0] = 0; break;
                case kFtRegTorqueLimit: put(0,torqueLimit); break;
                case kFtRegSpeed: put(0,speed); break;
                case kFtRegAcc: data[0] = acc; break;
                case kFtRegTorque: data[0] = torque; break;
                default: assert(false);
            }
        }
    } else {
        if (packet.id == 19 ? !rightOnline : !leftOnline) return;
#ifdef VER002_SIMULATED_BUS
        if (allAxes) advanceBusUs(2900);
#endif
        if (packet.data[0] == ver002::kFootIdentityReg) {
            uint8_t identity[ver002::kFootIdentityLen];
            ver002::footIdentity(packet.id, identity);
            memcpy(data, identity, sizeof(identity));
            len = ver002::kFootIdentityLen;
        } else {
            assert(packet.data[0] == ver002::kFootVoltageReg && packet.data[1] == 8);
            if (packet.id == 19 && !rightAdc) error = ver002::kFootUnavailable;
            else {
                const uint16_t mv[] = {uint16_t(packet.id == 19 ? 1000 : 500), 0, 2358, 4500};
                for (unsigned i=0;i<4;++i) {
                    data[2*i] = uint8_t(mv[i]);
                    data[2*i+1] = uint8_t(mv[i] >> 8);
                }
                len = 8;
            }
        }
    }
    const size_t count = ftBuild(buf, packet.id, error, data, len);
    uart.inject(buf, count);
}
int main() {
    setup();
#if defined(ARDUINO_USB_MODE) && ARDUINO_USB_MODE && defined(CONFIG_IDF_TARGET_ESP32S3)
    // The host task stub does not schedule tasks; call init on the USB core.
    assert(gLoopCore==1);
    simulatedCore()=0;
    initUsb();
    assert(gTxProgress.counters().initCore==0 && gTxProgress.counters().loopCore==1);
    assert(gTx.counters().capacity==2048);
    assert(!kickUsbTx() && usb_ll_test::enables==0 && usb_ll_test::flushes==0);
    Serial.plugged=true;
    usb_ll_test::writable=false;
    assert(kickUsbTx() && usb_ll_test::enables==1 && usb_ll_test::flushes==0);
    usb_ll_test::writable=true;
    assert(kickUsbTx() && usb_ll_test::enables==2 && usb_ll_test::flushes==1);
    Serial.plugged=false;
    simulatedCore()=1;
#endif
    assert(gBusState == u::BusState::Ready);
    HardwareSerial::uart1()->onWrite = respond;
    loop();
    assert(gHasSample && gSnapshot.version == wire::kVersion);
    assert(readIds == (std::vector<unsigned>{11,12,13,14,15,21,22,23,24,25,19,19,29}));
    assert(readRegs[10] == 0 && readRegs[11] == 0x10 && readRegs[12] == 0);
    assert(gSnapshot.nodes[10].status == uint8_t(u::NodeStatus::Ok));
    assert(gSnapshot.nodes[11].status == uint8_t(u::NodeStatus::Timeout));
    assert(gSnapshot.feet[0].grams[0] == 70 && gSnapshot.feet[0].saturated_mask == 8);
    assert(gSnapshot.feet[1].grams[0] == 0);
    leftOnline = true; rightAdc = false;
    loop();
    assert(gSnapshot.nodes[10].status == uint8_t(u::NodeStatus::DeviceError));
    assert(gSnapshot.nodes[10].error == ver002::kFootUnavailable);
    assert(gSnapshot.feet[0].grams[0] == 0 && gSnapshot.feet[0].saturated_mask == 0);
    assert(gSnapshot.nodes[11].status == uint8_t(u::NodeStatus::Ok));
    assert(gSnapshot.feet[1].mv[0] == 500 && gSnapshot.feet[1].grams[3] == 2000);
    rightAdc = true;
    loop();
    assert(gSnapshot.nodes[10].status == uint8_t(u::NodeStatus::Ok));
    assert(gSnapshot.feet[0].grams[0] == 70);
    rightOnline = false;
    loop();
    assert(gSnapshot.nodes[10].status == uint8_t(u::NodeStatus::Timeout));
    assert(gSnapshot.feet[0].grams[0] == 0 && gSnapshot.feet[1].grams[3] == 2000);
    // A realistic arm/hold/stop using the actual controller and bus loop.
    rightOnline = true;
    allowDrive = true;
    gInbox.hello(456);
    loop(); // idle clears cancellation from HELLO
    assert(configReads==1 && gConfigReady==1 && gConfigs[0].bytes[12]==32);
    assert(gTracking.validMask==1023 && gTracking.goal67[0]==2050);
    const auto idleConfigReads=configReads;
    wire::ControlRequest arm{};
    arm.version=20; arm.request_id=1; arm.boot_id=gBootId; arm.session=456;
    arm.op=uint8_t(u::Op::Arm); arm.mask=1;
    assert(gInbox.accept(arm,gBootId,millis()));
    readIds.clear();
    loop();
    assert(gSnapshot.drive.mode == uint8_t(u::DriveMode::Holding) && torque == 1);
    assert(configReads==idleConfigReads);
    for (unsigned i=0;i<10;++i) assert(gSnapshot.nodes[i].status==uint8_t(u::NodeStatus::Ok));
    assert(gTiming.seq==gSnapshot.seq && gTiming.failures>=2);
    assert(gSnapshot.nodes[10].status == uint8_t(u::NodeStatus::Ok));
    assert(gSnapshot.nodes[11].status == uint8_t(u::NodeStatus::Ok));
    assert(gSnapshot.feet[0].grams[0] == 70 && gSnapshot.feet[1].grams[3] == 2000);
    arm.request_id=2; arm.op=uint8_t(u::Op::Stop); arm.mask=0;
    assert(gInbox.accept(arm,gBootId,millis()));
    loop();
    assert(gSnapshot.drive.mode == uint8_t(u::DriveMode::Idle) && torque == 0);
    for (unsigned i=0;i<12;++i) loop();
    assert(configReads==10 && gConfigReady==1023);
    assert(gConfigs[9].ch==9 && gConfigs[9].session==456);
#ifdef VER002_SIMULATED_BUS
    busClockUs()=uint64_t(millis())*1000;
    timedBus()=true;
    allAxes=true;
    for(unsigned i=0;i<10;++i) {
        fullBus.response[i]=true;
        fullBus.raw[i]=2048;
        fullBus.temp[i]=35;
    }
    loop();
    arm.request_id=3; arm.op=uint8_t(u::Op::Arm); arm.mask=1023;
    assert(gInbox.accept(arm,gBootId,millis()));
    loop();
    for (unsigned i=0;i<12;++i) {
        assert(gSnapshot.nodes[i].status==uint8_t(u::NodeStatus::Ok));
        if (i<10) assert(gSnapshot.nodes[i].torque==1);
    }
    assert(gSnapshot.drive.mask==1023 && gDrive.active());
    assert(gSchedule.fast && gSchedule.seq==gSnapshot.seq);
    // In a healthy steady window, each new publication requires precisely
    // ten fresh safety reads, no repeated full sweep around either foot.
    const unsigned initialReads=safetyReads;
    const unsigned initialConfig=configReads;
    const auto initialSeq=gSnapshot.seq;
    uint32_t leaseId=4, minPeriod=0xffffffffu, maxPeriod=0;
    for(unsigned i=0;i<50;++i) {
        auto lease=arm;
        lease.request_id=leaseId++;
        lease.op=uint8_t(u::Op::Lease);
        lease.mask=0;
        assert(gInbox.accept(lease,gBootId,millis()));
        const auto priorSeq=gSnapshot.seq;
        loop();
        if(gSnapshot.seq!=priorSeq) {
            assert(gSchedule.fast && gSchedule.footReads==4 && !gSchedule.footDeferred);
            assert(gSnapshot.nodes[10].status==uint8_t(u::NodeStatus::Ok));
            assert(gSnapshot.nodes[11].status==uint8_t(u::NodeStatus::Ok));
            assert(gSchedule.footAgeMs[0]<15 && gSchedule.footAgeMs[1]<15);
            if (gSnapshot.seq>initialSeq+1) {
                assert(gSnapshot.period_us<100000);
                if (gSnapshot.period_us<minPeriod) minPeriod=gSnapshot.period_us;
                if (gSnapshot.period_us>maxPeriod) maxPeriod=gSnapshot.period_us;
            }
            for(auto age:gTiming.ageMs) assert(age<125);
        }
    }
    assert(gSnapshot.seq-initialSeq>=20);
    assert(safetyReads-initialReads==10*(gSnapshot.seq-initialSeq));
    assert(configReads==initialConfig);
    fprintf(stderr,"PASS: simulated healthy full-axis snapshot period %lu..%lu us (%lu new snapshots), ten safety reads per published round\n",
            (unsigned long)minPeriod,(unsigned long)maxPeriod,(unsigned long)(gSnapshot.seq-initialSeq));
    for(auto axis:gArmTiming.axis) assert(axis.maxGapMs<125);
    // A missing foot consumes its existing timeout budget. The scheduler
    // defers subsequent background work rather than inventing a valid load.
    rightOnline=false;
    for(unsigned i=0;i<3;++i) {
        auto lease=arm;
        lease.request_id=leaseId++;
        lease.op=uint8_t(u::Op::Lease);
        lease.mask=0;
        assert(gInbox.accept(lease,gBootId,millis()));
        loop();
        assert(gDrive.active());
        assert(gSnapshot.nodes[10].status!=uint8_t(u::NodeStatus::Ok));
        assert(gSnapshot.feet[0].grams[0]==0 && gSchedule.footAgeMs[0]==65535);
    }
    rightOnline=true;
    fullBus.current[9]=231;
    for(unsigned i=0;i<30 && gDrive.active();++i) loop();
    assert(!gDrive.active() && gSnapshot.drive.fault_ch==9);
    for(auto on:fullBus.torque) assert(!on);
    assert(gFeedback.eventId==1 && gFeedback.bits==feedback::Current);
    assert(gFeedback.ch==9 && gFeedback.currentRaw==231 && gFeedback.torque==1);
    fullBus.current[9]=0;
    loop();
    assert(gSnapshot.nodes[9].current_raw==0 && gSnapshot.nodes[9].torque==0);
    assert(gFeedback.currentRaw==231 && gFeedback.torque==1);
#endif
}
