#include "fake_joint_bus.hpp"
#include "ver002/usb_tx.hpp"
#include <cstdio>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

namespace v = ver002_v20;
using ver002_usb::Op;
using Fake=FakeBus<10>;
constexpr auto all = ver002::kAllMask;
static bool live=true;
static uint32_t now=0;
static bool guard(){return live;}
static uint32_t ticks(){return now;}
using Drive=joint_control::Controller<Fake,decltype(&guard),decltype(&ticks)>;
struct Bus : Fake {
    Bus() {
        for(unsigned i=0;i<10;++i) { raw[i]=2048; response[i]=true; temp[i]=35; }
    }
    void stopped() const { for(auto t:torque) assert(t==0); }
};
static v::Command cmd(Op op,unsigned mask=0,unsigned id=1) {
    v::Command c{};
    c.version=20; c.boot_id=42; c.session=123; c.request_id=id;
    c.op=uint8_t(op); c.mask=mask;
    return c;
}

static void masks() {
    Bus locked;
    joint_control::Controller<Fake,decltype(&guard),decltype(&ticks)> safe(locked,guard,ticks);
    safe.execute(cmd(Op::Arm,all+1));
    assert(!safe.active() && locked.writes.empty());
    for(unsigned m=0;m<=65535;++m)
        assert(ver002::validMask(m)==(m>0 && m<=all));
    for(unsigned m=1;m<=all;++m) {
        Bus f; Drive d(f,guard,ticks);
        d.execute(cmd(Op::Arm,m));
        assert(d.active() && d.pollMask()==m);
        for(unsigned i=0;i<10;++i) {
            assert(f.torque[i]==((m>>i)&1));
            assert(f.limit[i]==(f.torque[i] ? 400 : 0));
            assert(d.state.targets[i]==(f.torque[i]?2048:0xffff));
        }
        d.execute(cmd(Op::Plus));
        now+=50; d.step();
        for(unsigned i=0;i<10;++i) if(f.torque[i])
            assert(d.state.targets[i]==(ver002::singleJoint(m)?2070:2048));
        d.execute(cmd(Op::Stop));
        f.stopped(); assert(!d.active() && !d.state.unconfirmed);
        for(auto w:f.writes) assert(m & (1u<<w.ch));
    }
}
static void splitLimits() {
    for (unsigned ch : {2u,7u}) {
        for (unsigned r : {1535u,1536u,1944u,1974u,2026u,2037u,2047u,2048u,3299u,3310u,3311u}) {
            Bus f; Drive d(f,guard,ticks);
            f.raw[ch]=r;
            d.execute(cmd(Op::Arm,all));
            if (r<1536 || r>3310) {
                assert(!d.active() && d.state.fault==uint8_t(ver002_usb::Fault::HoldRange));
                assert(d.faultDetail==r && f.writes.empty());
                continue;
            }
            assert(d.active() && f.goal[ch]==r && d.state.targets[ch]==r);
            now+=50; d.step();
            assert(f.goal[ch]==r); // no automatic correction on ARM
            auto target=cmd(Op::Target,1u<<ch);
            for (unsigned bad : {2047u,3300u,3527u}) {
                target.target=bad;
                assert(!v::valid(target));
                d.execute(target);
                assert(d.state.targets[ch]==r);
            }
            d.execute(cmd(Op::Zero));
            for(unsigned i=0;i<500 && f.raw[ch]!=2048;++i) {
                const auto before=f.raw[ch];
                now+=50; d.step();
                assert(d.active() && right_test::distance(before,f.raw[ch])<=4);
                assert(right_test::distance(f.raw[ch],2048)<=right_test::distance(before,2048));
            }
            assert(f.raw[ch]==2048);
            d.execute(cmd(Op::Stop)); f.stopped();
            f.raw[ch]=1536;
            d.execute(cmd(Op::Arm,1u<<ch));
            assert(d.active() && f.goal[ch]==1536);
            f.raw[ch]=1525; now+=50; d.step(); assert(d.active());
            f.raw[ch]=1524; now+=50; d.step();
            assert(d.state.fault==uint8_t(ver002_usb::Fault::FeedbackRange) && d.faultDetail==1524);
            f.stopped();
            f.raw[ch]=2048; d.service(); assert(d.faultDetail==1524);
            d.execute(cmd(Op::Stop)); assert(!d.faultDetail && !d.state.fault);
        }
        Bus f; Drive d(f,guard,ticks);
        f.raw[ch]=2037;
        d.execute(cmd(Op::Arm,1u<<ch));
        d.execute(cmd(Op::Minus)); assert(d.state.targets[ch]==2037);
        d.execute(cmd(Op::Plus)); assert(d.state.targets[ch]==2059);
        now+=25; d.step();
        d.execute(cmd(Op::Stop)); f.stopped();
        f.raw[ch]=3310;
        d.execute(cmd(Op::Arm,1u<<ch));
        f.raw[ch]=3333; now+=50; d.step(); assert(d.active());
        f.raw[ch]=3334; now+=50; d.step(); f.stopped();
        assert(d.faultDetail==3334 && d.state.fault_ch==ch);
        d.execute(cmd(Op::Stop));
        f.raw[ch]=2026;
        d.execute(cmd(Op::Arm,1u<<ch)); d.execute(cmd(Op::Zero));
        now+=50; d.step(); f.response[ch]=false;
        now+=50; d.step();
        assert(!d.active() && d.state.unconfirmed==(1u<<ch));
        f.response[ch]=true; now+=250; d.service(); f.stopped();
        assert(!d.active() && !d.state.unconfirmed);
    }
    assert(!ver002::validStep(2,2037,2036));
    assert(!ver002::validStep(7,2048,2047));
    assert(!ver002::validStep(7,3302,3303));
}

