#pragma once

// Ver_002 USB v16. Uses the existing AA55/type/len16/CRC16 envelope.
// Payloads are little endian; distinct message IDs cannot be interpreted as v15.
#include "usb_frame.hpp"
#include "ver002_bus.hpp"

namespace ver002_usb {
constexpr uint8_t kVersion = 16;
constexpr uint8_t kHello = 0x20;
constexpr uint8_t kSnapshot = 0x21;
constexpr uint8_t kAck = 0x22;
constexpr uint8_t kHelloRequest = 0xA0;
constexpr uint8_t kPing = 0xA1;
// Read-only + extended SM105BL feedback capability. Old 85-byte v16 is
// intentionally rejected at HELLO (the framing and heartbeat stay unchanged).
constexpr uint8_t kReadOnly = 1;
constexpr uint8_t kFullFeedback = 2;
constexpr uint8_t kCapabilities = kReadOnly | kFullFeedback;
constexpr uint16_t kNoPosition = 0xFFFF;
constexpr uint32_t kHeartbeatTimeoutMs = 3000;
enum class BusState : uint8_t { Ready = 0, GroveError = 1, ChecksumError = 2 };
enum class NodeStatus : uint8_t { Ok = 0, Timeout = 1, DeviceError = 2, InvalidReply = 3 };
enum class AckResult : uint8_t { Ok = 0, BadVersion = 1, Unsupported = 2 };

#pragma pack(push, 1)
struct Request {
    uint8_t version;
    uint32_t request_id;
};
struct Hello {
    uint8_t version;
    uint8_t capabilities; // read-only + full servo feedback
    uint8_t bus_state;
    uint8_t nodes;
    uint8_t joints;
    uint32_t boot_id;
    uint32_t request_id;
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
struct Snapshot {
    uint8_t version;
    uint32_t boot_id;
    uint32_t seq;
    uint32_t uptime_ms;
    uint32_t period_us; // sweep start-to-start; 0 before second sweep
    uint32_t scan_us;   // full RS485 sweep duration
    uint32_t tx_drops;  // failed/skipped snapshot USB transmissions since boot
    NodeSample nodes[ver002::kNodeCount];
};
#pragma pack(pop)
static_assert(sizeof(Request) == 5, "v16 request layout");
static_assert(sizeof(Hello) == 13, "v16 hello layout");
static_assert(sizeof(Ack) == 11, "v16 ack layout");
static_assert(sizeof(NodeSample) == 18, "v16 node layout");
static_assert(sizeof(Snapshot) == 241, "v16 snapshot layout");
static_assert(sizeof(Snapshot) <= kUsbMaxPayload, "v16 snapshot exceeds USB cap");

// The only accepted request envelope is 5 bytes in the reserved v16 command
// range. Old commands and corrupted lengths are discarded, not dispatched.
// A partial command expires after 200 ms of inactivity. On bad CRC/length
// immediately search for another magic, rather than waiting for a new read.
class CommandReader {
public:
    void expire(uint32_t now) {
        if (len_ && uint32_t(now - last_) >= 200) len_ = 0;
    }

    template <class Handler>
    void feed(uint8_t byte, uint32_t now, Handler handler) {
        expire(now);
        last_ = now;
        buf_[len_++] = byte;
        for (;;) {
            if (!len_) return;
            if (buf_[0] != kUsbMagic0) { discardOne(); continue; }
            if (len_ == 1) return;
            if (buf_[1] != kUsbMagic1) { discardOne(); continue; }
            if (len_ < 5) return;
            if (buf_[2] < 0xA0 || buf_[2] > 0xAF ||
                buf_[3] != sizeof(Request) || buf_[4] != 0) {
                discardOne(); continue;
            }
            if (len_ < sizeof(buf_)) return;
            uint16_t got = uint16_t(buf_[10]) | (uint16_t(buf_[11]) << 8);
            if (usbCrc16(buf_ + 2, 3 + sizeof(Request)) != got) {
                discardOne(); continue;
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
    uint8_t buf_[kUsbFrameOverhead + sizeof(Request)]{};
    size_t len_ = 0;
    uint32_t last_ = 0;
};

// Explicit whitelist. No bus/master reference is available to this dispatcher.
// HELLO is acknowledged by Hello; ping and unsupported v16 commands by Ack.
template <class Send>
bool dispatch(uint8_t type, const Request& request, uint32_t boot_id,
              BusState bus_state, Send send) {
    if (type < 0xA0 || type > 0xAF) return false;
    if (request.version == kVersion && type == kHelloRequest) {
        Hello hello{kVersion, kCapabilities, static_cast<uint8_t>(bus_state),
                    static_cast<uint8_t>(ver002::kNodeCount),
                    static_cast<uint8_t>(ver002::kJointCount), boot_id, request.request_id};
        return send(kHello, &hello, sizeof(hello));
    }
    AckResult result = request.version != kVersion ? AckResult::BadVersion :
                       type == kPing ? AckResult::Ok : AckResult::Unsupported;
    Ack ack{kVersion, type, static_cast<uint8_t>(result), boot_id, request.request_id};
    return send(kAck, &ack, sizeof(ack)) && result == AckResult::Ok;
}
} // namespace ver002_usb
