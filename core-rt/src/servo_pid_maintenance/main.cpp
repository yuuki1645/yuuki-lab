// Isolated, interactive USB text maintenance firmware, not a drive firmware.
#include <Arduino.h>
#include "../grove_power.hpp"
#include "pid_maintenance.hpp"

namespace pm=pid_maintenance;
static HardwareSerial gBus(1);
static FtBus gFt;
static bool gReady=false, gWriteFailed=false;

struct SerialLog {
    void config(unsigned ch,const char* stage,const pm::Config& cfg) {
        Serial.printf("%s ID=%u P=%u I=%u D=%u config9_39=",stage,
            unsigned(ver002::jointId(ch)),unsigned(cfg.p()),unsigned(cfg.i()),unsigned(cfg.d()));
        for (auto b:cfg.bytes) Serial.printf("%02X",unsigned(b));
        Serial.println();
    }
    void failure(unsigned ch,const char* cause) {
        Serial.printf("FAIL ID=%u reason=%s\n",unsigned(ver002::jointId(ch)),cause);
    }
};

void setup() {
    Serial.begin(115200);
    if (core_grove::enablePower() && ftBuilderOk()) {
        gFt.begin(&gBus,8,9);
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
    const bool ok=pm::run(gFt,cmd,log,[](unsigned ms){ delay(ms); });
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