static void allAxisMargins() {
    for (unsigned ch=0; ch<10; ++ch) {
        const auto c=ver002::kCommandRanges[ch%5];
        const auto h=ver002::kHoldRanges[ch%5];
        const auto f=ver002::kFeedbackRanges[ch%5];
        assert(f.low<h.low && h.low<c.low && c.high<h.high && h.high<f.high);
        for (bool lower : {true,false}) {
            const auto end=lower?c.low:c.high;
            const auto hold=lower?h.low:h.high;
            const auto feedback=lower?f.low:f.high;
            const int delta=lower?-1:1;
            auto target=cmd(Op::Target,1u<<ch);
            target.target=end; assert(v::valid(target));
            target.target=end+delta; assert(!v::valid(target));
            // No torque writes if a stationary initial angle is outside hold.
            {
                Bus bus; Drive d(bus,guard,ticks);
                bus.raw[ch]=hold+delta;
                d.execute(cmd(Op::Arm,all));
                assert(!d.active() && bus.writes.empty());
                assert(d.state.fault==uint8_t(ver002_usb::Fault::HoldRange));
            }
            // Maintain (not snap) the original hold outside command, then
            // explicitly return inside the command window.
            {
                Bus bus; Drive d(bus,guard,ticks);
                bus.raw[ch]=hold; d.execute(cmd(Op::Arm,all));
                assert(d.active() && bus.goal[ch]==hold);
                now+=50; d.step(); assert(bus.goal[ch]==hold && d.active());
                d.execute(target); assert(d.state.targets[ch]==hold);
                d.execute(cmd(Op::Zero));
                for(unsigned i=0;i<1000 && bus.raw[ch]!=2048;++i) {
                    auto before=bus.raw[ch]; now+=50; d.step();
                    assert(d.active() && right_test::distance(before,bus.raw[ch])<=4);
                    assert(right_test::distance(bus.raw[ch],2048)<=right_test::distance(before,2048));
                }
                assert(bus.raw[ch]==2048);
                d.execute(cmd(Op::Stop)); bus.stopped();
            }
            // At the verified hold boundary, feedback may drift to the
            // monitor boundary. One count beyond it still stops every axis.
            {
                Bus bus; Drive d(bus,guard,ticks);
                bus.raw[ch]=hold; d.execute(cmd(Op::Arm,all)); assert(d.active());
                bus.raw[ch]=feedback; now+=50; d.step(); assert(d.active());
                bus.raw[ch]=feedback+delta; now+=50; d.step();
                assert(!d.active() && d.state.fault==uint8_t(ver002_usb::Fault::FeedbackRange));
                assert(d.state.fault_ch==ch && d.faultDetail==unsigned(feedback+delta));
                bus.stopped(); assert(!d.state.unconfirmed);
            }
        }
    }
}

static void independentMotion() {
    // Simultaneous neutral return, including both negative knees.
    {
        Bus f; Drive d(f,guard,ticks);
        const uint16_t initial[]={2057,1553,1944,1879,2086,2026,1577,1974,1954,2039};
        for (unsigned i=0;i<10;++i) f.raw[i]=initial[i];
        d.execute(cmd(Op::Arm,all));
        assert(d.active());
        d.execute(cmd(Op::Zero));
        for (int i=0; i<250 && d.state.mode==2; ++i) { now+=50; d.step(); }
        assert(d.active() && d.state.mode==1);
        for (auto value:f.raw) assert(value==2048);
        d.execute(cmd(Op::Stop)); f.stopped();
    }
    // At neutral roll a missing unrelated ankle is not a motion gate.
    {
        Bus f; Drive d(f,guard,ticks);
        f.response[9]=false;
        d.execute(cmd(Op::Arm,4)); d.execute(cmd(Op::Plus));
        now+=50; d.step(); now+=50; d.step();
        assert(d.active() && f.goal[2]>2048);
        d.execute(cmd(Op::Stop)); f.stopped();
    }
    for (unsigned ch : {0u,5u}) {
        Bus f; Drive d(f,guard,ticks);
        d.execute(cmd(Op::Arm,1u<<ch));
        d.execute(cmd(Op::Minus));
        now+=50; d.step();
        assert(d.active());
        f.response[5-ch]=false; now+=50; d.step();
        assert(d.active() && f.goal[ch]<2048);
        d.execute(cmd(Op::Stop)); f.stopped();
    }
    Bus f; Drive d(f,guard,ticks);
    d.execute(cmd(Op::Arm,all));
    auto batch=cmd(Op::Target,33);
    batch.op=v::kBatchOp;
    for(auto& value:batch.targets) value=0xffff;
    batch.targets[0]=batch.targets[5]=2030;
    d.execute(batch);
    now+=50; d.step(); now+=50; d.step();
    assert(d.active() && f.goal[0]<2048 && f.goal[5]<2048);
    d.execute(cmd(Op::Stop)); f.stopped();
}

