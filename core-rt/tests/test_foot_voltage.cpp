#include <initializer_list>
#include <assert.h>
#include <string.h>
#include "ads1115_foot.hpp"
#include "ver002/foot_sample.hpp"

using namespace ver002;

struct FakeAdc {
    uint8_t found = 0x48;
    bool second = false, ok = true, ready = true, mismatch = false;
    uint16_t cfg = 0;
    uint16_t raw[4] = {0, 5333, 16000, 26667}; // 0, 1000, 3000, 5000 mV
    unsigned writes = 0, reads = 0;
    bool probe(uint8_t addr) { return addr == found || (second && addr == 0x49); }
    bool writeReg(uint8_t addr, uint8_t reg, uint16_t val) {
        assert(addr == found && reg == foot_adc::kConfig);
        cfg = val; ++writes; return ok;
    }
    bool readReg(uint8_t addr, uint8_t reg, uint16_t& val) {
        assert(addr == found);
        if (!ok) return false;
        if (reg == foot_adc::kConfig)
            val = uint16_t((cfg & 0x7FFF) | (ready ? 0x8000 : 0)) ^ (mismatch ? 0x0200 : 0);
        else {
            assert(reg == foot_adc::kConversion && ready);
            val = raw[((cfg >> 12) & 7) - 4]; ++reads;
        }
        return true;
    }
};

struct Loopback {
    FootVoltage sample{};
    uint32_t now = 0;
    uint8_t id = 19, sentId = 0, sentInst = 0;
    uint8_t reg = 0, count = 0;
    unsigned requests = 0, replies = 0;
    bool online = true, corrupt = false, wrongId = false, badValue = false;
    FtPacket response{};
    void sendStatus(uint8_t who, uint8_t error, const uint8_t* data, uint8_t n) {
        ++replies;
        // Exercise actual FT-SCS builder, endian order, checksum and parser.
        uint8_t frame[48];
        size_t bytes = ftBuild(frame, who, error, data, n);
        if (corrupt) frame[bytes-1] ^= 1;
        response = FtPacket{};
        (void)ftTakePacket(frame, &bytes, &response);
        if (wrongId) response.id = 29;
        if (badValue && response.len >= 2) response.data[0] = response.data[1] = 0xFF;
    }
    bool transact(uint8_t who, uint8_t inst, const uint8_t* data, uint8_t n, FtPacket* out) {
        ++requests; sentId = who; sentInst = inst;
        assert(n == 2); reg = data[0]; count = data[1];
        if (!online) return false;
        uint8_t frame[48]; size_t len = ftBuild(frame, who, inst, data, n);
        FtPacket request{};
        assert(ftTakePacket(frame, &len, &request));
        if (!handleFootVoltage(*this, id, request, sample, now) || corrupt) return false;
        *out = response;
        return true;
    }
};

