#pragma once
#include <math.h>
#include "probe.hpp"
#include "feedback_fault.hpp"
#include "ver002_usb.hpp"
#include "ver002_joints.hpp"

// Only this class can issue motion writes. A single RS485 owner calls it;
// input is deliberately not a generic servo/register passthrough.
namespace right_test {
namespace u = ver002_usb;
constexpr uint8_t kRight = 31;
constexpr uint32_t kLeaseMs = 900;
constexpr uint16_t kSpeed = 69; // raw counts/s (~6 deg/s)
constexpr uint16_t kTorque = 250; // 25% of 1000, not a safety-rated torque limit
constexpr uint8_t kAcc = 1;
constexpr uint16_t kFollow = 91; // hard following error (~8 degrees)
constexpr uint16_t kPause = 34; // legacy v19 right-leg threshold (~3 degrees)
constexpr uint32_t kStallMs = 4000;
constexpr double kRate = 68.0; // counts/s (~6 deg/s)
constexpr double kRampAcc = 100.0; // counts/s^2
constexpr unsigned kMaxStep = 4; // max 50ms increment, rounded
constexpr uint16_t kJog = 22; // ~1.93 degrees
constexpr uint8_t kModeReg = 33; // SMS position mode = 0 (read only)
inline bool selection(uint8_t mask) {
    return mask && !(mask & ~kRight) && (mask == kRight || !(mask & (mask - 1)));
}
inline bool single(uint8_t mask) { return selection(mask) && mask != kRight; }
inline bool within(unsigned ch, uint16_t raw) {
    return ch < 5 && ver002::inRange(ch,raw);
}
inline unsigned distance(uint16_t a, uint16_t b) { return a > b ? a-b : b-a; }

// Production profile stays limited to the v19 right-leg command set.
struct RightProfile {
    using Request = u::ControlRequest;
    using State = u::ControlState;
    using Mask = uint8_t;
    static constexpr bool protective = false;
    static constexpr unsigned count = 5;
    static constexpr uint16_t torqueLimit = kTorque;
    static constexpr uint16_t pauseLimit = kPause;
    static constexpr uint32_t deadlineMs = 0;
    static bool validRequest(const Request& r) { return r.version==u::kVersion; }
    static bool allowed(Mask m) { return selection(m); }
    static bool batch(const Request&) { return false; }
    static void apply(const Request&, State&) {}
};

// Owned under a critical section by the USB and bus tasks. A new HELLO or
// STOP invalidates the lease and any pending start. Expiration cannot be
// reversed by a late lease frame. One mailbox, never a motion queue.
template<class Profile>
struct Mailbox {
    using Request = typename Profile::Request;
    uint32_t session = 0, last = 0, lease = 0, stopAt = 0;
    bool connected = false, seen = false, live = false, pending = false, cancelled = false, held = false, holdReady = false;
    Request command{};
    void hello(uint32_t id) {
        const bool stopPending = Profile::protective && pending && command.op==uint8_t(u::Op::Stop);
        if (Profile::protective && !stopPending && live) { held = true; holdReady = false; }
        session = id; connected = true; seen = false; live = false;
        pending = stopPending; cancelled = true;
    }
    bool valid(uint32_t now) {
        if (live && uint32_t(now - lease) >= kLeaseMs) {
            live = false; pending = false; cancelled = true;
            if (Profile::protective) { held = true; holdReady = false; }
        }
        return live && !cancelled;
    }
    // 0: hard stop, 1: move allowed, 2: monitored hold only.
    int status(uint32_t now) { return valid(now) ? 1 : (Profile::protective && held ? 2 : 0); }
    bool accept(const Request& r, uint32_t boot, uint32_t now) {
        if (!connected || !Profile::validRequest(r) || r.boot_id != boot || r.session != session ||
            (seen && (uint32_t(r.request_id - last) == 0 || uint32_t(r.request_id - last) >= 0x80000000u)))
            return false;
        valid(now);
        const auto op = static_cast<u::Op>(r.op);
        if (op != u::Op::Target && r.target != 0) return false;
        if (op == u::Op::Stop && r.mask == 0) {
            if (!pending || command.op!=r.op) stopAt=now;
            live = false; held = false; holdReady = false; cancelled = true; command = r; pending = true;
        } else if (Profile::protective && op == u::Op::Hold && r.mask==0 &&
                   (live || held) && !(pending && command.op==uint8_t(u::Op::Stop))) {
            live=false; held=true; holdReady=false; cancelled=true; command=r; pending=true;
        } else if (Profile::protective && op == u::Op::Resume && r.mask==0 &&
                   held && holdReady && !pending) {
            held=false; holdReady=false; live=true; cancelled=false; lease=now; command=r; pending=true;
        } else if (op == u::Op::Arm && !pending && !live && !cancelled && Profile::allowed(r.mask)) {
            live = true; lease = now; command = r; pending = true;
        } else if (op == u::Op::Lease && r.mask == 0 && valid(now)) {
            lease = now;
        } else if (op == u::Op::Target && Profile::allowed(r.mask) && ver002::singleJoint(r.mask) && r.target <= 4095 && !pending && valid(now)) {
            command = r; pending = true;
        } else if (Profile::batch(r) && !pending && valid(now)) {
            command = r; pending = true;
        } else if ((op == u::Op::Zero || op == u::Op::Plus || op == u::Op::Minus) &&
                   r.mask == 0 && !pending && valid(now)) {
            command = r; pending = true;
        } else return false;
        seen = true; last = r.request_id;
        return true;
    }
};

using Inbox = Mailbox<RightProfile>;

template<class Bus, class Guard, class Clock, class Profile=RightProfile>
class Controller {
    using Request = typename Profile::Request;
    using Mask = typename Profile::Mask;
    static constexpr unsigned count = Profile::count;
    static bool within(unsigned ch,uint16_t raw) {
        return ch<count && ver002::inRange(ch,raw);
    }
public:
    Controller(Bus& bus, Guard guard, Clock clock) : bus_(bus), guard_(guard), clock_(clock) {
        state.fault_ch = 255;
        clearTargets();
    }
    typename Profile::State state{};
    feedback::Detail feedbackFault{};
    feedback::FaultEvidence faultEvidence{};
    uint16_t faultInternalGoal=0xffff;
    bool faultInternalGoalValid=false;
    // Diagnostic access only: never update the ramp or its lag timer.
    Mask laggingMask() const {
        Mask mask=0;
        if (active()) for (unsigned ch=0;ch<count;++ch)
            if (selected(ch) && lagging_[ch]) mask|=1u<<ch;
        return mask;
    }
    uint16_t lagAge(unsigned ch,uint32_t now) const {
        if (ch>=count || !active() || !selected(ch) || !lagging_[ch]) return 0;
        const uint32_t age=now-lagSince_[ch];
        return age>65535 ? 65535 : uint16_t(age);
    }
    feedback::ArmTiming armTiming{};
    uint32_t faultDetail=0; // frozen raw reading or increment
    bool active() const { return state.mode == uint8_t(u::DriveMode::Holding) || state.mode == uint8_t(u::DriveMode::Moving) || protectiveHold(); }
    bool protectiveHold() const { return Profile::protective && state.mode==uint8_t(u::DriveMode::ProtectiveHold); }
    Mask pollMask() const { return active() ? state.mask : 0; }
    // A CoreS3 reboot may leave a servo holding its last goal. Never adopt
    // that old motion. If idle feedback reports energized torque, turn it off
    // and latch a fault. Unknown/missing devices cannot be guaranteed off.
    void observeIdle(unsigned ch,const ver002::ProbeResult& p) {
        if (ch<count && (!active() || !selected(ch)) && p.status==ver002::ProbeStatus::Ok && p.torque) {
            state.unconfirmed |= 1u<<ch;
            feedbackStop(ch,p,false,feedback::Phase::Idle,feedback::UnexpectedOn);
        }
    }
    uint32_t periodMs=0, peakPeriodMs=0;
    // Only advances after all selected feedback has passed the existing checks
    // (including ARM verification). The telemetry producer never renews readAt_.
    uint32_t completedSweeps() const { return completedSweeps_; }
    bool backgroundFits(uint32_t reserveMs) const {
        if (!Profile::deadlineMs || !active() || !state.mask) return false;
        const uint32_t now=clock_();
        const unsigned ch=oldest(state.mask,now);
        const uint32_t age=now-readAt_[ch];
        return age<Profile::deadlineMs && reserveMs<Profile::deadlineMs-age;
    }
    uint32_t stopMs=0xffffffffu;
    void stopRequested(uint32_t at) {
        if (!stopping_ && active()) {
            stopping_=true;
            stopStart_=at;
            stopMs=0xffffffffu;
        }
    }
    // Only reuse a successful sample from a still-active selected axis.
    bool cached(unsigned ch,ver002::ProbeResult& out,uint32_t& at) const {
        if (ch>=count || !active() || !selected(ch) || !seen_[ch] ||
            uint32_t(clock_()-readAt_[ch])>=Profile::deadlineMs) return false;
        at=readAt_[ch]; out=cache_[ch]; return true;
    }
    void service() {
        if (active()) {
            const int g=guard_();
            if (!g) fail(u::Fault::Lease);
            else if (g==2) protect();
        }
        if (Profile::deadlineMs && active()) expired(state.mask);
        if (state.unconfirmed && uint32_t(clock_()-lastOff_) >= 250) off();
    }
    void execute(const Request& r) {
        if (!Profile::validRequest(r)) return;
        state.request_id = r.request_id;
        auto op = static_cast<u::Op>(r.op);
        if (op == u::Op::Stop) {
            if (active()) { state.mode = uint8_t(u::DriveMode::Idle); state.fault = 0; state.fault_ch = 255; }
            else if (!state.unconfirmed) { state.mode = 0; state.fault = 0; state.fault_ch = 255; }
            off();
            if (!state.unconfirmed && !state.fault) { state.mask = 0; faultDetail=0; armTiming={}; }
            return;
        }
        if (Profile::protective && op==u::Op::Hold) { if (active() && guardStatus()==2) protect(); return; }
        if (Profile::protective && op==u::Op::Resume) {
            if (protectiveHold() && guardStatus()==1) state.mode=uint8_t(u::DriveMode::Holding);
            return;
        }
        if (guardStatus()!=1) {
            if (active()) { if (guardStatus()==2) protect(); else fail(u::Fault::Lease); }
            return;
        }
        if (protectiveHold()) return;
        if (op == u::Op::Arm) {
            if (state.mode != 0 || state.unconfirmed || !Profile::allowed(r.mask)) return;
            arm(r.mask);
            return;
        }
        if (!active()) return;
        if (Profile::batch(r)) {
            // Validate the entire set before changing any endpoint.
            if ((state.mask & r.mask) != r.mask) return;
            Profile::apply(r,state);
        } else if (op == u::Op::Target) {
            if (!ver002::singleJoint(r.mask) || !(state.mask & r.mask)) return;
            for (unsigned ch=0; ch<count; ++ch) if (r.mask & (1u<<ch)) {
                if (!within(ch,r.target)) return;
                state.targets[ch]=r.target;
            }
        } else {
            if (op != u::Op::Zero && op != u::Op::Plus && op != u::Op::Minus) return;
            if (op != u::Op::Zero && !ver002::singleJoint(state.mask)) return;
            for (unsigned ch=0; ch<count; ++ch) if (selected(ch)) {
                int target = op == u::Op::Zero ? 2048 :
                    int(state.targets[ch]) + (op == u::Op::Plus ? kJog : -int(kJog));
                // Jog away from an out-of-command hold is a no-op.
                if (op != u::Op::Zero && !within(ch,state.targets[ch]) &&
                    ((state.targets[ch]<2048 && op==u::Op::Minus) ||
                     (state.targets[ch]>2048 && op==u::Op::Plus))) return;
                state.targets[ch] = uint16_t(fmax(ver002::kCommandRanges[ch%5].low,
                    fmin(ver002::kCommandRanges[ch%5].high,target)));
            }
        }
        // Retarget during motion without re-arming or resetting the current ramp.
        state.mode = uint8_t(u::DriveMode::Moving);
    }
    void step() {
        service();
        if (!active()) return;
        const auto now = clock_();
        uint32_t dt = now-lastStep_;
        if (dt < 25) return;
        periodMs=dt;
        if (dt>peakPeriodMs) peakPeriodMs=dt;
        lastStep_=now;
        // Check ALL selected feedback before any new motion write.
        uint16_t actual[count]{};
        // Equal deadlines: oldest successful sample has least slack. Keep
        // target writes in channel order and visit each selected axis once.
        Mask pending=state.mask;
        while (pending) {
            if (Profile::deadlineMs && expired(state.mask)) return;
            const unsigned ch=oldest(pending,clock_());
            pending &= ~(1u<<ch);
            auto p = read(ch);
            const auto phase=protectiveHold() ? feedback::Phase::ProtectiveHold :
                (state.mode==uint8_t(u::DriveMode::Moving) ? feedback::Phase::Moving : feedback::Phase::Holding);
            if (!check(ch,p,true,phase)) return;
            actual[ch]=p.rawPosition;
        }
        if (Profile::deadlineMs && expired(state.mask)) return;
        service();
        if (!active()) return;
        const double seconds=fmin(dt,50u)/1000.0;
        bool moving=false;
        for (unsigned ch=0; ch<count; ++ch) if (selected(ch)) {
            const unsigned lag=distance(actual[ch],goal_[ch]);
            if (lag > Profile::pauseLimit) {
                // Do not accumulate a larger position error against a stuck joint.
                // Let the servo catch up to its last bounded goal.
                if (!lagging_[ch]) { lagging_[ch]=true; lagSince_[ch]=now; }
                else if (uint32_t(now-lagSince_[ch]) >= kStallMs) {
                    fail(u::Fault::Following,ch,0,feedback::Cause::SustainedLag,
                         nullptr,currentPhase(),uint32_t(now-lagSince_[ch])); return;
                }
                position_[ch]=goal_[ch]; velocity_[ch]=0; moving=true; continue;
            }
            lagging_[ch]=false;
            if (protectiveHold()) continue;
            const double target=state.targets[ch];
            const double remain=target-position_[ch];
            if (fabs(remain)<1e-6) { velocity_[ch]=0; continue; }
            const double desired=copysign(fmin(kRate,sqrt(2*kRampAcc*fabs(remain))),remain);
            const double dv=kRampAcc*seconds;
            velocity_[ch]+=fmax(-dv,fmin(dv,desired-velocity_[ch]));
            // A reversal never sends a further step away from the new target.
            if (velocity_[ch]*remain < 0) velocity_[ch]=0;
            const double increment=copysign(fmin(fabs(remain),fabs(velocity_[ch])*seconds),remain);
            position_[ch]+=increment;
            if (fabs(target-position_[ch])<1e-6) { position_[ch]=target; velocity_[ch]=0; }
            const uint16_t next=uint16_t(lround(position_[ch]));
            if (!ver002::validStep(ch,goal_[ch],next)) {
                fail(u::Fault::RampRange,ch,next,feedback::Cause::RampRange); return;
            }
            if (distance(next,goal_[ch])>kMaxStep) {
                fail(u::Fault::StepSize,ch,distance(next,goal_[ch]),feedback::Cause::StepSize); return;
            }
            if (next!=goal_[ch]) {
                if (Profile::deadlineMs && expired(state.mask)) return;
                // Check movement permission immediately before the bus write.
                const int g=guard_();
                if (g==2) { protect(); return; }
                if (!g) { fail(u::Fault::Lease,ch); return; }
                // No second guard check inside write: failure of an attempted
                // transaction is a real register fault, not a hold request.
                if (!write(ch,kFtRegGoal,next,2,true)) { fail(u::Fault::Register,ch,0,feedback::Cause::RegisterWrite); return; }
                goal_[ch]=next;
            }
            moving |= fabs(target-position_[ch])>1e-6;
        }
        // Do not require sub-degree encoder convergence or an exact zero
        // speed flag. Residual angle remains visible; sustained >3deg lag
        // still stops, as do communication, current and temperature faults.
        if (!protectiveHold()) state.mode=uint8_t(moving ? u::DriveMode::Moving : u::DriveMode::Holding);
        ++completedSweeps_;
    }
private:
    Bus& bus_;
    Guard guard_;
    Clock clock_;
    uint16_t goal_[count]{};
    double position_[count]{}, velocity_[count]{};
    uint32_t lastOff_=0,lastStep_=0,lagSince_[count]{},completedSweeps_=0;
    bool lagging_[count]{};
    int guardStatus() { return int(guard_()); }
    void protect() {
        if (!Profile::protective || !active() || protectiveHold()) return;
        // No new goal write: retain the last acknowledged intermediate goal,
        // never the old endpoint or an unverified sample.
        for (unsigned ch=0;ch<count;++ch) if (selected(ch)) {
            if (!ver002::canHold(ch,goal_[ch])) { fail(u::Fault::HoldRange,ch,goal_[ch],feedback::Cause::HoldRange); return; }
            state.targets[ch]=goal_[ch]; position_[ch]=goal_[ch]; velocity_[ch]=0;
        }
        state.mode=uint8_t(u::DriveMode::ProtectiveHold);
    }
    void clearTargets() {
        for (unsigned ch=0;ch<count;++ch) { state.targets[ch]=u::kNoPosition; velocity_[ch]=0; lagging_[ch]=false; }
    }
    bool selected(unsigned ch) const { return state.mask & (1u<<ch); }
    struct Sample : ver002::ProbeResult {
        Sample(): ver002::ProbeResult(ver002::ProbeStatus::InvalidReply) {}
    };
    Sample cache_[count];
    uint32_t readAt_[count]{}, stopStart_=0;
    bool seen_[count]{}, stopping_=false;
    unsigned oldest(Mask mask,uint32_t now) const {
        unsigned ch=count;
        for (unsigned i=0;i<count;++i) if (mask & (1u<<i)) {
            if (ch==count || uint32_t(now-readAt_[i])>uint32_t(now-readAt_[ch])) ch=i;
        }
        return ch;
    }
    bool expired(Mask mask) {
        if (!mask) return false;
        const uint32_t now=clock_();
        const unsigned ch=oldest(mask,now);
        const uint32_t age=now-readAt_[ch];
        if (age<Profile::deadlineMs) return false;
        armTiming.deadlineAgeMs=age;
        fail(u::Fault::Timeout,ch,age,feedback::Cause::Deadline);
        return true;
    }
    // Refresh already energized axes without advancing goals.
    bool refreshArmed(unsigned next) {
        const Mask armed=state.mask & ((1u<<next)-1);
        Mask pending=armed;
        while (pending) {
            if (expired(armed)) return false;
            const uint32_t now=clock_();
            const unsigned i=oldest(pending,now);
            if (uint32_t(now-readAt_[i])<Profile::deadlineMs/2) break;
            pending &= ~(1u<<i);
            ++armTiming.refreshes;
            auto p=read(i);
            if (!check(i,p,true,feedback::Phase::Refresh)) return false;
        }
        return !expired(armed);
    }
    bool arming_=false;
    void finishArm(bool ok) {
        if (!arming_) return;
        arming_=false;
        armTiming.durationMs=clock_()-armStarted_;
        armTiming.completed=ok;
    }
    static uint16_t boundedMs(uint32_t value) {
        return value>65535 ? 65535 : uint16_t(value);
    }
    ver002::ProbeResult read(unsigned ch) {
        const uint32_t start=clock_();
        if (arming_) ++armTiming.transactions;
        auto p=ver002::probe(bus_,ver002::kNodes[ch]);
        if (!Profile::deadlineMs) return p;
        const uint32_t now=clock_();
        auto& axis=armTiming.axis[ch];
        axis.readMs=boundedMs(now-start);
        if (p.status!=ver002::ProbeStatus::Ok) return p;
        if ((active() || (arming_ && cache_[ch].torque)) && seen_[ch]) {
            const uint32_t gap=now-readAt_[ch];
            if (gap>axis.maxGapMs) axis.maxGapMs=boundedMs(gap);
            // Pre-goal checks are not refreshes of an energized joint.
            if (gap>=Profile::deadlineMs) {
                p.deadlineExceeded=true;
                armTiming.deadlineAgeMs=gap;
                return p; // preserve late readback, never renew the cache
            }
        }
        static_cast<ver002::ProbeResult&>(cache_[ch])=p;
        seen_[ch]=true;
        readAt_[ch]=now;
        return p;
    }
    uint8_t failedAddr_=255, failedSize_=0;
    uint16_t failedExpected_=0;
    bool reg(unsigned ch,uint8_t addr,uint16_t value,uint8_t size) {
        if (arming_) ++armTiming.transactions;
        uint8_t params[]={addr,size}; FtPacket reply{};
        const bool ok=bus_.transact(ver002::jointId(ch),kFtRead,params,2,&reply) &&
            reply.id==ver002::jointId(ch) && reply.inst==0 && reply.len==size &&
            (size==1?reply.data[0]:ftU16Le(reply.data))==value;
        if (!ok) { failedAddr_=addr; failedSize_=size; failedExpected_=value; }
        return ok;
    }
    bool write(unsigned ch,uint8_t addr,uint16_t value,uint8_t size,bool stopping=false) {
        if (ch>=count || (!stopping && guardStatus()!=1)) { failedAddr_=255; failedSize_=0; return false; }
        if (arming_) {
            ++armTiming.transactions;
            if (addr!=kFtRegGoal) ++armTiming.writes;
        }
        uint8_t params[]={addr,uint8_t(value),uint8_t(value>>8)}; FtPacket reply{};
        const bool ok=bus_.transact(ver002::jointId(ch),kFtWrite,params,1+size,&reply) &&
            reply.id==ver002::jointId(ch) && reply.inst==0 && reply.len==0;
        if (!ok) { failedAddr_=addr; failedSize_=size; failedExpected_=value; }
        return ok;
    }
    uint32_t armStarted_=0;
    void feedbackStop(unsigned ch,const ver002::ProbeResult& p,bool expected,
                      feedback::Phase phase,uint8_t bits) {
        const bool first=state.mode!=uint8_t(u::DriveMode::Fault);
        const uint32_t at=clock_();
        // p is the original read, not a post-OFF probe. No extra bus transactions.
        fail(u::Fault::Feedback,ch,p.deadlineExceeded ? armTiming.deadlineAgeMs : 0,
             p.deadlineExceeded ? feedback::Cause::Deadline : feedback::Cause::Original,&p,phase);
        if (!first) return;
        feedbackFault={feedbackFault.eventId+1u,state.request_id,at,
                       phase==feedback::Phase::Idle ? 0u : uint32_t(at-armStarted_),
                       uint8_t(ch),uint8_t(phase),bits,uint8_t(expected),uint8_t(p.status),
                       p.error,p.servo_status,p.torque,p.voltage_dv,p.temp_c,
                       p.current_raw,p.rawPosition,p.goal};
    }
    bool check(unsigned ch,const ver002::ProbeResult& p,bool enabled,feedback::Phase phase) {
        const int g=guard_();
        if (!g || (g==2 && !active())) { fail(u::Fault::Lease,ch); return false; }
        if (g==2) protect();
        if (state.mode==uint8_t(u::DriveMode::Fault)) return false;
        if (p.deadlineExceeded) {
            feedbackStop(ch,p,enabled,phase,feedback::Communication);
            return false;
        }
        const uint8_t bits=feedback::reasons(p,enabled);
        if (bits) {
            feedbackStop(ch,p,enabled,phase,bits); return false;
        }
        if (Profile::deadlineMs) {
            if (enabled ? !ver002::validFeedback(ch,p.rawPosition) : !ver002::canHold(ch,p.rawPosition)) {
                fail(enabled ? u::Fault::FeedbackRange : u::Fault::HoldRange,ch,p.rawPosition,
                     enabled ? feedback::Cause::FeedbackRange : feedback::Cause::HoldRange,&p,phase);
                return false;
            }
        } else if (!within(ch,p.rawPosition)) { fail(u::Fault::Range,ch); return false; }
        if (enabled && (p.goal!=goal_[ch] || distance(p.rawPosition,goal_[ch])>kFollow)) {
            const bool mismatch=p.goal!=goal_[ch], hard=distance(p.rawPosition,goal_[ch])>kFollow;
            fail(u::Fault::Following,ch,0,
                 mismatch ? (hard ? feedback::Cause::GoalMismatchAndHardFollowing : feedback::Cause::GoalMismatch)
                          : feedback::Cause::HardFollowing,&p,phase);
            return false;
        }
        return true;
    }
    void arm(Mask mask) {
        armStarted_=clock_();
        armTiming={};
        armTiming.mask=mask;
        armTiming.request=state.request_id;
        armTiming.deadlineMs=Profile::deadlineMs;
        arming_=true;
        state.mask=mask;
        periodMs=0;
        for(unsigned ch=0;ch<count;++ch) seen_[ch]=false;
        // All axes preflight before any write. Require torque off, position mode,
        // valid range and near-stationary feedback. No EEPROM or direction changes.
        for(unsigned ch=0;ch<count;++ch) if(selected(ch)) {
            auto p=read(ch);
            if(!check(ch,p,false,feedback::Phase::Preflight)) return;
            if(p.moving || (p.speed_raw&0x7fff)) { fail(u::Fault::NotStationary,ch,0,feedback::Cause::NotStationary,&p,feedback::Phase::Preflight); return; }
            if(!reg(ch,kModeReg,0,1)) { fail(u::Fault::Register,ch,0,feedback::Cause::RegisterRead,nullptr,feedback::Phase::Preflight); return; }
        }
        for(unsigned ch=0;ch<count;++ch) if(selected(ch)) {
            if (Profile::deadlineMs && !refreshArmed(ch)) return;
            // Mark before writing: lost ACK may still have changed the device.
            state.unconfirmed |= 1u<<ch;
            if (Profile::deadlineMs) {
                // Only the current ARM's preflight is eligible. Every changed
                // field needs a WRITE ACK. Always verify all three before goal.
                const auto cfg=cache_[ch].settings;
                if ((cfg.limit!=Profile::torqueLimit && !write(ch,kFtRegTorqueLimit,Profile::torqueLimit,2)) ||
                    (cfg.acceleration!=kAcc && !write(ch,kFtRegAcc,kAcc,1)) ||
                    (cfg.speed!=kSpeed && !write(ch,kFtRegSpeed,kSpeed,2))) {
                    fail(guard_()?u::Fault::Register:u::Fault::Lease,ch,0,feedback::Cause::RegisterWrite,nullptr,feedback::Phase::BeforeGoal); return;
                }
            } else if(!write(ch,kFtRegTorqueLimit,Profile::torqueLimit,2) || !reg(ch,kFtRegTorqueLimit,Profile::torqueLimit,2) ||
               !write(ch,kFtRegAcc,kAcc,1) || !reg(ch,kFtRegAcc,kAcc,1) ||
               !write(ch,kFtRegSpeed,kSpeed,2) || !reg(ch,kFtRegSpeed,kSpeed,2)) {
                fail(guard_()?u::Fault::Register:u::Fault::Lease,ch); return;
            }
            auto p=read(ch);
            if(!check(ch,p,false,feedback::Phase::BeforeGoal)) return;
            if(p.moving || (p.speed_raw&0x7fff)) { fail(u::Fault::NotStationary,ch,0,feedback::Cause::NotStationary,&p,feedback::Phase::BeforeGoal); return; }
            if (Profile::deadlineMs) {
                auto& axis=armTiming.axis[ch];
                axis.acceleration=p.settings.acceleration;
                axis.speed=p.settings.speed;
                axis.limit=p.settings.limit;
                armTiming.readbackMask |= 1u<<ch;
                if (axis.limit!=Profile::torqueLimit || axis.acceleration!=kAcc || axis.speed!=kSpeed) {
                    fail(u::Fault::Register,ch,0,feedback::Cause::SettingsReadback,&p,feedback::Phase::BeforeGoal); return;
                }
                if (expired(mask & ((1u<<ch)-1))) return;
            }
            goal_[ch]=p.rawPosition;
            state.targets[ch]=p.rawPosition; position_[ch]=p.rawPosition; velocity_[ch]=0; lagging_[ch]=false;
            if(!write(ch,kFtRegGoal,goal_[ch],2)) { fail(guard_()?u::Fault::Register:u::Fault::Lease,ch,0,feedback::Cause::RegisterWrite,nullptr,feedback::Phase::BeforeGoal); return; }
            // On this servo the goal write energizes torque. Verify both.
            if(!check(ch,read(ch),true,feedback::Phase::VerifyGoal)) return;
        }
        if (Profile::deadlineMs && !refreshArmed(count)) return;
        // unconfirmed is only published for stopping, not while intentionally on.
        if (guardStatus()!=1) { fail(u::Fault::Lease); return; }
        energized_=state.unconfirmed; state.unconfirmed=0;
        state.mode=uint8_t(u::DriveMode::Holding); lastStep_=clock_();
        finishArm(true);
        ++completedSweeps_;
    }
    Mask energized_=0;
    feedback::Phase currentPhase() const {
        return protectiveHold() ? feedback::Phase::ProtectiveHold :
            state.mode==uint8_t(u::DriveMode::Moving) ? feedback::Phase::Moving :
            active() ? feedback::Phase::Holding : arming_ ? feedback::Phase::Preflight : feedback::Phase::Idle;
    }
    // Fixed-size copy only, before off() clears endpoints. Never perform another READ,
    // allocate, or send USB from the RS485 owner. Cached context is explicitly labelled.
    void captureFault(u::Fault fault,unsigned ch,uint32_t value,feedback::Cause cause,
                      const ver002::ProbeResult* p,feedback::Phase phase,uint32_t lag) {
        if (!Profile::deadlineMs) return;
        auto& e=faultEvidence;
        const auto event=e.eventId+1u;
        e={};
        faultInternalGoalValid=false; faultInternalGoal=0xffff;
        e.eventId=event; e.requestId=state.request_id; e.detectedMs=clock_();
        e.ch=uint8_t(ch); e.fault=uint8_t(fault); e.cause=uint8_t(cause);
        e.phase=uint8_t(phase); e.value=value; e.mask=state.mask;
        e.offMask=state.unconfirmed|energized_;
        e.sampleAgeMs=e.lagMs=0xffffffffu;
        e.target=e.commanded=e.rangeLow=e.rangeHigh=0xffff;
        e.regAddr=255;
        e.followLimit=kFollow; e.pauseLimit=Profile::pauseLimit; e.stallLimit=kStallMs;
        e.deadlineLimit=Profile::deadlineMs; e.stepLimit=kMaxStep;
        if (ch>=count) return;
        e.target=state.targets[ch];
        if (active() || phase==feedback::Phase::VerifyGoal) e.commanded=goal_[ch];
        if (lag!=0xffffffffu) e.lagMs=lag;
        else if (active() && lagging_[ch]) e.lagMs=uint32_t(e.detectedMs-lagSince_[ch]);
        if (cause==feedback::Cause::HoldRange || cause==feedback::Cause::FeedbackRange ||
            cause==feedback::Cause::RampRange) {
            const auto r=cause==feedback::Cause::HoldRange ? ver002::kHoldRanges[ch%5] :
                cause==feedback::Cause::FeedbackRange ? ver002::kFeedbackRanges[ch%5] : ver002::kCommandRanges[ch%5];
            e.rangeLow=r.low; e.rangeHigh=r.high;
        }
        if (fault==u::Fault::Register && (cause==feedback::Cause::RegisterRead || cause==feedback::Cause::RegisterWrite)) {
            e.regAddr=failedAddr_; e.regSize=failedSize_; e.regExpected=failedExpected_;
        }
        if (p) {
            e.source=uint8_t(feedback::Source::TriggerReply);
            if (p->status==ver002::ProbeStatus::Ok && phase!=feedback::Phase::Idle && seen_[ch] && !p->deadlineExceeded)
                e.sampleAgeMs=uint32_t(e.detectedMs-readAt_[ch]);
        } else if (seen_[ch]) {
            p=&cache_[ch]; e.source=uint8_t(feedback::Source::CachedReply);
            e.sampleAgeMs=uint32_t(e.detectedMs-readAt_[ch]);
        }
        if (!p) return;
        e.status=uint8_t(p->status); e.error=p->error;
        if (p->status!=ver002::ProbeStatus::Ok) return;
        faultInternalGoal=p->internalGoal; faultInternalGoalValid=true;
        e.position=p->rawPosition; e.servoGoal=p->goal; e.speedRaw=p->speed_raw; e.loadRaw=p->load_raw;
        e.currentRaw=p->current_raw; e.limit=p->settings.limit; e.settingSpeed=p->settings.speed; e.acceleration=p->settings.acceleration;
        e.torque=p->torque; e.voltageDv=p->voltage_dv; e.tempC=p->temp_c;
        e.servoStatus=p->servo_status; e.moving=p->moving;
    }
    void fail(u::Fault reason,unsigned ch=255,uint32_t detail=0,
              feedback::Cause cause=feedback::Cause::Original,
              const ver002::ProbeResult* p=nullptr,feedback::Phase phase=feedback::Phase::Idle,
              uint32_t lag=0xffffffffu) {
        if (state.mode==uint8_t(u::DriveMode::Fault)) { off(); return; }
        if (phase==feedback::Phase::Idle && !p) phase=currentPhase();
        // A lease failure takes precedence over any register operation context.
        if (reason==u::Fault::Lease) cause=feedback::Cause::Original;
        captureFault(reason,ch,detail,cause,p,phase,lag);
        finishArm(false);
        faultDetail=detail;
        state.mode=uint8_t(u::DriveMode::Fault);
        state.fault=uint8_t(reason); state.fault_ch=ch;
        off();
    }
    void off() {
        state.unconfirmed |= energized_; energized_=0;
        clearTargets();
        lastOff_=clock_();
        if (state.unconfirmed && !stopping_) {
            stopping_=true; stopStart_=lastOff_; stopMs=0xffffffffu;
        }
        for(unsigned ch=0;ch<count;++ch) if(state.unconfirmed&(1u<<ch)) {
            // No guard for torque-off; readback is stronger evidence than ACK.
            write(ch,kFtRegTorque,0,1,true);
            if(reg(ch,kFtRegTorque,0,1)) state.unconfirmed &= ~(1u<<ch);
        }
        if (!state.unconfirmed && stopping_) {
            stopping_=false;
            stopMs=uint32_t(clock_()-stopStart_);
        }
        if(state.unconfirmed) {
            state.mode=uint8_t(u::DriveMode::Fault);
            if(!state.fault) {
                captureFault(u::Fault::Register,255,0,feedback::Cause::OffReadback,nullptr,
                             feedback::Phase::Idle,0xffffffffu);
                state.fault=uint8_t(u::Fault::Register);
            }
        }
    }
};
} // namespace right_test