static void faults() {
    for(int i=0;i<10;++i) {
        Bus f; Drive d(f,guard,ticks);
        f.failGoalCh=i;
        d.execute(cmd(Op::Arm,all));
        assert(d.state.mode==3 && d.state.fault_ch==i);
        f.stopped();
    }
    Bus f; Drive d(f,guard,ticks);
    f.mode[9]=1;
    d.execute(cmd(Op::Arm,all));
    assert(d.state.mode==3 && f.writes.empty());
    d.execute(cmd(Op::Stop)); f.mode[9]=0;
    d.execute(cmd(Op::Arm,all));
    f.response[9]=false;
    now+=50; d.step();
    assert(d.state.mode==3 && d.state.unconfirmed==512 && f.torque[9]);
    for(unsigned i=0;i<9;++i) assert(!f.torque[i]);
    d.execute(cmd(Op::Arm,1)); assert(!d.active());
    f.response[9]=true; now+=250; d.service(); f.stopped();
    assert(!d.state.unconfirmed && d.state.mode==3);
    d.execute(cmd(Op::Stop)); d.execute(cmd(Op::Arm,all));
    assert(d.active()); live=false; d.service(); live=true;
    assert(d.state.mode==3); f.stopped();
    d.execute(cmd(Op::Stop)); d.execute(cmd(Op::Arm,1));
    f.torque[9]=1;
    d.observeIdle(9,ver002::probe(f,ver002::kNodes[9]));
    assert(d.state.mode==3 && d.state.fault_ch==9); f.stopped();
}

// Synthetic 5 ms full read, 2 ms register transaction, plus background load.
struct TimedBus : Bus {
    bool transact(uint8_t id,uint8_t op,const uint8_t* data,uint8_t n,FtPacket* reply) {
        now += (op==kFtRead && data[1]==31) ? 5 : 2;
        return Bus::transact(id,op,data,n,reply);
    }
};
static void timing() {
    TimedBus f;
    joint_control::Controller<TimedBus,decltype(&guard),decltype(&ticks)> d(f,guard,ticks);
    d.execute(cmd(Op::Arm,all));
    assert(d.active());
    auto move=cmd(Op::Target,512);
    move.target=2100;
    d.execute(move);
    for (unsigned i=0;i<30;++i) {
        now+=25;
        d.step();
        assert(d.active());
    }
    assert(d.peakPeriodMs>=75 && f.raw[9]==2100);
    d.stopRequested(now); now+=10;
    d.execute(cmd(Op::Stop)); f.stopped();
    assert(d.stopMs==50);
    d.execute(cmd(Op::Arm,all)); assert(d.active());
    now+=125;
    d.step();
    assert(!d.active() && d.state.fault==uint8_t(ver002_usb::Fault::Timeout));
    f.stopped();
}

// Exercise the actual mailbox guard (0=stop / 1=drive / 2=hold).
static joint_control::Inbox holdBox;
static int holdGuard(){return holdBox.status(now);}
static void protectiveHold() {
    using HDrive=joint_control::Controller<Fake,decltype(&holdGuard),decltype(&ticks)>;
    Bus f; HDrive d(f,holdGuard,ticks);
    now=0; holdBox=joint_control::Inbox{}; holdBox.hello(123); holdBox.cancelled=false;
    auto accept=[&](v::Command c) { return holdBox.accept(c,42,now); };
    auto service=[&]() {
        d.service();
        holdBox.holdReady=holdBox.held && d.protectiveHold();
        if (holdBox.pending) { auto c=holdBox.command; holdBox.pending=false; d.execute(c); }
        d.step();
    };
    assert(accept(cmd(Op::Arm,all,1))); service(); assert(d.active());
    auto target=cmd(Op::Target,1,2); target.target=2300;
    assert(accept(target)); service();
    for(unsigned i=0;i<17;++i) { now+=50; service(); }
    assert(f.goal[0]>2048 && f.goal[0]<2300);
    uint16_t last=f.goal[0];
    const auto writes=f.writes.size();
    now=900;
    // A late lease and target cannot revive an expired session.
    assert(!accept(cmd(Op::Lease,0,3)));
    assert(!accept(cmd(Op::Resume,0,4))); // bus has not confirmed hold yet
    service();
    assert(d.protectiveHold() && d.state.targets[0]==last && f.writes.size()==writes);
    for(unsigned i=0;i<10;++i) { now+=50; service(); }
    assert(d.protectiveHold() && f.goal[0]==last && f.writes.size()==writes);
    for(auto t:f.torque) assert(t==1);
    // New HELLO must not revive motion or drop torque.
    holdBox.hello(321); service();
    assert(d.protectiveHold());
    assert(!accept(cmd(Op::Resume,0,5))); // old session
    auto resume=cmd(Op::Resume,0,6); resume.session=321;
    assert(accept(resume)); service();
    assert(d.state.mode==uint8_t(ver002_usb::DriveMode::Holding));
    assert(f.goal[0]==last && d.state.targets[0]==last);
    auto hold=cmd(Op::Hold,0,7); hold.session=321;
    assert(accept(hold)); service(); assert(d.protectiveHold());
    // Local feedback watchdog remains authoritative while held.
    f.temp[8]=56; now+=50; service();
    assert(d.state.mode==3 && d.state.fault_ch==8); f.stopped();

    Bus b; HDrive e(b,holdGuard,ticks);
    holdBox=joint_control::Inbox{}; holdBox.hello(123); holdBox.cancelled=false;
    assert(accept(cmd(Op::Arm,all,1))); holdBox.pending=false; e.execute(holdBox.command);
    assert(e.active());
    assert(accept(cmd(Op::Hold,0,2)));
    e.service(); assert(e.protectiveHold());
    assert(accept(cmd(Op::Stop,0,3)));
    assert(!accept(cmd(Op::Resume,0,4)));
    holdBox.hello(999); // queued explicit STOP survives new HELLO
    assert(holdBox.pending && holdBox.command.op==uint8_t(Op::Stop));
    e.execute(holdBox.command); b.stopped();
}

