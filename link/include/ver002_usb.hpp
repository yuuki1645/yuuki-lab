#pragma once

// Ver_002 USB v19. Uses the existing AA55/type/len16/CRC16 envelope.
// Payloads are little endian; distinct message IDs cannot be interpreted as v15.
#include "usb_frame.hpp"
#include "ver002_bus.hpp"

namespace ver002_usb {
constexpr uint8_t kVersion = 19;
constexpr uint8_t kHello = 0x20;
constexpr uint8_t kSnapshot = 0x21;
constexpr uint8_t kAck = 0x22;
constexpr uint8_t kHelloRequest = 0xA0;
constexpr uint8_t kPing = 0xA1;
// Session-scoped right-leg control is unchanged.
constexpr uint8_t kRightTest = 4;
constexpr uint8_t kControl = 0xA5;
constexpr uint8_t kFullFeedback = 2;
constexpr uint8_t kFootFeedback = 8;
constexpr uint8_t kCapabilities = kRightTest | kFullFeedback | kFootFeedback;
constexpr uint16_t kNoPosition = 0xFFFF;
constexpr uint32_t kHeartbeatTimeoutMs = 3000;
enum class BusState : uint8_t { Ready = 0, GroveError = 1, ChecksumError = 2 };
enum class NodeStatus : uint8_t { Ok = 0, Timeout = 1, DeviceError = 2, InvalidReply = 3, NotPolled = 4 };
enum class AckResult : uint8_t { Ok = 0, BadVersion = 1, Unsupported = 2 };

#pragma pack(push, 1)
struct Request {
    uint8_t version;
    uint32_t request_id;
};
// All drive messages are bound to the current boot and HELLO request.
enum class Op : uint8_t { Arm = 1, Zero = 2, Plus = 3, Minus = 4, Stop = 5, Lease = 6, Target = 7, Hold = 9, Resume = 10 };
enum class DriveMode : uint8_t { Idle, Holding, Moving, Fault, ProtectiveHold };
enum class Fault : uint8_t { None, Lease, Feedback, Range, NotStationary, Register, Following, Rejected, Timeout,
    HoldRange, FeedbackRange, RampRange, StepSize }; // 13 and 14 retired
struct ControlRequest {
    uint8_t version;
    uint32_t request_id;
    uint32_t boot_id;
    uint32_t session;
    uint8_t op;
    uint8_t mask;
    uint16_t target; // absolute raw count for Target; otherwise zero
};
struct ControlState {
    uint32_t request_id;
    uint8_t mode;
    uint8_t mask;
    uint8_t unconfirmed;
    uint8_t fault;
    uint8_t fault_ch; // 255 = not axis-specific
    uint16_t targets[5]; // requested endpoints, kNoPosition when inactive
};
struct Hello {
    uint8_t version;
    uint8_t capabilities; // right-leg test + full servo + foot feedback
    uint8_t bus_state;
    uint8_t nodes;
    uint8_t joints;
    uint32_t boot_id;
    uint32_t request_id;
    uint32_t session; // fresh CoreS3 nonce for each successful HELLO
};
struct Ack {
    uint8_t version;
    uint8_t command;
    uint8_t result;
    uint32_t boot_id;
    uint32_t request_id;
};
struct NodeSample {
    uint8_t id;
    uint8_t status;
    uint8_t error;
    uint16_t raw; // 0xFFFF for feet and any unsuccessful read
    uint16_t goal;
    uint8_t voltage_dv;
    uint16_t current_raw;
    uint16_t speed_raw;
    uint16_t load_raw;
    uint8_t temp_c;
    uint8_t torque;
    uint8_t moving;
    uint8_t servo_status; // extra servo register; distinct from packet error

};
// Right ID19, left ID29. A0,A1,A2,A3 order. Zero-filled unless the
// corresponding NodeSample is Ok. Load is estimated, not calibrated.
struct FootSample {
    uint16_t mv[4];
    uint16_t grams[4];
    uint8_t saturated_mask;
};
struct Snapshot {
    uint8_t version;
    uint32_t boot_id;
    uint32_t seq;
    uint32_t uptime_ms;
    uint32_t period_us; // sweep start-to-start; 0 before second sweep
    uint32_t scan_us;   // full RS485 sweep duration
    uint32_t tx_drops;  // failed/skipped snapshot USB transmissions since boot
    NodeSample nodes[ver002::kNodeCount];
    ControlState drive;
    FootSample feet[2];
};
#pragma pack(pop)
static_assert(sizeof(ControlRequest) == 17, "control layout");
static_assert(sizeof(ControlState) == 19, "drive state layout");
static_assert(sizeof(Request) == 5, "v19 request layout");
static_assert(sizeof(Hello) == 17, "v19 hello layout");
static_assert(sizeof(Ack) == 11, "v19 ack layout");
static_assert(sizeof(NodeSample) == 18, "v19 node layout");
static_assert(sizeof(FootSample) == 17, "foot sample layout");
static_assert(sizeof(Snapshot) == 294, "v19 snapshot layout");
static_assert(sizeof(Snapshot) <= kUsbMaxPayload, "v19 snapshot exceeds USB cap");

// Each request type has an exact length. Old commands cannot drive the bus.
// A partial command expires after 200 ms of inactivity. On bad CRC/length
// immediately search for another magic, rather than waiting for a new read.
class CommandReader {
public:
    void expire(uint32_t now) {
        if (len_ && uint32_t(now - last_) >= 200) len_ = 0;
    }