int main() {
    static_assert(foot_adc::config(0) == 0xC183 && foot_adc::config(3) == 0xF183, "PGA/mux/rate");
    assert(foot_adc::toMv(0) == 0);
    assert(foot_adc::toMv(-1) == 0);
    assert(foot_adc::toMv(26667) == 5000);
    assert(foot_adc::toMv(32767) == 6144);
    FakeAdc io;
    foot_adc::Sampler<FakeAdc> adc(io);
    for (uint32_t t = 0; t <= 9; ++t) adc.tick(t);
    assert(!adc.sample.valid && io.reads == 1);
    // The entire four-corner sweep is published atomically.
    for (uint32_t t = 10; t < 40; ++t) adc.tick(t);
    assert(adc.sample.fresh(39) && adc.sample.mv[0] == 0 && adc.sample.mv[1] == 1000 &&
           adc.sample.mv[2] == 3000 && adc.sample.mv[3] == 5000);
    Loopback bus;
    bus.sample = adc.sample; bus.now = 39;
    FootVoltage result{};
    assert(readFootVoltage(bus, 19, result) == FootReadStatus::Ok);
    assert(bus.sentId == 19 && bus.sentInst == kFtRead && bus.reg == 0x10 && bus.count == 8);
    assert(result.valid && result.mv[0] == 0 && result.mv[1] == 1000 && result.mv[2] == 3000 && result.mv[3] == 5000);
    assert(bus.response.data[2] == 0xE8 && bus.response.data[3] == 0x03);
    assert(bus.response.data[6] == 0x88 && bus.response.data[7] == 0x13);
    unsigned requests = bus.requests;
    for (uint8_t invalid : {11, 21, 254, 1}) assert(readFootVoltage(bus, invalid, result) == FootReadStatus::InvalidReply);
    assert(bus.requests == requests);
    FtPacket wrong{}; wrong.id = 29; wrong.inst = kFtRead; wrong.len = 2;
    wrong.data[0] = 0x10; wrong.data[1] = 8;
    assert(!handleFootVoltage(bus, 19, wrong, bus.sample, 39));
    wrong.id = 19; wrong.inst = kFtWrite;
    assert(!handleFootVoltage(bus, 19, wrong, bus.sample, 39));
    wrong.inst = kFtRead; wrong.data[1] = 6;
    assert(!handleFootVoltage(bus, 19, wrong, bus.sample, 39));
    bus.now = 289; // expired, not a 0V sample
    assert(readFootVoltage(bus, 19, result) == FootReadStatus::Unavailable && !result.valid);
    assert(bus.response.inst == kFootUnavailable && bus.response.len == 0);
    FtPacket ping{}; ping.id = 19; ping.inst = kFtPing;
    assert(handleFootVoltage(bus, 19, ping, bus.sample, bus.now));
    assert(bus.response.inst == 0 && bus.response.len == 0);
    ping.inst = kFtRead; ping.len = 2; ping.data[0] = kFootIdentityReg; ping.data[1] = kFootIdentityLen;
    assert(handleFootVoltage(bus, 19, ping, bus.sample, bus.now));
    assert(validFootIdentity(19, bus.response.data, bus.response.len));
    bus.now = 39;
    bus.corrupt = true;
    assert(readFootVoltage(bus, 19, result) == FootReadStatus::Timeout);
    bus.corrupt = false; bus.wrongId = true;
    assert(readFootVoltage(bus, 19, result) == FootReadStatus::InvalidReply);
    bus.wrongId = false; bus.badValue = true;
    assert(readFootVoltage(bus, 19, result) == FootReadStatus::InvalidReply && !result.valid);
    bus.badValue = false; bus.id = 29;
    assert(readFootVoltage(bus, 29, result) == FootReadStatus::Ok);
    bus.online = false;
    assert(readFootVoltage(bus, 29, result) == FootReadStatus::Timeout && !result.valid);
    // Production firmware probes identity and ADC in order and publishes kg + mV.
    bus.online = true;
    for (uint8_t id : {19,29}) {
        bus.id = id; bus.now = 39;
        ver002_usb::FootSample live{};
        unsigned services = 0;
        auto service = [&]{ ++services; };
        const unsigned before = bus.requests;
        auto r = probeFoot(bus, *findNode(id), live, service);
        assert(r.status == ProbeStatus::Ok && services == 1 && bus.requests == before+2);
        assert(live.mv[0] == 0 && live.mv[1] == 1000 && live.grams[0] == 0 && live.grams[1] == 70);
        assert(live.mv[3] == 5000 && live.grams[3] == 2000 && live.saturated_mask == 8);
        bus.now = 289;
        r = probeFoot(bus, *findNode(id), live, service);
        assert(r.status == ProbeStatus::DeviceError && r.error == kFootUnavailable);
        for (unsigned i=0;i<4;++i) assert(!live.mv[i] && !live.grams[i]);
        assert(!live.saturated_mask);
        bus.online = false;
        r = probeFoot(bus, *findNode(id), live, service);
        assert(r.status == ProbeStatus::Timeout && services == 2);
        bus.online = true;
    }
    // I2C failure invalidates previous sample immediately; recover after retry.
    io.ok = false; adc.tick(40);
    assert(!adc.sample.valid && !adc.address());
    io.ok = true;
    for (uint32_t t = 250; t <= 289; ++t) adc.tick(t);
    assert(adc.sample.fresh(289));
    FakeAdc absent; absent.found = 0;
    foot_adc::Sampler<FakeAdc> missed(absent);
    missed.tick(0);
    assert(!missed.sample.valid && !strcmp(missed.error(), "adc_not_found"));
    FakeAdc multiple; multiple.second = true;
    foot_adc::Sampler<FakeAdc> duplicate(multiple);
    duplicate.tick(0);
    assert(!duplicate.sample.valid && !strcmp(duplicate.error(), "multiple_adc"));
    FakeAdc stuck; stuck.ready = false;
    foot_adc::Sampler<FakeAdc> timeout(stuck);
    for (uint32_t t = 0; t <= 30; ++t) timeout.tick(t);
    assert(!timeout.sample.valid && !strcmp(timeout.error(), "conversion_timeout"));
    FakeAdc wrongCfg; wrongCfg.mismatch = true;
    foot_adc::Sampler<FakeAdc> mismatch(wrongCfg);
    mismatch.tick(0); mismatch.tick(9);
    assert(!mismatch.sample.valid && !strcmp(mismatch.error(), "config_mismatch"));
    FakeAdc over; over.raw[0] = 32767;
    foot_adc::Sampler<FakeAdc> range(over);
    range.tick(0); range.tick(9);
    assert(!range.sample.valid && !strcmp(range.error(), "input_range"));
    return 0;
}