static v::Command receive(size_t n) {
    uint8_t frame[64]{};
    assert(fread(frame,1,n,stdin)==n);
    v::Command c{};
    assert(!v::decode(frame,n-1,c));
    assert(v::decode(frame,n,c));
    transport20::CommandReader parser;
    int delivered=0;
    auto feed=[&](uint8_t byte,uint32_t t) {
        parser.feed(byte,t,[](uint8_t,const ver002_usb::Request&){assert(false);},
                    [&](const v::Command& r){assert(r.mask==c.mask); ++delivered;});
    };
    for(size_t i=0;i<7;++i) feed(frame[i],0);
    for(size_t i=7;i<n;++i) feed(frame[i],201);
    for(size_t i=0;i<n;++i) feed(i==6?uint8_t(frame[i]^1):frame[i],202);
    assert(!delivered);
    for(size_t i=0;i<n;++i) feed(frame[i],203);
    assert(delivered==1);
    ver002_usb::CommandReader old;
    for(size_t i=0;i<n;++i)
        old.feed(frame[i],0,[](uint8_t,const ver002_usb::Request&){assert(false);},
                 [](const ver002_usb::ControlRequest&){assert(false);});
    frame[7]^=1; assert(!v::decode(frame,n,c));
    frame[7]^=1; frame[5]=19;
    auto crc=usbCrc16(frame+2,n-4);
    frame[n-2]=uint8_t(crc); frame[n-1]=uint8_t(crc>>8);
    assert(!v::decode(frame,n,c));
    return c;
}

static void feedbackCases() {
    using namespace feedback;
    ver002::ProbeResult p(ver002::ProbeStatus::Ok);
    p.voltage_dv=100; p.temp_c=55; p.current_raw=230;
    assert(reasons(p,false)==0);
    p.voltage_dv=130; assert(reasons(p,false)==0);
    p.voltage_dv=131; assert(reasons(p,false)==HighVoltage);
    p.voltage_dv=99; p.servo_status=4; p.temp_c=56; p.current_raw=231;
    assert(reasons(p,true)==(LowVoltage|ServoStatus|Temperature|Current|TorqueMismatch));
    for (auto status : {ver002::ProbeStatus::InvalidReply, ver002::ProbeStatus::Timeout,
                        ver002::ProbeStatus::DeviceError}) {
        p.status=status;
        assert(reasons(p,true)==Communication);
    }

    Bus f; Drive d(f,guard,ticks);
    f.raw[7]=2047; f.current[7]=230; f.temp[7]=55;
    d.execute(cmd(Op::Arm,all,45));
    assert(d.active());
    f.current[7]=248; f.temp[7]=56;
    now+=28; d.step();
    f.stopped();
    auto a=d.feedbackFault;
    assert(d.state.fault==uint8_t(ver002_usb::Fault::Feedback));
    assert(d.state.fault_ch==7 && !d.state.unconfirmed && a.bits==(Current|Temperature));
    assert(a.ch==7 && a.requestId==45 && a.phase==uint8_t(Phase::Holding));
    assert(a.torque==1 && a.expected==1 && a.position==2047 && a.currentRaw==248);
    assert(a.elapsedMs==28 && a.detectedMs==now);
    // Repeated idle observations cannot replace the first fault or prevent OFF retries.
    f.torque[2]=1; f.noOff=true;
    ver002::ProbeResult on(ver002::ProbeStatus::Ok); on.torque=1;
    d.observeIdle(2,on);
    assert(d.state.unconfirmed==4 && d.feedbackFault.ch==7);
    f.noOff=false; now+=250; d.service(); f.stopped();
    assert(!d.state.unconfirmed);
    d.execute(cmd(Op::Stop));
    f.torque[2]=1; d.observeIdle(2,on); f.stopped();
    assert(d.feedbackFault.bits==UnexpectedOn && d.feedbackFault.eventId==a.eventId+1);
    d.execute(cmd(Op::Stop));
    f.response[7]=false; d.execute(cmd(Op::Arm,all));
    assert(d.feedbackFault.bits==Communication && d.feedbackFault.phase==uint8_t(Phase::Preflight));
    assert(d.feedbackFault.status==uint8_t(ver002::ProbeStatus::Timeout));
    assert(transport20::diagnostic(42,1,d.feedbackFault).detail.status==5);
}

