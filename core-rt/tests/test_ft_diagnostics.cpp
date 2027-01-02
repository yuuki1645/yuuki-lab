#include <assert.h>
#include <string.h>
#include "foot_voltage_test/diagnostic.hpp"

using namespace foot_diag;
static unsigned requests = 0;
static bool footOnline = true, pingOnline = true, adcAvailable = true;
static void inject(HardwareSerial& uart, uint8_t id, uint8_t status, const uint8_t* data, uint8_t len) {
    uint8_t frame[48];
    const size_t n = ftBuild(frame, id, status, data, len);
    uart.inject(frame, n);
}
static void respond(HardwareSerial& uart, const uint8_t* tx, size_t n) {
    ++requests;
    uint8_t buf[48];
    memcpy(buf, tx, n);
    FtPacket p{};
    assert(ftTakePacket(buf, &n, &p) && n == 0);
    // Read-only scope enforced by actual transmitted packets.
    assert(p.inst == kFtPing || p.inst == kFtRead);
    if (p.id >= 11 && p.id <= 15) {
        assert(p.inst == kFtRead && p.len == 2 && p.data[0] == kFtRegPresent && p.data[1] == 2);
        const uint8_t position[] = {0, 8};
        inject(uart, p.id, 0, position, 2);
        return;
    }
    assert(p.id == 19);
    if (!footOnline) return;
    if (p.inst == kFtPing) {
        assert(p.len == 0);
        if (pingOnline) inject(uart, p.id, 0, nullptr, 0);
    } else if (p.data[0] == ver002::kFootIdentityReg) {
        assert(p.data[1] == ver002::kFootIdentityLen);
        uint8_t identity[ver002::kFootIdentityLen];
        ver002::footIdentity(p.id, identity);
        inject(uart, p.id, 0, identity, sizeof(identity));
    } else {
        assert(p.data[0] == ver002::kFootVoltageReg && p.data[1] == ver002::kFootVoltageLen);
        const uint8_t mv[] = {0, 0, 0xe8, 3, 0xd0, 7, 0x88, 0x13};
        if (adcAvailable) inject(uart, p.id, 0, mv, sizeof(mv));
        else inject(uart, p.id, ver002::kFootUnavailable, nullptr, 0);
    }
}
static void echoNoise(HardwareSerial& uart, const uint8_t* tx, size_t n) {
    uart.inject(tx, n); // request echo
    uint8_t wrong[48];
    const size_t len = ftBuild(wrong, 19, 0, nullptr, 0);
    wrong[len-1] ^= 1;
    uart.inject(wrong, len); // checksum failure
    inject(uart, 29, 0, nullptr, 0); // valid but different ID
    inject(uart, 19, 0, nullptr, 0); // valid target
}
int main() {
    HardwareSerial uart(1);
    FtBus bus; FtDiagnostics diag;
    bus.observe(&diag); bus.begin(&uart, 8, 9);
    uart.onWrite = echoNoise;
    FtPacket p{};
    assert(bus.transact(19, kFtPing, nullptr, 0, &p));
    assert(diag.txBytes == 6 && diag.rxBytes == 24 && diag.frames == 3);
    assert(diag.echoes == 1 && diag.otherIds == 1 && diag.matched == 1 && diag.checksumErrors == 1);
    assert(diag.rawLen == 24);
    char hex[97]; diag.rawHex(hex);
    assert(strlen(hex) == 48 && !strncmp(hex, "FFFF13", 6));
    uart.onWrite = nullptr;
    assert(!bus.transact(19, kFtPing, nullptr, 0, &p));
    assert(diag.rawLen == 0 && diag.rxBytes == 24 && diag.txBytes == 12);
    // The maintenance-only timeout specialization must not alter the
    // 25ms default used by ordinary control/read callers.
    const auto defaultStart=millis();
    assert(!bus.transact(19, kFtPing, nullptr, 0, &p));
    const auto defaultElapsed=millis()-defaultStart;
    const auto maintenanceStart=millis();
    assert(!bus.transact<100>(19, kFtPing, nullptr, 0, &p));
    const auto maintenanceElapsed=millis()-maintenanceStart;
    assert(defaultElapsed>=25 && defaultElapsed<30);
    assert(maintenanceElapsed>=100 && maintenanceElapsed<105);
    // Slave diagnostics: other ID discarded; addressed request matched.
    bus.begin(&uart, 5, 6); // reset master echo history before slave scenario
    inject(uart, 11, kFtPing, nullptr, 0);
    inject(uart, 19, kFtPing, nullptr, 0);
    assert(bus.pollForMe(19, &p));
    assert(diag.otherIds == 2 && diag.matched == 2 && p.inst == kFtPing);
    bus.sendStatus(19, 0, nullptr, 0);
    assert(diag.txBytes == 30);
    // Bounded hex capture and invalid length counter.
    FtDiagnostics capture;
    for (unsigned i = 0; i < 100; ++i) capture.capture(uint8_t(i));
    assert(capture.rxBytes == 100 && capture.rawLen == 48);
    capture.rawHex(hex); assert(strlen(hex) == 96);
    uint8_t bad[] = {255,255,19,1,0,0};
    size_t badLen = sizeof(bad);
    assert(!ftTakePacket(bad,&badLen,&p,&capture) && capture.lengthErrors == 1);

    uart.onWrite = respond;
    unsigned reports = 0;
    auto report = [&](uint8_t, const char*, const Result&) { ++reports; };
    auto s = run(bus, report);
    assert(s.servoOk() == 5 && s.ping.status == Status::Ok && s.identity.status == Status::Ok);
    assert(s.voltage.status == Status::Ok && s.sample.valid && s.sample.mv[3] == 5000);
    assert(requests == 8 && reports == 8);
    footOnline = false; requests = reports = 0;
    s = run(bus, report);
    assert(s.servoOk() == 5 && s.ping.status == Status::Timeout && s.identity.status == Status::Timeout);
    assert(s.voltage.status == Status::NotRun && !s.sample.valid && requests == 7 && reports == 7);
    footOnline = true; pingOnline = false; adcAvailable = false;
    s = run(bus, report);
    assert(s.ping.status == Status::Timeout && s.identity.status == Status::Ok);
    assert(s.voltage.status == Status::AdcUnavailable && !s.sample.valid);
}
