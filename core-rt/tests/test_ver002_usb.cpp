#include <cassert>
#include <cstdio>
#include <cstring>
#include <vector>
#include "ver002_usb.hpp"
#include "df9_force.hpp"

namespace u = ver002_usb;
using Bytes = std::vector<uint8_t>;

static Bytes frame(uint8_t type, const void* data, uint16_t len) {
    uint8_t buf[kUsbMaxPayload + kUsbFrameOverhead];
    auto n = usbBuildFrame(buf, sizeof(buf), type, data, len);
    assert(n);
    return Bytes(buf, buf + n);
}

static void printHex(const Bytes& bytes) {
    for (auto b : bytes) std::printf("%02x", b);
    std::puts("");
}

int main(int argc, char**) {
    constexpr uint32_t boot = 0x12345678;
    u::Request request{u::kVersion, 0x11223344};
    const Bytes ping = frame(u::kPing, &request, sizeof(request));
    const Bytes hello = frame(u::kHelloRequest, &request, sizeof(request));
    u::CommandReader parser;
    std::vector<uint8_t> calls;
    auto handler = [&](uint8_t type, const u::Request& req) {
        assert(req.version == u::kVersion && req.request_id == request.request_id);
        calls.push_back(type);
    };
    for (uint8_t b : ping) parser.feed(b, 0, handler);
    assert(calls == std::vector<uint8_t>{u::kPing});
    auto corrupted = hello;
    corrupted.back() ^= 1;
    for (uint8_t b : corrupted) parser.feed(b, 1, handler);
    for (uint8_t b : hello) parser.feed(b, 1, handler);
    assert(calls.size() == 2 && calls.back() == u::kHelloRequest);
    // Bad length, payload with magic, a truncated frame then timeout, and old
    // drive command must not be dispatched; next good request still works.
    auto badLen = ping;
    badLen[3] = 0xFF;
    for (uint8_t b : badLen) parser.feed(b, 2, handler);
    auto legacy = frame(0x88, &request, sizeof(request));
    for (uint8_t b : legacy) parser.feed(b, 2, handler);
    for (size_t i = 0; i < 8; ++i) parser.feed(ping[i], 3, handler);
    for (uint8_t b : ping) parser.feed(b, 250, handler);
    assert(calls.size() == 3);
    for (uint8_t b : ping) parser.feed(b, 251, handler);
    assert(calls.size() == 4);
    Bytes reply;
    auto sender = [&](uint8_t type, const void* data, uint16_t size) {
        reply = frame(type, data, size);
        return true;
    };
    assert(!u::dispatch(0x88, request, boot, u::BusState::Ready, sender));
    assert(reply.empty());
    assert(!u::dispatch(0xA2, request, boot, u::BusState::Ready, sender));
    assert(reply[2] == u::kAck && reply[7] == static_cast<uint8_t>(u::AckResult::Unsupported));
    u::Request wrong{15, 1};
    assert(!u::dispatch(u::kHelloRequest, wrong, boot, u::BusState::Ready, sender));
    assert(reply[7] == static_cast<uint8_t>(u::AckResult::BadVersion));
    assert(u::dispatch(u::kHelloRequest, request, boot, u::BusState::Ready, sender));
    Bytes helloReply = reply;
    assert(u::dispatch(u::kPing, request, boot, u::BusState::Ready, sender));
    Bytes ackReply = reply;
    u::Snapshot snap{};
    snap.version = u::kVersion;
    snap.boot_id = boot;
    snap.seq = 9;
    snap.uptime_ms = 1000;
    snap.period_us = 780000;
    snap.scan_us = 280000;
    snap.tx_drops = 2;
    for (size_t i = 0; i < ver002::kNodeCount; ++i) {
        snap.nodes[i].id = ver002::kNodes[i].id;
        snap.nodes[i].status = static_cast<uint8_t>(u::NodeStatus::Timeout);
        snap.nodes[i].raw = u::kNoPosition;
    }
    snap.nodes[0] = {11, static_cast<uint8_t>(u::NodeStatus::Ok), 0, 2111, 2112, 120, 100, 123, 44, 35, 1, 0, 0};
    snap.nodes[10].status = static_cast<uint8_t>(u::NodeStatus::Ok);
    const uint16_t mv[] = {0, 1000, 2358, 4500};
    for (unsigned i = 0; i < 4; ++i) {
        snap.feet[0].mv[i] = mv[i];
        snap.feet[0].grams[i] = uint16_t(lroundf(df9FootForceKg(mv[i]) * 1000.f));
    }
    snap.feet[0].saturated_mask = 8;
    u::ControlRequest motion{u::kVersion, 0x11223345, boot, request.request_id, uint8_t(u::Op::Arm), 31, 0};
    auto motionFrame = frame(u::kControl, &motion, sizeof(motion));
    int driveCalls = 0;
    auto driveHandler = [&](const u::ControlRequest& got) {
        assert(memcmp(&got, &motion, sizeof(got)) == 0); ++driveCalls;
    };
    auto badMotion = motionFrame; badMotion.back() ^= 1;
    for (auto b : badMotion) parser.feed(b, 252, handler, driveHandler);
    for (auto b : motionFrame) parser.feed(b, 253, handler, driveHandler);
    assert(driveCalls == 1);
    snap.drive.fault_ch = 255;
    for (unsigned ch=0;ch<5;++ch) snap.drive.targets[ch]=u::kNoPosition;
    if (argc > 1) {
        printHex(ping);
        printHex(helloReply);
        printHex(ackReply);
        printHex(frame(u::kSnapshot, &snap, sizeof(snap)));
        printHex(motionFrame);
    }
}
