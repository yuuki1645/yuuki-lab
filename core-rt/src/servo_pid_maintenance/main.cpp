// Isolated, interactive USB text maintenance firmware, not a drive firmware.
#include <Arduino.h>
#include "../grove_power.hpp"
#include "pid_maintenance.hpp"

namespace pm=pid_maintenance;
static HardwareSerial gBus(1);
static FtBus gFt;
static bool gReady=false, gWriteFailed=false;
static FtDiagnostics gDiag;
// Dedicated maintenance transport: capture response details and use a longer
// WRITE reply window, leaving ordinary 25ms READ/control timeouts unchanged.
struct MaintenanceBus {
    bool transact(uint8_t id,uint8_t op,const uint8_t* params,uint8_t len,FtPacket* reply) {
        gDiag=FtDiagnostics{};
        const uint32_t start=millis();
        const bool received=op==kFtWrite ?
            gFt.transact<100>(id,op,params,len,reply) : gFt.transact(id,op,params,len,reply);
        const uint32_t elapsed=uint32_t(millis()-start);
        const bool clean=gDiag.txBytes==unsigned(len)+6 && !gDiag.checksumErrors &&
            !gDiag.lengthErrors && !gDiag.otherIds && !gDiag.overflow && !gDiag.discarded;
        const bool ok=received && clean;
        if (op==kFtWrite || !ok || reply->id!=id || reply->inst!=0 ||
            (op==kFtRead && reply->len!=params[1])) {
            char raw[97]; gDiag.rawHex(raw);
            Serial.printf("BUS ID=%u op=%u reg=%u elapsed_ms=%lu received=%u reply_id=%u error=%u len=%u tx=%lu rx=%lu echo=%lu crc=%lu bad_len=%lu other_id=%lu discarded=%lu overflow=%lu raw=%s\n",
                unsigned(id),unsigned(op),unsigned(params[0]),(unsigned long)elapsed,unsigned(received),
                unsigned(reply->id),unsigned(reply->inst),unsigned(reply->len),
                (unsigned long)gDiag.txBytes,(unsigned long)gDiag.rxBytes,(unsigned long)gDiag.echoes,
                (unsigned long)gDiag.checksumErrors,(unsigned long)gDiag.lengthErrors,
                (unsigned long)gDiag.otherIds,(unsigned long)gDiag.discarded,
                (unsigned long)gDiag.overflow,raw);
        }
        return ok;
    }
    bool cleanWriteSilence(uint8_t id,const uint8_t* params) const {
        return pm::cleanWriteSilence(gDiag,id,params);
    }
};
static MaintenanceBus gMaintenance;

struct SerialLog {
    void config(unsigned ch,const char* stage,const pm::Config& cfg) {
        Serial.printf("%s ID=%u P=%u I=%u D=%u config9_39=",stage,
            unsigned(ver002::jointId(ch)),unsigned(cfg.p()),unsigned(cfg.i()),unsigned(cfg.d()));
        for (auto b:cfg.bytes) Serial.printf("%02X",unsigned(b));
        Serial.printf(" return_delay_raw=%u return_level=%u\n",unsigned(cfg.response[0]),unsigned(cfg.response[1]));
    }
    void write(unsigned ch,const char* stage,pm::WriteResult r) {
        Serial.printf("WRITE ID=%u stage=%s result=%s\n",unsigned(ver002::jointId(ch)),stage,pm::writeName(r));
    }
    void confirmed(unsigned ch) {
        Serial.printf("READBACK CONFIRMED ID=%u P/config unchanged except target, locked, torque OFF\n",unsigned(ver002::jointId(ch)));
    }
    void feedback(unsigned ch,uint8_t expected,const uint8_t* d) {
        Serial.printf("FEEDBACK ID=%u torque=%u lock=%u expected_lock=%u position=%u speed=%u status=%u moving=%u\n",
            unsigned(ver002::jointId(ch)),unsigned(d[0]),unsigned(d[15]),unsigned(expected),
            unsigned(ftU16Le(d+16)),unsigned(ftU16Le(d+18)),unsigned(d[25]),unsigned(d[26]));
    }
    void failure(unsigned ch,const char* cause) {
        Serial.printf("FAIL ID=%u reason=%s\n",unsigned(ver002::jointId(ch)),cause);
    }
};

void setup() {
    Serial.begin(115200);
    if (core_grove::enablePower() && ftBuilderOk()) {
        gFt.begin(&gBus,8,9);
        gFt.observe(&gDiag);
        gReady=true;
    }
    // No automatic bus write, no USB v20 HELLO, no torque ON.
}

static void execute(const char* line) {
    const auto cmd=pm::parse(line);
    if (cmd==pm::Command::Invalid) { Serial.println("INVALID COMMAND"); return; }
    const bool change=cmd==pm::Command::Apply || cmd==pm::Command::Restore;
    if (!gReady) { Serial.println("FAIL BUS NOT READY"); return; }
    if (change && gWriteFailed) {
        Serial.println("FAIL WRITE LATCHED; inspect, power cycle, VERIFY before retry");
        return;
    }
    SerialLog log;
    const bool ok=pm::run(gMaintenance,cmd,log,[](unsigned ms){ delay(ms); });
    if (!ok && change) gWriteFailed=true;
    Serial.println(ok ? "PASS ALL 10" : "FAIL NOT VERIFIED; DO NOT DRIVE");
}

void loop() {
    static char line[32]{};
    static unsigned len=0;
    static bool invalid=false;
    static uint32_t lastNotice=0;
    if (uint32_t(millis()-lastNotice)>=2000) {
        lastNotice=millis();
        Serial.println(gReady ? "PID MAINTENANCE (NO DRIVE): APPLY P36 ALL | RESTORE P32 ALL | VERIFY P36 ALL | VERIFY P32 ALL" :
            "FAIL BUS NOT READY");
    }
    for (unsigned i=0;i<64 && Serial.available()>0;++i) {
        const int c=Serial.read();
        if (c=='\r' || c=='\n') {
            if (invalid) Serial.println("INVALID COMMAND");
            else if (len) { line[len]=0; execute(line); }
            len=0; invalid=false;
            // Drain stale input across a completed command. A subsequent
            // command must be explicitly sent again by the operator.
            while (Serial.available()>0) Serial.read();
            break;
        } else if (c<32 || c>126 || len>=sizeof(line)-1) invalid=true;
        else if (!invalid) line[len++]=char(c);
    }
    delay(10);
}
