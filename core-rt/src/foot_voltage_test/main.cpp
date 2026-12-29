/** Ver_002 CoreS3: read-only RS485 and right foot ADC bench diagnostics.
 * No WRITE, broadcast, torque or driving; normal ver002 remains unchanged.
 */
#include <Arduino.h>
#include <M5Unified.h>
#include <stdio.h>
#include <string.h>
#include "diagnostic.hpp"
#include "df9_force.hpp"

static HardwareSerial gBus(1);
static FtBus gFt;
static FtDiagnostics gDiag, gPrevious;
static bool gReady = false;
static const char* gSetupError = "not_initialized";
static uint32_t gCycle = 0;
static uint32_t gServoRx[5]{}, gPingRx = 0, gIdentityRx = 0, gVoltageRx = 0;
// The DF9-40 divider is powered by Port A's nominal 5V, not the old 3.3V.
static constexpr float kFootExcitationV = 5.0f;
static float forceKg(uint16_t mv) {
    return df9VoltageToForceKg(mv / 1000.0f, kFootExcitationV);
}
static const char* limitMark(float kg) {
    return kg >= kDf9ForceMaxKg ? "+" : "";
}
static constexpr uint16_t kBg = 0x0841, kPanel = 0x10a3, kWhite = 0xffff;
static constexpr uint16_t kGreen = 0x07ef, kAmber = 0xfd20, kRed = 0xf986, kDim = 0x94b2;