// Experiment 014 estimates. Full READ and short transaction durations are
// injected independently. The fake implements actual writes and readbacks.
struct CommissionBus : Bus {
    unsigned us=0, calls=0, full=5670, shortUs=2320, jitter=0;
    unsigned lastRead[10]{};
    unsigned badOffset=0, lostAck=0, reads=0;
    std::vector<unsigned> order;
    void advance(unsigned delta) { us+=delta; now=us/1000; }
    bool transact(uint8_t id,uint8_t op,const uint8_t* data,uint8_t n,FtPacket* reply) {
        const bool block=op==kFtRead && data[1]==31;
        ++calls;
        advance((block ? full : shortUs)+(jitter ? (calls*137)%jitter : 0));
        if (!Bus::transact(id,op,data,n,reply)) return false;
        if (block) {
            order.push_back(id);
            for (unsigned ch=0;ch<10;++ch) if (id==ver002::jointId(ch)) lastRead[ch]=now;
            if (id==23 && ++reads==2 && badOffset) reply->data[badOffset]^=1;
        }
        return !(op==kFtWrite && data[0]==lostAck && id==23);
    }
    void preset() {
        for (unsigned ch=0;ch<10;++ch) {
            limit[ch]=joint_control::Profile::torqueLimit; speed[ch]=right_test::kSpeed; acc[ch]=right_test::kAcc;
        }
    }
};
using CommissionDrive=joint_control::Controller<CommissionBus,decltype(&guard),decltype(&ticks)>;
static void commissionCases() {
    for (unsigned warm:{0u,1u}) for (unsigned delay:{25u,27u,30u})
    for (unsigned jitter:{0u,300u}) {
        now=0;
        CommissionBus f;
        if (warm) f.preset();
        f.jitter=jitter;
        CommissionDrive d(f,guard,ticks);
        d.execute(cmd(Op::Arm,all));
        auto a=d.armTiming;
        assert(d.active() && a.completed && a.readbackMask==all && a.transactions==f.calls);
        assert(a.writes==(warm ? 0 : 30) && a.transactions==50+a.writes+a.refreshes);
        assert(a.durationMs==now && a.deadlineMs==125 && a.axis[7].limit==400);
        if (delay==27 && !jitter)
            fprintf(stderr,"ARM warm=%u calls=%u refresh=%u time=%ums\n",warm,f.calls,a.refreshes,now);
        unsigned oldest=0;
        for (unsigned ch=1;ch<10;++ch) if (f.lastRead[ch]<f.lastRead[oldest]) oldest=ch;
        f.order.clear();
        f.advance(delay*1000);
        d.step();
        assert(d.active() && f.order.size()==10);
        assert(f.order.front()==ver002::jointId(oldest));
        for (unsigned i=0;i<8;++i) { f.advance(5000); d.step(); assert(d.active()); }
        for (auto axis:d.armTiming.axis) assert(axis.maxGapMs>0 && axis.maxGapMs<125);
        d.execute(cmd(Op::Stop)); f.stopped();
        // Same MCU, servo 23 restarted and lost just its speed setting.
        f.speed[7]=0; f.writes.clear();
        d.execute(cmd(Op::Arm,all,2));
        assert(d.active() && d.armTiming.writes==1 && f.speed[7]==69);
        d.execute(cmd(Op::Stop)); f.stopped();
    }
    // Upgrade from a previous 25% setup: only the torque limit needs writing.
    // Confirm all ten readbacks and no setting writes on the subsequent ARM.
    {
        now=0;
        CommissionBus f; f.preset();
        for(auto& limit:f.limit) limit=250;
        CommissionDrive d(f,guard,ticks);
        d.execute(cmd(Op::Arm,all));
        assert(d.active() && d.armTiming.completed && d.armTiming.readbackMask==all);
        assert(d.armTiming.writes==10);
        for(unsigned ch=0;ch<10;++ch) {
            assert(f.limit[ch]==400 && d.armTiming.axis[ch].limit==400);
            assert(f.speed[ch]==69 && f.acc[ch]==1);
        }
        unsigned limitWrites=0;
        for(auto w:f.writes) if(w.addr==kFtRegTorqueLimit) {
            assert(w.value==400); ++limitWrites;
        }
        assert(limitWrites==10);
        d.execute(cmd(Op::Stop)); f.stopped();
        d.execute(cmd(Op::Arm,all,2));
        assert(d.active() && d.armTiming.writes==0);
        d.execute(cmd(Op::Stop)); f.stopped();
    }
    for (unsigned fault:{1u,6u,7u,8u,9u,41u,46u,48u}) {
        now=0;
        CommissionBus f;
        if (fault<10) { f.preset(); f.badOffset=fault; }
        else f.lostAck=fault;
        CommissionDrive d(f,guard,ticks);
        d.execute(cmd(Op::Arm,all));
        assert(!d.active() && d.state.fault==uint8_t(ver002_usb::Fault::Register));
        assert(d.state.fault_ch==7 && !d.armTiming.completed);
        for (auto w:f.writes) assert(w.ch!=7 || w.addr!=kFtRegGoal);
        f.stopped();
    }
    for (unsigned gap:{124u,125u,126u}) {
        now=0;
        CommissionBus f; f.full=6000;
        CommissionDrive d(f,guard,ticks);
        d.execute(cmd(Op::Arm,1<<7));
        f.advance((gap-6)*1000);
        d.step();
        if (gap<125) { assert(d.active()); d.execute(cmd(Op::Stop)); }
        else {
            assert(!d.active() && d.armTiming.deadlineAgeMs==gap && d.faultDetail==gap);
            auto diag=transport20::diagnostic(42,2,d.feedbackFault);
            assert(diag.detail.status==4 && diag.detail.position==2048 && diag.detail.torque==1);
        }
        f.stopped();
    }
}

static void diagnosticFrame() {
    Bus f; Drive d(f,guard,ticks);
    d.execute(cmd(Op::Arm,all,45));
    f.current[7]=248; f.temp[7]=56; now+=28; d.step();
    f.stopped();
    auto diag=transport20::diagnostic(42,616,d.feedbackFault);
    uint8_t frame[sizeof(diag)+kUsbFrameOverhead]{};
    size_t n=usbBuildFrame(frame,sizeof(frame),transport20::kFeedbackFault,&diag,sizeof(diag));
    assert(n==sizeof(frame) && fwrite(frame,1,n,stdout)==n);
    transport20::ArmReport report{20,42,616,d.armTiming};
    uint8_t timing[sizeof(report)+kUsbFrameOverhead]{};
    n=usbBuildFrame(timing,sizeof(timing),transport20::kArmTiming,&report,sizeof(report));
    assert(n==sizeof(timing) && fwrite(timing,1,n,stdout)==n);
}

