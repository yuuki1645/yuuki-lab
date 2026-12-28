/**
 * ATOM S3R を FT-SCS のマスターにする。
 *
 * PORT.A の絶縁 RS485 ユニット（ストレートケーブル）。
 * シールは黄が TXD、白が RXD。こちらは黄 G2 へ送信し、白 G1 で受信する。
 * バスの ID 1 は SM105BL、ID 2 は ATOMS3 Lite。
 * 画面には Lite の乱数、サーボへ出した目標カウント、読み戻した現在カウントを出す。
 * Lite の表面ボタンが押されているあいだは、画面を赤にして BTN を出す。
 *
 * サーボは最初に現在位置を読み、その位置を目標にしてからトルクを入れる。
 * 目標の初期値が 0 なので、先にトルクだけ入れると 0 カウントへ回る。
 * そのあと、読んだ位置の前後だけを往復させる。
 */

#include <M5Unified.h>

#include <stdio.h>

#include "ft_scs.hpp"

// UART1。USB CDC が Serial を使うので、RS485 はこちら。
static HardwareSerial gBus(1);
static FtBus gFt;

// 白 G1 がユニットの RXD、黄 G2 が TXD。atom-rs485 の iso で通った向き。
static constexpr int kRs485RxPin = 1;
static constexpr int kRs485TxPin = 2;

// 読んだ位置から、この幅だけ往復する。4096 カウントで 1 周。400 は約 35 度。
static constexpr int kSweepAmp = 400;
static constexpr int kSweepStep = 10;
static constexpr uint32_t kSweepMs = 50;
static constexpr uint32_t kPosMs = 80;
static constexpr uint32_t kLiteMs = 40;
static constexpr uint32_t kArmRetryMs = 400;
static constexpr uint32_t kLogMs = 200;

// 速度 0 は最高速になるので使わない。制限は 1000 が最大のところを 300 に抑える。
static constexpr uint16_t kTorqueLimit = 300;
static constexpr uint16_t kSpeed = 80;
static constexpr uint8_t kAcc = 20;

// 連続で失敗したら、もう一度現在位置から取り直す。1 回の取りこぼしでは止めない。
static constexpr uint8_t kDropAfter = 3;

static bool gArmed = false;
static uint8_t gServoMiss = 0;
static int gLo = 0;
static int gHi = 0;
static int gDir = 1;
static uint16_t gGoal = 0;

static bool gPosOk = false;
static uint16_t gPos = 0;

static bool gLiteOk = false;
static uint8_t gLiteMiss = 0;
static uint16_t gLiteValue = 0;
static bool gBtn = false;

static uint32_t gNextSweepMs = 0;
static uint32_t gNextPosMs = 0;
static uint32_t gNextLiteMs = 0;
static uint32_t gNextArmMs = 0;
static uint32_t gNextLogMs = 0;

struct View {
    bool armed;
    bool posOk;
    bool liteOk;
    bool btn;
    uint16_t goal;
    uint16_t pos;
    uint16_t lite;
};

static bool viewSame(const View& a, const View& b) {
    return a.armed == b.armed && a.posOk == b.posOk && a.liteOk == b.liteOk && a.btn == b.btn &&
           a.goal == b.goal && a.pos == b.pos && a.lite == b.lite;
}

static View currentView() {
    View v;
    v.armed = gArmed;
    v.posOk = gPosOk;
    v.liteOk = gLiteOk;
    v.btn = gBtn;
    v.goal = gGoal;
    v.pos = gPos;
    v.lite = gLiteValue;
    return v;
}

