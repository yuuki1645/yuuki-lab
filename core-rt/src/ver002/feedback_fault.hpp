#pragma once
#include "probe.hpp"

namespace feedback {
// Same inclusive limits as the original safety check. USB v20 reason bits.
constexpr uint8_t kMinDv=100, kMaxDv=130, kMaxTemp=55;
constexpr uint16_t kMaxCurrent=230;
enum Reason : uint8_t {
    Communication=1, ServoStatus=2, LowVoltage=4, HighVoltage=8,
    Temperature=16, Current=32, TorqueMismatch=64, UnexpectedOn=128
};
enum class Phase : uint8_t {
    Idle, Preflight, BeforeGoal, VerifyGoal, Refresh, Holding, Moving, ProtectiveHold
};
inline uint8_t reasons(const ver002::ProbeResult& p, bool enabled) {
    // Missing replies carry zero placeholders, never measured under-voltage.
    if (p.status!=ver002::ProbeStatus::Ok) return Communication;
    uint8_t bits=0;
    if (p.servo_status) bits |= ServoStatus;
    if (p.voltage_dv<kMinDv) bits |= LowVoltage;
    if (p.voltage_dv>kMaxDv) bits |= HighVoltage;
    if (p.temp_c>kMaxTemp) bits |= Temperature;
    if (p.current_raw>kMaxCurrent) bits |= Current;
    if (p.torque!=unsigned(enabled)) bits |= TorqueMismatch;
    return bits;
}

// Independent diagnostic reason; the existing Fault enum and thresholds remain authoritative.
enum class Cause : uint8_t {
    Original, GoalMismatch, HardFollowing, GoalMismatchAndHardFollowing, SustainedLag,
    HoldRange, FeedbackRange, RampRange, StepSize, Deadline, NotStationary,
    RegisterRead, RegisterWrite, SettingsReadback, OffReadback
};
enum class Source : uint8_t { None, TriggerReply, CachedReply };
#pragma pack(push,1)
struct FaultEvidence {
    uint32_t eventId, requestId, detectedMs, sampleAgeMs, lagMs, value;
    uint16_t mask, offMask, target, commanded, position, servoGoal, speedRaw, loadRaw,
             currentRaw, limit, followLimit, pauseLimit, stallLimit, deadlineLimit,
             rangeLow, rangeHigh, regExpected, settingSpeed, stepLimit;
    uint8_t ch, fault, cause, phase, source, status, error, torque, voltageDv, tempC,
            servoStatus, moving, regAddr, regSize, acceleration;
};
// Latched during ARM, then update only interval metrics until the first fault.
struct AxisTiming {
    uint16_t speed, limit, readMs, maxGapMs;
    uint8_t acceleration;
};
struct ArmTiming {
    uint32_t request, durationMs, deadlineAgeMs;
    uint16_t mask, transactions, refreshes, writes, readbackMask, deadlineMs;
    uint8_t completed;
    AxisTiming axis[10];
};
struct Detail {
    uint32_t eventId, requestId, detectedMs, elapsedMs;
    uint8_t ch, phase, bits, expected, status, error, servoStatus, torque, voltageDv, tempC;
    uint16_t currentRaw, position, goal;
};
#pragma pack(pop)
} // namespace feedback