static void txCases() {
    using namespace transport20;
    struct Port {
        int free=2048;
        size_t cap=2048, calls=0;
        std::vector<uint8_t> bytes;
        int availableForWrite() { return free; }
        size_t write(const uint8_t* p,size_t n) {
            ++calls;
            if (n>cap) n=cap;
            bytes.assign(p,p+n);
            return n;
        }
    } port;
    UsbTx tx;
    tx.begin(2048);
    Snapshot snap{};
    Timing timing{};
    FeedbackFault feedback{};
    assert(tx.sweep(port,snap,timing,&feedback));
    assert(port.calls==1 && port.bytes.size()==426);
    assert(fwrite(port.bytes.data(),1,426,stdout)==426);
    port.free=2048-373;
    assert(!tx.sweep(port,snap,timing,nullptr)); // no queue of stale sweeps
    assert(!tx.report(port,42,7,1));
    assert(port.calls==1);
    port.free=2048;
    port.cap=249;
    assert(!tx.sweep(port,snap,timing,nullptr));
    port.cap=313;
    assert(tx.sweep(port,snap,timing,nullptr)); // timing lost, snapshot complete
    port.cap=2048;
    assert(tx.report(port,42,9,2));
    assert(port.calls==4 && port.bytes.size()==116);
    assert(fwrite(port.bytes.data(),1,116,stdout)==116);
    tx.begin(512);
    port.free=372;
    assert(!tx.sweep(port,snap,timing,nullptr));
    port.free=373;
    assert(tx.sweep(port,snap,timing,nullptr));
    assert(port.bytes.size()==373);
    port.free=0;
    assert(!tx.single(port,ver002_usb::kAck,nullptr,0));
    assert(tx.counters().minFree==0 && tx.counters().frames[0].refused==1);
}

static void scheduleFrame() {
    using namespace transport20;
    struct Port {
        int free=2048;
        size_t calls=0;
        std::vector<uint8_t> bytes;
        int availableForWrite() { return free; }
        size_t write(const uint8_t* p,size_t n) { ++calls; bytes.assign(p,p+n); return n; }
    } port;
    UsbTx tx;
    tx.begin(2048);
    Snapshot snap{};
    Timing timing{};
    Schedule schedule{20,42,17,58000,12000,70000,5,{5,65535},1,3,2};
    assert(tx.sweep(port,snap,timing,nullptr,&schedule));
    assert(port.bytes.size()==412 && port.calls==1);
    assert(fwrite(port.bytes.data(),1,port.bytes.size(),stdout)==port.bytes.size());
    // 373 B fits under the original 608 B cap; 412 B does not.
    port.free=2048-235;
    assert(tx.sweep(port,snap,timing,nullptr,&schedule));
    assert(port.bytes.size()==373 && port.calls==2);
    assert(tx.counters().frames[1].refused==0);
}

static void txProgressCases() {
    using namespace transport20;
    TxProgress progress;
    progress.begin(kVersion,42,0,1);
    unsigned calls=0;
    auto kick=[&] { ++calls; return true; };
    // Reproduce experiment 002: 373 bytes accepted and no drain.
    progress.service(100,2048,1675,373,true,kick);
    progress.service(109,2048,1675,373,true,kick);
    assert(calls==0);
    progress.service(110,2048,1675,373,true,kick);
    progress.service(111,2048,1675,373,true,kick);
    assert(calls==1 && progress.counters().stalls==1);
    progress.service(120,2048,1675,373,true,kick);
    assert(calls==2 && progress.counters().maxStallMs==20);
    // Same occupancy but 64 bytes accepted/drained: real progress.
    progress.service(121,2048,1675,437,true,kick);
    progress.service(130,2048,1675,437,true,kick);
    assert(calls==2);
    // Empty, ambiguous, inactive and unplugged never cause a kick.
    progress.service(140,2048,2048,437,true,kick);
    progress.service(150,2048,0,437,true,kick);
    progress.service(160,2048,2049,437,true,kick);
    progress.service(170,2048,1675,437,false,kick);
    progress.service(190,2048,1675,437,false,kick);
    assert(calls==2);
    unsigned unavailable=0;
    auto unplugged=[&] { ++unavailable; return false; };
    progress.service(200,2048,1675,437,true,unplugged);
    progress.service(210,2048,1675,437,true,unplugged);
    progress.service(212,2048,1675,437,true,unplugged);
    assert(unavailable==1 && progress.counters().kicks==2);
    // Clock and accepted byte counters wrap as unsigned counters.
    progress.idle();
    progress.service(0xfffffff9u,2048,1675,0xfffffff0u,true,kick);
    progress.service(3,2048,1675,0xfffffff0u,true,kick);
    assert(calls==3);
    progress.service(4,2048,1675,48,true,kick);
    progress.service(13,2048,1675,48,true,kick);
    assert(calls==3);
    assert(progress.counters().stalls==3);
    assert(progress.counters().pendingBytes==373);
    assert(progress.counters().initCore==0 && progress.counters().loopCore==1);
    uint8_t frame[sizeof(TxProgressReport)+kUsbFrameOverhead];
    const auto n=usbBuildFrame(frame,sizeof(frame),kUsbProgress,&progress.counters(),sizeof(TxProgressReport));
    assert(n==sizeof(frame) && fwrite(frame,1,n,stdout)==n);
}