static void paint(const View& v) {
    // ボタンだけ色を変える。数字の更新で赤が消えないように、押下中は毎回赤で塗る。
    const uint16_t bg = v.btn ? TFT_RED : TFT_BLACK;
    M5.Display.fillScreen(bg);
    M5.Display.setTextColor(TFT_WHITE, bg);
    M5.Display.setTextDatum(top_left);

    char line[24];
    int y = 36;
    if (v.btn) {
        M5.Display.setTextSize(3);
        M5.Display.drawString("BTN", 8, 4);
        M5.Display.setTextSize(2);
        y = 48;
    } else {
        M5.Display.setTextSize(2);
        M5.Display.drawString("FT-SCS", 8, 6);
    }

    if (v.liteOk) {
        snprintf(line, sizeof(line), "Lite %u", v.lite);
    } else {
        snprintf(line, sizeof(line), "Lite --");
    }
    M5.Display.drawString(line, 8, y);

    if (v.armed) {
        snprintf(line, sizeof(line), "Goal %u", v.goal);
    } else {
        snprintf(line, sizeof(line), "Goal wait");
    }
    M5.Display.drawString(line, 8, y + 28);

    if (v.posOk) {
        snprintf(line, sizeof(line), "Pos  %u", v.pos);
    } else {
        snprintf(line, sizeof(line), "Pos  --");
    }
    M5.Display.drawString(line, 8, y + 56);
}

static bool write8(uint8_t id, uint8_t addr, uint8_t value) {
    const uint8_t param[2] = {addr, value};
    FtPacket reply;
    return gFt.transact(id, kFtWrite, param, 2, &reply);
}

static bool write16(uint8_t id, uint8_t addr, uint16_t value) {
    const uint8_t param[3] = {addr, (uint8_t)(value & 0xFF), (uint8_t)(value >> 8)};
    FtPacket reply;
    return gFt.transact(id, kFtWrite, param, 3, &reply);
}

static bool readBytes(uint8_t id, uint8_t addr, uint8_t len, FtPacket* reply) {
    const uint8_t param[2] = {addr, len};
    if (!gFt.transact(id, kFtRead, param, 2, reply)) {
        return false;
    }
    // 短い応答を成功にすると、隣のレジスタを別の値として表示する。
    return reply->len >= len;
}

static void noteServoMiss() {
    if (gServoMiss < 255) {
        ++gServoMiss;
    }
    if (gServoMiss < kDropAfter) {
        return;
    }
    gArmed = false;
    gPosOk = false;
    gServoMiss = 0;
    // 次の arm は、この時刻から kArmRetryMs 後。未来の時刻を入れると符号なしの差がすぐ満了する。
    gNextArmMs = millis();
}

// 端に近いときは、往復の窓を 0〜4095 の中へずらす。幅は入るときだけ保つ。
static void placeWindow(uint16_t center) {
    int lo = (int)center - kSweepAmp;
    int hi = (int)center + kSweepAmp;
    if (lo < 0) {
        hi -= lo;
        lo = 0;
    }
    if (hi > (int)kFtPosMax) {
        lo -= hi - (int)kFtPosMax;
        hi = (int)kFtPosMax;
    }
    if (lo < 0) {
        lo = 0;
    }
    if (hi < lo) {
        hi = lo;
    }
    gLo = lo;
    gHi = hi;
}

static bool armServo() {
    FtPacket reply;
    if (!readBytes(kFtServoId, kFtRegPresent, 2, &reply)) {
        return false;
    }
    const uint16_t raw = ftU16Le(reply.data);
    if (raw > kFtPosMax) {
        return false;
    }
    // 前回の試験でトルクが残っていても、現在位置を書く前に一度脱力する。
    if (!write8(kFtServoId, kFtRegTorque, kFtTorqueOff)) {
        return false;
    }
    if (!write16(kFtServoId, kFtRegTorqueLimit, kTorqueLimit)) {
        return false;
    }
    if (!write8(kFtServoId, kFtRegAcc, kAcc)) {
        return false;
    }
    if (!write16(kFtServoId, kFtRegSpeed, kSpeed)) {
        return false;
    }
    // この書き込みでトルクが戻る。目標はいまの位置なので、その場で保持してから往復に入る。
    if (!write16(kFtServoId, kFtRegGoal, raw)) {
        write8(kFtServoId, kFtRegTorque, kFtTorqueOff);
        return false;
    }
    gGoal = raw;
    gPos = raw;
    gPosOk = true;
    gServoMiss = 0;
    gDir = 1;
    placeWindow(raw);
    gArmed = true;
    // 最初の一歩は、保持がバスに載ってから 1 周期あとに出す。
    gNextSweepMs = millis();
    gNextPosMs = millis();
    return true;
}

