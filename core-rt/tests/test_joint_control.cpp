#include "fake_joint_bus.hpp"
#include "ver002/v20_transport.hpp"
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

int main() {
#ifdef _WIN32
    _setmode(_fileno(stdin),_O_BINARY);
    _setmode(_fileno(stdout),_O_BINARY);
#endif
    namespace usb = ver002_usb;
    const auto hello = [](uint8_t type, const void* data, size_t bytes) {
        assert(type==usb::kHello && bytes==sizeof(usb::Hello));
        const auto& h=*static_cast<const usb::Hello*>(data);
        assert(h.version==20 && h.capabilities==58 && h.joints==10 && h.nodes==12);
        return true;
    };
    assert(transport20::dispatch(usb::kHelloRequest,{20,1},42,usb::BusState::Ready,hello,123));
    assert(!transport20::dispatch(usb::kHelloRequest,{19,1},42,usb::BusState::Ready,hello,123));
    masks(); faults(); timing();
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