static uint16_t color(foot_diag::Status st) {
    using S = foot_diag::Status;
    return st == S::Ok ? kGreen : st == S::NotRun ? kDim :
           st == S::AdcUnavailable ? kAmber : kRed;
}
static void row(int y, const char* text, uint16_t fg = kWhite, int size = 1) {
    // Clear only the changed row, no full-screen flash during live diagnostics.
    M5.Display.fillRect(0, y, 320, size == 2 ? 19 : 12, kBg);
    M5.Display.setTextSize(size);
    M5.Display.setTextColor(fg, kBg);
    M5.Display.setCursor(7, y + 1);
    M5.Display.print(text);
}
static void draw(const foot_diag::Sweep& s) {
    char line[96];
    snprintf(line, sizeof(line), "RIGHT LEG %u/5 | FOOT 19", s.servoOk());
    row(35, line, s.servoOk() == 5 ? kGreen : kAmber, 2);
    for (unsigned i = 0; i < 5; ++i) {
        const auto& r = s.servo[i];
        if (r.status == foot_diag::Status::Ok)
            snprintf(line, sizeof(line), "ID %u OK pos %4u (%+.1f deg) rx:%lu", ver002::jointId(i),
                     r.raw, (int(r.raw) - 2048) * 360.0 / 4096.0, (unsigned long)gServoRx[i]);
        else snprintf(line, sizeof(line), "ID %u %s err:%02X rx:%lu", ver002::jointId(i), foot_diag::name(r.status), r.error, (unsigned long)gServoRx[i]);
        row(57 + int(i)*13, line, color(r.status));
    }
    snprintf(line, sizeof(line), "PING:%s(%lu) ID:%s(%lu)", foot_diag::name(s.ping.status), (unsigned long)gPingRx, foot_diag::name(s.identity.status), (unsigned long)gIdentityRx);
    row(125, line, color(s.identity.status));
    if (s.sample.valid) {
        const float a0 = forceKg(s.sample.mv[0]), a1 = forceKg(s.sample.mv[1]);
        const float a2 = forceKg(s.sample.mv[2]), a3 = forceKg(s.sample.mv[3]);
        const bool limited = a0 >= kDf9ForceMaxKg || a1 >= kDf9ForceMaxKg ||
                             a2 >= kDf9ForceMaxKg || a3 >= kDf9ForceMaxKg;
        snprintf(line, sizeof(line), "ADC:ok rx:%lu  EST sum:%s%.2f kg",
                 (unsigned long)gVoltageRx, limited ? ">=" : "", a0+a1+a2+a3);
        row(139, line, limited ? kAmber : kGreen);
        snprintf(line, sizeof(line), "A0 %.2f%s  A1 %.2f%s kg", a0, limitMark(a0), a1, limitMark(a1));
        row(153, line, limited ? kAmber : kGreen, 2);
        snprintf(line, sizeof(line), "A3 %.2f%s  A2 %.2f%s kg", a3, limitMark(a3), a2, limitMark(a2));
        row(173, line, limited ? kAmber : kGreen, 2);
    } else {
        snprintf(line, sizeof(line), "ADC:%s  rx:%lu", foot_diag::name(s.voltage.status), (unsigned long)gVoltageRx);
        row(139, line, color(s.voltage.status));
        row(153, "A0 ----  A1 ---- kg", kDim, 2); row(173, "A3 ----  A2 ---- kg", kDim, 2);
    }
    snprintf(line, sizeof(line), "UART TX %lu  RX %lu  good %lu", (unsigned long)gDiag.txBytes,
             (unsigned long)gDiag.rxBytes, (unsigned long)gDiag.matched); row(195, line);
    snprintf(line, sizeof(line), "CRC %lu  echo %lu  other %lu  len %lu", (unsigned long)gDiag.checksumErrors,
             (unsigned long)gDiag.echoes, (unsigned long)gDiag.otherIds, (unsigned long)gDiag.lengthErrors); row(208, line);
    snprintf(line, sizeof(line), "#%lu  uptime %lus  %s", (unsigned long)gCycle, (unsigned long)(millis()/1000),
             s.identity.status == foot_diag::Status::Ok ? "FOOT LINK OK" : s.servoOk() ? "CHECK FOOT LINK" : "CHECK MASTER/BUS");
    row(222, line, s.identity.status == foot_diag::Status::Ok ? kGreen : kAmber);
}
static void report(uint8_t id, const char* op, const foot_diag::Result& r) {
    const auto rx = gDiag.rxBytes - gPrevious.rxBytes;
    if (id >= 11 && id <= 15) gServoRx[id-11] = rx;
    else if (!strcmp(op, "ping")) gPingRx = rx;
    else if (!strcmp(op, "identity")) gIdentityRx = rx;
    else if (!strcmp(op, "voltage")) gVoltageRx = rx;
    char raw[97]; gDiag.rawHex(raw);
    if (Serial && Serial.availableForWrite() >= 300) {
        Serial.printf("@bus id=%u op=%s status=%s err=%u tx=%lu rx=%lu frames=%lu echo=%lu other=%lu crc=%lu lenerr=%lu drop=%lu overflow=%lu raw=%s\n",
            id, op, foot_diag::name(r.status), r.error,
            (unsigned long)(gDiag.txBytes-gPrevious.txBytes), (unsigned long)(gDiag.rxBytes-gPrevious.rxBytes),
            (unsigned long)(gDiag.frames-gPrevious.frames), (unsigned long)(gDiag.echoes-gPrevious.echoes),
            (unsigned long)(gDiag.otherIds-gPrevious.otherIds), (unsigned long)(gDiag.checksumErrors-gPrevious.checksumErrors),
            (unsigned long)(gDiag.lengthErrors-gPrevious.lengthErrors), (unsigned long)(gDiag.discarded-gPrevious.discarded),
            (unsigned long)(gDiag.overflow-gPrevious.overflow), raw[0] ? raw : "-");
    }
    gPrevious = gDiag;
}
void setup() {
    auto cfg = M5.config();
    cfg.serial_baudrate = 0;
    cfg.internal_imu = false;
    cfg.internal_rtc = false;
    cfg.internal_mic = false;
    cfg.internal_spk = false;
    M5.begin(cfg);
    M5.Display.setRotation(0);
    if (M5.Display.width() < M5.Display.height()) M5.Display.setRotation(1);
    M5.Display.setBrightness(128);
    M5.Display.fillScreen(kBg);
    M5.Display.fillRect(0, 0, 320, 34, kPanel);
    M5.Display.setTextColor(kWhite, kPanel);
    M5.Display.setTextSize(2);
    M5.Display.setCursor(7, 2); M5.Display.print("RS485 DIAGNOSTICS");
    M5.Display.setTextSize(1);
    M5.Display.setCursor(7, 21); M5.Display.print("PORT B  RX8 TX9  115200  READ ONLY");
    Serial.setTxBufferSize(1024);
    Serial.setTxTimeoutMs(20);
    Serial.begin(115200);
    // M5Unified owns internal I2C after display initialization. Do not
    // reinitialize Wire1 on those same pins (normal ver002 uses Wire1).
    M5.Power.setExtOutput(true);
    delay(50);
    if (!M5.Power.getExtOutput()) { gSetupError = "grove_power"; return; }
    if (!ftBuilderOk()) { gSetupError = "ft_checksum"; return; }
    gFt.observe(&gDiag);
    gFt.begin(&gBus, 8, 9);  // CoreS3 PORT.B / U094
    gReady = true;
    Serial.println("@hello name=ver002-right-foot-diagnostics id=19 mode=read_only rx=8 tx=9 baud=115200");
}
void loop() {
    if (!gReady) {
        row(40, gSetupError, kRed, 2);
        if (Serial) Serial.printf("@err %s\n", gSetupError);
        delay(1000); return;
    }
    gVoltageRx = 0;
    const auto s = foot_diag::run(gFt, report);
    ++gCycle;
    draw(s);
    if (Serial && Serial.availableForWrite() >= 160) {
        Serial.printf("@diag cycle=%lu servo_ok=%u/5 ping=%s identity=%s voltage=%s\n",
            (unsigned long)gCycle, s.servoOk(), foot_diag::name(s.ping.status), foot_diag::name(s.identity.status), foot_diag::name(s.voltage.status));
        if (s.sample.valid)
            Serial.printf("@foot id=19 status=ok A0_mV=%u A1_mV=%u A2_mV=%u A3_mV=%u\n",
                s.sample.mv[0], s.sample.mv[1], s.sample.mv[2], s.sample.mv[3]);
        else if (s.identity.status != foot_diag::Status::Ok)
            Serial.printf("@foot id=19 status=%s\n", s.identity.status == foot_diag::Status::Timeout ? "identity_timeout" : "identity_invalid");
        else Serial.printf("@foot id=19 status=%s\n", foot_diag::name(s.voltage.status));
    }
    delay(200);
}
