#pragma once
#include <math.h>
#include "probe.hpp"
#include "ver002_usb.hpp"

// Only this class can issue motion writes. A single RS485 owner calls it;
// input is deliberately not a generic servo/register passthrough.
namespace right_test {
namespace u = ver002_usb;
constexpr uint8_t kRight = 31;
constexpr uint32_t kLeaseMs = 900;
constexpr uint16_t kSpeed = 23; // raw counts/s (~2 deg/s)
constexpr uint16_t kTorque = 100; // 10% of 1000, not a safety-rated torque limit
constexpr uint8_t kAcc = 1;
constexpr uint16_t kFollow = 34; // ~3 degrees
constexpr uint16_t kJog = 22; // ~1.93 degrees
constexpr uint8_t kModeReg = 33; // SMS position mode = 0 (read only)
// Rounded INWARD from the centered URDF's right-side revolute limits.
constexpr uint16_t kMin[] = {1821, 797, 2048, 1821, 1707};
constexpr uint16_t kMax[] = {2560, 2389, 3527, 3072, 2275};
inline bool selection(uint8_t mask) {
    return mask && !(mask & ~kRight) && (mask == kRight || !(mask & (mask - 1)));
}
inline bool within(unsigned ch, uint16_t raw) {
    return ch < 5 && raw >= kMin[ch] && raw <= kMax[ch];
}
inline unsigned distance(uint16_t a, uint16_t b) { return a > b ? a-b : b-a; }

// Owned under a critical section by the USB and bus tasks. A new HELLO or
// STOP invalidates the lease and any pending start. Expiration cannot be
// reversed by a late lease frame. One mailbox, never a motion queue.
struct Inbox {
    uint32_t session = 0, last = 0, lease = 0;
    bool connected = false, seen = false, live = false, pending = false, cancelled = false;
    u::ControlRequest command{};
    void hello(uint32_t id) {
        session = id; connected = true; seen = false; live = false;
        pending = false; cancelled = true;
    }
    bool valid(uint32_t now) {
        if (live && uint32_t(now - lease) >= kLeaseMs) {
            live = false; pending = false; cancelled = true;
        }
        return live && !cancelled;
    }
    bool accept(const u::ControlRequest& r, uint32_t boot, uint32_t now) {
        if (!connected || r.version != u::kVersion || r.boot_id != boot || r.session != session ||
            (seen && (uint32_t(r.request_id - last) == 0 || uint32_t(r.request_id - last) >= 0x80000000u)))
            return false;
        valid(now);
        const auto op = static_cast<u::Op>(r.op);
        if (op == u::Op::Stop && r.mask == 0) {
            live = false; cancelled = true; command = r; pending = true;
        } else if (op == u::Op::Arm && !pending && !live && !cancelled && selection(r.mask)) {
            live = true; lease = now; command = r; pending = true;
        } else if (op == u::Op::Lease && r.mask == 0 && valid(now)) {
            lease = now;
        } else if ((op == u::Op::Zero || op == u::Op::Plus || op == u::Op::Minus) &&
                   r.mask == 0 && !pending && valid(now)) {
            command = r; pending = true;
        } else return false;
        seen = true; last = r.request_id;
        return true;
    }
};

template<class Bus, class Guard, class Clock>
class Controller {
public:
    Controller(Bus& bus, Guard guard, Clock clock) : bus_(bus), guard_(guard), clock_(clock) {
        state.fault_ch = 255;
    }
    u::ControlState state{};
    bool active() const { return state.mode == uint8_t(u::DriveMode::Holding) || state.mode == uint8_t(u::DriveMode::Moving); }
    uint8_t pollMask() const { return active() ? state.mask : 0; }
    // A CoreS3 reboot may leave a servo holding its last goal. Never adopt
    // that old motion. If idle feedback reports energized torque, turn it off
    // and latch a fault. Unknown/missing devices cannot be guaranteed off.
    void observeIdle(unsigned ch,const ver002::ProbeResult& p) {
        if (ch<5 && (!active() || !selected(ch)) && p.status==ver002::ProbeStatus::Ok && p.torque) {
            state.unconfirmed |= 1u<<ch;
            fail(u::Fault::Feedback,ch);
        }
    }
    void service() {
        if (active() && !guard_()) fail(u::Fault::Lease);
        if (state.unconfirmed && uint32_t(clock_()-lastOff_) >= 250) off();
    }
    void execute(const u::ControlRequest& r) {
        state.request_id = r.request_id;
        auto op = static_cast<u::Op>(r.op);
        if (op == u::Op::Stop) {
            if (active()) { state.mode = uint8_t(u::DriveMode::Idle); state.fault = 0; state.fault_ch = 255; }
            else if (!state.unconfirmed) { state.mode = 0; state.fault = 0; state.fault_ch = 255; }
            off();
            if (!state.unconfirmed && !state.fault) state.mask = 0;
            return;
        }
        if (!guard_()) { if (active()) fail(u::Fault::Lease); return; }
        if (op == u::Op::Arm) {
            if (state.mode != 0 || state.unconfirmed || !selection(r.mask)) return;
            arm(r.mask);
            return;
        }
        if (state.mode != uint8_t(u::DriveMode::Holding)) return;
        if (op != u::Op::Zero && op != u::Op::Plus && op != u::Op::Minus) return;
        if (op != u::Op::Zero && state.mask == kRight) return;
        double duration = 0.25;
        for (unsigned ch=0; ch<5; ++ch) if (selected(ch)) {
            auto p = read(ch);
            if (!check(ch,p,true)) return;
            if (p.moving || (p.speed_raw & 0x7fff) || distance(p.rawPosition, goal_[ch]) > 2) {
                fail(u::Fault::NotStationary,ch); return;
            }
            start_[ch] = goal_[ch];
            int target = op == u::Op::Zero ? 2048 : int(goal_[ch]) + (op == u::Op::Plus ? kJog : -int(kJog));
            if (target < kMin[ch] || target > kMax[ch]) { fail(u::Fault::Range,ch); return; }
            target_[ch] = uint16_t(target);
            const double d = distance(start_[ch],target_[ch]);
            // Smoothstep: peak velocity=1.5*d/T, acceleration=6*d/T^2.
            duration = fmax(duration, fmax(1.5*d/22.0, sqrt(6*d/45.0)));
        }
        elapsed_=0; duration_=duration; lastStep_=clock_(); completedAt_=0;
        state.mode = uint8_t(u::DriveMode::Moving);
    }
    void step() {
        service();
        if (!active()) return;
        const auto now = clock_();
        uint32_t dt = now-lastStep_;
        if (dt < 25) return;
        lastStep_=now;
        // Check ALL selected feedback before any new motion write.
        bool settled = true;
        for (unsigned ch=0; ch<5; ++ch) if (selected(ch)) {
            auto p = read(ch);
            if (!check(ch,p,true)) return;
            settled &= distance(p.rawPosition,goal_[ch]) <= 2 && !p.moving && !(p.speed_raw & 0x7fff);
        }
        if (state.mode != uint8_t(u::DriveMode::Moving)) return;
        if (elapsed_ >= duration_) {
            if (settled) { state.mode = uint8_t(u::DriveMode::Holding); return; }
            if (uint32_t(now-completedAt_) >= 2000) fail(u::Fault::Timeout);
            return;
        }
        elapsed_=fmin(duration_,elapsed_+fmin(dt,50u)/1000.0);
        const double t=elapsed_/duration_, s=t*t*(3-2*t);
        for (unsigned ch=0; ch<5; ++ch) if (selected(ch)) {
            const uint16_t next=uint16_t(lround(start_[ch]+(int(target_[ch])-int(start_[ch]))*s));
            if (next == goal_[ch]) continue;
            if (!within(ch,next) || distance(next,goal_[ch])>2) { fail(u::Fault::Range,ch); return; }
            if (!write(ch,kFtRegGoal,next,2)) { fail(guard_()?u::Fault::Register:u::Fault::Lease,ch); return; }
            goal_[ch]=next;
        }
        if (elapsed_ >= duration_) completedAt_=now;
    }
private:
    Bus& bus_;
    Guard guard_;
    Clock clock_;
    uint16_t goal_[5]{}, start_[5]{}, target_[5]{};
    uint32_t lastOff_=0,lastStep_=0,completedAt_=0;
    double elapsed_=0,duration_=0;
    bool selected(unsigned ch) const { return state.mask & (1u<<ch); }
    ver002::ProbeResult read(unsigned ch) { return ver002::probe(bus_,ver002::kNodes[ch]); }
    bool reg(unsigned ch,uint8_t addr,uint16_t value,uint8_t size) {
        uint8_t params[]={addr,size}; FtPacket reply{};
        return bus_.transact(ver002::jointId(ch),kFtRead,params,2,&reply) &&
            reply.id==ver002::jointId(ch) && reply.inst==0 && reply.len==size &&
            (size==1?reply.data[0]:ftU16Le(reply.data))==value;
    }
    bool write(unsigned ch,uint8_t addr,uint16_t value,uint8_t size,bool stopping=false) {
        if (ch>=5 || (!stopping && !guard_())) return false;
        uint8_t params[]={addr,uint8_t(value),uint8_t(value>>8)}; FtPacket reply{};
        return bus_.transact(ver002::jointId(ch),kFtWrite,params,1+size,&reply) &&
            reply.id==ver002::jointId(ch) && reply.inst==0 && reply.len==0;
    }
    bool check(unsigned ch,const ver002::ProbeResult& p,bool enabled) {
        if (!guard_()) { fail(u::Fault::Lease,ch); return false; }
        if (p.status!=ver002::ProbeStatus::Ok || p.servo_status || p.voltage_dv<100 ||
            p.voltage_dv>130 || p.temp_c>55 || p.current_raw>230 || p.torque!=unsigned(enabled)) {
            fail(u::Fault::Feedback,ch); return false;
        }
        if (!within(ch,p.rawPosition)) { fail(u::Fault::Range,ch); return false; }
        if (enabled && (p.goal!=goal_[ch] || distance(p.rawPosition,goal_[ch])>kFollow)) {
            fail(u::Fault::Following,ch); return false;
        }
        return true;
    }
    void arm(uint8_t mask) {
        state.mask=mask;
        // All axes preflight before any write. Require torque off, position mode,
        // valid range and near-stationary feedback. No EEPROM or direction changes.
        for(unsigned ch=0;ch<5;++ch) if(selected(ch)) {
            auto p=read(ch);
            if(!check(ch,p,false)) return;
            if(p.moving || (p.speed_raw&0x7fff)) { fail(u::Fault::NotStationary,ch); return; }
            if(!reg(ch,kModeReg,0,1)) { fail(u::Fault::Register,ch); return; }
        }
        for(unsigned ch=0;ch<5;++ch) if(selected(ch)) {
            // Mark before writing: lost ACK may still have changed the device.
            state.unconfirmed |= 1u<<ch;
            if(!write(ch,kFtRegTorqueLimit,kTorque,2) || !reg(ch,kFtRegTorqueLimit,kTorque,2) ||
               !write(ch,kFtRegAcc,kAcc,1) || !reg(ch,kFtRegAcc,kAcc,1) ||
               !write(ch,kFtRegSpeed,kSpeed,2) || !reg(ch,kFtRegSpeed,kSpeed,2)) {
                fail(guard_()?u::Fault::Register:u::Fault::Lease,ch); return;
            }
            auto p=read(ch);
            if(!check(ch,p,false)) return;
            if(p.moving || (p.speed_raw&0x7fff)) { fail(u::Fault::NotStationary,ch); return; }
            goal_[ch]=p.rawPosition;
            if(!write(ch,kFtRegGoal,goal_[ch],2)) { fail(guard_()?u::Fault::Register:u::Fault::Lease,ch); return; }
            // On this servo the goal write energizes torque. Verify both.
            if(!check(ch,read(ch),true)) return;
        }
        // unconfirmed is only published for stopping, not while intentionally on.
        energized_=state.unconfirmed; state.unconfirmed=0;
        state.mode=uint8_t(u::DriveMode::Holding); lastStep_=clock_();
    }
    uint8_t energized_=0;
    void fail(u::Fault reason,unsigned ch=255) {
        state.mode=uint8_t(u::DriveMode::Fault);
        state.fault=uint8_t(reason); state.fault_ch=ch;
        off();
    }
    void off() {
        state.unconfirmed |= energized_; energized_=0;
        lastOff_=clock_();
        for(unsigned ch=0;ch<5;++ch) if(state.unconfirmed&(1u<<ch)) {
            // No guard for torque-off; readback is stronger evidence than ACK.
            write(ch,kFtRegTorque,0,1,true);
            if(reg(ch,kFtRegTorque,0,1)) state.unconfirmed &= ~(1u<<ch);
        }
        if(state.unconfirmed) {
            state.mode=uint8_t(u::DriveMode::Fault);
            if(!state.fault) state.fault=uint8_t(u::Fault::Register);
        }
    }
};
} // namespace right_test
