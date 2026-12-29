#include <cassert>
#include <vector>
#include "ver002/right_test.hpp"
namespace r=right_test;
namespace u=ver002_usb;
struct Write { unsigned ch, addr, value; };
struct Fake {
    uint16_t raw[5]{2100,2000,2100,2100,2000}, goal[5]{}, speed[5]{}, limit[5]{};
    uint8_t acc[5]{}, torque[5]{}, mode[5]{}, temp[5]{35,35,35,35,35};
    uint16_t current[5]{};
    uint16_t residual=0;
    bool response[5]{true,true,true,true,true}, stuck=false, lossOnGoal=false, noOff=false;
    int failGoalCh=-1;
    std::vector<Write> writes;
    bool transact(uint8_t id,uint8_t inst,const uint8_t* data,uint8_t len,FtPacket* out) {
        assert(id>=11 && id<=15);
        const unsigned ch=id-11, addr=data[0];
        if(!response[ch]) return false;
        out->id=id; out->inst=0; out->len=0;
        auto put=[&](int pos,uint16_t v){out->data[pos]=uint8_t(v);out->data[pos+1]=uint8_t(v>>8);};
        if(inst==kFtRead) {
            out->len=data[1];
            memset(out->data,0,sizeof(out->data));
            if(addr==40 && data[1]==31) {
                out->data[0]=torque[ch]; put(2,goal[ch]); put(16,raw[ch]);
                out->data[22]=120; out->data[23]=temp[ch]; put(29,current[ch]);
            } else if(addr==r::kModeReg) out->data[0]=mode[ch];
            else if(addr==kFtRegTorque) out->data[0]=torque[ch];
            else if(addr==kFtRegSpeed) put(0,speed[ch]);
            else if(addr==kFtRegTorqueLimit) put(0,limit[ch]);
            else if(addr==kFtRegAcc) out->data[0]=acc[ch];
            else assert(false);
        } else {
            assert(inst==kFtWrite);
            unsigned v=len==2?data[1]:ftU16Le(data+1);
            writes.push_back({ch,addr,v});
            if(addr==kFtRegTorque) { assert(v==0); if(!noOff) torque[ch]=0; }
            else if(addr==kFtRegTorqueLimit) limit[ch]=v;
            else if(addr==kFtRegAcc) acc[ch]=v;
            else if(addr==kFtRegSpeed) speed[ch]=v;
            else if(addr==kFtRegGoal) {
                assert(limit[ch]==r::kTorque && acc[ch]==r::kAcc && speed[ch]==r::kSpeed);
                assert(r::within(ch,v)); goal[ch]=v; torque[ch]=1;
                if(!stuck) raw[ch]=v+residual;
                if(lossOnGoal || int(ch)==failGoalCh) return false; // write applied, ACK lost
            } else assert(false);
        }
        return true;
    }
};
static uint32_t now=0;
static bool lease=true;
static bool guard(){return lease;}
static uint32_t clockFn(){return now;}
using C=r::Controller<Fake,decltype(&guard),decltype(&clockFn)>;
static u::ControlRequest cmd(u::Op op,uint8_t mask=0,uint32_t id=1,uint16_t target=0) {
    return {u::kVersion,id,42,123,uint8_t(op),mask,target};
}
static void advance(C& c,unsigned n=1) {for(unsigned i=0;i<n;++i){now+=50;c.step();}}
static unsigned mode(const C& c){return c.state.mode;}
int main(){
    // Replayed/wrong-session commands, masks, stop priority, lease lapse,
    // and late leases cannot restart motion.
    r::Inbox box;
    assert(!box.accept(cmd(u::Op::Arm,1),42,0));
    box.hello(123); box.cancelled=false;
    assert(!box.accept(cmd(u::Op::Arm,32),42,0));
    assert(!box.accept(cmd(u::Op::Arm,3),42,0));
    auto wrong=cmd(u::Op::Arm,1); wrong.boot_id=43; assert(!box.accept(wrong,42,0));
    wrong=cmd(u::Op::Arm,1); wrong.session=124; assert(!box.accept(wrong,42,0));
    assert(box.accept(cmd(u::Op::Arm,31),42,0));
    assert(!box.accept(cmd(u::Op::Arm,1),42,0));
    assert(!box.accept(cmd(u::Op::Zero,0,2),42,0));
    box.pending=false;
    assert(box.accept(cmd(u::Op::Lease,0,2),42,100));
    assert(!box.accept(cmd(u::Op::Lease,0,3),42,1000));
    assert(!box.valid(1000));
    assert(!box.accept(cmd(u::Op::Arm,1,4),42,1000));
    box.cancelled=false;
    assert(!box.accept(cmd(u::Op::Lease,0,5),42,1000));
    assert(box.accept(cmd(u::Op::Arm,1,6),42,1000));
    assert(box.accept(cmd(u::Op::Stop,0,7),42,1001));
    assert(!box.valid(1001) && box.pending && box.command.op==uint8_t(u::Op::Stop));
    box.hello(124); assert(!box.pending && !box.valid(1002));

    // All five preflight BEFORE any write; negative knee must never energize.
    { Fake f; f.raw[2]=1700; C c(f,guard,clockFn); c.execute(cmd(u::Op::Arm,31));
      assert(mode(c)==3 && c.state.fault==uint8_t(u::Fault::Range) && c.state.fault_ch==2 && f.writes.empty()); }
    { Fake f; f.response[4]=false; C c(f,guard,clockFn); c.execute(cmd(u::Op::Arm,31));
      assert(mode(c)==3 && f.writes.empty()); }
    { Fake f; f.mode[0]=1; C c(f,guard,clockFn); c.execute(cmd(u::Op::Arm,1));
      assert(mode(c)==3 && f.writes.empty()); }
    // Single-axis holding and monotonic neutral trajectory, bounded step.
    { Fake f; C c(f,guard,clockFn); const auto initial=f.raw[0];
      c.execute(cmd(u::Op::Arm,1)); assert(mode(c)==1 && f.goal[0]==initial);
      c.execute(cmd(u::Op::Zero)); assert(mode(c)==2);
      advance(c,200); assert(mode(c)==1 && f.raw[0]==2048);
      unsigned prev=initial;
      for(auto w:f.writes) {assert(w.ch==0); if(w.addr==kFtRegGoal){assert(w.value<=prev && prev-w.value<=r::kMaxStep);prev=w.value;}}
      c.execute(cmd(u::Op::Plus)); advance(c,100); assert(f.raw[0]==2048+r::kJog);
      c.execute(cmd(u::Op::Minus)); advance(c,100); assert(f.raw[0]==2048);
      c.execute(cmd(u::Op::Stop)); assert(mode(c)==0 && f.torque[0]==0 && !c.state.unconfirmed); }
    // Small nonzero residual is not a fault; a new bar target can be set
    // without meeting sub-count settling, including during a reversal.
    { Fake f; C c(f,guard,clockFn); c.execute(cmd(u::Op::Arm,1)); f.residual=6;
      c.execute(cmd(u::Op::Target,1,2,2400)); advance(c,10);
      assert(mode(c)==2 && f.goal[0]>2100 && c.state.targets[0]==2400);
      c.execute(cmd(u::Op::Target,1,3,2000)); advance(c,200);
      assert(mode(c)==1 && f.goal[0]==2000 && f.raw[0]==2006 && f.torque[0]);
      c.execute(cmd(u::Op::Target,2,4,2100)); assert(c.state.targets[1]==u::kNoPosition);
      c.execute(cmd(u::Op::Target,1,5,4095)); assert(c.state.targets[0]==2000);
      c.execute(cmd(u::Op::Zero)); advance(c,100);
      assert(mode(c)==1 && f.goal[0]==2048 && f.raw[0]==2054); }
    // Right-five no left/foot transactions; synchronized completion.
    { Fake f; C c(f,guard,clockFn); c.execute(cmd(u::Op::Arm,31)); assert(mode(c)==1);
      for(unsigned i=0;i<5;++i) assert(f.torque[i] && f.goal[i]==f.raw[i]);
      c.execute(cmd(u::Op::Zero)); advance(c,200); assert(mode(c)==1);
      for(auto pos:f.raw) assert(pos==2048);
      lease=false; c.service(); assert(mode(c)==3 && c.state.fault==uint8_t(u::Fault::Lease));
      for(auto t:f.torque) assert(t==0);
      lease=true; auto count=f.writes.size(); c.execute(cmd(u::Op::Arm,31)); assert(f.writes.size()==count);
      c.execute(cmd(u::Op::Stop)); assert(mode(c)==0); }
    // Mid-arm ACK missing after actual energization; rollback prior axes.
    { Fake f; f.failGoalCh=2; C c(f,guard,clockFn); c.execute(cmd(u::Op::Arm,31));
      assert(mode(c)==3); for(auto t:f.torque) assert(t==0); assert(!c.state.unconfirmed); }
    // Bus loss makes torque-off unconfirmed, then confirmed on return, no rearm.
    { Fake f; C c(f,guard,clockFn); c.execute(cmd(u::Op::Arm,1)); f.response[0]=false;
      advance(c); assert(mode(c)==3 && c.state.unconfirmed==1 && f.torque[0]);
      f.response[0]=true; now+=250; c.service(); assert(!c.state.unconfirmed && !f.torque[0] && mode(c)==3); }
    { Fake f; C c(f,guard,clockFn); c.execute(cmd(u::Op::Arm,1)); f.current[0]=231;
      advance(c); assert(mode(c)==3 && !f.torque[0]); }
    { Fake f; C c(f,guard,clockFn); c.execute(cmd(u::Op::Arm,1)); f.noOff=true;
      c.execute(cmd(u::Op::Stop)); assert(mode(c)==3 && c.state.unconfirmed==1);
      c.execute(cmd(u::Op::Arm,1)); assert(mode(c)==3); }
    { Fake f; C c(f,guard,clockFn); c.execute(cmd(u::Op::Arm,1)); f.stuck=true;
      c.execute(cmd(u::Op::Zero)); advance(c,200);
      assert(mode(c)==3 && c.state.fault==uint8_t(u::Fault::Following) && !f.torque[0]); }
    // Unexpected torque on startup must not be adopted as a live command.
    { Fake f; f.torque[0]=1; C c(f,guard,clockFn); c.observeIdle(0,ver002::probe(f,ver002::kNodes[0]));
      assert(mode(c)==3 && !f.torque[0] && f.writes.size()==1 && f.writes[0].addr==kFtRegTorque); }
    // Lower knee boundary: do not wrap or issue an out-of-range negative jog.
    { Fake f; f.raw[2]=2048; C c(f,guard,clockFn); c.execute(cmd(u::Op::Arm,4));
      c.execute(cmd(u::Op::Minus)); assert(mode(c)==2 && f.torque[2]); advance(c,5); assert(mode(c)==1 && f.raw[2]==2048); }
}