static void stepGoal() {
    if ((int)gGoal >= gHi) {
        gDir = -1;
    } else if ((int)gGoal <= gLo) {
        gDir = 1;
    }
    int next = (int)gGoal + gDir * kSweepStep;
    if (next > gHi) {
        next = gHi;
    }
    if (next < gLo) {
        next = gLo;
    }
    if (!write16(kFtServoId, kFtRegGoal, (uint16_t)next)) {
        noteServoMiss();
        return;
    }
    gServoMiss = 0;
    gGoal = (uint16_t)next;
}

static void readPosition() {
    FtPacket reply;
    if (!readBytes(kFtServoId, kFtRegPresent, 2, &reply)) {
        noteServoMiss();
        return;
    }
    const uint16_t raw = ftU16Le(reply.data);
    if (raw > kFtPosMax) {
        noteServoMiss();
        return;
    }
    gServoMiss = 0;
    gPos = raw;
    gPosOk = true;
}

static void readLite() {
    FtPacket reply;
    if (!readBytes(kFtLiteId, kFtLiteRegRandom, kFtLiteReadLen, &reply)) {
        if (gLiteMiss < 255) {
            ++gLiteMiss;
        }
        // 1 回のタイムアウトで BTN を消すと、押し続けていても赤が点滅する。
        if (gLiteMiss >= kDropAfter) {
            gLiteOk = false;
            gBtn = false;
        }
        return;
    }
    gLiteMiss = 0;
    gLiteOk = true;
    gLiteValue = ftU16Le(reply.data);
    gBtn = reply.data[2] != 0;
}

static void logLine() {
    Serial.printf("@arm=%d lite_ok=%d lite=%u btn=%d goal=%u pos_ok=%d pos=%u\n",
                  gArmed ? 1 : 0,
                  gLiteOk ? 1 : 0,
                  gLiteValue,
                  gBtn ? 1 : 0,
                  gGoal,
                  gPosOk ? 1 : 0,
                  gPos);
}

void setup() {
    auto cfg = M5.config();
    M5.begin(cfg);
    // 画面の初期化のあとで Grove を UART にする。PORT.A は G1 と G2。
    Serial.begin(115200);
    Serial.println("@hello name=atom-ftscs-master servo=1 lite=2");
    if (!ftBuilderOk()) {
        Serial.println("@err builder");
    }

    gFt.begin(&gBus, kRs485RxPin, kRs485TxPin);

    View blank = currentView();
    paint(blank);
}

void loop() {
    const uint32_t now = millis();

    // Lite を先に読む。サーボを探しているあいだも、ボタンを画面に出せるようにする。
    if ((uint32_t)(now - gNextLiteMs) >= kLiteMs) {
        gNextLiteMs = now;
        readLite();
    }

    if (!gArmed) {
        if ((uint32_t)(now - gNextArmMs) >= kArmRetryMs) {
            gNextArmMs = now;
            armServo();
        }
    } else {
        if ((uint32_t)(now - gNextSweepMs) >= kSweepMs) {
            gNextSweepMs = now;
            stepGoal();
        }
        if (gArmed && (uint32_t)(now - gNextPosMs) >= kPosMs) {
            gNextPosMs = now;
            readPosition();
        }
    }

    static bool painted = false;
    static View shown;
    const View nowView = currentView();
    if (!painted || !viewSame(shown, nowView)) {
        paint(nowView);
        shown = nowView;
        painted = true;
    }

    if ((uint32_t)(now - gNextLogMs) >= kLogMs) {
        gNextLogMs = now;
        logLine();
    }
}