static void evidenceCases(bool emit=false) {
    using feedback::Cause;
    using feedback::Source;
    using namespace transport20;
    for(unsigned kind=1;kind<=3;++kind) {
        Bus f; Drive d(f,guard,ticks);
        d.execute(cmd(Op::Arm,all,45));
        const auto writes=f.writes.size();
        f.raw[7]=2139; now+=50; d.step(); // exactly 91, not hard fault
        assert(d.active() && f.writes.size()==writes);
        f.raw[7]=kind==1 ? 2048 : 2140;
        if (kind!=2) f.goal[7]=2049;
        now+=50; d.step();
        assert(!d.active()); f.stopped();
        const auto e=d.faultEvidence;
        assert(d.state.fault==uint8_t(ver002_usb::Fault::Following));
        assert(e.cause==kind && e.ch==7 && e.requestId==45);
        assert(e.position==f.raw[7] && e.commanded==2048 && e.target==2048);
        assert(e.torque==1 && e.limit==400 && e.offMask==all && e.followLimit==91 && e.pauseLimit==68);
        assert(e.source==uint8_t(Source::TriggerReply) && e.sampleAgeMs==0);
        assert(d.state.targets[7]==65535 && f.writes.size()==writes+10);
        if(emit && kind==2) {
            FaultEvidence wire{20,42,17,e};
            uint8_t frame[sizeof(wire)+kUsbFrameOverhead];
            auto n=usbBuildFrame(frame,sizeof(frame),kFaultEvidence,&wire,sizeof(wire));
            assert(n==sizeof(frame) && fwrite(frame,1,n,stdout)==n);
        }
        now+=250; d.service();
        assert(d.faultEvidence.eventId==e.eventId && d.faultEvidence.torque==1);
    }
    // While a bounded ramp is active, >68 pauses updates; recovery at
    // exactly 68 clears the timer. A later >68 starts a fresh 4s window.
    {
        Bus b; Drive c(b,guard,ticks);
        c.execute(cmd(Op::Arm,all,46));
        auto req=cmd(Op::Target,1u<<7,47); req.target=2300;
        c.execute(req);
        b.stuck=true;
        for(unsigned i=0;i<100 && !c.laggingMask();++i) { now+=50; c.step(); assert(c.active()); }
        assert(c.laggingMask()==(1u<<7));
        const auto paused=b.goal[7]; const auto writes=b.writes.size();
        assert(paused-b.raw[7]>68 && paused-b.raw[7]<=91);
        for(unsigned i=0;i<100;++i) { now+=25; c.step(); assert(c.active() && b.goal[7]==paused); }
        assert(b.writes.size()==writes);
        b.raw[7]=paused-68; now+=25; c.step();
        assert(c.active() && !c.laggingMask());
        b.raw[7]=b.goal[7]-69; now+=25; c.step();
        assert(c.active() && c.laggingMask()==(1u<<7));
        // The hard limit still bypasses the 4s wait, including during pause.
        b.raw[7]=b.goal[7]-92; now+=25; c.step();
        assert(!c.active() && c.faultEvidence.cause==uint8_t(Cause::HardFollowing));
        assert(c.faultEvidence.followLimit==91 && c.faultEvidence.pauseLimit==68);
        b.stopped();
    }
    Bus f; Drive d(f,guard,ticks);
    d.execute(cmd(Op::Arm,all,46));
    // A former 35-count fault is now below the v20 pause boundary.
    f.raw[7]=2083; now+=50; d.step();
    assert(d.active() && d.laggingMask()==0);
    for(unsigned ms=0;ms<4000;ms+=25) { now+=25; d.step(); assert(d.active() && d.laggingMask()==0); }
    f.raw[7]=2116; now+=50; d.step(); // exactly 68, no pause
    assert(d.active() && d.laggingMask()==0);
    f.raw[7]=2117; now+=25; d.step(); // first >68
    const uint32_t start=now;
    assert(d.laggingMask()==(1u<<7));
    while(uint32_t(now-start)<3975) { now+=25; d.step(); assert(d.active()); }
    now+=25; d.step();
    assert(!d.active()); f.stopped();
    const auto e=d.faultEvidence;
    assert(e.cause==uint8_t(Cause::SustainedLag) && e.lagMs==4000 && e.position==2117);
    assert(e.source==uint8_t(Source::CachedReply) && e.pauseLimit==68);
    assert(d.faultInternalGoalValid && d.faultInternalGoal==2049 && d.laggingMask()==0);
    d.execute(cmd(Op::Stop));
    d.execute(cmd(Op::Arm,all,47));
    f.response[7]=false; now+=50; d.step();
    assert(d.faultEvidence.eventId==e.eventId+1 && d.faultEvidence.status==1);
    assert(d.faultEvidence.sampleAgeMs==0xffffffffu && d.faultEvidence.source==uint8_t(Source::TriggerReply));
    assert(!d.faultInternalGoalValid);
    f.response[7]=true; now+=250; d.service(); f.stopped();

    // An optional new diagnostic must not delay any pre-existing sweep fields.
    struct Port {
        int free=2048;
        size_t cap=2048, calls=0;
        std::vector<uint8_t> bytes;
        int availableForWrite() { return free; }
        size_t write(const uint8_t* p,size_t n) {
            ++calls; if(n>cap) n=cap; bytes.assign(p,p+n); return n;
        }
    } port;
    UsbTx tx; tx.begin(2048);
    Snapshot snap{}; Timing timing{}; FeedbackFault feedback{}; Schedule schedule{};
    FaultEvidence diag{20,42,17,e};
    assert(tx.sweep(port,snap,timing,&feedback,&schedule,&diag));
    assert(port.calls==1 && port.bytes.size()==465+sizeof(diag)+kUsbFrameOverhead && tx.evidenceAccepted());
    port.free=2048-(608-465);
    assert(tx.sweep(port,snap,timing,&feedback,&schedule,&diag));
    assert(port.calls==2 && port.bytes.size()==465 && !tx.evidenceAccepted());
    assert(tx.counters().frames[1].refused==0);
    port.free=2048; port.cap=465;
    assert(tx.sweep(port,snap,timing,&feedback,&schedule,&diag));
    assert(port.bytes.size()==465 && tx.counters().shortWrites==1 && !tx.evidenceAccepted());
    ServoConfigReport config{}; TrackingReport tracking{};
    port.free=2047;
    const auto calls=port.calls;
    assert(!tx.optional(port,kServoConfig,&config,sizeof(config)) && port.calls==calls);
    port.free=2048; port.cap=2048;
    assert(tx.optional(port,kServoConfig,&config,sizeof(config)));
    assert(tx.optional(port,kTracking,&tracking,sizeof(tracking)));
    assert(tx.counters().frames[0].attempts==0);
}
static void pidFrames() {
    using namespace transport20;
    ServoConfigReport cfg{};
    cfg.version=20; cfg.boot=42; cfg.session=123; cfg.uptime=500; cfg.ch=7;
    cfg.bytes[12]=32; cfg.bytes[13]=4; cfg.bytes[14]=2;
    TrackingReport track{};
    track.version=20; track.boot=42; track.seq=17; track.validMask=1023;
    track.pausedMask=1u<<7; track.goal67[7]=2084; track.lagAge[7]=250;
    track.faultCh=255;
    uint8_t frame[128];
    auto n=usbBuildFrame(frame,sizeof(frame),kServoConfig,&cfg,sizeof(cfg));
    assert(n==sizeof(cfg)+kUsbFrameOverhead && fwrite(frame,1,n,stdout)==n);
    n=usbBuildFrame(frame,sizeof(frame),kTracking,&track,sizeof(track));
    assert(n==sizeof(track)+kUsbFrameOverhead && fwrite(frame,1,n,stdout)==n);
}
int main(int argc,char** argv) {
#ifdef _WIN32
    _setmode(_fileno(stdin),_O_BINARY);
    _setmode(_fileno(stdout),_O_BINARY);
#endif
    if (argc>1 && !strcmp(argv[1],"--pid")) { pidFrames(); return 0; }
    if (argc>1 && !strcmp(argv[1],"--evidence")) { evidenceCases(true); return 0; }
    if (argc>1 && !strcmp(argv[1],"--schedule")) { scheduleFrame(); return 0; }
    if (argc>1 && !strcmp(argv[1],"--progress")) { txProgressCases(); return 0; }
    if (argc>1 && !strcmp(argv[1],"--tx")) { txCases(); return 0; }
    if (argc>1) { diagnosticFrame(); return 0; }
    commissionCases();
    feedbackCases();
    evidenceCases();
    namespace usb = ver002_usb;
    const auto hello = [](uint8_t type, const void* data, size_t bytes) {
        assert(type==usb::kHello && bytes==sizeof(usb::Hello));
        const auto& h=*static_cast<const usb::Hello*>(data);
        assert(h.version==20 && h.capabilities==251 && h.joints==10 && h.nodes==12);
        return true;
    };
    assert(transport20::dispatch(usb::kHelloRequest,{20,1},42,usb::BusState::Ready,hello,123));
    assert(!transport20::dispatch(usb::kHelloRequest,{19,1},42,usb::BusState::Ready,hello,123));
    masks(); splitLimits(); allAxisMargins(); independentMotion(); faults(); timing(); protectiveHold();
    auto arm=receive(25), batch=receive(43), target=receive(25);
    joint_control::Inbox box;
    box.hello(123); box.cancelled=false;
    assert(!box.accept(arm,41,0));
    assert(box.accept(arm,42,0));
    Bus f; Drive d(f,guard,ticks);
    d.execute(box.command); box.pending=false;
    assert(!box.accept(arm,42,0));
    assert(box.accept(batch,42,1));
    auto bad=batch; bad.targets[9]=4095;
    d.execute(bad); assert(d.state.targets[0]==2048);
    bad=batch; bad.targets[1]=2048; assert(!v::valid(bad));
    d.execute(box.command); box.pending=false;
    assert(d.state.targets[0]==2100 && d.state.targets[9]==2000);
    assert(box.accept(target,42,2));
    d.execute(box.command); box.pending=false;
    assert(d.state.targets[9]==2010);
    for(unsigned j=0;j<40;++j) { now+=50; d.step(); }
    assert(f.raw[0]==2100 && f.raw[9]==2010);
    assert(box.valid(899) && !box.valid(900));
    assert(!box.accept(cmd(Op::Lease,0,4),42,901));
    assert(box.accept(cmd(Op::Stop,0,5),42,902));
    assert(!box.accept(cmd(Op::Arm,all,6),42,903));
    v::Snapshot snap{}; snap.version=20; snap.drive=d.state;
    assert(fwrite(&snap,1,sizeof(snap),stdout)==sizeof(snap));
    d.execute(box.command); f.stopped();
    Bus fresh; Drive subset(fresh,guard,ticks);
    subset.execute(cmd(Op::Arm,1)); subset.execute(batch);
    assert(subset.state.targets[0]==2048);
    subset.execute(cmd(Op::Stop)); fresh.stopped();
}