    template <class Handler>
    void feed(uint8_t byte, uint32_t now, Handler handler) {
        feed(byte, now, handler, [](const ControlRequest&) {});
    }
    template <class Handler, class ControlHandler>
    void feed(uint8_t byte, uint32_t now, Handler handler, ControlHandler control) {
        expire(now);
        last_ = now;
        buf_[len_++] = byte;
        for (;;) {
            if (!len_) return;
            if (buf_[0] != kUsbMagic0) { discardOne(); continue; }
            if (len_ == 1) return;
            if (buf_[1] != kUsbMagic1) { discardOne(); continue; }
            if (len_ < 5) return;
            const size_t size = buf_[2] == kControl ? sizeof(ControlRequest) : sizeof(Request);
            if (buf_[2] < 0xA0 || buf_[2] > 0xAF ||
                buf_[3] != size || buf_[4] != 0) {
                discardOne(); continue;
            }
            if (len_ < kUsbFrameOverhead + size) return;
            uint16_t got = uint16_t(buf_[5 + size]) | (uint16_t(buf_[6 + size]) << 8);
            if (usbCrc16(buf_ + 2, 3 + size) != got) {
                discardOne(); continue;
            }
            if (buf_[2] == kControl) {
                ControlRequest request{};
                memcpy(&request, buf_ + 5, sizeof(request));
                len_ = 0;
                control(request);
                return;
            }
            Request request{};
            memcpy(&request, buf_ + 5, sizeof(request));
            uint8_t type = buf_[2];
            len_ = 0;
            handler(type, request);
            return;
        }
    }
private:
    void discardOne() {
        --len_;
        memmove(buf_, buf_ + 1, len_);
    }
    uint8_t buf_[kUsbFrameOverhead + sizeof(ControlRequest)]{};
    size_t len_ = 0;
    uint32_t last_ = 0;
};

// Explicit whitelist. No bus/master reference is available to this dispatcher.
// HELLO is acknowledged by Hello; ping and unsupported v19 commands by Ack.
template <class Send>
bool dispatch(uint8_t type, const Request& request, uint32_t boot_id,
              BusState bus_state, Send send, uint32_t session = 0) {
    if (type < 0xA0 || type > 0xAF) return false;
    if (request.version == kVersion && type == kHelloRequest) {
        Hello hello{kVersion, kCapabilities, static_cast<uint8_t>(bus_state),
                    static_cast<uint8_t>(ver002::kNodeCount),
                    static_cast<uint8_t>(ver002::kJointCount), boot_id, request.request_id, session};
        return send(kHello, &hello, sizeof(hello));
    }
    AckResult result = request.version != kVersion ? AckResult::BadVersion :
                       type == kPing ? AckResult::Ok : AckResult::Unsupported;
    Ack ack{kVersion, type, static_cast<uint8_t>(result), boot_id, request.request_id};
    return send(kAck, &ack, sizeof(ack)) && result == AckResult::Ok;
}
} // namespace ver002_usb
